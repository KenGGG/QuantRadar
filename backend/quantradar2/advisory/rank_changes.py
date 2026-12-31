"""Explain the two archived screens without recomputing a score or changing a trade."""
from math import isfinite
import sqlite3

from . import Conflict


REGIMES = {"cold": "冷市", "warm": "温市", "hot": "热市"}
LIMIT = 8


def _name(row):
    return " ".join((row.get("name") or row["symbol"]).split())[:16]


def _number(value, digits):
    return f"{value:.{digits}f}"


def _change(label, old, new, digits=2, suffix=""):
    """Don't display identical rounded endpoints for a real change."""
    if old is None or new is None:
        return ""
    if old == new:
        return f"{label} {_number(new, digits)}{suffix}"
    for precision in range(digits, 8):
        a, b = _number(old, precision), _number(new, precision)
        if a != b:
            return f"{label} {a}{suffix}→{b}{suffix}"
    return label + ("微升" if new > old else "微降")


def _rows(paper):
    rows = {r["symbol"]: r for r in paper["rows"]}
    ranked = [r for r in rows.values() if r["status"] == "ranked"]
    order = sorted(ranked, key=lambda r: (-r["score"], r["symbol"]))
    if (len(rows) != len(paper["rows"]) or len(rows) != paper["counts"]["members"] or len(rows) != 300
            or any((r["rank"] is not None) != (r["status"] == "ranked") for r in rows.values())
            or any(r["rank"] != i or not isfinite(r["score"]) for i, r in enumerate(order, 1))):
        raise ValueError("invalid ranking")
    return rows


def _label(row):
    if row is None:
        return "非成分股"
    if row["rank"]:
        return f"第 {row['rank']} 名"
    if row["status"] in {"unknown", "missing"}:
        return "待核验"
    return "未入选"


def _financial_notes(old, new):
    a, b = old["facts"], new["facts"]
    if a["report_period"] != b["report_period"]:
        return f"财报期 {int(a['report_period'])}→{int(b['report_period'])}"
    if all(a[k] == b[k] for k in a if k != "pb_mrq"):
        return "财务指标未变"
    return "财务指标有更新"


def _screen(old, new, prior, today):
    """One side did not rank. Explain the actual failed checks for that day."""
    exiting = new is None or not new["rank"]
    failed, paper = (new, today) if exiting else (old, prior)
    if failed is None:
        return "调出沪深 300" if exiting else "新纳入沪深 300，符合筛选条件"
    if failed["status"] in {"unknown", "missing"}:
        return ("当日" if exiting else "上日") + "数据不齐，无法核实名次"
    if failed["status"] == "excluded":
        reason = {"st": "有 ST 风险标记", "paused": "停牌或无成交"}.get(failed["exclusion"], "不在主板范围")
        return reason if exiting else f"上日{reason}，今日通过筛选"
    checks = failed["checks"]
    rules = paper["rules"]
    a, b = old["facts"], new["facts"]
    notes = []
    for key in ("pb", "profit", "inflow", "cash", "roe", "growth"):
        if checks[key] is not False:
            continue
        if key == "pb":
            if old["close"] != new["close"]:
                notes.append(_change("股价", old["close"], new["close"]))
            value = _change("PB", old["pb_used"], new["pb_used"])
            condition = "须高于 3" if paper["index"]["regime"] == "hot" else "须大于 0 且低于 1"
            notes.append(f"{value}（{REGIMES[paper['index']['regime']]}{condition}）")
        elif key in {"profit", "inflow"}:
            item = "扣非归母利润" if key == "profit" else "经营现金流入"
            notes.append(item + ("不为正" if exiting else "转正"))
        else:
            if key == "cash":
                value = _change("现金流入比", old["cash_ratio"], new["cash_ratio"]) or "现金流入比"
                suffix = ""
            else:
                field, name = ("quarterly_roe", "ROE") if key == "roe" else ("quarterly_profit_growth", "净利同比")
                value, suffix = _change(name, a[field], b[field], suffix="%"), "%"
            notes.append(f"{value}（须高于 {rules[key]:g}{suffix}）")
    finance = _financial_notes(old, new)
    if not exiting:
        notes.insert(0, "上日未达标，今日通过筛选")
    if finance != "财务指标有更新":
        notes.append(finance)
    return "，".join(notes)


def _score_notes(old, new, regime, switched):
    first, last = old["facts"]["quarterly_roa"], new["facts"]["quarterly_roa"]
    notes = []
    if old["facts"]["report_period"] != new["facts"]["report_period"]:
        notes.append(_financial_notes(old, new))
    if regime != "hot" and old["pb_used"] != new["pb_used"]:
        notes.append(_change("PB", old["pb_used"], new["pb_used"]))
    if first != last:
        notes.append(_change("ROA", first, last, 3, "%"))
    if not switched:
        if old["score"] == new["score"]:
            notes.append("自身得分未变")
        else:
            notes.append(_change("得分", old["score"], new["score"], 4))
    return notes


def _movement(symbol, before, after, prior, today):
    old, new = before.get(symbol), after.get(symbol)
    label = f"{_name(new or old)} {_label(old)}→{_label(new)}"
    if not (old and old["rank"] and new and new["rank"]):
        return f"{label}，{_screen(old, new, prior, today)}"
    # Count the actual changes ahead of this name. Its score may have moved
    # against its rank, or remained constant while other stocks crossed it.
    was = {s for s, r in before.items() if r["rank"] and r["rank"] < old["rank"]}
    now = {s for s, r in after.items() if r["rank"] and r["rank"] < new["rank"]}
    up = old["rank"] > new["rank"]
    rows, others, delta = (before, after, was - now) if up else (after, before, now - was)
    peer = min(delta, key=lambda s: rows[s]["rank"])
    name = _name(rows[peer])
    other_rank = others.get(peer, {}).get("rank")
    if len(delta) > 1:
        driver = f"前面{'少' if up else '多'}了{name}等 {len(delta)} 只"
        counter = len(now - was if up else was - now)
        if counter:
            driver += f"，同时{'多' if up else '少'}了 {counter} 只"
    elif other_rank:
        driver = f"超过{name}" if up else f"被{name}超过"
        if after[peer]["score"] == new["score"]:
            driver += "（同分按代码排序）"
        elif before[peer]["score"] != after[peer]["score"] and prior["index"]["regime"] == today["index"]["regime"]:
            driver += "（" + _change("对方得分", before[peer]["score"], after[peer]["score"], 4) + "）"
    elif others.get(peer, {}).get("status") in {"missing", "unknown"}:
        driver = f"{name}当日待核验" if up else f"{name}上日待核验"
    else:
        driver = f"{name}落榜后顺位上升" if up else f"{name}新入榜并排在前面"
    regime = today["index"]["regime"]
    notes = _score_notes(old, new, regime, regime != prior["index"]["regime"])
    return "，".join([label, driver, *notes])

def explain(prior, today, delivered=False):
    before, after = _rows(prior), _rows(today)
    previous, current = prior["index"]["regime"], today["index"]["regime"]
    partial = not prior["complete_for_delivery"] or not today["complete_for_delivery"]
    source = "仅含可核实样本" if partial else ("飞书正式名单" if delivered else "本地已核验底稿")
    summary = f"对比 {prior['trade_date']} · {source}"
    if previous != current:
        summary += f"。{REGIMES[previous]}→{REGIMES[current]}，按{today['rules']['score']}排名，筛选门槛随之调整"
    held = {h["symbol"] for p in (prior, today) for h in p["holdings"]}
    moves, stable = [], []
    for symbol in sorted(before.keys() | after.keys()):
        old, new = before.get(symbol, {}), after.get(symbol, {})
        a, b = old.get("rank") or 301, new.get("rank") or 301
        if min(a, b) > 10 and symbol not in held:
            continue
        if a != b:
            priority = (0 if min(a, b) <= 6 and max(a, b) == 301 else
                        1 if min(a, b) == 1 or (a <= 5) != (b <= 5) or (a <= 6) != (b <= 6) else
                        2 if symbol in held else 3)
            moves.append((priority, min(a, b), b, symbol))
        elif a <= 6 and old["score"] != new["score"] and previous == current:
            stable.append((a, symbol))
    lines = [_movement(s, before, after, prior, today) for *_, s in sorted(moves)]
    if not moves:
        count = min(10, sum(r["rank"] is not None for r in after.values()))
        if count:
            scope = "前十" if count == 10 else f"前 {count} 名"
            summary += f"。{scope}及持仓名次未变"
        else:
            summary += "。两日均无可排名的候选"
        for rank, symbol in sorted(stable)[:2]:
            old, new = before[symbol], after[symbol]
            notes = _score_notes(old, new, current, False)
            lines.append("，".join([f"{_name(new)}仍排第 {rank} 名", *notes]))
    elif all(minrank > 6 for _, minrank, _, _ in moves):
        summary += "。前六名次未变"
    elif all(minrank > 5 for _, minrank, _, _ in moves):
        summary += "。前五名次未变"
    # Highlight qualification, leadership and target/retention boundary changes first.
    highlights = max(3, sum(priority <= 1 for priority, *_ in moves))
    return dict(basis_date=prior["trade_date"], basis_digest=prior.get("digest"), partial=partial,
                summary=summary, lines=lines, highlights=min(len(lines), LIMIT, highlights))


def comparison(store, portfolio, today):
    """A missing or untrusted prior never vetoes today's independently verified report."""
    day = today["closes"][-2]["day"]
    unavailable = dict(basis_date=day, basis_digest=None, partial=True, lines=[])
    try:
        prior, delivered = store.rank_baseline(portfolio["id"], portfolio["revision_id"], day)
        if prior is None:
            return unavailable | dict(summary=f"缺少上一交易日 {day} 的底稿，暂不比较名次。")
        if (prior["trade_date"] != day or prior["closes"][-1]["day"] != day
                or prior["portfolio_id"] != portfolio["id"] or prior["strategy_id"] != portfolio["strategy_id"]
                or prior["revision_id"] != portfolio["revision_id"]
                or prior["schema_version"] != today["schema_version"]
                or prior["strategy_sha256"] != today["strategy_sha256"]
                or prior["next_session"] not in (None, today["trade_date"])):
            raise Conflict("历史底稿与本次观察不匹配")
        if today["complete_for_delivery"] and not prior["complete_for_delivery"]:
            return unavailable | dict(summary=f"上一交易日 {day} 数据未齐，暂不比较名次。")
        return explain(prior, today, delivered)
    except (KeyError, TypeError, ValueError, AttributeError, IndexError, OverflowError, OSError, sqlite3.Error):
        return unavailable | dict(summary=f"上一交易日 {day} 的底稿未通过核验，暂不比较名次。")


def card_lines(changes):
    lines = changes["lines"]
    shown = []
    for line in lines[:changes.get("highlights", LIMIT)]:
        if sum(len(x.encode()) for x in shown) + len(line.encode()) > 3400:
            break
        shown.append(line)
    if len(lines) > len(shown):
        shown.append(f"另有 {len(lines) - len(shown)} 只变动，详见工作台。")
    return ["排名变化原因", changes["summary"], *("• " + line for line in shown)]
