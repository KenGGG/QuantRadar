"""Content-verified official exchange sessions for bounded, already closed intervals."""
import hashlib
import json
import os
import re
import tempfile
from datetime import date, datetime, timedelta
from pathlib import Path

from .data_health import CHINA
from .frozen import canonical
from .core.errors import DomainValidationError


def atomic_json(path, value):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as f:
        pending = Path(f.name)
        try:
            f.write(canonical(value))
            f.flush()
            os.fsync(f.fileno())
        except BaseException:
            f.close()
            pending.unlink(missing_ok=True)
            raise
    try:
        pending.replace(path)
    finally:
        pending.unlink(missing_ok=True)


def closed_through():
    now = datetime.now(CHINA)
    return (now.date() if now.hour >= 16 else now.date() - timedelta(days=1)).isoformat()


def archive_info(runtime, symbol, observed_at, info):
    if not re.fullmatch(r"\d{6}\.(XSHG|XSHE)",symbol):
        raise ValueError("证券代码格式无效")
    body = dict(security=symbol, observed_at=observed_at, source="big_qmt",
                start_date=str(info.get("start_date") or "")[:10], end_date=str(info.get("end_date") or "")[:10],
                type=info.get("type"))
    atomic_json(runtime.root/"calendars/metadata"/(symbol+".json"),
                dict(body=body,sha256=hashlib.sha256(canonical(body)).hexdigest()))


def archived_info(runtime):
    info = {}
    for path in (runtime.root/"calendars/metadata").glob("*.json"):
        record = json.loads(path.read_bytes())
        body = record["body"]
        if body["security"] != path.stem or hashlib.sha256(canonical(body)).hexdigest()!=record["sha256"]:
            raise DomainValidationError("日历关联证券信息校验失败：" + path.name)
        info[path.stem]=body
    return info


def archive(runtime, start, end, sessions):
    start, end = date.fromisoformat(start).isoformat(), date.fromisoformat(end).isoformat()
    if start > end:
        raise ValueError("交易日历日期倒置")
    days = [date.fromisoformat(str(d)[:10]).isoformat() for d in sessions]
    if days != sorted(set(days)) or any(d < start or d > end for d in days):
        raise ValueError("官方日历包含越界或乱序日期")
    confirmed = min(end, closed_through())
    if confirmed < start:
        return None
    body = dict(source="big_qmt_official", start=start, end=confirmed, confirmed_through=confirmed,
                acquired_at=datetime.now(CHINA).isoformat(), days=[d for d in days if d <= confirmed])
    if not body["days"]:
        return None  # An empty RPC reply cannot certify an exchange closure.
    identity = hashlib.sha256(canonical(body)).hexdigest()
    atomic_json(runtime.root / "calendars" / f"{start}_{confirmed}_{identity}.json", body)
    return identity


def lookup(runtime, start, end):
    candidates = []
    for path in (runtime.root / "calendars").glob("*.json"):
        match = re.fullmatch(r"(\d{4}-\d\d-\d\d)_(\d{4}-\d\d-\d\d)_([0-9a-f]{64})", path.stem)
        if not match or match[1] > start or match[2] < end:
            continue
        raw = path.read_bytes()
        if hashlib.sha256(raw).hexdigest() != match[3]:
            raise DomainValidationError("官方日历归档校验失败：" + path.name)
        body = json.loads(raw)
        if (body["source"], body["start"], body["confirmed_through"]) != ("big_qmt_official", match[1], match[2]):
            raise DomainValidationError("官方日历归档身份不符")
        candidates.append((body["acquired_at"], match[3], body))
    if not candidates:
        return None
    _, identity, body = max(candidates, key=lambda row: row[:2])
    return [d for d in body["days"] if start <= d <= end], archived_info(runtime), {
        "kind": "archived_official_calendar", "sha256": identity,
        "acquired_at": body["acquired_at"], "confirmed_through": body["confirmed_through"]}
