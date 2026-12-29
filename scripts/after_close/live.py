"""One user-invoked paper run against the installed, loopback-only research API."""

from __future__ import annotations

import re
import time as clock
from datetime import date, datetime, time
from hashlib import sha256
from math import isfinite

import httpx
import pandas as pd

from . import paper, review, snapshot
from .paper import require

API = "http://127.0.0.1:7242/api/v2/"


def fetch_market(provider, day, holdings):
    health = provider._connection.request("admin.health", {}, timeout=15)
    health = health.get("value", health)
    require(
        health.get("features") == ["data"] and health.get("backend_type") == "big_qmt",
        "未连接到指定的只读行情服务。",
    )
    dates = provider.get_trade_days("2020-09-10", day)
    sessions = [pd.Timestamp(d).date().isoformat() for d in dates]
    require(
        len(sessions) >= 220 and sessions == sorted(set(sessions)) and sessions[-1] == day,
        "行情服务的交易日历未覆盖当日。",
    )
    for a, b in zip(sessions[-220:-1], sessions[-219:], strict=True):
        if a >= "2026-01-01":
            require(
                paper.next_session(date.fromisoformat(a)).isoformat() == b, "交易日历与交易所休市安排不符。"
            )
    members = set(provider.get_index_stocks(review.INDEX, date=day))
    require(len(members) == 300, "沪深 300 成分不完整。")
    universe = sorted(
        {s for s in members if s.startswith(("60", "00"))} | set(holdings) | {review.INDEX, paper.BENCHMARK}
    )
    closes = {}
    for start in range(0, len(universe), 40):
        batch = universe[start : start + 40]
        table = provider.get_price(
            batch,
            start_date=day,
            end_date=day + " 15:00:00",
            frequency="daily",
            fields=["open", "high", "low", "close", "volume"],
            fq="none",
            panel=False,
            fill_paused=False,
        )
        require(set(table.code) == set(batch) and len(table) == len(batch), "缺少当天成分或持仓的日线。")
        for row in table.itertuples():
            require(
                str(row.time)[:10] == day
                and all(isfinite(x) and x > 0 for x in (row.open, row.high, row.low, row.close, row.volume))
                and row.low <= min(row.close, row.open) <= max(row.close, row.open) <= row.high,
                "当日行情日期、成交量或价格异常。",
            )
            closes[row.code] = row.close
    st, limits = set(), {}
    for code in universe:
        if code in (review.INDEX, paper.BENCHMARK):
            continue
        info = provider.get_security_info(code, date=day)
        name = info.get("InstrumentName")
        require(info.get("InstrumentID") == code[:6] and name, "缺少当日证券状态。")
        if "ST" in name.upper():
            st.add(code)
        limits[code] = info.get("UpStopPrice")
    return {"sessions": sessions, "members": members, "closes": closes, "st": st, "limits": limits}


def market_for(day, holdings):
    from quantradar2.data_service import connect
    from quantradar2.runtime import Runtime

    provider = connect(Runtime.from_env())
    try:
        return fetch_market(provider, day, holdings)
    finally:
        provider._connection.close()


def validate_revision(client):
    version = client.get("revisions/" + paper.REVISION).raise_for_status().json()
    digest = sha256(version["source"].replace("\r\n", "\n").encode()).hexdigest()
    require(
        version["id"] == paper.REVISION
        and digest == review.SOURCE
        and version["strategy_id"] == "c1ec21ec462248949dad7c4d2025cf4b",
        "策略修订与已确认版本不符。",
    )


def native_run(client, day, existing=None, save_id=lambda _: None):
    validate_revision(client)
    body = paper.request_for(day)
    if existing is None:
        response = client.post("runs", json=body).raise_for_status().json()
        existing = response["id"]
        require(re.fullmatch("[0-9a-f]{32}", existing), "回测标识异常。")
        save_id(existing)
    require(re.fullmatch("[0-9a-f]{32}", existing), "回测标识异常。")
    until = clock.monotonic() + 1800
    while True:
        run = client.get("runs/" + existing).raise_for_status().json()
        require(run["id"] == existing and run["revision_id"] == paper.REVISION, "模拟运行的修订不一致。")
        req = run["request"]
        require(all(req[k] == v for k, v in body.items() if k != "revision_id"), "模拟运行参数不一致。")
        checked = datetime.fromisoformat(req["data_check"]["checked_at"]).astimezone(paper.CHINA)
        require(
            checked.date().isoformat() == day and checked.time() >= time(15),
            "模拟运行没有使用当日盘后数据。",
        )
        if run["status"] == "SUCCEEDED":
            return existing
        require(
            run["status"] in {"QUEUED", "STARTING", "RUNNING", "PREPARING", "FINALIZING"}
            and clock.monotonic() < until,
            "当日模拟运行未成功完成。",
        )
        clock.sleep(3)


def calculate(project, day, prior=None, existing=None, save_id=lambda _: None):
    root = project / "var/quantradar2/runs"
    run_id = ""
    stage = "模拟基准或交易日历未通过核验。"
    try:
        require(day > paper.BASE_DATE and paper.is_session(date.fromisoformat(day)), stage)
        previous = {paper.BASE_DATE: snapshot.baseline(root)}
        if prior:
            previous.update(prior)
        stage = "大 QMT 行情或交易日历无法核验。"
        market = market_for(day, previous[max(previous)][0])
        stage = "盘后模拟运行不可用。"
        with httpx.Client(base_url=API, trust_env=False, timeout=30, follow_redirects=False) as client:
            run_id = native_run(client, day, existing, save_id)
        stage = "模拟仓、策略记录或冻结数据未通过复核。"
        return snapshot.evaluate(root / run_id, day, market, previous)
    except paper.Gap as error:
        return paper.warning(day, str(error), run_id)
    except Exception as error:  # noqa: BLE001 - provider failures must yield only a sanitized warning
        # Never transfer a remote response, local path, token, or arbitrary exception into chat.
        print(f"{stage} [{type(error).__name__}]", flush=True)
        return paper.warning(day, stage, run_id)
