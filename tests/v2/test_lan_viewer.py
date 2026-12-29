import asyncio
from unittest.mock import patch
from ipaddress import IPv4Interface
from runpy import run_path
from pathlib import Path

import httpx


original_send = httpx.AsyncClient.send


async def mock_send(client, request, **kwargs):
    if request.url.host == "127.0.0.1" and request.url.port == 7242:
        return httpx.Response(200, text="<body></body>")
    return await original_send(client, request, **kwargs)


def test_lan_guard():
    with patch.object(httpx.AsyncClient, "send", new=mock_send):
        asyncio.run(check_guard())


async def check_guard():
    module = run_path(str(Path(__file__).resolve().parents[2] / "scripts/v2_lan.py"))
    allowed = module["tailscale_peer"]("100.99.1.2")
    app = module["viewer"](IPv4Interface("192.168.8.118/24"), [allowed])
    for peer in ("192.168.8.33", "192.168.9.33", "100.99.1.2", "100.99.1.3"):
        transport = httpx.ASGITransport(app=app, client=(peer, 5000))
        async with httpx.AsyncClient(transport=transport, base_url="https://192.168.8.118:7243") as client:
            if peer in {"192.168.9.33", "100.99.1.3"}:
                assert (await client.get("/")).status_code == 403
                continue
            assert (await client.get("/")).status_code == 200
            link = {"Sec-Fetch-Site": "cross-site", "Sec-Fetch-Mode": "navigate",
                    "Sec-Fetch-Dest": "document"}
            assert (await client.get("/", headers=link)).status_code == 200
            assert (await client.get("/api/v2/health", headers=link)).status_code == 403
            assert (await client.get("/", headers={**link, "Sec-Fetch-Dest": "iframe"})).status_code == 403
            assert (await client.post("/")).status_code == 403
            assert (await client.get("/", headers={"Origin": "https://example.org"})).status_code == 403
            assert (await client.get("/", headers={"Host": "example.org"})).status_code == 403

    local = module["viewer"](IPv4Interface("127.0.0.1/32"))
    for peer, status in [("127.0.0.1", 302), ("192.168.8.33", 403)]:
        transport = httpx.ASGITransport(app=local, client=(peer, 5000))
        async with httpx.AsyncClient(transport=transport, base_url="http://127.0.0.1:7243") as client:
            response = await client.get("/", headers={"Origin": "http://127.0.0.1:7243"})
            assert response.status_code == status
            if status == 302:
                assert response.headers["location"] == "http://127.0.0.1:7242/"
            assert (await client.post("/")).status_code == 403
