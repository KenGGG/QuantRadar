"""Resumable data-only preparation; completed datasets use the native replay format."""
from __future__ import annotations

import hashlib
import json
import tempfile
import threading
import time
import uuid
from pathlib import Path

import pandas as pd
from filelock import FileLock, Timeout

from .calendar_archive import archive, archive_info, atomic_json, closed_through
from .data_service import connect, settings
from .frozen import FrozenDataError, canonical
from .prepared import dates, decode_frame, encode_frame, prepare, requirements
from .runtime import engine_identity
from .storage import now


def verified_connection(runtime):
    provider = connect(runtime)
    try:
        reply = provider._connection.request("admin.health", {}, timeout=10)
        health = reply.get("value", reply)
        if health.get("backend_type") != "big_qmt" or health.get("features") != ["data"]:
            raise ValueError("补数要求独立的大 QMT 只读数据服务")
        return provider
    except BaseException:
        provider._connection.close()
        raise


def read_part(path):
    if not path.exists():
        return None
    try:
        record = json.loads(path.read_bytes())
        if hashlib.sha256(canonical(record["value"])).hexdigest() != record["sha256"]:
            return None
    except (ValueError, KeyError, TypeError):
        # This cache contains replaceable acquisition fragments. Frozen
        # dataset manifests and portable bundles use strict fail-closed reads.
        return None
    return record["value"]


def save_part(path, value):
    atomic_json(path, dict(sha256=hashlib.sha256(canonical(value)).hexdigest(), value=value))


class ResumeProvider:
    def __init__(self, remote, runtime, directory, progress):
        self.remote, self.runtime, self.directory, self.progress = remote, runtime, directory, progress
        self.reused = self.fetched = 0
        self.sessions = []
        self.drift = []

    def __getattr__(self, name):
        return getattr(self.remote, name)

    def get_trade_days(self, *args, **kwargs):
        days = self.remote.get_trade_days(*args, **kwargs)
        if len(args) == 2:
            archive(self.runtime, args[0], args[1], days)
            self.sessions = [pd.Timestamp(d) for d in days]
        return days

    def get_security_info(self, security, date):
        path = self.directory / security / "info" / (date + ".json")
        saved = read_part(path)
        if saved is not None:
            self.reused += 1
            return saved
        result = self.remote.get_security_info(security, date=date)
        if not result:
            raise ValueError(f"{security} 缺少 {date} 的证券信息")
        save_part(path, result)
        self.fetched += 1
        return result

    def get_price(self, security, **kwargs):
        # Counted probes remain independent live checks. Adjusted views are fetched
        # as entire ranges; they are never stitched across ex-dates or anchors.
        if kwargs.get("fq") != "none" or "count" in kwargs:
            return self.remote.get_price(security, **kwargs)
        start, end = pd.Timestamp(kwargs["start_date"]), pd.Timestamp(kwargs["end_date"])
        parts = []
        for month in pd.period_range(start, end, freq="M"):
            left, right = max(start, month.start_time), min(end, month.end_time.normalize())
            if not any(left <= d <= right for d in self.sessions):
                continue
            path = self.directory / security / f"raw-{left.date()}.json"
            saved = read_part(path)
            original = decode_frame(saved["frame"]) if saved else None
            # Reuse whole closed spans only. A five-bar overlap protects each
            # continuation against revisions at the join.
            if saved and saved["end"] >= str(right.date()):
                frame = original.loc[dates(original) <= right]
                self.reused += 1
            else:
                if original is None and parts:
                    previous = parts[-1].tail(5)
                    overlap_args = dict(kwargs,start_date=str(dates(previous)[0].date()),
                                        end_date=str(dates(previous)[-1].date()))
                    probe = self.remote.get_price(security, **overlap_args)
                    try:
                        pd.testing.assert_frame_equal(previous,probe,check_freq=False,check_exact=True)
                    except AssertionError:
                        for old in (self.directory / security).glob("raw-*.json"):
                            old.unlink()
                        raise ValueError(f"{security} 历史分片边界已变更，请重新采集") from None
                begin = left if original is None or original.empty else dates(original)[-min(5,len(original))]
                args = dict(kwargs, start_date=str(begin.date()), end_date=str(right.date()))
                fresh = self.remote.get_price(security, **args)
                if original is not None and not original.empty:
                    overlap = original.loc[dates(original) >= begin]
                    try:
                        pd.testing.assert_frame_equal(overlap, fresh.loc[dates(fresh) <= pd.Timestamp(saved["end"])],
                                                      check_freq=False, check_exact=True)
                    except AssertionError:
                        self.drift.append(dict(security=security, start=str(left.date()), end=saved["end"]))
                        # Earlier complete months may have been revised as well.
                        for old in (self.directory / security).glob("raw-*.json"):
                            old.unlink()
                        raise ValueError(f"{security} 历史重叠行情已变更，旧断点已失效，请重新采集")
                    frame = pd.concat([original.loc[dates(original) < begin], fresh])
                else:
                    frame = fresh
                encoded = encode_frame(frame)
                if len(frame) and (dates(frame).min() < left or dates(frame).max() > right):
                    raise ValueError(f"{security} 行情超出请求区间")
                if str(right.date()) <= closed_through():
                    save_part(path, dict(end=str(right.date()), frame=encoded))
                self.fetched += 1
            if not frame.empty:
                parts.append(frame)
            self.progress(security, str(right.date()), self.reused, self.fetched)
        if not parts:
            raise ValueError(f"{security} 在请求区间内缺少日线")
        combined = pd.concat(parts)
        info = self.get_security_info(security, date=min(str(end.date()),closed_through()))
        archive_info(self.runtime,security,min(str(end.date()),closed_through()),info)
        listing = pd.Timestamp(info.get("start_date") or start).normalize()
        delisting = pd.Timestamp(info.get("end_date") or end).normalize()
        first = max(start, listing)
        last = min(end, delisting, pd.Timestamp(closed_through()))
        required = {d for d in self.sessions if first <= d <= last}
        absent = sorted(required.difference(dates(combined)))
        if absent:
            # Discard the incomplete months so the next attempt fetches the gaps.
            for d in absent:
                path = self.directory / security / f"raw-{max(start,d.to_period('M').start_time).date()}.json"
                path.unlink(missing_ok=True)
            raise ValueError(f"{security} 缺少上市期间日线或停牌证据：" + "、".join(str(d.date()) for d in absent[:10]))
        return combined


def acquire(runtime, body, progress, *, provider_factory=verified_connection, environment=None):
    plan = requirements("", {"securities": body["securities"], "warmup_bars": body["warmup_bars"]})
    request = dict(start_date=body["start"], end_date=body["end"], reference_date=body["reference"],
                   benchmark=body.get("benchmark"), frequency="day", refresh_data=True)
    if not request["start_date"] <= request["end_date"] <= closed_through() or request["reference_date"] > closed_through():
        raise ValueError("仅支持已收市的历史日期区间和复权基准日")
    env = environment or engine_identity()
    identity = {k:env[k] for k in ("adapter_fingerprint","source_fingerprint","native_config_fingerprint","dependency_versions")}
    cache = runtime.root / "data-cache"
    base = cache / "acquisition"
    base.mkdir(parents=True, exist_ok=True)
    namespace = hashlib.sha256(canonical(dict(identity=identity, config=str(runtime.data_config.resolve()),
                                              port=settings(runtime).get("QMT_SERVER_PORT",58621),
                                              source="big_qmt", version=1))).hexdigest()
    remote = provider_factory(runtime)
    try:
        provider = ResumeProvider(remote, runtime, base / namespace, progress)
        with tempfile.TemporaryDirectory(dir=base) as directory:
            try:
                stats = prepare(provider, request, plan, Path(directory), cache, identity, {"acquisition":namespace})
            except FrozenDataError as error:
                if "bulk/window semantics differ" in str(error):
                    for symbol in set(plan["securities"]) | ({request["benchmark"]} if request["benchmark"] else set()):
                        for path in (provider.directory/symbol).glob("raw-*.json"):
                            path.unlink()
                raise
        return dict(stats, reused=provider.reused, fetched=provider.fetched, scope=plan, request=request)
    finally:
        # RemoteConnection.close is not idempotent after its event loop exits.
        try:
            remote._connection.close()
        except RuntimeError as error:
            if str(error) != "Event loop is closed":
                raise


def state(runtime):
    base = runtime.root / "data-cache/acquisition"
    path = base / "latest.json"
    if not path.is_file():
        return {"status":"not_started"}
    result = json.loads(path.read_bytes())
    if result["status"] == "running":
        try:
            with FileLock(base / "active.lock", timeout=0):
                result = json.loads(path.read_bytes())
                if result["status"] == "running":
                    result.update(status="interrupted", error="采集进程已结束，可使用原参数续传")
        except Timeout:
            pass
    return result


def submit(runtime, body):
    base = runtime.root / "data-cache/acquisition"
    base.mkdir(parents=True, exist_ok=True)
    lock = FileLock(base / "active.lock", timeout=0, thread_local=False)
    lock.acquire()
    path = base / "latest.json"
    job = dict(id=uuid.uuid4().hex, status="running", started_at=now(), request=body)
    def progress(symbol, through, reused, fetched):
        job.update(security=symbol, through=through, reused=reused, fetched=fetched)
        atomic_json(path, job)

    def work():
        try:
            for attempt in range(1,4):
                job["attempt"] = attempt
                atomic_json(path, job)
                try:
                    result = acquire(runtime, body, progress)
                    break
                except (ConnectionError,TimeoutError):
                    if attempt == 3:
                        raise
                    time.sleep(2**(attempt-1))
            job.update(status="completed", result=result)
        except Exception as error:
            job.update(status="interrupted", error=str(error)[:500])
        finally:
            try:
                job["finished_at"] = now()
                atomic_json(path, job)
            finally:
                lock.release()
    try:
        atomic_json(path, job)
        threading.Thread(target=work, name="qmt-daily-acquisition", daemon=True).start()
    except BaseException:
        lock.release()
        raise
    return {"id":job["id"]}
