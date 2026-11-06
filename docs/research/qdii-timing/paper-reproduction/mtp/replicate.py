"""Replicate published Momentum Turning Points tables from the authors' frozen archive."""
from pathlib import Path
import ast
import hashlib
import io
import json
import re
import zipfile
import xml.etree.ElementTree as ET

import numpy as np
import pandas as pd

BASE = Path(__file__).resolve().parent
COLS = ["Market", "SLOW", "a25", "MED", "a75", "FAST"]
STATES = ["Bull", "Correction", "Bear", "Rebound"]
YEARS = range(1968, 2004, 5)
NS = {"s": "http://schemas.openxmlformats.org/spreadsheetml/2006/main"}


def load_archive():
    expected = json.loads((BASE / "author-files.json").read_bytes())
    with zipfile.ZipFile(BASE / "author.zip") as z:
        files = {Path(i).name: z.read(i) for i in z.namelist() if not i.endswith("/")}
    for row in expected:
        name = row["filename"]
        assert hashlib.sha256(files[name]).hexdigest() == row["content_details"]["sha256_hash"], name
    return files


def month(raw):
    records = [
        (line[:6], float(line.split(",")[1]) / 100)
        for line in raw.decode("utf-8-sig").splitlines()
        if re.match(r"^\d{6},", line)
    ]
    values = pd.Series(dict(records), name="market")
    assert len(values) == len(records) and values.index.is_monotonic_increasing
    return values


def states(mkt):
    history = mkt.shift()
    slow = history.rolling(12).mean()
    ready = slow.notna()
    slow, fast = slow[ready].ge(0), history[ready].ge(0)
    labels = np.select([slow & fast, slow & ~fast, ~slow & ~fast], STATES[:3], default=STATES[3])
    return pd.DataFrame({"Market": mkt[ready], "slow": slow * 2 - 1, "fast": fast * 2 - 1,
                         "state": labels})


def weights(panel):
    return pd.DataFrame({col: (1 - a) * panel.slow + a * panel.fast
                         for col, a in zip(COLS[1:], [0, .25, .5, .75, 1], strict=True)}).assign(Market=1)[COLS]


def cov(a, b):
    return np.cov(a, b)[0, 1]


def sharpe(r):
    return r.mean() / r.std() * np.sqrt(12)


def static(panel):
    w = weights(panel)
    returns = w.mul(panel.Market, axis=0)
    nav = (1 + returns).cumprod()
    drawdown = 100 * (nav / nav.cummax() - 1).min()
    beta = returns.apply(lambda x: cov(x, panel.Market)) / panel.Market.var()
    residuals = returns - np.outer(panel.Market, beta)
    t = residuals.mean() / residuals.std().replace(0, np.nan) * np.sqrt(len(panel))
    result = pd.DataFrame({"return_pct": returns.mean() * 1200, "vol_pct": returns.std() * np.sqrt(12) * 100,
                           "sharpe": sharpe(returns), "position": w.mean(), "beta": beta,
                           "alpha_pct": residuals.mean() * 1200, "alpha_t": t,
                           "skew": returns.skew(), "max_dd_pct": drawdown,
                           "return_dd": returns.mean() * 1200 / drawdown.abs()}).T
    return result, w, returns


def cycle_tables(panel, w, returns):
    groups = panel.state
    freq = groups.value_counts(normalize=True).reindex(STATES)
    market = returns.Market
    figures = pd.DataFrame({"frequency": freq, "return_pct": market.groupby(groups).mean() * 1200,
                            "vol_pct": market.groupby(groups).std() * np.sqrt(12) * 100,
                            "skew": market.groupby(groups).skew()})
    means = returns.groupby(groups).mean().mul(freq, axis=0).reindex(STATES) * 1200
    variances = pd.DataFrame({state: returns.apply(lambda x: cov(x.where(groups.eq(state), 0), x))
                              for state in STATES}).T * (1200 * (len(panel) - 1) / len(panel))
    # The published variance panel uses additive covariance, unlike the notebook.
    for tab, overall in [(means, returns.mean()), (variances, returns.var(ddof=0))]:
        tab.loc["Unconditional"] = overall * 1200
        tab.loc["Bull + Bear"] = tab.loc[["Bull", "Bear"]].sum()
        tab.loc["Correction + Rebound"] = tab.loc[["Correction", "Rebound"]].sum()
    var, m = market.var(), market.mean()
    cw = w.apply(lambda x: cov(x, market))
    vcw = w.apply(lambda x: cov(x, (market - m) ** 2))
    decomposition = pd.DataFrame({"static_beta": w.mean(), "market_timing_beta": cw * m / var,
                                  "vol_timing_beta": vcw / var,
                                  "market_timing_alpha_pct": 1200 * cw * (1 - m**2 / var),
                                  "vol_timing_alpha_pct": -1200 * vcw * m / var})
    percentiles = market.groupby(groups).quantile([0, .01, .05, .10, .25, .50, .75, .90, .95, .99, 1]).unstack(0) * 100
    return figures, means, variances, decomposition, percentiles.reindex(columns=STATES)


def estimate(panel, version):
    r = panel.Market
    moments = r.groupby(panel.state).agg(["mean", "size"])
    prob = moments["size"] / len(panel)
    second = r.pow(2).groupby(panel.state).mean()
    same = ["Bull", "Bear"]
    if version == "author":
        prob = prob.round(3)
        numerator = r[panel.state.isin(same)].pow(2).mean() * prob[same].sum()
    elif version == "paper_unrounded":
        numerator = (second[same] * prob[same]).sum()
    else:
        raise ValueError(version)
    denominator = moments.loc["Bull", "mean"] * prob["Bull"] - moments.loc["Bear", "mean"] * prob["Bear"]
    correction = .5 * (1 - numerator / denominator * moments.loc["Correction", "mean"] / second["Correction"])
    rebound = .5 * (1 + numerator / denominator * moments.loc["Rebound", "mean"] / second["Rebound"])
    # Published notes specify clipping. Author notebook additionally rounds applied speeds.
    a = np.array([correction, rebound])
    if version == "author":
        a = a.round(2)
    return np.clip(a, 0, 1)


def dynam(panel, speeds):
    blend = panel.state.map({"Bull": .5, "Bear": .5, "Correction": speeds[0], "Rebound": speeds[1]})
    return ((1 - blend) * panel.slow + blend * panel.fast) * panel.Market


def optimal(panel):
    # Exhaustive 101-by-101 author grid, vectorized via mutually exclusive states.
    r = panel.Market
    agreement = (panel.slow == panel.fast)
    const = r[agreement] * panel.slow[agreement]
    correction, rebound = [r[panel.state == state] for state in ["Correction", "Rebound"]]
    v = np.linspace(1, -1, 101)
    c, e = v[:, None], -v[None, :]
    total = const.sum() + c * correction.sum() + e * rebound.sum()
    squares = (const**2).sum() + c**2 * (correction**2).sum() + e**2 * (rebound**2).sum()
    n = len(panel)
    score = total / n / np.sqrt((squares - total**2 / n) / (n - 1)) * np.sqrt(12)
    i, j = np.unravel_index(score.argmax(), score.shape)
    return float(score[i, j]), i / 100, j / 100


def dynamic_table(panel):
    rows = []
    for year in YEARS:
        train, test = panel.loc[:f"{year}12"], panel.loc[f"{year + 1}01":"201812"]
        op, opc, opr = optimal(test)
        for version in ("author", "paper_unrounded"):
            ac, ar = estimate(train, version)
            sh = sharpe(dynam(test, (ac, ar)))
            rows.append(dict(train_end=year * 100 + 12, eval_start=(year + 1) * 100 + 1,
                             train_rows=len(train), eval_rows=len(test), method=version,
                             speed_correction=ac, speed_rebound=ar, dyn=sh, opt=op, efficiency=sh / op,
                             rounded_efficiency=round(round(sh, 3) / round(op, 3), 3),
                             opt_correction=opc, opt_rebound=opr))
    return pd.DataFrame(rows)


def read_sheet(raw, name):
    with zipfile.ZipFile(io.BytesIO(raw)) as z:
        shared = [el.text or "" for el in ET.fromstring(z.read("xl/sharedStrings.xml")).findall("s:si/s:t", NS)]
        wb = ET.fromstring(z.read("xl/workbook.xml"))
        sheet = next(el for el in wb.findall("s:sheets/s:sheet", NS) if el.get("name") == name)
        rid = sheet.get("{http://schemas.openxmlformats.org/officeDocument/2006/relationships}id")
        rel = ET.fromstring(z.read("xl/_rels/workbook.xml.rels"))
        target = next(el.get("Target") for el in rel if el.get("Id") == rid)
        sheet_name = target.lstrip("/") if target.startswith("/") else "xl/" + target
        rows = []
        for row in ET.fromstring(z.read(sheet_name)).findall("s:sheetData/s:row", NS):
            items = {}
            for cell in row:
                val = cell.findtext("s:v", namespaces=NS)
                if val is not None:
                    items[re.sub(r"\d", "", cell.get("r"))] = shared[int(val)] if cell.get("t") == "s" else float(val)
            rows.append(items)
    out = pd.DataFrame(rows)
    out.columns = out.iloc[0]
    return out.iloc[1:].copy()


def workbook_returns(raw):
    out = read_sheet(raw, "ExcessReturn").dropna(subset=["Date"])
    out.index = pd.to_datetime(out.pop("Date").astype(float), origin="1899-12-30", unit="D").dt.strftime("%Y%m")
    return out.loc["198001":"201812"].apply(pd.to_numeric, errors="coerce")


def autoreg_innovation(series):
    observations = series.dropna()
    values = observations.to_numpy()
    options = []
    for lag in range(1, 6):
        y = values[lag:]
        x = np.column_stack([np.ones(len(y)), *(values[lag - i:-i] for i in range(1, lag + 1))])
        residual = y - x @ np.linalg.lstsq(x, y, rcond=None)[0]
        bic = len(y) * (1 + np.log(2 * np.pi * np.mean(residual**2))) + (lag + 2) * np.log(len(y))
        options.append((bic, pd.Series(residual, index=observations.index[lag:])))
    return min(options, key=lambda item: item[0])[1]


def macro(raw, panel):
    order = ["Income", "Consumption", "Employment", "Sales", "MPShock", "NFCI", "PS_Innovation",
             "TED Spread", "Noise", "PVS", "NewsUnc", "UMConsSent", "PMI", "QTR1", "DCPROF2"]
    monthly = [c for c in order if c not in {"PVS", "QTR1", "DCPROF2"}]
    quarterly = ["PVS", "QTR1", "DCPROF2"]
    def subset(name, fields):
        values = read_sheet(raw, name)
        values = values.loc[pd.to_numeric(values.date, errors="coerce").notna()]
        date = (pd.to_numeric(values.date) // 100).astype(int).astype(str)
        return values[fields].apply(pd.to_numeric, errors="coerce").set_axis(date)

    inputs = subset("DatasetM", monthly).join(subset("DatasetQ", quarterly))
    inputs = (inputs - inputs.mean()).loc[:"201812"]
    rows = {}
    for label in order:
        innovation = inputs[label] if label in {"MPShock", "PS_Innovation"} else autoreg_innovation(inputs[label])
        y = innovation.reindex(panel.index)
        if label in quarterly:
            y = y.shift(-3)
        group = panel.state.shift(-1)
        obs = y.loc[y.notna() & group.notna()]
        groups = group.reindex(obs.index)
        means = obs.groupby(groups).mean()
        counts = obs.groupby(groups).size()
        resid = obs - groups.map(means)
        t = means / np.sqrt((resid.pow(2).sum() / (len(obs) - len(means))) / counts)
        if label in {"NFCI", "TED Spread", "Noise", "NewsUnc", "QTR1"}:
            t = -t
        rows[label] = t
    return pd.DataFrame(rows).loc[STATES, order]


def international(raw):
    values = workbook_returns(raw)
    static_rows, dynamic_rows = [], []
    for code, series in values.items():
        panel = states(series.dropna())
        whole = weights(panel).mul(panel.Market, axis=0)
        annual = sharpe(whole)
        static_rows.append(dict(country=code, SLOW=annual.SLOW, FAST=annual.FAST,
                                avg_slow_fast=(round(annual.SLOW, 3) + round(annual.FAST, 3)) / 2, MED=annual.MED))
        test = panel.loc["200401":"201812"]
        annual = sharpe(whole.loc["200401":"201812"])
        ac, ar = estimate(panel.loc[:"200312"], "author")
        dynamic_rows.append(dict(country=code, **annual.drop("Market").to_dict(), DYN=sharpe(dynam(test, (ac, ar))),
                                 speed_correction=ac, speed_rebound=ar))
    return pd.DataFrame(static_rows), pd.DataFrame(dynamic_rows)


def mop(monthly, daily_raw, sample, med):
    records = [(line[:8], sum(float(x) for x in (line.split(",")[1], line.split(",")[4])) / 100)
               for line in daily_raw.decode("utf-8-sig").splitlines() if re.match(r"^\d{8},", line)]
    daily = pd.Series(dict(records))
    decay = 60 / 61
    average = daily.ewm(alpha=1 - decay, adjust=False).mean().shift()
    # At the evaluation start, initial mass decayed below numerical precision.
    mean_square = daily.pow(2).ewm(alpha=1 - decay, adjust=False).mean().shift()
    volatility = np.sqrt(261 * (mean_square - average**2).clip(lower=0))
    volatility = volatility.loc[~volatility.index.str[:6].duplicated()]
    volatility.index = volatility.index.str[:6]
    gm = (1 + monthly.shift()).rolling(12).apply(np.prod, raw=True) - 1
    ret = sample.Market * np.where(gm.reindex(sample.index).ge(0), 1, -1) * .15 / volatility.reindex(sample.index)
    residual = med - ret * cov(ret, med) / ret.var()
    return pd.DataFrame({"MOP": [ret.mean() * 1200, ret.std() * np.sqrt(12) * 100, sharpe(ret), 0, np.nan],
                         "MED": [med.mean() * 1200, med.std() * np.sqrt(12) * 100, sharpe(med),
                                 residual.mean() * 1200, residual.mean() / residual.std() * np.sqrt(len(ret))]},
                        index=["return_pct", "vol_pct", "sharpe", "alpha_pct", "alpha_t"])


def author_check(source, tables):
    notebook = json.loads(source["MTP_main.ipynb"])
    t1, t2, t3a, t3b, t4, t5, t6, t7, t8, t9, c1 = tables
    diffs = []
    for name, cell, replica in [
        ("1a", 73, t1.iloc[:, :5]), ("1b", 75, t1.iloc[:, 5:10]), ("1c", 77, t1.iloc[:, 10:]),
        ("2", 142, t2), ("3a", 167, t3a), ("3b", 170, t3b), ("4", 199, t4),
        ("5", 207, t5), ("6", 215, t6), ("7", 261, t7), ("8", 272, t8),
        ("9", 278, t9), ("C1", 298, c1),
    ]:
        outputs = notebook["cells"][cell]["outputs"]
        text = "".join(next(x["text"] for x in outputs if "text" in x))
        parsed = [[item.strip() for item in row.strip("|").split("|")]
                  for row in text.replace("|Max. DD|", "abs Max. DD").splitlines() if row.startswith("|")]
        replica = replica.copy()
        computed = replica.to_numpy()
        output_row = 0
        for fields in parsed[1:]:
            if all(not x for x in fields[1:]):
                continue
            if name == "6":
                value_fields = [fields[i] for i in [6, 7, 8, 9]]
            else:
                value_fields = fields[1:]
            flat = []
            for value in value_fields:
                if value.startswith("("):
                    flat.extend(ast.literal_eval(value))
                elif value == "-":
                    flat.append(np.nan)
                else:
                    flat.append(float(value))
            assert len(flat) == len(computed[output_row]), (name, fields, computed[output_row])
            for col, (expected, actual) in enumerate(zip(flat, computed[output_row], strict=True)):
                if np.isnan(expected):
                    continue
                digits = 3 if name in {"4", "6", "8", "9"} else 2
                if name == "7":
                    digits = 1
                display_value = np.round(actual, 3) if name.startswith("1") else actual
                diff = np.round(display_value, digits) - expected
                diffs.append((name, output_row, col, expected, actual, np.round(diff, 6)))
            output_row += 1
        assert output_row == len(computed), name
    return pd.DataFrame(diffs, columns=["table", "row", "col", "author_saved", "replica", "difference"])


def compare_published(t2, t6):
    rows = []
    rows_expected = {
        "return_pct": [5.91, 6.46, 6.17, 5.88, 5.59, 5.30],
        "vol_pct": [15.64, 15.62, 12.72, 11.60, 12.74, 15.66],
        "sharpe": [.38, .41, .48, .51, .44, .34],
        "position": [1, .46, .39, .32, .25, .18],
        "beta": [1, .15, .05, -.04, -.13, -.23],
        "alpha_pct": [0, 5.58, 5.85, 6.12, 6.39, 6.66],
        "alpha_t": [None, 2.55, 3.26, 3.73, 3.59, 3.09],
        "skew": [-.55, -.43, -.13, .02, .03, .15],
        "max_dd_pct": [-54.36, -43.43, -37.96, -34.43, -34.07, -44.53],
        "return_dd": [.11, .14, .16, .17, .17, .12],
    }
    for metric, values in rows_expected.items():
        for col, value in zip(COLS, values, strict=True):
            if value is not None:
                rows.append(("2", col, metric, value, t2.loc[metric, col], 2))
    table = [
        (.524, 0, .58, .570, .920), (.547, .07, .59, .572, .956),
        (.611, .08, .65, .626, .977), (.614, .22, .67, .623, .985),
        (.688, .26, .69, .721, .954), (.675, .11, .71, .684, .988),
        (.564, .17, .69, .579, .975), (.611, .16, .69, .621, .984),
    ]
    for (_, computed), vals in zip(t6[t6.method == "author"].iterrows(), table, strict=True):
        for metric, value in zip(["dyn", "speed_correction", "speed_rebound", "opt", "efficiency"], vals, strict=True):
            digits = 2 if metric.startswith("speed") else 3
            rows.append(("6", str(computed.train_end), metric, value, computed[metric], digits))
    compare = pd.DataFrame(rows, columns=["table", "key", "metric", "paper", "replica", "digits"])
    compare["replica_at_print_precision"] = [round(x, int(d)) for x, d in zip(compare.replica, compare.digits)]
    compare["difference"] = (compare.replica_at_print_precision - compare.paper).round(6)
    return compare


def main():
    source = load_archive()
    monthly = month(source["F-F_Research_Data_Factors.CSV"])
    panel = states(monthly)
    chosen = panel.loc["196901":"201812"]
    assert len(chosen) == 600
    causal_checks = 0
    for year in YEARS:
        train_end, eval_start = f"{year}12", f"{year + 1}01"
        original_speeds = estimate(panel.loc[:train_end], "author")
        tail = monthly.copy()
        tail.loc[eval_start:] *= -2
        perturbed = states(tail)
        pd.testing.assert_frame_equal(panel.loc[:train_end], perturbed.loc[:train_end])
        pd.testing.assert_series_equal(panel.loc[eval_start, ["slow", "fast", "state"]],
                                       perturbed.loc[eval_start, ["slow", "fast", "state"]])
        np.testing.assert_array_equal(original_speeds, estimate(perturbed.loc[:train_end], "author"))
        causal_checks += 3
    t1 = macro(source["US_Analysis_corrected.xlsx"], panel.loc[:"201906"])
    t2, w, returns = static(chosen)
    fig1, t3a, t3b, t4, t5 = cycle_tables(chosen, w, returns)
    t6 = dynamic_table(panel)
    t7 = pd.crosstab(panel.state, panel.state.shift(-1)).loc[STATES, STATES]
    sample_trans = pd.crosstab(chosen.state, panel.state.shift(-1).reindex(chosen.index)).loc[STATES, STATES]
    assert sample_trans.sum().sum() == len(chosen) and t7.sum().sum() >= len(chosen)
    t7 = sample_trans.div(sample_trans.sum(axis=1), axis=0)
    t7["Up"] = chosen.Market.ge(0).groupby(chosen.state).mean()
    t7["Down"] = 1 - t7.Up
    t8, t9 = international(source["TotalReturnAndRf - local excess ret data.xlsx"])
    assert len(t8) == len(t9) == 20
    c1 = mop(monthly, source["F-F_Research_Data_Factors_daily.CSV"], chosen, returns.MED)
    t3_tables = []
    order = ["Unconditional", *STATES, "Bull + Bear", "Correction + Rebound"]
    freq = chosen.state.value_counts(normalize=True).round(3)
    for moments, unconditional in [(returns.groupby(chosen.state).mean(), returns.mean()),
                                   (returns.groupby(chosen.state).var(), returns.var())]:
        parts = (moments.mul(freq, axis=0) * 1200).round(2)
        parts.loc["Unconditional"] = (unconditional * 1200).round(2)
        parts.loc["Bull + Bear"] = parts.loc[["Bull", "Bear"]].sum()
        parts.loc["Correction + Rebound"] = parts.loc[["Correction", "Rebound"]].sum()
        t3_tables.append(parts.loc[order])
    t4_saved = pd.concat([t2.loc[["beta", "alpha_pct", "alpha_t", "position"]].round(2),
                          t4.drop(columns="static_beta").T]).loc[:, COLS[1:]]
    t6_saved = t6.loc[t6.method.eq("author"), ["dyn", "speed_correction", "speed_rebound", "opt", "rounded_efficiency"]]
    authors = author_check(source, (t1, t2, *t3_tables, t4_saved, t5, t6_saved, t7 * 100,
                                    t8.sort_values("country").drop(columns="country"),
                                    t9.sort_values("country").drop(columns="country"), c1))
    comparison = compare_published(t2, t6)
    output = BASE / "results"
    output.mkdir(exist_ok=True)
    for name, frame in {"monthly": chosen.join(w.add_prefix("w_")).join(returns.add_prefix("ret_")),
                        "figure1": fig1, "table1": t1, "table2": t2, "table3_returns": t3a, "table3_variance": t3b,
                        "table4": t4, "table5": t5, "table6": t6, "table7": t7, "table8": t8,
                        "table9": t9, "tableC1": c1, "author_differences": authors, "paper_differences": comparison}.items():
        frame.to_csv(output / (name + ".csv"))
    counts = {"archive_members_hash_verified": len(source), "core_months": len(chosen),
              "causal_checks": causal_checks, "author_cells": len(authors),
              "author_exact_cells": int(authors.difference.eq(0).sum()),
              "journal_2_and_6_cells": len(comparison),
              "journal_exact_cells": int(comparison.difference.eq(0).sum())}
    (output / "audit.json").write_text(json.dumps(counts, indent=2) + "\n", encoding="utf-8")
    print(authors.groupby("table").difference.agg(["count", "min", "max"]))
    print(authors.loc[authors.difference.ne(0)].to_string(index=False))
    print(comparison.groupby("table").difference.agg(["count", "min", "max"]))
    print(comparison.loc[comparison.difference.ne(0)].to_string(index=False))


if __name__ == "__main__":
    main()
