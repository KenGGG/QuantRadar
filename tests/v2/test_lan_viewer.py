"""Exercise the LAN boundary with simulated client addresses and a disposable API."""

import asyncio
from ipaddress import IPv4Interface
from pathlib import Path
from runpy import run_path

import httpx
from quantradar2.api import create_app
from quantradar2.runtime import Runtime

module = run_path(str(Path(__file__).resolve().parents[2] / "scripts/v2_lan.py"))
LAN = IPv4Interface("192.168.8.118/24")
ORIGIN = "https://192.168.8.118:7243"
HOME = {"Sec-Fetch-Site": "cross-site", "Sec-Fetch-Mode": "navigate", "Sec-Fetch-Dest": "document"}


def browser(app, peer, origin=ORIGIN):
    return httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app, client=(peer, 5000)),
        base_url=origin,
    )


def test_lan_guard(tmp_path):
    asyncio.run(check_guard(tmp_path))


async def check_guard(tmp_path):
    calls = []

    def upstream(request):
        calls.append(request)
        assert str(request.url).startswith("http://127.0.0.1:7242/")
        assert not {"authorization", "cookie", "x-forwarded-for", "origin"} & set(request.headers)
        return httpx.Response(200, text="<head></head><body></body>")

    transport = httpx.MockTransport(upstream)
    allowed = module["tailscale_peer"]("100.99.1.2")
    panel = module["Panel"](module["ROOT"], folder=tmp_path)
    app = module["viewer"](LAN, [allowed], transport=transport, panel=panel)
    for peer in ("192.168.9.33", "100.99.1.3"):
        async with browser(app, peer) as client:
            assert (await client.get("/", headers={"X-Forwarded-For": "192.168.8.11"})).status_code == 403
            assert (await client.post("/api/v2/runs", headers={"Origin": ORIGIN})).status_code == 403
    assert not calls

    for peer in ("192.168.8.33", "100.99.1.2"):
        async with browser(app, peer) as client:
            assert (await client.get("/")).status_code == 200
            response = await client.get("/", headers=HOME)
            assert (
                response.status_code == 200 and "<style>" in response.text and "只读" not in response.text
            )
            assert (await client.get("/api/v2/health", headers=HOME)).status_code == 403
            assert (await client.get("/", headers={**HOME, "Sec-Fetch-Dest": "iframe"})).status_code == 403
            assert (await client.get("/", headers={"Origin": "https://example.org"})).status_code == 403
            assert (await client.get("/", headers={"Host": "example.org"})).status_code == 403
            demo = await client.get("/after-close", headers=HOME)
            assert demo.status_code == 200 and "飞书群消息预览" in demo.text
            assert "飞书群「投资建议」" in demo.text and "未连接券商" in demo.text
            assert "机器人配置不可用" in demo.text and "<form" not in demo.text
            assert "default-src 'none'" in demo.headers["content-security-policy"]
            before = len(calls)
            for headers in (
                {},
                {"Origin": "null"},
                {"Origin": "https://example.org"},
                {"Origin": ORIGIN, "Sec-Fetch-Site": "cross-site"},
                {"Origin": ORIGIN, "Host": "wrong.local"},
            ):
                assert (await client.post("/api/v2/runs", headers=headers)).status_code == 403
                assert (
                    await client.post("/after-close/run", data={"day": "2026-12-29"}, headers=headers)
                ).status_code == 403
            client.headers.update(
                {
                    "Origin": ORIGIN,
                    "Sec-Fetch-Site": "same-origin",
                    "Authorization": "unused",
                    "Cookie": "test=unused",
                }
            )
            assert (await client.post("/assets/index.html")).status_code == 403
            assert (await client.post("/after-close")).status_code == 403
            assert (await client.post("/api/v2/runs", data={"foo": "bar"})).status_code == 415
            assert len(calls) == before
            result = await client.patch("/api/v2/research/item?code=a%20b", json={"title": "中文"})
            assert result.status_code == 200
            assert calls[-1].method == "PATCH"
            assert calls[-1].url.query == b"code=a%20b"
            assert "中文" in calls[-1].content.decode()

    local = module["viewer"](IPv4Interface("127.0.0.1/32"), transport=transport)
    for site, peer, origin in [(local, "127.0.0.1", "http://127.0.0.1:7243"), (app, str(LAN.ip), ORIGIN)]:
        async with browser(site, peer, origin) as client:
            response = await client.get("/?page=research")
            assert response.status_code == 302
            assert response.headers["location"] == "http://127.0.0.1:7242/?page=research"
    async with browser(local, "192.168.8.33", "http://127.0.0.1:7243") as client:
        assert (await client.get("/")).status_code == 403


def test_lan_workbench(tmp_path):
    api = create_app(Runtime(tmp_path, tmp_path / "absent.env"), worker=False)
    app = module["viewer"](LAN, transport=httpx.ASGITransport(app=api))
    asyncio.run(workbench_flow(app))


async def workbench_flow(app):
    async with browser(app, "192.168.8.33") as client:
        client.headers.update({"Origin": ORIGIN, "Sec-Fetch-Site": "same-origin"})
        strategies = "/api/v2/strategies"
        item = {"name": "手机草稿", "source": ""}
        draft = (await client.post(strategies, json=item)).json()
        path = strategies + "/" + draft["id"]
        item["source"] = "def initialize(context): pass"
        saved = (await client.put(path, json=item)).json()
        assert saved["revision"] == 2 and saved["source"] == item["source"]
        body = {
            "revision_id": saved["revision_id"],
            "start_date": "2026-09-01",
            "end_date": "2026-09-04",
            "data_requirements": {"securities": ["510300.XSHG"], "warmup_bars": 84},
        }
        assert (await client.post("/api/v2/runs", json={})).status_code == 422
        created = await client.post("/api/v2/runs", json=body)
        assert created.status_code == 202
        stop = await client.post("/api/v2/runs/" + created.json()["id"] + "/stop")
        assert stop.json()["status"] == "CANCELLED"
        assert (await client.delete(path)).is_success
        assert (await client.get(strategies)).json() == []
        assert (await client.post(path + "/restore")).is_success
        assert (await client.get(strategies)).json()[0]["name"] == item["name"]
