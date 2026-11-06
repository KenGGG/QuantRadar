"""Independent numeric checks for frozen paper-reproduction artifacts."""
import hashlib
import json
from pathlib import Path
import re
import zipfile

import numpy as np
import pandas as pd

root = Path(__file__).resolve().parent
mtp = root / "mtp"
with zipfile.ZipFile(mtp / "author.zip") as archive:
    assert archive.testzip() is None
    packed = {Path(name).name: archive.read(name) for name in archive.namelist() if not name.endswith("/")}
for item in json.loads((mtp / "author-files.json").read_text(encoding="utf-8-sig")):
    assert hashlib.sha256(packed[item["filename"]]).hexdigest() == item["content_details"]["sha256_hash"]
raw = packed["F-F_Research_Data_Factors.CSV"].decode("utf-8-sig")
r = pd.Series({k: float(v) / 100 for k, v in re.findall(r"(?m)^(\d{6}),\s*([-+.\d]+)", raw)})
a = r.to_numpy()
idx = r.index[12:]
slow = np.sign(np.array([a[i-12:i].sum() for i in range(12, len(a))]))
slow[slow == 0] = 1
fast = np.where(a[11:-1] >= 0, 1, -1)
regime = np.array(["Bull", "Correction", "Rebound", "Bear"])[(slow < 0).astype(int) * 2 + (fast < 0)]
panel = pd.DataFrame(dict(market=a[12:], slow=slow, fast=fast, regime=regime), index=idx)
p = panel.loc["196901":"201812"]
saved = pd.read_csv(mtp / "results" / "monthly.csv", index_col=0)
assert len(p) == len(saved) == 600
assert (p.regime.to_numpy() == saved.state).all()
assert np.allclose(p.market, saved.Market)
w = np.column_stack([np.ones(len(p))] + [(1-k)*p.slow + k*p.fast for k in (0,.25,.5,.75,1)])
rr = w * p.market.to_numpy()[:, None]
t2 = pd.read_csv(mtp / "results" / "table2.csv", index_col=0)
for metric, expected in {
    "return_pct": rr.mean(axis=0) * 1200,
    "vol_pct": rr.std(axis=0, ddof=1) * np.sqrt(12) * 100,
    "sharpe": rr.mean(axis=0) / rr.std(axis=0, ddof=1) * np.sqrt(12),
}.items():
    assert np.allclose(expected, t2.loc[metric])
state_returns = pd.read_csv(mtp / "results" / "table3_returns.csv", index_col=0)
state_variances = pd.read_csv(mtp / "results" / "table3_variance.csv", index_col=0)
centered = rr - rr.mean(axis=0)
for state in ("Bull", "Correction", "Bear", "Rebound"):
    mask = p.regime.to_numpy() == state
    component = rr * mask[:, None]
    assert np.allclose(component.mean(axis=0)*1200, state_returns.loc[state])
    assert np.allclose((component*centered).mean(axis=0)*1200, state_variances.loc[state])
assert np.allclose(state_variances.iloc[:4].sum(), rr.var(axis=0)*1200)
m = p.market.to_numpy()
b = np.cov(rr.T, m)[:-1, -1] / m.var(ddof=1)
t4 = pd.read_csv(mtp / "results" / "table4.csv", index_col=0)
assert np.allclose(t4.iloc[:, :3].sum(axis=1), b)
for fold in pd.read_csv(mtp / "results" / "table6.csv").query("method == 'author'").itertuples():
    train = panel.loc[:str(fold.train_end)]
    test = panel.loc[str(fold.eval_start):"201812"]
    assert train.index[-1] < test.index[0]
    assert len(train) == fold.train_rows and len(test) == fold.eval_rows
    m1 = train.groupby("regime").market.mean()
    m2 = train.market.pow(2).groupby(train.regime).mean()
    freq = train.regime.value_counts(normalize=True).round(3)
    agree = train.regime.isin(("Bull", "Bear"))
    scale = (train.loc[agree, "market"].pow(2).mean() * (freq.Bull + freq.Bear)
             / (m1.Bull * freq.Bull - m1.Bear * freq.Bear))
    ac = np.clip(round(.5 - .5 * scale * m1.Correction / m2.Correction, 2), 0, 1)
    ar = np.clip(round(.5 + .5 * scale * m1.Rebound / m2.Rebound, 2), 0, 1)
    assert np.allclose([ac, ar], [fold.speed_correction, fold.speed_rebound])
    exposure = np.where(test.regime == "Correction", 1-2*ac,
                        np.where(test.regime == "Rebound", 2*ar-1, test.slow))
    pnl = test.market * exposure
    assert np.isclose(pnl.mean() / pnl.std() * np.sqrt(12), fold.dyn)
    grid = np.linspace(0, 1, 101)
    matrix = test.market.to_numpy()[None, None, :] * np.where(
        (test.regime == "Correction").to_numpy()[None, None, :], (1 - 2*grid)[:, None, None],
        np.where((test.regime == "Rebound").to_numpy()[None, None, :], (2*grid - 1)[None, :, None],
                 test.slow.to_numpy()[None, None, :]),
    )
    maximum = (matrix.mean(axis=2) / matrix.std(axis=2, ddof=1) * np.sqrt(12)).max()
    assert np.isclose(maximum, fold.opt)
    assert np.isclose(fold.dyn / fold.opt, fold.efficiency)

bench = root / "baselines"
base = pd.read_csv(bench / "metrics.csv")
for row in base.itertuples():
    file = "aqr-original-aggregate.csv" if row.input == "aqr_published_excess" else f"{row.input}.csv"
    realized = pd.read_csv(bench / file)[row.method]
    nav = np.r_[1., (1+realized).cumprod()]
    assert len(realized) == row.months
    assert np.allclose([realized.mean()*12, nav[-1]**(12/len(realized))-1,
                        realized.std()*np.sqrt(12), (1-nav/np.maximum.accumulate(nav)).max()],
                       [row.annualized_mean,row.cagr,row.annualized_vol,row.max_drawdown])
print("600 MTP state months, Tables 2/3/4/6, and", len(base), "baseline rows independently reconciled")

bbt = root / "bbt" / "results"
ledger = pd.read_csv(bbt / "monthly.csv.gz").rename(columns={"Unnamed: 0": "month"})
valid = ledger.dropna(subset=["weight"])
assert np.allclose(valid.strategy_return, valid.weight * valid.r)
fit = pd.read_csv(bbt / "fit-weights.csv")
assert (fit.last_observed < fit.month).all()
assert (fit[["n_bull", "n_bear", "n_correction", "n_rebound"]] >= 12).all().all()
for _, events in fit.groupby(["asset", "fast", "variant"]):
    assert (np.diff(pd.PeriodIndex(events.month, freq="M").asi8) == 30).all()
asset_years = pd.read_csv(bbt / "asset-years.csv")
assert len(asset_years) == 66
for row in asset_years.itertuples():
    months = ledger[(ledger.asset == row.asset) & (ledger.fast == 1) &
                    (ledger.variant == "static12") & (ledger.month.str[:4] == str(row.year))]
    assert len(months) == 12
    assert months.state.isin(["correction", "rebound"]).sum() == row.n_disagreement
print(len(valid), "BBT proxy P&L identities,", len(fit), "fit windows and 66 asset-years verified")
