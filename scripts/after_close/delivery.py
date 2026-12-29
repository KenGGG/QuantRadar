"""A single Feishu text post. No redirects, address logging, proxies or retries."""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import ssl
from datetime import datetime
from http.client import HTTPException, HTTPSConnection
from urllib.parse import urlsplit

from . import paper
from .binding import Binding


def payload(text, secret, timestamp):
    data = {"msg_type": "text", "content": {"text": text}}
    if secret:
        key = f"{timestamp}\n{secret}".encode()
        data["timestamp"] = str(timestamp)
        data["sign"] = base64.b64encode(hmac.digest(key, b"", "sha256")).decode("ascii")
    return json.dumps(data, ensure_ascii=False).encode("utf-8")


def receipt(status, raw):
    """Only explicit success is accepted. Never persist or print the response body."""
    try:
        result = json.loads(raw)
    except (UnicodeError, ValueError):
        return "unknown", None
    if not isinstance(result, dict):
        return "unknown", None
    codes = [result[k] for k in ("code", "StatusCode") if k in result]
    if not codes or any(type(code) is not int for code in codes) or len(set(codes)) != 1:
        return "unknown", None
    if status == 200 and codes[0] == 0:
        return "accepted", 0
    if codes[0] and (status == 200 or 400 <= status < 500):
        return "rejected", codes[0]
    return "unknown", None


def post(binding: Binding, body: bytes):
    # Fixed origin and a validated path. Explicitly connect before the write so
    # an uncertain timeout after the write can never be mistaken for a DNS error.
    conn = HTTPSConnection("open.feishu.cn", 443, timeout=12, context=ssl.create_default_context())
    try:
        try:
            conn.connect()
        except (OSError, HTTPException):
            return "unreachable", None
        conn.request(
            "POST", urlsplit(binding.url).path, body, {"Content-Type": "application/json; charset=utf-8"}
        )
        response = conn.getresponse()
        return receipt(response.status, response.read(32768))
    except (OSError, HTTPException):
        return "unknown", None
    finally:
        conn.close()


def lookup(db, day):
    db.execute("""CREATE TABLE IF NOT EXISTS notifications (
        day TEXT PRIMARY KEY, kind TEXT NOT NULL, digest TEXT NOT NULL, run_id TEXT NOT NULL,
        status TEXT NOT NULL, code INTEGER, updated TEXT NOT NULL)""")
    return db.execute("SELECT status,code,updated,kind FROM notifications WHERE day=?", (day,)).fetchone()


def deliver(db, report, binding, *, now=None, retry_rejected=False):
    current = (now or datetime.now(paper.CHINA)).astimezone(paper.CHINA)
    if not paper.eligible(current) or report.day != current.date().isoformat():
        raise ValueError("只允许发送当日收盘后的状态。")
    if report.kind not in ("hold", "plan", "warning") or not report.text.startswith("【模拟仓 · "):
        raise ValueError("消息类型不符。")
    if db.isolation_level is not None or db.in_transaction:
        raise RuntimeError("发送前必须持久化去重记录。")
    previous = lookup(db, report.day)
    if previous and not (retry_rejected and previous[0] in ("rejected", "unreachable")):
        return "duplicate", previous[1]
    digest = hashlib.sha256(report.text.encode()).hexdigest()
    stamp = current.isoformat(timespec="seconds")
    body = payload(report.text, binding.secret, int(current.timestamp()))
    # The committed 'sending' row also protects against a crash during network I/O.
    claim = db.execute(
        """INSERT INTO notifications(day,kind,digest,run_id,status,updated)
           VALUES(?,?,?,?,'sending',?) ON CONFLICT(day) DO UPDATE SET
           kind=excluded.kind,digest=excluded.digest,run_id=excluded.run_id,
           updated=excluded.updated,status='sending',code=NULL
           WHERE ? AND status IN ('rejected','unreachable')""",
        (report.day, report.kind, digest, report.run_id, stamp, int(retry_rejected)),
    )
    if claim.rowcount != 1:
        return "duplicate", None
    status, code = post(binding, body)
    db.execute(
        "UPDATE notifications SET status=?,code=?,updated=? WHERE day=?",
        (status, code, datetime.now(paper.CHINA).isoformat(timespec="seconds"), report.day),
    )
    return status, code
