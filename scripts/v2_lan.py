"""Serve the complete research workbench on a trusted home subnet."""
import argparse
import shutil
import subprocess
import sys
from ipaddress import IPv4Interface, ip_address, ip_network
from pathlib import Path

import httpx
import uvicorn
from fastapi import FastAPI, Request, Response
from fastapi.responses import HTMLResponse
from starlette.concurrency import run_in_threadpool

if __name__ == "__main__":
    from after_close.panel import HEADERS, Panel
else:
    from scripts.after_close.panel import HEADERS, Panel

ROOT = Path(__file__).resolve().parents[1]
STATE = ROOT / "var/lan"
PORT = 7243
UPSTREAM = httpx.URL("http://127.0.0.1:7242")
WRITE_METHODS = {"POST", "PUT", "PATCH", "DELETE"}


def tailscale_peer(value):
    address = ip_address(value)
    if address not in ip_network("100.64.0.0/10"):
        raise argparse.ArgumentTypeError("Expected a Tailscale IPv4 address")
    return address


def viewer(interface, peers=(), *, transport=None, panel=None):
    app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)
    panel = panel or Panel(ROOT)
    host = f"{interface.ip}:{PORT}"
    origin = ("http://" if interface.ip.is_loopback else "https://") + host
    css = (ROOT / "frontend/src/v2/mobile.css").read_bytes()

    @app.middleware("http")
    async def guard(request: Request, call_next):
        headers = request.headers
        peer = ip_address(request.client.host)
        if peer not in interface.network and peer not in peers:
            print(f"Rejected source {peer}", flush=True)
            return Response("Source address not allowed", 403)
        # Links from chats are cross-site even for top-level page navigation.
        target = request.scope["raw_path"]
        page_navigation = (
            request.method == "GET" and target in {b"/", b"/after-close"}
            and headers.get("sec-fetch-mode") == "navigate"
            and headers.get("sec-fetch-dest") == "document"
        )
        if headers.get("host") != host:
            return Response("Unexpected host", 403)
        if headers.get("origin", origin) != origin:
            return Response("Unexpected origin", 403)
        if headers.get("sec-fetch-site") in {"cross-site", "same-site"} and not page_navigation:
            return Response("Open the site home page directly", 403)
        if not target.startswith(b"/") or target.startswith(b"//"):
            return Response(status_code=400)
        if target == b"/after-close" and request.method in {"GET", "HEAD"}:
            return HTMLResponse(await run_in_threadpool(panel.show), headers=HEADERS)
        if target == b"/after-close/run":
            if (request.method != "POST" or request.scope["query_string"]
                    or headers.getlist("origin") != [origin]
                    or headers.get("sec-fetch-site", "same-origin") != "same-origin"
                    or headers.get("content-type", "").partition(";")[0] != "application/x-www-form-urlencoded"
                    or headers.get("content-length") != "14"):
                return Response(status_code=403)
            started = await run_in_threadpool(panel.show, submit=await request.body())
            if not started:
                return Response("当日不可重复投递，请返回刷新状态。", 409, media_type="text/plain", headers=HEADERS)
            return Response(status_code=303, headers={"Location": "/after-close", **HEADERS})
        query = request.scope["query_string"]
        # On this computer, use the original workbench and its native origin.
        if peer == interface.ip and target == b"/" and request.method in {"GET", "HEAD"}:
            return Response(status_code=302, headers={
                "Location": "http://127.0.0.1:7242/" + ("?" + query.decode("ascii") if query else ""),
                "Cache-Control": "no-store",
            })
        # Validate against the public origin before building a new local request.
        # Never forward browser cookies, credentials or proxy headers to 7242.
        body = None
        upstream_headers = {}
        if request.method in WRITE_METHODS:
            if (not request.url.path.startswith("/api/v2/")
                    or headers.getlist("origin") != [origin]
                    or headers.get("sec-fetch-site", "same-origin") != "same-origin"):
                return Response("Same-origin API request required", 403)
            body = await request.body()
            if body:
                if headers.get("content-type", "").partition(";")[0].strip().lower() != "application/json":
                    return Response("Expected JSON", 415)
                upstream_headers["Content-Type"] = "application/json"
        elif request.method not in {"GET", "HEAD"}:
            return Response(status_code=405)
        url = UPSTREAM.copy_with(raw_path=target + (b"?" + query if query else b""))
        try:
            async with httpx.AsyncClient(trust_env=False, timeout=90, transport=transport) as client:
                result = await client.request(request.method, url, content=body, headers=upstream_headers)
        except httpx.HTTPError:
            return Response("Local API unavailable", 502)
        data = result.content
        if target == b"/" and result.status_code == 200:
            data = data.replace(b"</head>", b"<style>" + css + b"</style></head>", 1)
        outgoing = {k: v for k, v in result.headers.items() if k in {"content-type", "content-disposition"}}
        outgoing.update({"Cache-Control": "no-store", "X-Frame-Options": "DENY",
                         "X-Content-Type-Options": "nosniff", "Referrer-Policy": "same-origin"})
        return Response(data, result.status_code, headers=outgoing)

    return app


if __name__ == "__main__":
    # Task Scheduler runs pythonw without a console.
    if sys.stderr is None:
        STATE.mkdir(parents=True, exist_ok=True)
        sys.stdout = sys.stderr = (STATE / "viewer.log").open("a", encoding="utf-8", buffering=1)
    parser = argparse.ArgumentParser()
    parser.add_argument("--tailscale-peer", action="append", type=tailscale_peer, default=[])
    parser.add_argument("address", help="Ethernet IPv4 with prefix, e.g. 192.168.8.118/24")
    options = parser.parse_args()
    interface = IPv4Interface(options.address)
    if str(interface) == "127.0.0.1/32":
        uvicorn.run(viewer(interface), host="127.0.0.1", port=PORT,
                    proxy_headers=False, access_log=False)
        sys.exit(0)
    if not any(interface.network.subnet_of(ip_network(n)) for n in ("10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16")):
        parser.error("Use a private LAN subnet")
    STATE.mkdir(parents=True, exist_ok=True)
    openssl = shutil.which("openssl") or r"C:\Program Files\Git\usr\bin\openssl.exe"
    cert = STATE / f"{interface.ip}.crt"
    key = cert.with_suffix(".key")
    if not cert.exists():
        subprocess.run([openssl, "req", "-x509", "-newkey", "rsa:3072", "-nodes",
                        "-keyout", str(key), "-out", str(cert), "-days", "365",
                        "-subj", "/CN=QuantRadar", "-addext", f"subjectAltName=IP:{interface.ip}"], check=True)
    subprocess.run([openssl, "x509", "-in", str(cert), "-noout", "-fingerprint", "-sha256"], check=True)
    print(f"https://{interface.ip}:{PORT}/", flush=True)
    uvicorn.run(viewer(interface, options.tailscale_peer), host=str(interface.ip), port=PORT,
                proxy_headers=False, access_log=False, ssl_certfile=str(cert), ssl_keyfile=str(key))
