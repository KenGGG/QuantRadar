"""One fresh process per case, using QuantRadar's native offline research engine."""

import sys
from pathlib import Path

from common import CASH, END, OUT, START, read_json, sha, write_json
from quantradar2.dynamic_prepared import DynamicProvider, jq
from quantradar2.runner import write_json as qr_json
from quantradar2.runtime import engine_identity

INIT = """def initialize(context):
    from datetime import date
    set_benchmark('000300.XSHG')
    set_option('fq_ref_date',date(2026,12,28))
    set_option('use_real_price',True)
    set_option('avoid_future_data',True)
    set_option('order_match_mode','immediate')
    set_option('preserve_simulated_fill_precision',True)
    set_option('equity_cash_budget','fees_included')
    set_option('equity_cash_decimals',None)
    set_option('dividend_tax_rate',0.0)
    set_slippage(PriceRelatedSlippage(.002))
    set_order_cost(OrderCost(open_tax=0,close_tax=.001,open_commission=.00025,
        close_commission=.00025,min_commission=5),type='stock')
    run_daily(rebalance,'09:31')

def holdings(context):
    return {s:int(p.total_amount) for s,p in context.portfolio.positions.items() if p.total_amount>0}

"""


def replay_source():
    from market import Market
    from reconcile import repair

    x = repair(Market())
    orders = {
        d: [(jq(r.sym), int(r.qty) if r.side == "BUY" else -int(r.qty)) for r in g.itertuples()]
        for d, g in x.groupby("d")
    }
    return (
        '"""仅复核原流水与推定的两条补单，不作选股。价格、佣金、现金分红与每日估值由 QuantRadar 计算。"""\n'
        + "SCHEDULE="
        + repr(orders)
        + "\n"
        + INIT
        + """
def rebalance(context):
    today=str(context.current_dt.date())
    if today not in SCHEDULE:return
    before=holdings(context)
    for s,q in SCHEDULE[today]:
        if q<0:
            if before.get(s)!=-q:raise ValueError((today,s,before.get(s),q))
            order_target(s,0)
        else:
            order(s,q)
    g.rebalance_audit={'date':today,'before':before,'after':holdings(context)}
"""
    )


def run(label, kind, start=START, end=END):
    from bullet_trade.core.analysis import generate_report
    from bullet_trade.data.api import set_data_provider
    from quantradar2.compat_engine import JoinQuantBacktestEngine

    path = OUT / "native" / label
    path.mkdir(exist_ok=False, parents=True)
    identity = engine_identity()
    if label.endswith("_events"):
        from events import corrected_engine

        JoinQuantBacktestEngine = corrected_engine()
        identity["event_adapter"] = sha(Path(__file__).with_name("events.py"))
    provider = DynamicProvider(OUT / "prepared")
    set_data_provider(provider)
    if kind == "replay":
        source = replay_source()
    else:
        src = Path(__file__).parent
        groupdata = ""
        if kind in ("positive_cash", "cash_profit", "cash_cover", "safety", "cap2"):
            table = read_json(OUT / "groups.json")["data"]
            members = {
                d: z["groups" if kind == "cap2" else "fin"]
                for d, z in table.items()
                if start <= d <= end
            }
            groupdata = "GROUPS=" + repr(members) + "\n"
        source = (
            f'"""高息低估成长。QuantRadar 大 QMT 独立选股。仅供本次冻结研究。"""\nCASE={kind!r}\nBEGIN={start!r}\n'
            + INIT
            + (src / "rules.py").read_text(encoding="utf8")
            + "\n"
            + groupdata
            + (src / "strategy.py").read_text(encoding="utf8")
        )
    (path / "strategy.py").write_text(source, encoding="utf8")
    write_json(
        path / "case.json",
        {
            "case": kind,
            "input_key": provider.manifest["dataset_key"],
            "source_sha256": sha(path / "strategy.py"),
            "engine": identity,
            "execution_model": "daily_open_approximation",
            "start": start,
            "end": end,
            "benchmark": "000300.XSHG",
            "initial_cash": CASH,
        },
    )
    engine = JoinQuantBacktestEngine(
        strict_data=True,
        strategy_file=str(path / "strategy.py"),
        start_date=start,
        end_date=end,
        frequency="day",
        initial_cash=CASH,
        benchmark="000300.XSHG",
        extras={},
        log_file=str(path / "backtest.log"),
    )
    try:
        result = engine.run()
        log = (path / "backtest.log").read_text("utf8", errors="replace")
        errors = [s for s in log.splitlines() if "[ERROR]" in s]
        if provider._connection.errors or errors:
            raise ValueError((provider._connection.errors[:3], errors[:3]))
        qr_json(path / "selection_audit.json", list(engine.dynamic_selection_audit.values()))
        qr_json(path / "financial_queries.json", provider.query_audit)
        if hasattr(engine, "extra_events"):
            qr_json(path / "issuer_events.json", engine.extra_events)
        generate_report(
            result, output_dir=str(path), gen_images=False, gen_csv=True, gen_html=False
        )
        audited = [
            *sorted(path.glob("*.csv")),
            path / "selection_audit.json",
            path / "financial_queries.json",
            path / "metrics.json",
            path / "case.json",
            path / "strategy.py",
        ]
        write_json(path / "hashes.json", {f.name: sha(f) for f in audited})
        print("COMPLETE", label, len(result["daily_records"]), len(provider.query_audit))
    finally:
        provider._connection.close()


if __name__ == "__main__":
    run(*sys.argv[1:])
