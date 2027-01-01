"""Rebuild the pinned White Horse monthly screen from an offline QMT archive."""
from __future__ import annotations

from collections import Counter
from datetime import date
from hashlib import sha256
from math import isclose, isfinite
from pathlib import Path
import json
import re

from .runtime import ROOT


INDEX = "000300.XSHG"
HORIZONS = (5, 20, 60)
STATES = ("cold", "warm", "hot")
RULES = {"cold": (2.0, 1.5, -15.0), "warm": (1.0, 2.0, 0.0), "hot": (0.5, 3.0, 20.0)}
FIELDS = (
    "valuation.pb_mrq", "indicator.quarterly_roa", "indicator.quarterly_roe",
    "indicator.quarterly_profit_growth", "indicator.quarterly_adjusted_profit",
    "cash_flow.quarterly_operating_inflow", "indicator.report_period", "indicator.publication_date",
)
FACTS = tuple(field.split(".")[1] for field in FIELDS)
ARTIFACTS = ("request.json", "strategy.py", "environment.json", "selection_audit.json",
             "financial_queries.json", "prepared_archive.json")
ID = re.compile(r"[a-f0-9]{32}")
HASH = re.compile(r"[a-f0-9]{64}")
MARKET_FILE = re.compile(r"market/[0-9]{6}\.(?:XSHG|XSHE)\.npz")
CORE_FILES = {"dataset.json", "history.json", "financial.npy", "corporate-actions.json"}


class WhiteEvidenceError(ValueError):
    pass


def require(ok, message):
    if not ok:
        raise WhiteEvidenceError(message)


def json_bytes(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False).encode("utf-8")


def checked_bytes(path, expected):
    raw = path.read_bytes()
    require(sha256(raw).hexdigest() == expected, f"文件摘要不符：{path.name}")
    return raw


def verified_run(run):
    """Chain completion -> archive -> DynamicProvider manifest -> frozen files."""
    require(bool(ID.fullmatch(run.name)), "回放目录名称须为运行 ID")
    completion_raw = (run / "completion.json").read_bytes()
    completion = json.loads(completion_raw)
    require(completion["status"] == "SUCCEEDED", "原运行未成功结束")
    artifacts = {item["name"]: item["sha256"] for item in completion["artifacts"]}
    require(len(artifacts) == len(completion["artifacts"]), "结案清单含重复文件")
    raw = {name: checked_bytes(run / name, artifacts[name]) for name in ARTIFACTS}
    archive = json.loads(raw["prepared_archive.json"])
    prepared = run / "prepared"
    require(prepared.resolve() == run.resolve() / "prepared", "冻结目录超出原运行")
    manifest_name = "prepared/dynamic-manifest.json"
    identity_name = "prepared/task-identity.json"
    manifest = json.loads(checked_bytes(run / manifest_name, archive[manifest_name]))
    identity = json.loads(checked_bytes(run / identity_name, archive[identity_name]))
    normalized_files = {name.replace("\\", "/"): digest for name, digest in manifest["files"].items()}
    require(manifest["version"] == 2 and bool(HASH.fullmatch(manifest["dataset_key"])),
            "不支持的冻结数据版本")
    require(len(normalized_files) == len(manifest["files"]) and normalized_files.keys() >= CORE_FILES
            and all(name in CORE_FILES or MARKET_FILE.fullmatch(name) for name in normalized_files)
            and archive == {f"prepared/{name}": digest for name, digest in normalized_files.items()}
            | {manifest_name: archive[manifest_name], identity_name: archive[identity_name]},
            "运行档案与冻结文件清单不一致")
    for name in (*normalized_files, "dynamic-manifest.json", "task-identity.json"):
        path = prepared / name
        require(path.resolve().is_relative_to(prepared.resolve()), "冻结文件位于档案之外")

    request = json.loads(raw["request.json"])
    request_input = {
        key: value for key, value in request.items() if key not in {"data_mode", "frozen_source_run_id", "data_check"}
    }
    source = raw["strategy.py"].replace(b"\r\n", b"\n")
    pinned_source = (ROOT / "examples/v2/white_horse_rotation.py").read_bytes().replace(b"\r\n", b"\n")
    environment = json.loads(raw["environment.json"])
    require(source == pinned_source and sha256(source).hexdigest() == identity["strategy_sha256"],
            "原运行策略与白马月调参考版本不一致")
    require(sha256(json_bytes(request_input)).hexdigest() == identity["request_sha256"]
            and request.get("reference_date") == identity["reference_date"]
            and all(environment[key] == identity[key] for key in (
                "adapter_fingerprint", "native_config_fingerprint", "source_fingerprint"
            )) and environment["dependency_versions"] == identity["dependencies"],
            "冻结任务身份与原运行不一致")
    require(request["data_mode"] in ("prepared", "replay") and request["frequency"] == "day"
            and request["execution_model"] == "daily_open_approximation"
            and request["data_requirements"]["financial_profile"] == "main_board_quarterly",
            "原运行不是白马月度开盘近似研究")

    from .dynamic_prepared import DynamicProvider

    provider = DynamicProvider(prepared, identity=identity)
    data = provider.dataset
    require(provider.manifest == manifest and data["kind"] == "historical_equity" and data["version"] == 2
            and data["stock_scope"] == "sh_sz_main_board" and data["execution_model"] == request["execution_model"]
            and data["run_start"] == request["start_date"] and data["run_end"] == request["end_date"]
            and not data["errors"] and INDEX in data["indexes"] and set(FIELDS) <= set(data["features"])
            and len(provider.symbol_index) == len(provider.symbols)
            and provider.financial.shape == (len(provider.symbols), len(data["financial_calendar"]), len(data["features"]))
            and normalized_files.keys() == CORE_FILES | {f"market/{s}.npz" for s in data["metadata"]},
            "冻结快照字段、区间或证券覆盖与任务身份不一致")
    days = data["calendar"]
    require(bool(days) and days == sorted(set(days)) and data["lower"] == days[0]
            and data["upper"] == days[-1] and days[-1] >= data["run_end"], "冻结交易日历无效")
    require(provider.financial_calendar.is_unique and provider.financial_calendar.is_monotonic_increasing
            and set(days) <= set(data["financial_calendar"]), "冻结财务日历无效")
    evidence = {
        "run_id": run.name,
        "strategy_sha256": identity["strategy_sha256"],
        "snapshot_key": manifest["dataset_key"],
        "completion_sha256": sha256(completion_raw).hexdigest(),
        "artifacts": {name: artifacts[name] for name in ARTIFACTS},
        "archive": archive,
        "files_verified": len(normalized_files),
        "run_start": data["run_start"], "run_end": data["run_end"], "price_cutoff": days[-1],
        "acquired_at": data["acquired_at"],
        "limitations": data["limitations"],
        "missing_input_counts": dict(Counter(row["kind"] for row in data["missing"])),
    }
    return provider, json.loads(raw["selection_audit.json"]), json.loads(raw["financial_queries.json"]), evidence


def schedule(days, start, end):
    sessions = [i for i, day in enumerate(days) if start <= day <= end]
    return [i for ordinal, i in enumerate(sessions) if ordinal == 1 or
            (ordinal > 1 and days[i][:7] != days[i - 1][:7])]


def classify(closes, previous):
    require(len(closes) == 220 and all(isfinite(x) and x > 0 for x in closes), "沪深 300 缺少 220 个已收盘交易日")
    floor, ceiling = min(closes), max(closes)
    height = (sum(closes[-5:]) / 5 - floor) / (ceiling - floor) if ceiling > floor else 0.5
    rebound = max(closes[-60:]) / floor
    state = "cold" if height < .20 else "hot" if height > .90 else "warm" if rebound > 1.20 else previous
    return state, height, rebound


def resolve_fact_values(raw, asof):
    facts = {field: float(raw[field]) if isfinite(raw[field]) else None for field in FACTS}
    cutoff = int(asof.replace("-", ""))
    for field in ("report_period", "publication_date"):
        stamp = facts[field]
        if stamp is None:
            continue
        require(stamp == int(stamp) and int(stamp) <= cutoff, f"{asof} 出现晚于决策截点或无效财务日期")
        day = date.fromisoformat(f"{int(stamp):08d}")
        facts[field] = int(day.strftime("%Y%m%d"))
    if facts["report_period"] is not None and facts["publication_date"] is not None:
        require(facts["report_period"] <= facts["publication_date"], "公告日期早于报告期")
    return facts


def score_facts(facts, state, rounded_pb):
    raw_pb = facts["pb_mrq"]
    pb = rounded_pb if state == "cold" and raw_pb is not None else raw_pb
    roa = facts["quarterly_roa"]
    roa_pb = roa / pb if pb is not None and pb > 0 and roa is not None else None
    score = roa if state == "hot" else roa_pb
    result = dict(facts=facts, pb_used=pb, cash_ratio=None, factor_score=score, roa=roa, roa_pb=roa_pb,
                  rank=None, rejection=[])
    missing = [field for field, value in facts.items() if value is None]
    if missing:
        return result | {"status": "missing_facts", "missing_facts": missing, "factor_score": None}
    cash, roe, growth = RULES[state]
    profit = facts["quarterly_adjusted_profit"]
    inflow = facts["quarterly_operating_inflow"]
    cash_ratio = inflow / profit if profit > 0 and inflow > 0 else None
    pb_ok = pb > 3 if state == "hot" else 0 < pb < 1
    failed = [field for field, ok in (
        ("adjusted_profit", profit > 0), ("operating_inflow", inflow > 0), ("roe", facts["quarterly_roe"] > roe),
        ("growth", facts["quarterly_profit_growth"] > growth), ("pb", pb_ok),
        ("cash_ratio", cash_ratio is not None and cash_ratio > cash),
    ) if not ok]
    return result | dict(status="rejected" if failed else "qualified", rejection=failed, cash_ratio=cash_ratio)


def number_equal(actual, expected):
    return isinstance(expected, (int, float)) and isfinite(expected) and isclose(actual, expected, rel_tol=1e-12, abs_tol=1e-12)


def verify_audit(month, audit, query, fact_codes):
    keys = ("date", "asof", "temperature", "pool", "complete", "qualified", "periods", "selected")
    require(all(month[key] == audit[key] for key in keys) and audit["pb_mode"] == "cold_buffer"
            and audit["strict_five"] is False
            and all(number_equal(month[key], audit[key]) for key in ("height", "rebound")),
            f"{month['date']} 全截面计数、选股、温度或参数与原审计不符")
    require(query["asof"] == month["asof"] and query["rows"] == month["pool"]
            and query["missing_rows"] == month["pool"] - month["complete"] and query["codes"] == fact_codes,
            f"{month['date']} 财务查询截点或股票范围与原查询不符")
    require(len(month["top"]) == len(audit["top"]), f"{month['date']} 原审计前十名单不完整")
    for row, old in zip(month["top"], audit["top"], strict=True):
        values = row["facts"] | {"pb_used": row["pb_used"], "cash_ratio": row["cash_ratio"], "score": row["factor_score"]}
        require(row["code"] == old["code"] and all(number_equal(value, old[field]) for field, value in values.items()),
                f"{month['date']} 前十股票顺序或因子值与原审计不符")


def month_screen(provider, days, pos, previous):
    import pandas as pd
    from .dynamic_prepared import jq
    from .fundamental_query import Field, query

    day, asof = days[pos], days[pos - 1]
    window = provider.get_price(INDEX, end_date=asof, count=220, fq="none", fields=["close", "volume", "paused"])
    require(list(window.index.strftime("%Y-%m-%d")) == days[pos - 220:pos]
            and not window.paused.any() and bool((window.volume > 0).all()), f"{day} 温度窗口缺少有效指数日线")
    state, height, rebound = classify(window.close.tolist(), previous)
    current = provider.current(pd.Timestamp(f"{day} 09:31"))
    members = sorted(jq(symbol) for symbol in provider.indexes[INDEX].members(day))
    require(len(members) == len(set(members)) == 300, f"{day} 沪深 300 成分不完整")
    main_board = {code for code in members if code.startswith(("60", "00"))}
    require(main_board == {code for code in provider.get_index_stocks(INDEX, day) if code.startswith(("60", "00"))},
            f"{day} 主板成分与回放范围不一致")
    rows = {}
    pool = []
    for code in members:
        row = rows[code] = {"code": code, "rank": None}
        if code not in main_board:
            row["status"] = "other_board"
        elif current[code].is_st:
            row["status"] = "st"
        elif code not in provider.dataset["metadata"]:
            row["status"] = "no_market"
        elif current[code].paused:
            row["status"] = "paused_or_missing"
        else:
            pool.append(code)
    code_field = Field("valuation", "code")
    columns = [Field(*field.split(".")) for field in FIELDS]
    frame = provider.get_fundamentals(query(code_field, *columns).filter(code_field.in_(pool)), date=asof)
    fact_codes = frame.code.tolist()
    require(len(set(fact_codes)) == len(fact_codes) == len(pool) and set(fact_codes) == set(pool),
            f"{day} 财务查询覆盖与基础池不符")
    for raw, rounded in zip(frame.to_dict("records"), frame.pb_mrq.round(2), strict=True):
        rows[raw["code"]].update(score_facts(resolve_fact_values(raw, asof), state, float(rounded)))
    ranked = sorted((rows[code] for code in pool if rows[code]["status"] == "qualified"),
                    key=lambda row: (-row["factor_score"], row["code"]))
    for rank, row in enumerate(ranked, 1):
        row["rank"] = rank
    complete = sum(rows[code]["status"] != "missing_facts" for code in pool)
    require(complete > 0, f"{day} 基础池无完整财务及估值")
    periods = dict(Counter(str(rows[code]["facts"]["report_period"]) for code in pool
                           if rows[code]["facts"]["report_period"] is not None))
    month = dict(date=day, asof=asof, previous_temperature=previous, temperature=state, height=height, rebound=rebound,
                 periods=periods, pool=len(pool), complete=complete, qualified=len(ranked), top=ranked[:10],
                 selected=[row["code"] for row in ranked[:6]], exclusions=dict(Counter(
                     rows[code]["status"] for code in members if code not in pool)),
                 start_window=days[pos - 220], close_window_end=asof)
    return month, rows, pool, fact_codes


def forward_return(days, position, horizon, prices, actions):
    """Buy at D open and value a single share and its pretax cash at D+N close."""
    target = position + horizon
    if target >= len(days):
        return {"status": "unmatured", "end_date": None}
    day, end = days[position], days[target]
    result = {"end_date": end}
    start, finish = prices.iloc[position], prices.iloc[target]
    begin_price, end_price = float(start.open), float(finish.close)
    if not isfinite(begin_price) or begin_price <= 0:
        return result | {"status": "missing_open"}
    if bool(start.paused) or not isfinite(start.volume) or start.volume <= 0:
        return result | {"status": "open_paused_or_missing"}
    if not isfinite(end_price) or end_price <= 0:
        return result | {"status": "missing_close", "open": begin_price}
    if bool(finish.paused) or not isfinite(finish.volume) or finish.volume <= 0:
        return result | {"status": "close_paused_or_missing", "open": begin_price}
    result.update(open=begin_price, close=end_price)
    if actions is None:
        return result | {"status": "missing_actions"}
    selected = [event for event in actions if day < event["date"] <= end]
    action_dates = [event["date"] for event in selected]
    action_fields = ("date", "interest", "stock_bonus", "stock_gift", "allot_num", "allot_price", "gugai")
    result.update(action_dates=action_dates,
                  action_events=[{key: event[key] for key in action_fields if key in event} for event in selected])
    if len(set(action_dates)) != len(action_dates):
        return result | {"status": "unsupported_action"}
    shares, cash = 1.0, 0.0
    for event in selected:
        bonus, gift, interest = (event[key] for key in ("stock_bonus", "stock_gift", "interest"))
        if (any(not isfinite(x) or x < 0 for x in (bonus, gift, interest)) or event["allot_num"]
                or event.get("gugai", 0)):
            return result | {"status": "unsupported_action"}
        cash += shares * interest
        shares *= 1 + bonus + gift
    return result | dict(
        status="observed", return_pct=(shares * end_price + cash) / begin_price - 1,
        shares=shares, pretax_cash=cash,
        interim_paused_or_missing=int(prices.paused.iloc[position + 1:target].sum()),
    )


def adjacent_changes(day, previous, rows, pool):
    prior_day, prior_rows = previous if previous is not None else (None, {})
    if prior_day:
        before_date = date.fromisoformat(prior_day)
        current_date = date.fromisoformat(day)
        if (current_date.year - before_date.year) * 12 + current_date.month - before_date.month != 1:
            prior_day, prior_rows = None, {}
    for code in pool:
        row, past = rows[code], prior_rows.get(code)
        before = past.get("rank") if past else None
        now = row["rank"]
        delta = before - now if before is not None and now is not None else None
        if prior_day is None:
            bucket = "no_prior"
        elif row["status"] == "missing_facts" or past and past["status"] == "missing_facts":
            bucket = "missing_facts"
        elif not past or "facts" not in past:
            bucket = "new_pool"
        elif before is None:
            bucket = "entered_rank" if now is not None else "unranked"
        elif now is None:
            bucket = "exited_rank"
        else:
            bucket = "up" if delta > 0 else "down" if delta < 0 else "flat"
        row.update(change=bucket, prior_rank=before, rank_delta=delta)
    left = sorted({code for code, past in prior_rows.items() if "facts" in past} - set(pool))
    return {"previous_date": prior_day, "left_pool": left}


def replay_white(run):
    provider, audits, queries, evidence = verified_run(run)
    days = provider.dataset["calendar"]
    positions = schedule(days, evidence["run_start"], evidence["run_end"])
    require(bool(positions) and [days[i] for i in positions] == [audit["date"] for audit in audits]
            and len(positions) == len(queries), "冻结月调日历与原排名审计或财务查询记录不一致")
    months = []
    previous = None
    state = "warm"
    for position, audit, query in zip(positions, audits, queries, strict=True):
        month, rows, pool, fact_codes = month_screen(provider, days, position, state)
        verify_audit(month, audit, query, fact_codes)
        state = month["temperature"]
        month["migration"] = adjacent_changes(month["date"], previous, rows, pool)
        for code in pool:
            prices = provider._frame(code)
            events = provider.actions.get(code)
            actions = sorted(events, key=lambda event: event["date"]) if events is not None else None
            rows[code]["returns"] = {
                str(horizon): forward_return(days, position, horizon, prices, actions) for horizon in HORIZONS
            }
        month["audit"] = {"matched": True, "original_top": [row["code"] for row in audit["top"]],
                          "original_selected": audit["selected"], "original_temperature": audit["temperature"],
                          "original_qualified": audit["qualified"], "original_pool": audit["pool"],
                          "original_complete": audit["complete"], "financial_query_codes_sha256": sha256(json_bytes(fact_codes)).hexdigest()}
        month["rows"] = list(rows.values())
        month["targets"] = {str(n): days[position + n] if position + n < len(days) else None for n in HORIZONS}
        month.pop("top")
        months.append(month)
        previous = (month["date"], rows)
    return months, evidence


def warning_workpaper(path, strategy_sha256, runs_dir):
    """Check an exported workpaper, without opening the advisory database."""
    from .advisory import PORTFOLIO_ID, STRATEGY_ID
    from .advisory.store import encode

    paper = json.loads(path.read_bytes())
    digest = paper.pop("digest")
    require(sha256(encode(paper).encode("utf-8")).hexdigest() == digest, "盘后预警底稿摘要不符")
    require(paper["schema_version"] == 1 and paper["strategy_sha256"] == strategy_sha256
            and paper["strategy_id"] == STRATEGY_ID and paper["portfolio_id"] == PORTFOLIO_ID
            and paper["complete_for_delivery"] is False and bool(paper["blockers"])
            and bool(ID.fullmatch(paper["run_id"])), "底稿身份不符或并非盘后预警")
    day = date.fromisoformat(paper["trade_date"]).isoformat()
    require(paper["trade_date"] == day and paper["closes"][-1]["day"] == day
            and len(paper["closes"]) == 220 and len(paper["rows"]) == paper["counts"]["members"] == 300,
            "盘后预警底稿的日期或行数不符")
    folder = runs_dir / paper["run_id"] / "prepared"
    checked_bytes(folder / "task-identity.json", paper["task_identity_sha256"])
    manifest = json.loads(checked_bytes(folder / "dynamic-manifest.json", paper["manifest_sha256"]))
    require(manifest["dataset_key"] == paper["dataset_key"], "盘后预警底稿与冻结数据键不符")
    return {key: paper[key] for key in (
        "trade_date", "run_id", "counts", "blockers", "dataset_key", "manifest_sha256", "task_identity_sha256"
    )} | {"digest": digest, "kind": "warning", "complete_for_delivery": False}
