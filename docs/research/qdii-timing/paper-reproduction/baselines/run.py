"""Fixed monthly controls and read-only AQR published-output benchmark."""
from pathlib import Path
import hashlib
import json
from xml.etree import ElementTree as ET
from zipfile import ZipFile

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parent
FRENCH = ROOT.parent / "mtp" / "F-F_Research_Data_5_Factors_2x3.csv"
AQR = ROOT / "aqr-original.xlsx"
YAHOO = ROOT.parents[1] / "monthly-yahoo"


def parse_aqr(path):
    with ZipFile(path) as archive:
        sheet = ET.fromstring(archive.read("xl/worksheets/sheet1.xml"))
        strings = [
            "".join(t.text or "" for t in row.findall(".//{*}t"))
            for row in ET.fromstring(archive.read("xl/sharedStrings.xml"))
        ]
    header = ["DATE", "TSMOM", "TSMOM^EQ", "TSMOM^FX", "TSMOM^FI", "TSMOM^CM"]
    rows = {}
    for row in sheet.findall(".//{*}row"):
        cells = {}
        for cell in row:
            value = cell.find("{*}v")
            if value is None:
                continue
            col = cell.attrib["r"].rstrip("0123456789")
            if col in "ABCDEF" and len(col) == 1:
                cells[col] = strings[int(value.text)] if cell.attrib.get("t") == "s" else value.text
        if list(cells.values()) == header:
            rows["header"] = header
        if "header" in rows and len(cells) == 6 and cells["A"].isdigit():
            date = pd.Timestamp("1899-12-30") + pd.Timedelta(int(cells["A"]), "D")
            if pd.Timestamp("1985-01-01") <= date <= pd.Timestamp("2009-12-31"):
                if date.to_period("M") in rows:
                    raise ValueError("Duplicate AQR factor month")
                rows[date.to_period("M")] = [float(cells[col]) for col in "BCDEF"]
    del rows["header"]
    result = pd.DataFrame.from_dict(rows, orient="index", columns=header[1:])
    if not result.index.equals(pd.period_range("1985-01", "2009-12", freq="M")):
        raise ValueError("AQR reference does not contain all 300 months")
    return result


def french(path):
    rows = []
    for line in path.read_text(encoding="utf-8-sig").splitlines():
        cells = line.split(",")
        if len(cells[0].strip()) != 6 or not cells[0].strip().isdigit():
            continue
        rows.append((pd.Period(cells[0].strip(), freq="M"), float(cells[1]) / 100,
                     float(cells[-1]) / 100))
    data = pd.DataFrame(rows, columns=["month", "excess", "cash"]).set_index("month")
    return data.assign(market=data.excess + data.cash)


def apply_fixed(market, cash):
    index = (1 + market).cumprod()
    sma = index.rolling(10).mean()
    # Exact equality preserves the last allocation. The signal at month t
    # determines the return from month t close through month t+1 close.
    faber = pd.Series(np.where(index > sma, 1, np.where(index < sma, 0, np.nan)),
                      index=index.index).ffill().shift()
    excess = market - cash
    slow = np.sign(excess.rolling(12).mean()).shift()
    return pd.DataFrame({
        "market": market,
        "cash": cash,
        "faber_weight": faber,
        "faber": cash + faber * excess,
        "tsmom_weight": slow,
        "tsmom_unit_excess": slow * excess,
    })


def summary(series):
    r = series.dropna()
    nav = (1 + r).cumprod()
    high = nav.cummax().clip(lower=1)
    return {
        "start": str(r.index[0]),
        "end": str(r.index[-1]),
        "months": len(r),
        "annualized_mean": float(r.mean() * 12),
        "cagr": float(nav.iloc[-1] ** (12 / len(r)) - 1),
        "annualized_vol": float(r.std(ddof=1) * np.sqrt(12)),
        "max_drawdown": float((1 - nav / high).max()),
    }


def main():
    aqr = parse_aqr(AQR)
    aqr.to_csv(ROOT / "aqr-original-aggregate.csv", index_label="month")
    ff = french(FRENCH)
    panels = {"french_mktrf_plus_rf": apply_fixed(ff.market, ff.cash).loc["1969-01":"2018-12"]}
    for name in ("spx", "ndx"):
        path = YAHOO / f"{name}-yahoo.csv"
        daily = pd.read_csv(path, parse_dates=["date"]).set_index("date").close
        month = daily.loc[:"2026-10-31"].groupby(daily.loc[:"2026-10-31"].index.to_period("M")).last()
        r = month.pct_change()
        panel = apply_fixed(r, r * 0).dropna()
        panels[f"{name}_price_zero_cash"] = panel
    measures = []
    for panel_name, panel in panels.items():
        panel.to_csv(ROOT / f"{panel_name}.csv", index_label="month")
        for method in ("market", "faber", "tsmom_unit_excess"):
            measures.append({"input": panel_name, "method": method, **summary(panel[method])})
    for method in aqr.columns:
        measures.append({"input": "aqr_published_excess", "method": method, **summary(aqr[method])})
    pd.DataFrame(measures).to_csv(ROOT / "metrics.csv", index=False)
    paths = [AQR, FRENCH, *(YAHOO / f"{name}-yahoo.csv" for name in ("spx", "ndx"))]
    evidence = {path.name: hashlib.sha256(path.read_bytes()).hexdigest() for path in paths}
    (ROOT / "input-sha256.json").write_text(json.dumps(evidence, indent=2) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
