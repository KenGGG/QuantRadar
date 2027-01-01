"""Read and verify already registered BulletTrade artifacts."""
from __future__ import annotations

import csv
import hashlib
import io
import json
import math
import re
from dataclasses import dataclass
from datetime import date, datetime

from .core.errors import NotFoundError

RUN = r"^[0-9a-f]{32}$"
DAILY = "daily_records.csv"
MAX_DAILY_BYTES = 16 * 1024 * 1024
COST_KEYS = ("order_cost", "order_cost_overrides", "slippage", "slippage_map")
ENGINE_KEYS = ("source_fingerprint", "adapter_fingerprint", "native_config_fingerprint", "dependency_versions")


class InputIssue(ValueError):
    def __init__(self, code, message):
        super().__init__(message)
        self.code = code


def canonical(value):
    return json.dumps(value, sort_keys=True, ensure_ascii=False, separators=(",", ":"), allow_nan=False)


def digest(value):
    return hashlib.sha256(canonical(value).encode("utf-8")).hexdigest()


@dataclass(frozen=True)
class Account:
    run_id: str
    name: str
    days: dict[date, float]
    start: date
    end: date
    initial_cash: float
    assumptions: dict
    evidence: dict


def _verified(runtime, run_id, name, entries, limit):
    entry = entries.get(name)
    if entry is None:
        raise InputIssue("missing_artifact", f"未登记 {name}。")
    if not 0 < entry["bytes"] <= limit:
        raise InputIssue("artifact_size", f"{name} 大小超出读取范围。")
    path = runtime.run_dir(run_id) / name
    try:
        if path.resolve(strict=True) != runtime.root.resolve() / "runs" / run_id / name or not path.is_file():
            raise OSError("not in run directory")
        with path.open("rb") as source:
            raw = source.read(limit + 1)
    except (OSError, RuntimeError) as exc:
        raise InputIssue("unreadable_artifact", f"无法读取登记的 {name}。") from exc
    if len(raw) != entry["bytes"] or hashlib.sha256(raw).hexdigest() != entry["sha256"]:
        raise InputIssue("artifact_hash_mismatch", f"{name} 的 SHA-256 或字节数不符。")
    return raw


def daily_equity(raw):
    reader = csv.DictReader(io.StringIO(raw.decode("utf-8-sig"), newline=""), strict=True)
    fields = reader.fieldnames or []
    if not {"date", "total_value"}.issubset(fields) or len(fields) != len(set(fields)):
        raise ValueError("缺少日期或总资产，或表头重复")
    result = {}
    previous = None
    for row in reader:
        if None in row or any(value is None for value in row.values()):
            raise ValueError(f"第 {reader.line_num} 行列数不符")
        timestamp = datetime.fromisoformat(row["date"])
        if timestamp.tzinfo is not None:
            raise ValueError("日账需用本地交易日期")
        day = timestamp.date()
        if previous is not None and day <= previous:
            raise ValueError(f"{day} 日期重复或逆序")
        equity = float(row["total_value"])
        if not math.isfinite(equity) or not 1e-12 <= equity <= 1e18:
            raise ValueError(f"{day} 账户权益超出有效范围")
        result[day] = equity
        previous = day
    if not result:
        raise ValueError("缺少日账记录")
    return result


def _metadata(run):
    request = run["request"]
    effective = run.get("effective") or {}
    settings = effective.get("settings") or {}
    policy = effective.get("engine_policy") or {}
    env = run.get("environment") or {}
    if (
        not all(key in settings for key in COST_KEYS)
        or not isinstance(settings["order_cost"], dict) or not settings["order_cost"]
        or not isinstance(settings.get("options"), dict) or not policy.get("strict_data")
        or not all(env.get(key) for key in ENGINE_KEYS)
    ):
        raise InputIssue("missing_assumptions", "回测缺少可核对的成本、执行或引擎元数据。")
    if request.get("frequency", "day") != "day":
        raise InputIssue("unsupported_frequency", "稳健性验证需要 1 日 1 行的日频回测。")
    options = dict(settings["options"])
    # The universe can be the subject of a parameter trial. Each sealed replay
    # still has to match its own training run's full strategy configuration.
    options.pop("universe", None)
    assumptions = {
        "costs": {key: settings[key] for key in COST_KEYS},
        "options": options,
        "engine_policy": policy,
        "engine": {key: env[key] for key in ENGINE_KEYS},
        "execution_model": effective.get("execution_model") or request.get("execution_model", "native"),
        "benchmark": effective.get("benchmark"),
        "reference_date": request.get("reference_date"),
        "initial_cash": float(request["initial_cash"]),
        "subportfolios": settings.get("subportfolios"),
    }
    if any(
        '"value":"unknown"' in canonical(assumptions[key]) for key in ("costs", "options")
    ):
        raise InputIssue("unverifiable_assumptions", "回测成本或执行设置含未序列化对象。")
    start, end = (date.fromisoformat(request[key]) for key in ("start_date", "end_date"))
    if start > end or not 1e-12 <= assumptions["initial_cash"] <= 1e12:
        raise ValueError("起止日期或初始资金无效")
    return request, settings, assumptions, start, end


def load_account(runtime, store, run_id):
    if re.fullmatch(RUN, run_id) is None:
        raise InputIssue("invalid_id", "回测 ID 格式无效。")
    try:
        run = store.run(run_id)
        entries = {item["name"]: item for item in store.artifacts(run_id)} if run["status"] == "SUCCEEDED" else {}
    except NotFoundError as exc:
        raise InputIssue("run_missing", "回测不存在。") from exc
    except (OSError, ValueError) as exc:
        raise InputIssue("unreadable_run_metadata", "回测登记的输入或配置无法读取。") from exc
    if run["status"] != "SUCCEEDED":
        raise InputIssue("run_not_successful", f"回测结束状态为 {run['status']}。")
    try:
        request, settings, assumptions, start, end = _metadata(run)
        daily = daily_equity(_verified(runtime, run_id, DAILY, entries, MAX_DAILY_BYTES))
        if next(iter(daily)) < start or next(reversed(daily)) > end:
            raise ValueError("日账日期超出登记的回测日期")
        parameters = request.get("extras") or {}
        if not isinstance(parameters, dict):
            raise ValueError("回测参数应为对象")
        revision = store.revision(run["revision_id"])
        source = _verified(runtime, run_id, "strategy.py", entries, 4 * 1024 * 1024)
        original = revision["source"].encode("utf-8")
        source_sha = hashlib.sha256(original).hexdigest()
        if source_sha != revision["source_hash"] or source not in (original, original.replace(b"\n", b"\r\n")):
            raise InputIssue("revision_mismatch", "运行源码与登记的策略版本不一致。")
        config = {
            "strategy_source_sha256": source_sha,
            "parameters": parameters,
            "data_requirements": request.get("data_requirements"),
            "universe": settings["options"].get("universe"),
        }
        evidence = {
            "run_id": run_id,
            "revision_id": run["revision_id"],
            "strategy_id": revision["strategy_id"],
            "requested_start": start.isoformat(),
            "requested_end": end.isoformat(),
            "first_session": next(iter(daily)).isoformat(),
            "last_session": next(reversed(daily)).isoformat(),
            "sessions": len(daily),
            "finished_at": run.get("finished_at"),
            "data_mode": request.get("data_mode"),
            "artifact": entries[DAILY],
            "strategy_artifact": entries["strategy.py"],
            "config_sha256": digest(config),
            "config": config,
            "assumptions_sha256": digest(assumptions),
        }
    except InputIssue:
        raise
    except (KeyError, TypeError, ValueError, csv.Error, NotFoundError) as exc:
        raise InputIssue("invalid_run_evidence", "回测配置或日账格式无效。") from exc
    return Account(run_id, request.get("strategy_name") or run_id, daily, start, end,
                   assumptions["initial_cash"], assumptions, evidence)
