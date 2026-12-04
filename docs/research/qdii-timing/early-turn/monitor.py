"""Print read-only, timestamped QDII shadow targets from refreshed Yahoo-format CSVs."""
import argparse
from datetime import date
import json
from pathlib import Path

import pandas as pd

import signals
import study


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--session", required=True, type=date.fromisoformat)
    parser.add_argument("--data", type=Path, default=study.ROOT.parent / "monthly-yahoo")
    args = parser.parse_args()
    session = pd.Timestamp(args.session)
    seal = json.loads((study.OUTPUT / "seal.json").read_text(encoding="utf-8"))
    gate = json.loads((study.OUTPUT / "qualification.json").read_text(encoding="utf-8"))
    rows = []
    for index, fund in study.SYMBOLS.items():
        price = study.frame(args.data / f"{index}-yahoo.csv").loc[lambda x: x.index < session].close
        observed = price.index[-1] if not price.empty else None
        row = {"fund": fund, "session": str(args.session),
               "us_close_date": str(observed.date()) if observed is not None else None,
               "research_rule": seal["diagnostic"], "instruction": "WAIT",
               "qualified": gate[fund]["live_qualified"]}
        if observed is None or len(price) < 253 or (session - observed).days > 5:
            row["condition"] = "Refresh complete US daily closes and verify trading session"
        else:
            desired = signals.target(price, seal["diagnostic"]).iloc[-1]
            row["diagnostic_sleeve_target"] = float(desired)
            row["policy_sleeve_target"] = 1.0
            row["condition"] = "Research monitor; verify live qualification and execution inputs"
        rows.append(row)
    print(json.dumps(rows, indent=2, allow_nan=False))


if __name__ == "__main__":
    main()
