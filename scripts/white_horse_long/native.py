"""One offline BulletTrade verification job per process, without broker access."""

from __future__ import annotations

import argparse
from pathlib import Path

from bullet_trade.core.analysis import generate_report
from bullet_trade.data.api import set_data_provider
from quantradar2.compat_engine import JoinQuantBacktestEngine
from quantradar2.dynamic_prepared import DynamicProvider, sha
from quantradar2.runner import write_json
from quantradar2.runtime import engine_identity

from . import BASE, job, read, save
from .sim import Case, Panel, Research
from .validate import native


def run(label, case, early_rebase=False):
    ref = job("main")
    src = job(label)
    name = "native_" + label + ("_2008" if early_rebase else "") + "_" + case.key
    out = BASE / name
    anchor = read(ref / "environment.json")
    env = engine_identity()
    for k in (
        "source_fingerprint",
        "adapter_fingerprint",
        "native_config_fingerprint",
        "dependency_versions",
    ):
        if env[k] != anchor[k]:
            raise ValueError("Runner differs " + k)
    provider = DynamicProvider(src / "prepared")
    set_data_provider(provider)
    path = Path(__file__).resolve().parents[2] / "examples/v2"
    legacy = case.size == "legacy"
    source = path / ("white_horse_rotation.py" if legacy else "white_horse_long.py")
    params = {} if legacy else dict(target=case.n, frequency_code=case.freq, mode=case.rule)
    cfg = read(src / "request.json")
    if early_rebase:
        if label not in ("early", "continuous"):
            raise ValueError("Rebase requires 2007 data")
        cfg["start_date"] = "2007-12-28"
    cfg["extras"] = params
    if cfg["execution_model"] != "daily_open_approximation" or cfg["frequency"] != "day":
        raise RuntimeError("Native run should use daily opens")
    if not (out / "completion.json").exists():
        out.mkdir(parents=True, exist_ok=True)
        (out / "strategy.py").write_bytes(source.read_bytes())
        template = (ref / "bootstrap.py").read_text(encoding="utf8")
        filename = repr(str(ref / "strategy.py"))
        if template.count(filename) != 2:
            raise ValueError("Unknown bootstrap")
        code = template.replace(filename, repr(str(out / "strategy.py"))).replace(
            "2026-10-30", cfg["end_date"]
        )
        (out / "bootstrap.py").write_text(code, encoding="utf8")
        save(out / "request.json", cfg)
        save(
            out / "evidence.json",
            dict(
                input_key=provider.manifest["dataset_key"],
                source=sha(source),
                case=case.key,
                engine=env["adapter_fingerprint"],
            ),
        )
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
        try:
            result = engine.run()
            if provider._connection.errors or "[ERROR]" in (out / "backtest.log").read_text(
                "utf8", errors="replace"
            ):
                raise RuntimeError("Engine or data errors in " + name)
            write_json(out / "selection_audit.json", list(engine.dynamic_selection_audit.values()))
            write_json(out / "financial_queries.json", provider.query_audit)
            generate_report(result, output_dir=str(out), gen_images=False, gen_csv=True, gen_html=False)
            save(out / "completion.json", dict(status="SUCCEEDED"))
        finally:
            provider._connection.close()
    else:
        provider._connection.close()
        if (
            read(out / "request.json") != cfg
            or sha(out / "strategy.py") != sha(source)
            or read(out / "evidence.json")["engine"] != env["adapter_fingerprint"]
        ):
            raise ValueError("Stored native run no longer matches settings")
    value = native(Research(Panel(label)), name, case, external=out)
    save(BASE / "results" / (name + ".json"), value)
    print("VERIFIED", value)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("label", choices=["main", "early", "recent", "continuous"])
    parser.add_argument("freq", choices=["W", "B", "M", "Q"])
    parser.add_argument("rule")
    parser.add_argument("--legacy", action="store_true")
    parser.add_argument("--early-rebase", action="store_true")
    a = parser.parse_args()
    if a.legacy and (a.freq, a.rule) != ("M", "base"):
        raise ValueError("Legacy uses monthly baseline only")
    run(a.label, Case(freq=a.freq, rule=a.rule, size="legacy" if a.legacy else "strict"), a.early_rebase)
