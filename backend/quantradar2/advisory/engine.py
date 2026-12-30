"""White Horse after-close verification, dispatch and real portfolio accounting."""

import csv
import json
from bisect import bisect_right
from collections import defaultdict
from datetime import date, datetime, timedelta
from hashlib import sha256
from math import isclose, isfinite
from threading import Lock

from .. import qmt_files
from ..storage import Store
from . import BASELINE_ID, PORTFOLIO_ID, REVISION_ID, STRATEGY_ID, Conflict
from . import calendar_rules as calendar, feishu, market, workpaper
from .workpaper import FIELDS, THRESHOLDS, current_facts, rankings

BASE_DATE = "2026-12-28"
SOURCE_SHA = "4fafd1aeb9ff7290c19fdd0bb0bbbec1610db40677ef0ee535173b7ecf521f88"
INDEX = "000300.XSHG"
BENCHMARK = "000001.XSHG"
RUN_INPUTS = dict(start_date="2021-10-15", frequency="day", initial_cash=1_000_000,
                  benchmark=BENCHMARK, extras={}, data_mode="prepared",
                  execution_model="daily_open_approximation")
REGIME_LABELS = {"cold": "冷", "warm": "温", "hot": "热"}
REFRESH_RETRY = timedelta(minutes=30)
PENDING = "当日盘后刷新仍在运行，完成后可重新生成建议"


class DataGap(ValueError):
    """A failed verification with a locally defined explanation."""


def require(condition, message):
    if not condition:
        raise DataGap(message)


def reference_closes(symbol):
    try:
        path = calendar.daily_path(symbol)
        if path is not None:
            return {row["date"]: row["close"] for row in qmt_files.read_file(path)
                    if isfinite(row["close"]) and row["close"] > 0}
    except (OSError, ValueError, KeyError, TypeError):
        pass
    return {}


def percent(numerator, denominator, default=0.0):
    return 100 * numerator / denominator if denominator > 0 else default


def performance(portfolio, executions, now=None):
    current = calendar.local_time(now)
    today = current.date().isoformat()
    close_cutoff = today if current.time() >= calendar.CLOSE else (current.date() - timedelta(days=1)).isoformat()
    rows = sorted((row for row in executions if row["execution_status"] in {"FILLED", "PARTIAL"}
                   and datetime.fromisoformat(row["executed_at"]) <= current),
                  key=lambda row: (row["executed_at"], row["created_at"], row["id"]))
    by_date = defaultdict(list)
    for row in rows:
        by_date[row["executed_at"][:10]].append(row)
    prices = {}
    for symbol in {r["symbol"] for r in rows if r["side"] in {"BUY", "SELL"}}:
        quotes = reference_closes(symbol)
        prices[symbol] = sorted((day, price) for day, price in quotes.items() if day <= close_cutoff)

    initial = cash = portfolio["initial_cash"]
    flow = fees = dividends = 0.0
    positions, last_execution, realized, curve = {}, {}, [], []
    start = next(iter(by_date), today)
    day = date.fromisoformat(start)
    observed = calendar.index_days()
    previous_equity = initial
    nav = peak = 1.0
    trade_count = 0
    while day <= current.date():
        stamp = day.isoformat()
        if stamp != today and stamp not in by_date and not (
            calendar.is_session(day, observed) or stamp in observed or
            (day.year not in calendar.CLOSED and day.weekday() < 5 and not observed)
        ):
            day += timedelta(days=1)
            continue
        daily_flow = 0.0
        for row in by_date.get(stamp, ()):
            side, symbol, fee = row["side"], row["symbol"], row["fee"]
            fees += fee
            cash -= fee
            if side in {"CASH_IN", "CASH_OUT"}:
                amount = row["amount"] * (1 if side == "CASH_IN" else -1)
                daily_flow += amount
                cash += amount
            elif side == "DIVIDEND":
                dividends += row["amount"] - fee
                cash += row["amount"]
            else:
                trade_count += 1
                shares, price = row["shares"], row["price"]
                last_execution[symbol] = price
                holding = positions.setdefault(symbol, dict(symbol=symbol, name=row["name"], shares=0,
                    cost_basis=0.0, first_buy_at=row["executed_at"]))
                if row["name"]:
                    holding["name"] = row["name"]
                if side == "BUY":
                    holding["shares"] += shares
                    holding["cost_basis"] += shares * price + fee
                    cash -= shares * price
                else:
                    avg = holding["cost_basis"] / holding["shares"]
                    basis = shares * avg
                    pnl = shares * price - fee - basis
                    realized.append(dict(execution_id=row["id"], executed_at=row["executed_at"], symbol=symbol,
                        name=holding["name"], shares=shares, buy_cost=avg, sell_price=price, fee=fee,
                        pnl=pnl, pnl_pct=percent(pnl, basis)))
                    cash += shares * price
                    holding["shares"] -= shares
                    holding["cost_basis"] -= basis
                    if not holding["shares"]:
                        del positions[symbol]

        holdings = []
        fallback = False
        for symbol, holding in sorted(positions.items()):
            quotes = prices[symbol]
            at = bisect_right(quotes, (stamp, float("inf"))) - 1
            if at < 0:
                fallback = True
            last = quotes[at][1] if at >= 0 else last_execution[symbol]
            basis, shares = holding["cost_basis"], holding["shares"]
            value = shares * last
            pnl = value - basis
            holdings.append(holding | dict(avg_cost=basis / shares, last_price=last, market_value=value,
                unrealized_pnl=pnl, unrealized_pnl_pct=percent(pnl, basis)))
        flow += daily_flow
        value = sum(h["market_value"] for h in holdings)
        equity = cash + value
        # Adjust the drawdown series for external cash movements.
        available = previous_equity + daily_flow
        if available > 0:
            nav *= max(0, equity / available)
        peak = max(peak, nav)
        drawdown = percent(peak - nav, peak)
        total_return = percent(equity - initial - flow, initial + flow)
        curve.append(dict(date=stamp, equity=equity, return_pct=total_return, drawdown_pct=drawdown))
        previous_equity = equity
        day += timedelta(days=1)

    for holding in holdings:
        holding["weight_pct"] = percent(holding["market_value"], equity)
    elapsed = (current.date() - date.fromisoformat(start)).days
    annualized = None
    if elapsed and initial + flow > 0 and equity >= 0:
        try:
            candidate = 100 * ((equity / (initial + flow)) ** (365 / elapsed) - 1)
            annualized = candidate if isfinite(candidate) else None
        except OverflowError:
            pass
    return dict(initial_cash=initial, net_cash_flow=flow, invested_capital=initial + flow, cash=cash,
                market_value=value, total_equity=equity, total_return_pct=total_return,
                annualized_return_pct=annualized, max_drawdown_pct=max(p["drawdown_pct"] for p in curve),
                unrealized_pnl=sum(h["unrealized_pnl"] for h in holdings),
                realized_pnl=sum(row["pnl"] for row in realized) + dividends, total_fees=fees,
                trade_count=trade_count, closed_trade_count=len(realized),
                win_rate_pct=percent(sum(row["pnl"] > 0 for row in realized), len(realized), None),
                valuation_date=close_cutoff, price_source="cost_fallback" if fallback or not holdings else "qmt_local",
                holdings=holdings, equity_curve=curve, realized_trades=list(reversed(realized)))


def verified_files(run, names):
    completion = json.loads((run / "completion.json").read_text(encoding="utf-8"))
    require(completion["status"] == "SUCCEEDED", "模拟运行未成功完成")
    artifacts = {item["name"]: item["sha256"] for item in completion["artifacts"]}
    result = {}
    for name in names:
        raw = (run / name).read_bytes()
        require(sha256(raw).hexdigest() == artifacts.get(name), "模拟运行文件校验失败")
        result[name] = raw
    return result


def account(files, day):
    rows = csv.DictReader(files["daily_positions.csv"].decode("utf-8-sig").splitlines())
    positions = {}
    for row in rows:
        if row["date"][:10] == day:
            code, shares, price, value = row["code"], int(row["amount"]), float(row["price"]), float(row["value"])
            require(code not in positions and shares > 0 and isfinite(price) and price > 0 and
                    isclose(shares * price, value, abs_tol=0.01), "模拟持仓明细异常")
            positions[code] = (shares, price)
    records = [row for row in csv.DictReader(files["daily_records.csv"].decode("utf-8-sig").splitlines())
               if row["date"][:10] == day]
    require(len(records) == 1, "缺少唯一的模拟仓收盘记录")
    record = records[0]
    value = sum(shares * price for shares, price in positions.values())
    cash = float(record["cash"])
    require(isfinite(cash) and cash >= 0 and isclose(value, float(record["positions_value"]), abs_tol=0.01)
            and isclose(cash + value, float(record["total_value"]), abs_tol=0.01), "模拟仓资产无法对账")
    return positions, cash


def checkpoint(files, day):
    positions, cash = account(files, day)
    audits = [row for row in json.loads(files["selection_audit.json"]) if row["date"] <= day]
    require(bool(audits), "缺少模拟仓调仓记录")
    return positions, cash, audits[-1]


def regime(closes, prior):
    require(len(closes) == 220 and all(isfinite(v) and v > 0 for v in closes), "沪深 300 近期收盘数据不完整")
    return market.temperature(closes, prior)["regime"]


class FinancialGap(DataGap):
    """A missing filing can only be fixed by new source data."""

    def __init__(self, data, missing, total):
        self.files = data.get("source_spec", {}).get("files", {})
        self.missing = missing
        examples = "、".join(s.split(".")[0] for s in missing[:5])
        super().__init__(f"沪深 300 主板候选中，{total-len(missing)}/{total} 只的财务及估值指标齐全且按时公告。"
                         f"待核验代码 {examples}")

    def inputs_changed(self):
        from ..data_health import qmt_roots
        from ..dynamic_prepared import qmt

        if not self.files:
            return True
        root = qmt_roots()[0]
        for symbol in self.missing:
            code, market = qmt(symbol).split(".")
            for table in (7001, 7002, 7003, 7004, 7008):
                path = root / "Finance" / market / "86400" / f"{code}_{table}.DAT"
                if str(path) not in self.files:
                    return True
                stat = path.stat() if path.exists() else None
                if self.files[str(path)] != ([stat.st_size, stat.st_mtime_ns] if stat else None):
                    return True
        return False


def checked_facts(provider, pool, day):
    facts = current_facts(provider, pool, day)
    if len(facts) != len(pool):
        raise FinancialGap(provider.dataset, sorted(set(pool) - facts.keys()), len(pool))
    return facts


def shortlist(facts, state):
    return [r["symbol"] for r in rankings(facts, state)[:6]]


def calculate(runtime, run_id, day, title, previous_runs=()):
    from ..dynamic_prepared import DynamicProvider, qmt

    names = ("strategy.py", "request.json", "effective_config.json", "selection_audit.json",
             "daily_positions.csv", "daily_records.csv", "prepared_archive.json")
    run = runtime.run_dir(run_id)
    files = verified_files(run, names)
    strategy = files["strategy.py"].decode().replace("\r\n", "\n")
    require(sha256(strategy.encode()).hexdigest() == SOURCE_SHA, "策略版本与已确认修订不符")
    request = json.loads(files["request.json"])
    require(all(request.get(key) == value for key, value in RUN_INPUTS.items()) and
            request["end_date"] == request["reference_date"] == day, "模拟账户参数与策略基准不一致")
    checked = calendar.local_time(datetime.fromisoformat(request["data_check"]["checked_at"]))
    require(checked.date().isoformat() == day and checked.time() >= calendar.CLOSE, "模拟运行缺少当日盘后核验")
    require(json.loads(files["effective_config.json"])["engine_policy"]["strict_data"] is True,
            "模拟运行未启用严格数据检查")
    archive = json.loads(files["prepared_archive.json"])
    for name in ("prepared/dynamic-manifest.json", "prepared/task-identity.json"):
        require(sha256((run / name).read_bytes()).hexdigest() == archive.get(name), "冻结快照校验失败")

    ledger_names = ("selection_audit.json", "daily_positions.csv", "daily_records.csv")
    for prior_day, prior_id in [(BASE_DATE, BASELINE_ID), *previous_runs]:
        historical = verified_files(runtime.run_dir(prior_id), ledger_names)
        old_positions, old_cash, old_audit = checkpoint(historical, prior_day)
        replay_positions, replay_cash, replay_audit = checkpoint(files, prior_day)
        require(old_positions == replay_positions and isclose(old_cash, replay_cash, abs_tol=0.01) and
                (old_audit["date"], old_audit["temperature"]) == (replay_audit["date"], replay_audit["temperature"]),
                "重放后的历史模拟持仓、现金或冷热状态变化，需复核")

    provider = DynamicProvider(run / "prepared")
    data = provider.dataset
    require(data["run_end"] == day == data["calendar"][-1] and not data["errors"],
            "冻结快照日期不符或行情文件缺失")
    observed = calendar.index_days()
    require(not observed or day in observed, "本地 QMT 指数日线尚未覆盖当日")
    if observed:
        sessions = data["calendar"][-220:]
        require(sessions == sorted(d for d in observed if sessions[0] <= d <= day),
                "冻结快照与本地 QMT 交易日历不一致")
    held, _, audit = checkpoint(files, day)
    require(audit["date"][:7] == day[:7] and not audit["strict_five"] and audit["pb_mode"] == "cold_buffer",
            "当月模拟调仓记录或参数不符合已确认策略")
    members = workpaper.constituents(provider, INDEX, day)
    labels = market.quote_names(runtime, day, set(members) | set(held))
    rows = workpaper.base_screen(provider, day, members, held, labels)
    pool = [s for s, r in rows.items() if r["base"]]
    facts = current_facts(provider, pool, day, trace=rows)
    missing = sorted(set(pool) - facts.keys())
    prior = audit["temperature"]
    require(prior in THRESHOLDS, "缺少上一次市场温度")

    quotes = {s: rows[s]["close"] for s in pool}
    blocks = []
    if data["missing"]:
        blocks.append("冻结快照存在缺失文件")
    unknown = [r["symbol"] for r in rows.values() if r["status"] == "unknown"]
    if unknown:
        blocks.append(f"{len(unknown)} 只主板成分缺少有效当日日线")
    for symbol in sorted(set(held) | {INDEX, BENCHMARK}):
        price, _, paused = workpaper.daily(provider, symbol, day)
        if symbol in held:
            if paused is not False or not isclose(held[symbol][1], price, abs_tol=0.0051):
                blocks.append(f"{qmt(symbol)} 模拟持仓收盘估值或交易状态待核验")
                # The simulation mark is only for reconciling the blocked workpaper.
                price = held[symbol][1]
        else:
            require(paused is False, "指数当日收盘数据缺失或有停牌状态待核验")
        quotes[symbol] = price

    sessions = data["calendar"][-220:]
    window = provider._frame(INDEX).tail(220)
    require(len(set(sessions)) == 220 and sessions == sorted(sessions)
            and [str(d)[:10] for d in window.index] == sessions
            and not window.paused.any() and (window.volume > 0).all(), "沪深 300 收盘序列与交易日不符")
    closes = [float(c) for c in window.close]
    state = regime(closes, prior)
    stats = market.temperature(closes, prior)
    next_day = calendar.next_session(date.fromisoformat(day), observed)
    ranking = rankings(facts, state, trace=rows)
    diagnostics = market.describe(runtime, day, stats, sessions, ranking, held, quotes,
                                  missing, audit, len(pool), next_day, provider, labels=labels)
    # A filing-only retry can wait for changes to the financial files. Quote
    # or position failures must remain eligible for the normal data refresh.
    retry_market = bool(blocks) or not next_day
    financial_gap = FinancialGap(data, missing, len(pool)) if missing else None
    if financial_gap:
        blocks.append(str(financial_gap))
    if audit["pool"] != audit["complete"]:
        blocks.append("最近一次模拟调仓的财务数据不完整")
    if not next_day:
        blocks.append("下一交易日尚未核验")
    if next_day and next_day[:7] != day[:7] and not ranking:
        blocks.append("没有可核验的候选名单")
    ranked = [r["symbol"] for r in ranking[:6]]
    limits = {}
    if not blocks and next_day[:7] != day[:7]:
        for symbol in sorted(set(held) - set(ranked)):
            try:
                bar = provider.get_price(symbol, end_date=day, count=1, fq="none", fields=["high_limit"])
                limit = float(bar.iloc[-1].high_limit)
                if not isfinite(limit) or limit <= 0:
                    raise ValueError
                limits[symbol] = limit
            except (ValueError, TypeError, KeyError, IndexError, AttributeError, OSError, RuntimeError):
                blocks.append("模拟持仓的涨停保护数据缺失")
                break
    diagnostics["partial"] = bool(blocks)
    paper = workpaper.assemble(rows, diagnostics, sessions, closes, day, run_id, SOURCE_SHA, archive,
                               getattr(provider, "manifest", {}).get("dataset_key"), blocks)
    if limits:
        paper["high_limits"] = {qmt(s): v for s, v in limits.items()}
    # The workpaper is available locally even when formal advice is blocked.
    if blocks:
        gap = financial_gap if financial_gap and not retry_market else DataGap("。".join(blocks))
        gap.diagnostics = diagnostics
        gap.workpaper = paper
        raise gap
    kind = "hold" if next_day[:7] == day[:7] else "plan"
    items = []

    labels = {r["symbol"]: r["name"] for r in diagnostics["ranking"] + diagnostics["holdings"]}

    def add(symbol, action, shares, reason):
        items.append(dict(symbol=qmt(symbol), name=labels.get(qmt(symbol), qmt(symbol)),
                          action=action, suggested_shares=shares, reference_price=quotes[symbol], reason=reason))

    lines = [title, f"{next_day} {'非调仓日，模拟仓不新增买卖' if kind == 'hold' else '月初条件预案'}",
             market.index_line(diagnostics)]
    if ranking:
        lines.append("评分前五 · " + "、".join(r["name"] for r in diagnostics["ranking"][:5]))
        next_five = diagnostics["ranking"][5:10]
        if next_five:
            lines.append("第 6 至 10 名 · " + "、".join(r["name"] for r in next_five))
    if kind == "plan":
        retained = set()
        for symbol, (qty, _) in sorted(held.items()):
            if symbol in ranked:
                retained.add(symbol)
                add(symbol, "HOLD", qty, "保留在前六")
                continue
            if quotes[symbol] >= limits[symbol]:
                retained.add(symbol)
                add(symbol, "PROTECTED", qty, "收盘涨停保护")
            else:
                add(symbol, "SELL", qty, "退出前六拟调出")
        if len(retained) < 5:
            for symbol in ranked[:5]:
                if symbol not in retained:
                    add(symbol, "WATCH", None, "开盘复核后按空位与余款确定调入及股数")
        if len(retained) + sum(item["action"] == "WATCH" for item in items) > 5:
            lines.append("保留仓位可能让持股超过五只，暂缓确定调入数量。")
        lines.append("开盘复核成分、ST、停牌及涨跌停后，再确认候选。")
    else:
        for symbol, (qty, _) in sorted(held.items()):
            add(symbol, "HOLD", qty, "非调仓日")
    for item in items:
        qty = f" {item['suggested_shares']:,} 股" if item["suggested_shares"] is not None else ""
        verb = {"HOLD": "持有", "PROTECTED": "保护", "SELL": "拟调出", "WATCH": "观察"}[item["action"]]
        lines.append(f"{item['symbol']} {item['name']} · {verb}{qty} · ¥{item['reference_price']:.2f}")
    lines.append("仅作策略模拟，未接入券商。")
    return dict(run_id=run_id, kind=kind, market_regime=state, title=title, body="\n".join(lines),
                items=items, diagnostics=diagnostics, workpaper=paper)


def read_close_quotes(runtime, day):
    """Ask only the local data-only feed for today's bars before freezing QMT files."""
    from ..data_service import connect

    provider = connect(runtime)
    try:
        raw = provider._connection.request("admin.health", {}, timeout=15)
        health = raw.get("value", raw)
        require(health.get("features") == ["data"] and health.get("backend_type") == "big_qmt",
                "行情服务不是指定的只读大 QMT 服务")
        sessions = provider.get_trade_days(day, day)
        require(len(sessions) == 1 and str(sessions[0])[:10] == day, "行情日历未覆盖当日")
        members = set(provider.get_index_stocks(INDEX, date=day))
        require(len(members) == 300, "沪深 300 成分不完整")
        symbols = sorted({s for s in members if s.startswith(("60", "00"))} | {INDEX, BENCHMARK})
        for offset in range(0, len(symbols), 40):
            batch = symbols[offset:offset + 40]
            frame = provider.get_price(
                batch, start_date=day, end_date=day + " 15:00:00", frequency="daily",
                fields=["open", "high", "low", "close", "volume"], fq="none", panel=False, fill_paused=False,
            )
            seen = set(frame.code)
            require(len(frame) == len(seen) and seen <= set(batch)
                    and all(str(stamp)[:10] == day for stamp in frame.time)
                    and all(s not in {INDEX, BENCHMARK} and workpaper.zero_volume_bar(s, day)
                            for s in set(batch) - seen),
                    "行情服务的日线未覆盖当日候选或指数")
        # Never use these values to construct advice. calculate() verifies the
        # native run, closes, holdings, and the point-in-time financial snapshot.
    finally:
        provider._connection.close()


class AdvisoryEngine:
    def __init__(self, store, runtime, research_store=None):
        self.store = store
        self.runtime = runtime
        self.research_store = research_store
        self._refresh_lock = Lock()

    def research(self):
        if self.research_store is not None:
            return self.research_store
        path = self.runtime.root / "metadata.sqlite3"
        require(path.is_file(), "本地尚无白马策略或其他策略运行记录")
        return Store(path)

    def _runs(self, day):
        research = self.research()
        return research, research.revision_runs(REVISION_ID, day)

    def _queue_refresh(self, research, day):
        from ..auto_plan import resolve_requirements
        from ..research_check import assess, require as require_data

        revision = research.revision(REVISION_ID)
        source = revision["source"].replace("\r\n", "\n")
        require(revision["strategy_id"] == STRATEGY_ID and sha256(source.encode()).hexdigest() == SOURCE_SHA,
                "策略版本与已确认修订不符")
        plan, origin = resolve_requirements(source, None, {}, BENCHMARK)
        if self.runtime.data_config.is_file() and day not in calendar.index_days():
            read_close_quotes(self.runtime, day)
        request = RUN_INPUTS | dict(end_date=day, reference_date=day, refresh_data=True,
                                   strategy_name=research.strategy(STRATEGY_ID)["name"],
                                   data_requirements=plan, data_requirements_origin=origin)
        request["data_check"] = require_data(assess(source, request, plan))
        return research.create_run(REVISION_ID, request)["id"]

    def _report(self, portfolio, status, refresh, automatic):
        day = status["today"]
        name = " ".join(portfolio["strategy_name"].split())[:64]
        title = f"{name} · 模拟仓 · {day} 盘后建议 · v{portfolio['revision_number']}"
        run_id = diagnostics = paper = None
        try:
            require(status["can_push_now"], status["reason"])
            if portfolio["tracking_mode"] == "snapshot":
                from .tracking import snapshot
                return snapshot(self.store, self.research(), self.runtime, portfolio, day)
            require(day > BASE_DATE, "该日未晚于已确认模拟基准")
            with self._refresh_lock:
                research, runs = self._runs(day)
                candidates = []
                for run in runs:
                    request = run["request"]
                    if run["revision_id"] != REVISION_ID or request.get("end_date") != day:
                        continue
                    checked = request.get("data_check", {}).get("checked_at")
                    if not checked:
                        continue
                    stamp = calendar.local_time(datetime.fromisoformat(checked))
                    if stamp.date().isoformat() == day and stamp.time() >= calendar.CLOSE and all(
                        request.get(key) == value for key, value in RUN_INPUTS.items()
                    ):
                        candidates.append(run)
                pending = next((r for r in candidates if r["status"] in
                                {"QUEUED", "STARTING", "RUNNING", "PREPARING", "FINALIZING"}), None)
                if pending:
                    run_id = pending["id"]
                    raise DataGap(PENDING)
                if refresh or (automatic and not candidates):
                    run_id = self._queue_refresh(research, day)
                    raise DataGap(PENDING)
                latest = candidates[0] if candidates else None
                require(latest is not None, "缺少通过核验的当日盘后模拟运行，请核对本地 QMT 数据并刷新")
                run_id = latest["id"]
                require(latest["status"] == "SUCCEEDED", "当日盘后模拟运行失败，请核对本地 QMT 数据并刷新")
            # Verify continuity through the most recent previously accepted formal close.
            previous = self.store.previous_close(portfolio["id"], BASE_DATE, day)
            checkpoints = [previous] if previous else []
            return calculate(self.runtime, run_id, day, title, checkpoints)
        except DataGap as error:
            reason = str(error)
            diagnostics = getattr(error, "diagnostics", None)
            paper = getattr(error, "workpaper", None)
            if automatic and isinstance(error, FinancialGap):
                try:
                    # Skip expensive full replays while the missing filings are unchanged.
                    automatic = error.inputs_changed()
                except (OSError, ValueError, IndexError):
                    pass
        except Exception:
            # I/O, parser and provider errors can contain paths or connection details.
            reason = "本地 QMT 行情、财务或模拟仓文件缺失，或未通过校验"
        if automatic and run_id and reason != PENDING:
            self._retry_stale_run(day, status["now"], run_id)
        details, state = [], None
        if diagnostics:
            state = diagnostics["index"]["regime"]
            details.append(market.index_line(diagnostics))
            audit = diagnostics["last_rebalance"]
            if audit["complete"] != audit["pool"]:
                details.append(f"{audit['date']} 调仓数据覆盖 {audit['complete']}/{audit['pool']}。")
        lines = [f"【数据预警】{title}", *details, f"{reason}。", "本次暂停输出操作建议，不沿用旧名单。"]
        return dict(run_id=run_id, kind="warning", market_regime=state, title=title, items=[],
                    diagnostics=diagnostics, workpaper=paper, body="\n".join(lines))

    def _retry_stale_run(self, day, now, run_id):
        try:
            with self._refresh_lock:
                research, runs = self._runs(day)
                latest = next((r for r in runs if r["revision_id"] == REVISION_ID and
                               r["request"].get("end_date") == day), None)
                if latest is None or latest["id"] != run_id:
                    return
                stamp = latest.get("finished_at") or latest["created_at"]
                if datetime.fromisoformat(now) - calendar.local_time(datetime.fromisoformat(stamp)) >= REFRESH_RETRY:
                    self._queue_refresh(research, day)
        except Exception:
            # Preserve the original verification warning if retry cannot be queued.
            return

    def run(self, portfolio_id=PORTFOLIO_ID, *, send_feishu=False, refresh_data=False, now=None, automatic=False):
        portfolio = self.store.portfolio(portfolio_id)
        if portfolio["tracking_mode"] == "snapshot" and refresh_data:
            raise Conflict("请在策略工作台运行已接入版本，再生成收盘持仓快照")
        status = calendar.market_status(now)
        if send_feishu and not status["can_push_now"]:
            raise Conflict(calendar.BLOCKED)
        report = self._report(portfolio, status, refresh_data, automatic)
        is_pending = report["kind"] == "warning" and PENDING in report["body"]
        if automatic and is_pending:
            return dict(id=None, portfolio_id=portfolio["id"], trade_date=status["today"],
                        generated_at=status["now"], strategy_name=portfolio["strategy_name"],
                        revision_id=portfolio["revision_id"], feishu_status="pending_run",
                        feishu_sent_at=None, feishu_code=None, feishu_error=None,
                        linked_execution_count=0, **report)
        if is_pending:
            report["pending_run"] = True
        signal = self.store.add_signal(portfolio, status["today"], status["now"], report, automatic=automatic)
        if send_feishu and not is_pending:
            try:
                return self.push(signal["id"], now=now, strict=False, portfolio_id=portfolio_id)
            except Conflict:
                # A long verification can cross midnight. Keep the generated advice.
                return signal
        return signal

    def push(self, signal_id, *, now=None, strict=True, portfolio_id=PORTFOLIO_ID):
        current = calendar.local_time(now)
        status = calendar.market_status(current)
        if not status["can_push_now"]:
            raise Conflict(calendar.BLOCKED)
        signal = self.store.signal(signal_id)
        if signal["portfolio_id"] != portfolio_id:
            raise KeyError(signal_id)
        if signal.get("diagnostics") and signal["diagnostics"].get("partial") and signal["kind"] != "warning":
            raise Conflict("未通过数据核验，禁止发送正式建议")
        if self.store.portfolio(portfolio_id)["revision_id"] != signal["revision_id"]:
            raise Conflict("策略版本已变更，暂停推送")
        if signal.get("pending_run") or (signal["kind"] == "warning" and PENDING in signal["body"]):
            raise Conflict(PENDING)
        generated = calendar.local_time(datetime.fromisoformat(signal["generated_at"]))
        if (signal["trade_date"] != status["today"] or generated.date() != current.date()
                or generated.time() < calendar.CLOSE or generated > current):
            raise Conflict("仅允许在收盘后推送当日最新盘后投资建议")
        attempt, owner, body = self.store.claim_delivery(signal, current.isoformat(), retry=strict, validate=feishu.validate_card)
        if attempt is None:
            if strict:
                raise Conflict("当日同类消息已推送、正在推送或回执待核实")
            return self.store.signal(owner)
        try:
            binding = feishu.load_binding()
        except (OSError, ValueError, TypeError):
            result, code, error = "unreachable", None, "本机飞书绑定不可用"
        else:
            try:
                result, code = feishu.post(binding, body, current)
            except Exception:
                result, code = "unknown", None
            error = {"accepted": None, "rejected": "飞书拒绝请求", "unreachable": "无法连接飞书",
                     "unknown": "未收到明确飞书回执"}[result]
        self.store.receipt(attempt, owner, calendar.local_time(now).isoformat(), result, code, error)
        return self.store.signal(signal_id)
