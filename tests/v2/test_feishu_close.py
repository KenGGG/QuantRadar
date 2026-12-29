"""Local-only tests. Never contact Feishu or open a user's real binding."""

import base64
import hmac
import json
import os
from datetime import datetime
from http.client import HTTPException

import pytest

from scripts.after_close import binding, delivery, paper, state

URL = "https://open.feishu.cn/open-apis/bot/v2/hook/" + "00000000-0000-0000-0000-000000000000"
NOW = datetime(2026, 12, 29, 17, 15, tzinfo=paper.CHINA)
DAY = "2026-12-29"
REPORT = paper.warning(DAY, "数据不足。")


@pytest.mark.parametrize(
    "url",
    [
        URL.replace("https://", "http://"),
        URL.replace("feishu.cn", "feishu.cn.example.org"),
        URL + "?request=1",
        URL + "/more",
        URL.replace("open.", "abc@open."),
        URL + "\n",
    ],
)
def test_reject_unknown_webhook_origin_path_or_query(url):
    with pytest.raises(ValueError) as e:
        binding.Binding(url)
    assert url not in str(e.value)


@pytest.mark.skipif(os.name != "nt", reason="DPAPI is Windows-only")
def test_user_dpapi_round_trip_and_no_plaintext(tmp_path):
    client = binding.Binding(URL, "fake-test-secret")
    binding.save(tmp_path, client)
    assert binding.load(tmp_path) == client
    raw = (tmp_path / binding.FILENAME).read_bytes()
    for s in (URL, client.secret):
        assert s.encode() not in raw and s not in repr(client)
    assert len(list(tmp_path.iterdir())) == 1
    (tmp_path / binding.FILENAME).write_bytes(raw[:-10])
    with pytest.raises(OSError):
        binding.load(tmp_path)


def test_signed_and_unsigned_payloads():
    body = json.loads(delivery.payload(REPORT.text, "", 123))
    assert body == {"msg_type": "text", "content": {"text": REPORT.text}}
    signed = json.loads(delivery.payload(REPORT.text, "fake", 123))
    assert signed["timestamp"] == "123"
    assert signed["sign"] == base64.b64encode(hmac.digest(b"123\nfake", b"", "sha256")).decode()
    assert "fake" not in str(signed)


@pytest.mark.parametrize(
    "http_status,raw,expected",
    [
        (200, b'{"code":0}', ("accepted", 0)),
        (200, b'{"StatusCode":0}', ("accepted", 0)),
        (200, b'{"code":19021}', ("rejected", 19021)),
        (400, b'{"code":19024}', ("rejected", 19024)),
        (200, b'{"code":false}', ("unknown", None)),
        (200, b'{"code":0,"StatusCode":1}', ("unknown", None)),
        (200, b'{"msg":"success"}', ("unknown", None)),
        (302, b'{"code":0}', ("unknown", None)),
        (503, b'{"code":0}', ("unknown", None)),
        (200, b"<html>greeting</html>", ("unknown", None)),
    ],
)
def test_receipt(http_status, raw, expected):
    assert delivery.receipt(http_status, raw) == expected


@pytest.mark.parametrize("fail,expected", [("connect", "unreachable"), ("response", "unknown")])
def test_network_failures_never_echo_hook(monkeypatch, fail, expected, capsys):
    class FakeConnection:
        def __init__(self, host, port, **kwargs):
            assert host == "open.feishu.cn" and port == 443
            assert kwargs["context"].check_hostname

        def connect(self):
            if fail == "connect":
                raise TimeoutError(URL)

        def request(self, method, path, body, headers):
            assert method == "POST" and path.startswith("/open-apis/bot/v2/hook/")
            assert URL.encode() not in body

        def getresponse(self):
            raise HTTPException(URL)

        def close(self):
            pass

    monkeypatch.setattr(delivery, "HTTPSConnection", FakeConnection)
    assert delivery.post(binding.Binding(URL), b"{}") == (expected, None)
    assert URL not in str(capsys.readouterr())


@pytest.mark.parametrize("outcome", ["unknown", "accepted", "sending", "rejected", "unreachable"])
def test_one_per_day_survives_restart_and_ambiguous_attempts(tmp_path, monkeypatch, outcome):
    attempts = []
    target = binding.Binding(URL)

    def post(credential, data):
        attempts.append(json.loads(data)["content"]["text"])
        assert credential == target
        if outcome == "sending":
            raise InterruptedError
        return outcome, 0 if outcome == "accepted" else None

    monkeypatch.setattr(delivery, "post", post)
    with state.exclusive(tmp_path) as db:
        if outcome == "sending":
            with pytest.raises(InterruptedError):
                delivery.deliver(db, REPORT, target, now=NOW)
        else:
            assert delivery.deliver(db, REPORT, target, now=NOW)[0] == outcome
    with state.exclusive(tmp_path) as db:
        assert delivery.lookup(db, DAY)[0] == outcome
        newer = paper.warning(DAY, "另一份结果。")
        assert delivery.deliver(db, newer, target, now=NOW)[0] == "duplicate"
        assert attempts == [REPORT.text]
        repeat = delivery.deliver(db, REPORT, target, now=NOW, retry_rejected=True)
        if outcome in ("rejected", "unreachable"):
            assert len(attempts) == 2
        else:
            assert repeat[0] == "duplicate" and len(attempts) == 1
    raw = (tmp_path / "paper.sqlite").read_bytes()
    assert URL.encode() not in raw and REPORT.text.encode() not in raw


def test_no_backfill_or_preclose_message(tmp_path, monkeypatch):
    monkeypatch.setattr(delivery, "post", lambda *_: pytest.fail("unexpected external call"))
    with state.exclusive(tmp_path) as db:
        for now in (NOW.replace(day=30), NOW.replace(hour=14)):
            with pytest.raises(ValueError):
                delivery.deliver(db, REPORT, binding.Binding(URL), now=now)
        assert delivery.lookup(db, DAY) is None
