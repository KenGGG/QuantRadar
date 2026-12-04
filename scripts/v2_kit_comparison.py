"""Run all three fixed models over the complete shared seven-index daily window."""
import argparse
import json
import os
from pathlib import Path
import subprocess
import sys

os.environ.setdefault("CUBLAS_WORKSPACE_CONFIG", ":4096:8")
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))
import numpy as np
import pandas as pd
from quantradar2.kit_daily import KitDailyPredictor, file_digest
from quantradar2.kronos_canonical import PredictionStore, hashed, write_json
from quantradar2.kronos_comparison import CONFIG, SEED, signals_from_sampler
from quantradar2.kronos_research import validate_bars
from quantradar2.policy_flow import capitalized_diagnostic_account

SOURCE = ROOT / "var/china-etf-policy/kronos-same-data-v1"
KIT = ROOT / "var/kit"
KRONOS = ROOT / "var/kronos"
OUT = KIT / "seven-indices-v1"
WEIGHT_HASH = "7637d62c76ab9cce78de04a439f952b25c2a427cd46d4292d4ad9511633ed0b7"
MODELS = ("kit", "base", "trained")


def inputs(source=SOURCE):
    protocol = json.loads((source / "protocol.json").read_text())
    frames = {}
    for item in protocol["inputs"]:
        path = source / "inputs" / (item["symbol"] + ".csv")
        if file_digest(path) != item["sha256"]:
            raise ValueError(f"Changed snapshot: {path}")
        frames[item["symbol"]] = validate_bars(pd.read_csv(path))
    start = max(max(frame.date.iloc[249] for frame in frames.values()), protocol.get("evaluation_start", ""))
    calendar = next(iter(frames.values())).query("date >= @start").date.tolist()
    for frame in frames.values():
        if frame.query("date >= @start").date.tolist() != calendar:
            raise ValueError("Seven-index calendars differ")
    return frames, calendar


def generate(kind, frames, calendar, source=SOURCE, calendar_path=KIT/"trade_dates.csv"):
    import torch
    torch.set_num_threads(8)
    if not torch.cuda.is_available():
        raise RuntimeError("CUDA required")
    if kind == "kit":
        sys.path.insert(0, str(KIT / "upstream"))
        checkpoint = KIT / "step_market_284M.pt"
        if file_digest(checkpoint) != WEIGHT_HASH:
            raise ValueError("KiT checkpoint checksum mismatch")
        predictor = KitDailyPredictor(checkpoint, KIT/"stats.json", calendar_path, KIT/"instruments.json")
        identity = dict(checkpoint=WEIGHT_HASH, upstream=subprocess.check_output(
            ["git", "-C", str(KIT/"upstream"), "rev-parse", "HEAD"], text=True).strip(),
            assets={f:file_digest(calendar_path if f=="trade_dates.csv" else KIT/f) for f in ("stats.json","trade_dates.csv","instruments.json")},
            steps=32, solver="euler", precision="bf16")
    else:
        from importlib import import_module
        sys.path.insert(0, str(KRONOS / "upstream"))
        module = import_module("model")
        torch.backends.cuda.matmul.allow_tf32 = False
        torch.backends.cudnn.allow_tf32 = False
        torch.use_deterministic_algorithms(True)
        identity = json.loads((SOURCE/"models"/kind/"identity.json").read_text())
        model_dir = KRONOS / ("models/Kronos-base" if kind == "base" else "finetune-v2/predictor/best")
        tokenizer_dir = KRONOS / ("models/Kronos-Tokenizer-base" if kind == "base" else "finetune-v2/tokenizer/best")
        for directory, key in ((model_dir,"model_sha256"), (tokenizer_dir,"tokenizer_sha256")):
            if file_digest(directory/"model.safetensors") != identity["weights"][key]:
                raise ValueError(f"Changed weights: {directory}")
        predictor = module.KronosPredictor(module.Kronos.from_pretrained(str(model_dir), local_files_only=True).eval(),
            module.KronosTokenizer.from_pretrained(str(tokenizer_dir), local_files_only=True).eval(),
            device="cuda", max_context=512)
    runtime = dict(model=identity, seed=SEED, sampling=CONFIG, torch=str(torch.__version__),
                   gpu=torch.cuda.get_device_name(0), calendar=calendar,
                   runner=file_digest(__file__), adapter=file_digest(ROOT/"backend/quantradar2/kit_daily.py"),
                   inputs={s:file_digest(source/"inputs"/(s+".csv")) for s in frames})
    directory = OUT / kind
    directory.mkdir(parents=True, exist_ok=True)
    manifest = directory/"identity.json"
    if manifest.exists() and json.loads(manifest.read_text()) != runtime:
        raise ValueError(f"Experiment identity changed: {directory}")
    write_json(manifest,runtime)
    for symbol, frame in frames.items():
        store = None
        if kind != "kit":
            store = PredictionStore(predictor, frame, identity["weights"], SEED,
                                    directory/symbol, runtime, symbol=symbol)
        rows = []
        for day in calendar[:-5]:
            i = frame.index[frame.date == day][0]
            if store:
                values = pd.DataFrame(store.sample(i, CONFIG))
            else:
                seed = int(hashed([SEED, symbol, day])[:15], 16)
                values = predictor.forecast(symbol, frame.iloc[:i+1], seed)
            if values.target_date.tolist() != frame.date.iloc[i+1:i+6].tolist():
                raise ValueError(f"Calendar mismatch: {symbol} {day}")
            rows.extend(values[["target_date","horizon","predicted_close"]].assign(signal_date=day).to_dict("records"))
        target = directory/(symbol+".csv")
        tmp = target.with_suffix(".tmp")
        pd.DataFrame(rows).to_csv(tmp,index=False)
        tmp.replace(target)
        print(kind,symbol,len(rows),flush=True)


def evaluate(frames, calendar):
    predictions, accounts, ledgers = [], [], []
    for kind in MODELS:
        for symbol, frame in frames.items():
            rows = pd.read_csv(OUT/kind/(symbol+".csv"))
            if rows.duplicated(["signal_date","horizon"]).any() or len(rows) != 5*(len(calendar)-5):
                raise ValueError("Incomplete predictions")
            by_day = {day:g.to_dict("records") for day,g in rows.groupby("signal_date")}
            close = frame.set_index("date").close
            fifth = rows.query("horizon == 5").copy()
            fifth["pred"] = fifth.predicted_close / fifth.signal_date.map(close) - 1
            fifth["actual"] = fifth.target_date.map(close) / fifth.signal_date.map(close) - 1
            predictions.append(fifth.assign(model=kind,symbol=symbol))
            start = frame.index[frame.date == calendar[0]][0]
            bars = frame.iloc[start-249:].reset_index(drop=True)
            state, decisions, _ = signals_from_sampler(bars, lambda i: by_day[bars.date.iloc[i]])
            for bps in (0,20):
                summary, ledger = capitalized_diagnostic_account(bars.close.iloc[249:],state.iloc[249:],cost_bps=bps)
                accounts.append(dict(model=kind,symbol=symbol,entries=int(decisions.enter.sum()),**summary))
                ledgers.append(ledger.assign(date=bars.date.iloc[249:],model=kind,symbol=symbol,cost_bps=bps))
    detail = pd.concat(predictions)
    detail.to_csv(OUT/"paired.csv",index=False)
    accounts = pd.DataFrame(accounts)
    accounts.to_csv(OUT/"accounts.csv",index=False)
    pd.concat(ledgers).to_csv(OUT/"ledgers.csv",index=False)
    summary = []
    for kind, group in detail.groupby("model"):
        ranks = group.groupby("signal_date")[["pred","actual"]].rank()
        ic = [r.pred.corr(r.actual) for _,r in ranks.groupby(group.signal_date.to_numpy())]
        a = accounts.query("model == @kind")
        summary.append(dict(model=kind,anchors=len(ic),pairs=len(group),mae=(group.pred-group.actual).abs().mean(),
            direction=(np.sign(group.pred)==np.sign(group.actual)).mean(),rank_ic=np.mean(ic),
            gross=a.query("cost_bps == 0").total_return.mean(), net=a.query("cost_bps == 20").total_return.mean(),
            trades=int(a.query("cost_bps == 0").entries.sum())))
    result = pd.DataFrame(summary)
    result.to_csv(OUT/"summary.csv",index=False)
    print(result.to_string(index=False))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("stage",choices=(*MODELS,"evaluate"))
    parser.add_argument("--snapshot", type=Path, help="Frozen QMT input directory containing protocol.json and trade_dates.csv")
    args = parser.parse_args()
    stage = args.stage
    source = args.snapshot or SOURCE
    if args.snapshot:
        OUT = source / "comparison"
    frames, calendar = inputs(source)
    if stage == "evaluate":
        evaluate(frames,calendar)
    else:
        generate(stage,frames,calendar,source,source/"trade_dates.csv" if args.snapshot else KIT/"trade_dates.csv")
