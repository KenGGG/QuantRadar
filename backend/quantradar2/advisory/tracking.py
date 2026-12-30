"""Attach an immutable research revision to its own execution and signal history."""
from datetime import datetime
from hashlib import sha256
import json
import re

from . import Conflict
from . import calendar_rules as calendar, market
from .engine import DataGap, PENDING, account, require, verified_files

ACTIVE = {"QUEUED", "STARTING", "RUNNING", "PREPARING", "FINALIZING"}


def digest(source):
    return sha256(source.replace("\r\n", "\n").encode()).hexdigest()


def pinned(research, strategy_id, revision_id):
    revision = research.revision(revision_id)
    if revision["strategy_id"] != strategy_id or not revision["source"].strip():
        raise Conflict("所选版本不属于该策略，或版本内容为空")
    if sha256(revision["source"].encode()).hexdigest() != revision["source_hash"]:
        raise Conflict("策略修订内容校验失败，请回到策略工作台核实")
    return revision, digest(revision["source"])


def connect_strategy(store, research, strategy_id, revision_id, name, initial_cash):
    strategy = research.strategy(strategy_id)
    if strategy["archived"] or strategy["revision_id"] != revision_id:
        raise Conflict("策略已归档或最新版本已变化，请刷新策略列表后确认")
    revision, source_hash = pinned(research, strategy_id, revision_id)
    return store.add_portfolio(strategy, revision, source_hash, name, initial_cash)


def watch_runs(research, portfolio):
    return [dict(id=row["id"], status=row["status"], created_at=row["created_at"],
                 finished_at=row.get("finished_at"), end_date=row["request"].get("end_date"),
                 start_date=row["request"].get("start_date"), initial_cash=row["request"].get("initial_cash"))
            for row in research.revision_runs(portfolio["revision_id"], limit=30)]


def after_close(request, day):
    checked = request.get("data_check", {}).get("checked_at")
    if not checked:
        return False
    stamp = calendar.local_time(datetime.fromisoformat(checked))
    return stamp.date().isoformat() == day and stamp.time() >= calendar.CLOSE


def parameters(request):
    from ..frozen import canonical

    fields = ("start_date", "initial_cash", "benchmark", "extras")
    profile = {k: request.get(k) for k in fields}
    profile["execution_model"] = request.get("execution_model") or "native"
    return sha256(canonical(profile)).hexdigest()


def verify_dataset(folder, archive, request, effective, day):
    from .. import dynamic_prepared, prepared

    root = folder / "prepared"
    model = request.get("execution_model") or "native"
    actual = effective.get("execution_model") or "native"
    require(model == actual, "运行模型不匹配")
    if "prepared/dynamic-manifest.json" in archive:
        # Historical-equity snapshots are produced by the daily-open approximation.
        # They describe closing positions only and are explicitly labelled in the card.
        for name in ("prepared/dynamic-manifest.json", "prepared/task-identity.json"):
            require(sha256((folder / name).read_bytes()).hexdigest() == archive.get(name), "冻结快照校验失败")
        manifest = dynamic_prepared.verify(root)
        dataset = json.loads((root / "dataset.json").read_bytes())
        require(manifest["files"].get("dataset.json") == archive.get("prepared/dataset.json") and
                bool(archive.get("prepared/dataset.json")), "缺少行情数据清单")
        require(model == dataset["execution_model"] == "daily_open_approximation" and
                dataset["kind"] == "historical_equity" and dataset["calendar"][-1] == day and
                not dataset["errors"] and not dataset["missing"], "历史股票快照缺失或模型异常")
        identity = json.loads((root / "task-identity.json").read_bytes())
    else:
        name = "prepared/dataset-manifest.json"
        require(model == "native" and sha256((folder / name).read_bytes()).hexdigest() == archive.get(name),
                "原生运行行情快照校验失败")
        dataset, manifest = prepared.load_snapshot(root)
        identity = manifest["identity"]
        require(not dataset.get("errors") and not dataset.get("missing") and dataset["reference_date"] == day,
                "原生行情快照缺失或参考日期异常")
    # Static providers retain seven days of additional dates for suspension checks.
    observed = calendar.index_days()
    require(dataset["run_start"] == request["start_date"] and dataset["run_end"] == day and
            day in dataset["calendar"] and (not observed or day in observed), "行情快照日期或交易日历不符")
    require(identity["engine_policy"]["strict_data"] is True, "冻结行情未启用严格数据检查")
    return identity


def verify_snapshot(runtime, run, source_hash, day):
    from ..frozen import canonical

    folder = runtime.run_dir(run["id"])
    files = verified_files(folder, ("strategy.py", "request.json", "effective_config.json",
                                    "daily_positions.csv", "daily_records.csv", "prepared_archive.json"))
    request = json.loads(files["request.json"])
    effective = json.loads(files["effective_config.json"])
    require(request == run["request"] == effective["request"] and request["end_date"] == day and
            request["reference_date"] == day and request["data_mode"] == "prepared" and
            request["frequency"] == "day" and after_close(request, day), "当日模拟运行参数或时间不一致")
    require(digest(files["strategy.py"].decode()) == source_hash, "运行代码与跟踪版本不一致")
    require(effective["engine_policy"]["strict_data"] is True, "运行未启用严格校验")
    archive = json.loads(files["prepared_archive.json"])
    identity = verify_dataset(folder, archive, request, effective, day)
    frozen = {k: v for k, v in request.items() if k not in {"data_mode", "frozen_source_run_id", "data_check"}}
    require(identity["strategy_sha256"] == source_hash and identity["reference_date"] == day and
            identity["request_sha256"] == sha256(canonical(frozen)).hexdigest(), "冻结任务与策略或运行参数不符")
    return account(files, day)


def snapshot(store, research, runtime, portfolio, day):
    """Summarize actual closing positions. Never infer trades from position changes."""
    from ..dynamic_prepared import qmt

    revision, source_hash = pinned(research, portfolio["strategy_id"], portfolio["revision_id"])
    require(store.source_digest(portfolio["id"]) == source_hash, "跟踪策略版本内容发生变化，请核验")
    runs = [row for row in research.revision_runs(revision["id"], day)
            if row["request"].get("data_mode") == "prepared" and
            row["request"].get("frequency") == "day" and after_close(row["request"], day)]
    require(bool(runs), "缺少该版本当日盘后核验的日频模拟运行，请在策略工作台完成回测")
    if any(row["status"] in ACTIVE for row in runs):
        raise DataGap(PENDING)
    current = runs[0]
    require(current["status"] == "SUCCEEDED", "最近一次盘后模拟运行未成功，未沿用历史结果")
    request = current["request"]
    key = parameters(request)
    require(all(parameters(r["request"]) == key for r in runs if r["status"] == "SUCCEEDED"),
            "同一版本当日存在多组模拟参数，请复核")
    previous = store.last_snapshot_key(portfolio["id"], day)
    require(previous is None or previous == key, "模拟账户参数较上次已发送快照发生变化，请复核")
    positions, cash = verify_snapshot(runtime, current, source_hash, day)
    labels = market.quote_names(runtime, day, sorted(positions)[:60])
    seen, items = set(), []
    for code, (shares, price) in sorted(positions.items()):
        symbol = qmt(code)
        require(re.fullmatch(r"\d{6}\.(SH|SZ|BJ)", symbol) and symbol not in seen, "证券代码缺失或重复")
        seen.add(symbol)
        items.append(dict(symbol=symbol, name=labels.get(code, symbol), action="POSITION",
                          suggested_shares=None, position_shares=shares, reference_price=price, reason="收盘持仓快照"))
    name = " ".join(portfolio["strategy_name"].split())[:64]
    model = request.get("execution_model") or "native"
    label = "原生日频" if model == "native" else "日线开盘近似"
    title = f"{name} · 模拟仓 · {day} 持仓快照 · v{portfolio['revision_number']} · {label}"
    value = cash + sum(qty * price for qty, price in positions.values())
    lines = [title, f"持仓 {len(items)} 只 · 总资产 ¥{value:,.2f} · 现金 ¥{cash:,.2f}"]
    for item in items[:10]:
        lines.append(f"{item['symbol']} {item['name']}  {item['position_shares']:,} 股  ¥{item['reference_price']:.2f}")
    if len(items) > 10:
        lines.append(f"另有 {len(items)-10} 只持仓，详见跟踪记录。")
    lines.append("仅记录模拟仓收盘状态，不推断买卖，未接入券商。")
    return dict(kind="snapshot", run_id=current["id"], title=title, body="\n".join(lines), items=items,
                market_regime=None, snapshot=dict(initial_cash=request["initial_cash"], cash=cash,
                total_value=value, start_date=request["start_date"], execution_model=model, parameter_key=key))
