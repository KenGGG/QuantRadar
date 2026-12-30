"""Point-in-time trace of the pinned White Horse screen. No live prices or orders."""

from collections import Counter
from datetime import datetime
from hashlib import sha256
from math import isfinite

FIELDS = ("report_period", "publication_date", "pb_mrq", "quarterly_roa", "quarterly_roe",
          "quarterly_profit_growth", "quarterly_adjusted_profit", "quarterly_operating_inflow")
FIELD_LABELS = dict(zip(FIELDS, ("报告期", "公告日", "原始 PB", "单季 ROA", "单季 ROE", "净利润同比",
                               "单季扣非归母净利润", "单季经营现金流入")))
THRESHOLDS = {"cold": (2, 1.5, -15), "warm": (1, 2, 0), "hot": (0.5, 3, 20)}
BOARDS = {"sh": "沪市主板", "sz": "深市主板", "growth": "创业板", "star": "科创板",
          "bj": "北交所", "other": "其他板块"}
STATUS = {"ranked": "入选", "rejected": "条件未通过", "missing": "财务待核验",
          "excluded": "基础剔除", "unknown": "行情待核验"}


def board(symbol):
    if symbol.endswith(".BJ"):
        return "bj"
    if symbol.endswith(".SH"):
        if symbol.startswith("60"):
            return "sh"
        if symbol.startswith("68"):
            return "star"
    if symbol.endswith(".SZ"):
        if symbol.startswith("00"):
            return "sz"
        if symbol.startswith("30"):
            return "growth"
    return "other"


def constituents(provider, index, day):
    from ..dynamic_prepared import jq
    from .engine import require

    # The replay adapter intentionally filters out Beijing. The raw history must
    # still account for every constituent, including those without market frames.
    history = getattr(provider, "indexes", {}).get(index)
    native = provider.get_index_stocks(index, day)
    members = [jq(s) for s in history.members(day)] if history is not None else native
    require(len(members) == len(set(members)) == 300, "沪深 300 成分不完整")
    require({s for s in members if s.startswith(("60", "00"))} ==
            {s for s in native if s.startswith(("60", "00"))}, "沪深 300 主板成分与策略快照不一致")
    return sorted(members)


def zero_volume_bar(symbol, day, source_hashes=None):
    """The adapter also sets paused on a forward-filled day. Require the raw,
    hash-matched QMT file to contain a real zero-volume bar before exclusion."""
    from .. import qmt_files
    from ..dynamic_prepared import qmt
    from .calendar_rules import daily_path

    try:
        path = daily_path(qmt(symbol))
        if not path:
            return False
        expected = sha256(path.read_bytes()).hexdigest()
        # Before freezing only a dated local zero-volume bar can explain
        # a missing stock in a live batch. The archive must then match it.
        if source_hashes is not None and source_hashes.get(str(path)) != expected:
            return False
        raw = qmt_files.read_file(path)
        return any(r["date"] == day and r["volume"] == 0 for r in raw) and sha256(path.read_bytes()).hexdigest() == expected
    except (OSError, ValueError, TypeError, KeyError):
        return False


def daily(provider, symbol, day):
    """Only use a bar dated today. A filled close is not evidence of trading."""
    if "metadata" in provider.dataset and symbol not in provider.dataset["metadata"]:
        return None, None, None
    try:
        last = provider._frame(symbol).iloc[-1]
        if str(last.name)[:10] != day:
            return None, None, None
        volume, price = float(last.volume), float(last.close)
        if not isfinite(volume) or volume < 0:
            return None, None, None
        if bool(last.paused) and volume == 0:
            confirmed = zero_volume_bar(symbol, day, provider.dataset.get("source_hashes", {}))
            return (None, 0, True) if confirmed else (None, None, None)
        if bool(last.paused) or not volume or not isfinite(price) or price <= 0:
            return None, volume, None
        return price, volume, False
    except (KeyError, IndexError, ValueError, OSError, TypeError):
        return None, None, None


def base_screen(provider, day, members, held, labels):
    from ..dynamic_prepared import qmt

    rows = {}
    missing_bars = {qmt(r["symbol"]) for r in provider.dataset.get("missing", [])
                    if r.get("kind") in ("daily", "empty_daily")}
    for symbol in members:
        code = qmt(symbol)
        kind = board(code)
        shares, mark = held.get(symbol, (0, None))
        row = rows[symbol] = dict(symbol=code, name=labels.get(symbol, code), board=BOARDS[kind],
                                  st=None, paused=None, close=None, volume=None, held_shares=shares,
                                  held_price=mark, base=False, status="excluded", reasons=[],
                                  facts=None, checks=None, pb_used=None, cash_ratio=None, score=None, rank=None)
        if kind not in ("sh", "sz"):
            row.update(exclusion=kind, reasons=[row["board"]])
            continue
        st = provider.st
        row["st"] = st.status(code, day) if hasattr(st, "status") else ("ST" if st.is_st(code, day) else "")
        if row["st"]:
            row.update(exclusion="st", reasons=[row["st"] + " 风险标记"])
            continue
        if code not in missing_bars:
            row["close"], row["volume"], row["paused"] = daily(provider, symbol, day)
        if row["paused"] is None:
            row.update(status="unknown", exclusion="unknown", reasons=["缺少有效当日日线，无法核验交易状态"])
        elif row["paused"]:
            row.update(exclusion="paused", reasons=["停牌或无成交日线，按策略不可交易"])
        else:
            row.update(base=True, exclusion=None, status="missing")
    return rows


def minimum_period(day):
    year, mmdd = divmod(int(day.replace("-", "")), 10000)
    minimum = (year - 1) * 10000 + 930
    for first, quarter in ((501, 331), (901, 630), (1101, 930)):
        if mmdd >= first:
            minimum = year * 10000 + quarter
    return minimum


def filing_issues(values, minimum, cutoff):
    issues = [f"缺少{FIELD_LABELS[k]}" for k, v in values.items() if v is None]
    period, publication = values["report_period"], values["publication_date"]
    for key, number in (("报告期", period), ("公告日", publication)):
        if number is not None:
            try:
                if int(number) != number or len(str(int(number))) != 8:
                    raise ValueError
                datetime.strptime(str(int(number)), "%Y%m%d")
            except ValueError:
                issues.append(key + "无效")
    if period is not None and period < minimum:
        issues.append(f"报告期早于 {minimum}")
    if publication is not None:
        if publication > cutoff:
            issues.append("公告日晚于计算日")
        if period is not None and publication < period:
            issues.append("公告日早于报告期")
    return issues


def current_facts(provider, pool, day, trace=None):
    from .engine import require

    require(bool(pool), "沪深 300 主板候选为空")
    cutoff, minimum = int(day.replace("-", "")), minimum_period(day)
    data = provider.dataset
    columns = {name.split(".")[-1]: i for i, name in enumerate(data["features"])}
    days = data["financial_calendar"]
    day_index = days.index(day) if day in days else None
    facts = {}
    for symbol in pool:
        values = dict.fromkeys(FIELDS)
        if day_index is not None and symbol in provider.symbol_index:
            raw = provider.financial[provider.symbol_index[symbol], day_index]
            for key in FIELDS:
                if key in columns:
                    number = float(raw[columns[key]])
                    values[key] = number if isfinite(number) else None
        issues = filing_issues(values, minimum, cutoff)
        if trace is not None:
            trace[symbol].update(facts=values, reasons=issues)
        if not issues:
            facts[symbol] = values
    return facts


def rankings(facts, state, trace=None):
    """Produce both the ordered list and the individual decisions in the same pass."""
    import numpy as np
    from .engine import require

    cash, roe, growth = THRESHOLDS[state]
    scores = []
    for symbol, row in facts.items():
        # Match pandas Series.round(2), including binary half-to-even cases.
        pb = float(np.round(row["pb_mrq"], 2)) if state == "cold" else row["pb_mrq"]
        profit = row["quarterly_adjusted_profit"]
        inflow = row["quarterly_operating_inflow"]
        ratio = inflow / profit if profit > 0 else None
        require(isfinite(pb) and (ratio is None or isfinite(ratio)), "候选财务比率异常")
        checks = dict(pb=pb > 3 if state == "hot" else 0 < pb < 1, profit=profit > 0, inflow=inflow > 0,
                      cash=ratio > cash if ratio is not None else None,
                      roe=row["quarterly_roe"] > roe, growth=row["quarterly_profit_growth"] > growth)
        if trace is not None:
            reasons = dict(pb="PB 不高于 3" if state == "hot" else "PB 不在 (0, 1) 内",
                           profit="扣非归母净利润不为正", inflow="经营现金流入不为正",
                           cash=f"现金流入比不高于 {cash:g}", roe=f"ROE 不高于 {roe:g}%",
                           growth=f"净利润同比不高于 {growth:g}%")
            trace[symbol].update(pb_used=pb, cash_ratio=ratio, checks=checks, status="rejected",
                                 reasons=[reasons[k] for k, passed in checks.items() if passed is False])
        if all(checks.values()):
            roa = row["quarterly_roa"]
            score = roa if state == "hot" else roa / pb
            require(isfinite(score), "候选评分异常")
            scores.append(dict(symbol=symbol, pb=pb, roa=roa, score=score))
    scores.sort(key=lambda row: (-row["score"], row["symbol"]))
    if trace is not None:
        for rank, row in enumerate(scores, 1):
            trace[row["symbol"]].update(rank=rank, score=row["score"], status="ranked")
    return scores


def assemble(rows, diagnostics, sessions, closes, day, run_id, source_sha, archive, dataset_key, blocks):
    counts = Counter(r["status"] for r in rows.values())
    counts["members"] = len(rows)
    counts["base"] = sum(r["base"] for r in rows.values())
    counts["complete"] = counts["ranked"] + counts["rejected"]
    exclusions = Counter(r["exclusion"] for r in rows.values() if r["exclusion"])
    state = diagnostics["index"]["regime"]
    cash, roe, growth = THRESHOLDS[state]
    return dict(schema_version=1, trade_date=day, run_id=run_id, strategy_sha256=source_sha,
                manifest_sha256=archive["prepared/dynamic-manifest.json"], dataset_key=dataset_key,
                task_identity_sha256=archive["prepared/task-identity.json"], counts=dict(counts),
                exclusions=dict(exclusions), index=diagnostics["index"], minimum_period=minimum_period(day),
                last_rebalance=diagnostics["last_rebalance"], next_session=diagnostics["next_session"],
                next_rebalance_date=diagnostics["next_rebalance_date"], holdings=diagnostics["holdings"],
                rules=dict(cash=cash, roe=roe, growth=growth, score=diagnostics["score_formula"],
                           pb="PB > 3" if state == "hot" else "0 < PB < 1", pb_rounded=state == "cold"),
                complete_for_delivery=not blocks, blockers=blocks, rows=list(rows.values()),
                closes=[dict(day=d, close=c) for d, c in zip(sessions, closes, strict=True)])
