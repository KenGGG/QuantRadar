"""Compare transaction identities and each daily balance using the native, offline engine."""

import sys

import numpy as np
from bullet_trade.core.analysis import generate_report
from bullet_trade.data.api import set_data_provider
from quantradar2.compat_engine import JoinQuantBacktestEngine
from quantradar2.dynamic_prepared import DynamicProvider, qmt, sha
from quantradar2.runtime import engine_identity

from scripts.v2_white_horse_audit import rows
from scripts.white_horse_long import job
from scripts.white_horse_long.experiments import span
from scripts.white_horse_long.sim import Panel

from . import RESULTS, RISK, ROOT, read, save
from .engine import Engine
from .intraday import lows
from .rules import INDEX


def validate(out, mode):
    p = Panel("recent")
    r = Engine(p).run(
        *span(p, "main"),
        INDEX[mode.removeprefix("low")],
        detail=True,
        trigger_lows=lows(p) if mode.startswith("low") else None,
    )
    book = rows(out / "daily_records.csv")
    if [x["date"][:10] for x in book] != list(p.days[r.start : r.end + 1]):
        raise ValueError("Calendar mismatch")
    trades = rows(out / "trades.csv")
    for i, (x, (t, j, n, px, f, reason)) in enumerate(zip(trades, r.orders)):
        if (x["时间"][:10], qmt(x["标的"]), int(x["数量"])) != (p.days[t], p.codes[j], n) or (
            abs(float(x["价格"]) - px) > 1.0e-7 or abs(float(x["cost"]) - f) > 1.0e-6
        ):
            raise ValueError((i, x, (p.days[t], p.codes[j], n, px, f, reason)))
    if len(trades) != len(r.orders):
        raise ValueError((len(trades), len(r.orders)))
    native = read(out / "signals.json")
    signals = [
        [str(p.days[e["signal"]]), str(p.days[e["t"]]), str(p.codes[e["j"]]), e["qty"]] for e in r.stops
    ]
    if [[a, b, qmt(c), n] for a, b, c, n in native] != signals:
        raise ValueError("Signal mismatch")
    ranks = read(out / "reviews.json")
    if len(ranks) != len(r.reviews):
        raise ValueError("Ranking count mismatch")
    for v, (t, (_, st, seq, n, _)) in zip(ranks, r.reviews.items()):
        if (v["date"], v["asof"], v["temperature"], v["qualified"], [qmt(i) for i in v["selected"]]) != (
            p.days[t],
            p.days[t - 1],
            st,
            n,
            [p.codes[j] for j in seq],
        ):
            raise ValueError("Ranking mismatch")
    daily = {}
    for x in rows(out / "daily_positions.csv"):
        daily.setdefault(x["date"][:10], {})[qmt(x["code"])] = int(float(x["amount"]))
    for t, hold in enumerate(r.positions, r.start + 1):
        if daily.get(p.days[t], {}) != {p.codes[j]: n for j, n in hold.items()}:
            raise ValueError("Holding discrepancy on " + str(p.days[t]))
    diff = abs(np.array([float(x["total_value"]) for x in book]) - r.nav)
    cash = abs(np.array([float(x["cash"]) for x in book]) - r.level[:, 5])
    if max(cash.max(), diff.max()) >= 0.01:
        raise ValueError((cash.max(), diff.max()))
    if read(out / "id.json")["input"] != p.meta["key"]:
        raise ValueError("Different QMT snapshot")
    report = dict(
        mode=mode,
        tickets=len(trades),
        days=len(book),
        sells=len(signals),
        reviews=len(ranks),
        max_equity_error=float(diff.max()),
        max_cash_error=float(cash.max()),
        evidence=read(out / "id.json"),
    )
    save(RESULTS / ("native_" + mode + ".json"), report)
    print("verified", report, flush=True)


def main(mode):
    ref = job("main")
    src = job("recent")
    params = {"stop_mode": mode}
    cfg = read(ref / "request.json")
    if cfg["execution_model"] != "daily_open_approximation" or cfg["frequency"] != "day":
        raise ValueError("Expected frozen daily configuration")
    anchor = read(ref / "environment.json")
    env = engine_identity()
    for key in (
        "source_fingerprint",
        "adapter_fingerprint",
        "native_config_fingerprint",
        "dependency_versions",
    ):
        if env[key] != anchor[key]:
            raise ValueError("Engine mismatch " + key)
    source = ROOT / "examples/v2/white_horse_drawdown.py"
    out = RISK / ("native_" + mode + "_" + sha(source)[:10])
    out.mkdir(parents=True, exist_ok=True)
    provider = DynamicProvider(src / "prepared")
    identity = dict(
        input=provider.manifest["dataset_key"],
        source=sha(source),
        mode=mode,
        engine=env["adapter_fingerprint"],
    )
    try:
        if (out / "complete.json").exists():
            if read(out / "id.json") != identity:
                raise ValueError("Cache mismatch")
        else:
            set_data_provider(provider)
            save(out / "id.json", identity)
            template = (ref / "bootstrap.py").read_text("utf8")
            old = repr(str(ref / "strategy.py"))
            if template.count(old) != 2:
                raise ValueError("Unrecognized bootstrap")
            (out / "strategy.py").write_bytes(source.read_bytes())
            (out / "bootstrap.py").write_text(template.replace(old, repr(str(out / "strategy.py"))), "utf8")
            engine = JoinQuantBacktestEngine(
                strict_data=True,
                strategy_file=str(out / "bootstrap.py"),
                start_date=cfg["start_date"],
                end_date=cfg["end_date"],
                frequency="day",
                initial_cash=cfg["initial_cash"],
                benchmark=cfg["benchmark"],
                extras=params,
                log_file=str(out / "backtest.log"),
            )
            result = engine.run()
            if provider._connection.errors or "[ERROR]" in (out / "backtest.log").read_text(
                "utf8", errors="replace"
            ):
                raise ValueError("Native engine errors in " + str(out))
            from bullet_trade.core.globals import g

            save(out / "signals.json", g.stop_trades)
            save(out / "reviews.json", list(engine.dynamic_selection_audit.values()))
            generate_report(result, output_dir=str(out), gen_images=False, gen_csv=True, gen_html=False)
            save(out / "complete.json", dict(ok=True))
    finally:
        provider._connection.close()
    validate(out, mode)


if __name__ == "__main__":
    main(sys.argv[1])
