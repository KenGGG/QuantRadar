import asyncio
from datetime import datetime
from hashlib import sha256
from ipaddress import IPv4Interface
from pathlib import Path
from types import SimpleNamespace

import httpx

from scripts import v2_lan
from scripts.after_close import delivery, panel, paper, state

ROOT = Path(__file__).resolve().parents[2]
NOW = datetime(2026, 12, 29, 17, tzinfo=paper.CHINA)
DAY = "2026-12-29"


def test_panel_escapes_matching_receipt_and_disallows_repeats(tmp_path, monkeypatch):
    page = panel.Panel(ROOT, folder=tmp_path)
    monkeypatch.setattr(page, "_ready", lambda folder: True)
    text = paper.warning(DAY, "<test>缺数据</test>").text
    digest = sha256(text.encode()).hexdigest()
    with state.exclusive(tmp_path) as db:
        delivery.lookup(db, DAY)
        db.execute(
            "INSERT INTO notifications VALUES (?, 'warning', ?, '', 'accepted', 0, ?)",
            (DAY, digest, NOW.isoformat()),
        )
        db.execute("CREATE TABLE reports(day TEXT, digest TEXT, body TEXT)")
        db.execute("INSERT INTO reports VALUES (?,?,?)", (DAY, digest, text))
    html = page.show(now=NOW)
    assert "飞书已接收" in html and "&lt;test&gt;缺数据" in html and "<test>" not in html
    assert "<form" not in html and "hook/" not in html and "dpapi" not in html
    assert page.show(submit=b"day=2026-12-29", now=NOW) is None
    assert "今日尚未推送" in page.show(now=NOW.replace(day=30))
    with state.exclusive(tmp_path) as db:
        db.execute("UPDATE reports SET body=?", ("未投递的新数据",))
    assert "未投递的新数据" not in page.show(now=NOW)


def test_panel_no_background_send_and_one_same_day_action(tmp_path, monkeypatch):
    page = panel.Panel(ROOT, folder=tmp_path)
    monkeypatch.setattr(page, "_ready", lambda folder: True)
    spawned = []

    def fake_launch(*, verify):
        spawned.append(verify)
        return SimpleNamespace(poll=lambda: None)

    monkeypatch.setattr(page, "_launch", fake_launch)
    assert "<form" not in page.show(now=NOW.replace(hour=14))
    assert "<form" not in page.show(now=NOW.replace(day=27))
    assert "<form" in page.show(now=NOW)
    assert page.show(submit=b"day=2026-12-28", now=NOW) is None
    assert page.show(submit=b"day=2026-12-29&url=x", now=NOW) is None
    assert not spawned
    assert page.show(submit=b"day=2026-12-29", now=NOW) == "started"
    assert "正在核对" in page.show(now=NOW)
    assert page.show(submit=b"day=2026-12-29", now=NOW) is None and spawned == [False]
    page.worker = SimpleNamespace(poll=lambda: 1, returncode=1)
    assert "<form" not in page.show(now=NOW)
    assert "<form" in page.show(now=NOW.replace(day=30))
    assert page.show(submit=b"day=2026-12-29", now=NOW.replace(day=30)) is None


def test_lan_post_accepts_only_fixed_same_origin_form():
    asyncio.run(check())


async def check():
    calls = []

    def submit(*, submit):
        calls.append(submit)
        return "started" if len(calls) == 1 else None

    app = v2_lan.viewer(IPv4Interface("192.168.8.118/24"), panel=SimpleNamespace(show=submit))
    origin = "https://192.168.8.118:7243"
    srv = httpx.ASGITransport(app=app, client=("192.168.8.19", 3500))
    async with httpx.AsyncClient(transport=srv, base_url=origin) as c:
        route = "/after-close/run"
        data = {"day": DAY}
        assert (await c.get(route)).status_code == 403
        assert (await c.post(route, data=data)).status_code == 403
        c.headers["Origin"] = origin
        assert (await c.post(route, json=data)).status_code == 403
        assert (await c.post(route, data={**data, "text": "anything"})).status_code == 403
        assert (await c.post(route + "?body=other", data=data)).status_code == 403
        assert (await c.post(route, data=data, headers={"Sec-Fetch-Site": "cross-site"})).status_code == 403
        assert not calls
        first = await c.post(route, data=data)
        assert first.status_code == 303 and first.headers["location"] == "/after-close"
        assert calls == [b"day=2026-12-29"]
        assert (await c.post(route, data=data)).status_code == 409
