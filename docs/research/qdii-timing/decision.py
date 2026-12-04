"""Read-only QuantRadar QDII pre-trade signal. Inputs are operator-verified."""
import argparse
from datetime import date, datetime, time, timedelta, timezone
import json
from math import isfinite
from pathlib import Path

import pandas as pd

from loop import target

FUNDS = {
    "513500": "spx", "159612": "spx", "159655": "spx", "513650": "spx",
    "513100": "ndx", "159941": "ndx", "513300": "ndx", "159501": "ndx", "159696": "ndx",
}


def required_history(spec):
    if spec in {"hold", "hold50"}:
        return 1
    name, args = spec.split(":", 1)
    if name == "confirmed":
        base, days = args.split("|")
        return required_history(base) + int(days) - 1
    if "|" in args:
        return max(required_history(component) for component in args.split("|"))
    if name == "bear":
        return 252
    if name == "trail":
        return int(args.split(":")[1])
    return int(args) + (name == "mom")


def decision(code, session, path, spec, sleeve, snapshot, qualified, *, now=None):
    closes = pd.read_csv(path, parse_dates=["date"]).set_index("date")["close"]
    if closes.empty or not closes.index.is_unique or not closes.index.is_monotonic_increasing:
        raise ValueError(f"Invalid index history: {path}")
    closes = closes.loc[closes.index < pd.Timestamp(session)]
    observed = None if closes.empty else closes.index[-1].date()
    output = {"fund": code, "session": str(session), "rule": spec,
              "index_close_date": str(observed) if observed else None,
              "model_target": None, "instruction": "WAIT", "next_condition": None}
    if closes.empty or session - observed > timedelta(days=5):
        output["next_condition"] = "Refresh completed US sessions"
        return output
    if len(closes) < required_history(spec) or not all(isfinite(p) and p > 0 for p in closes):
        output["next_condition"] = "Supply positive finite closes and enough rule history"
        return output
    weight = float(target(closes, spec).iloc[-1])
    if not isfinite(weight) or not 0 <= weight <= 1:
        output["next_condition"] = "Obtain a valid warmed-up model target"
        return output
    output["model_target"] = sleeve * weight
    if not qualified:
        output["next_condition"] = "Research monitor only; independent trading qualification required"
        return output
    if not snapshot:
        output["next_condition"] = "Supply broker holdings and verified exchange snapshot"
        return output

    now = now if now is not None else datetime.now(timezone.utc)
    observed_at = datetime.fromisoformat(snapshot["observed_at"])
    if observed_at.tzinfo is None:
        raise ValueError("Snapshot timestamp must include an offset")
    age = now - observed_at
    china = now.astimezone(timezone(timedelta(hours=8)))
    in_window = (time(9, 35) <= china.time() < time(11, 30)
                 or time(13) <= china.time() < time(14, 55))
    if (china.date() != session or not in_window or not timedelta(0) <= age <= timedelta(minutes=5)
            or snapshot.get("confirmed_us_close_date") != str(observed)
            or snapshot.get("tradable") is not True):
        output["next_condition"] = "Verify live tradability and newest completed US close"
        return output
    held = float(snapshot["weight"])
    if not isfinite(held) or not 0 <= held <= 1:
        raise ValueError("Invalid broker position weight")
    # Broker input is weight within the independently funded sleeve.
    desired = weight
    pending = snapshot.get("target_pending")
    if desired > 0 and pending is not True:
        if pending is False and held > 0:
            output.update(instruction="HOLD", next_condition="Recalculate after next completed US session")
        else:
            output["next_condition"] = "Confirm new or still-unfilled sleeve target"
        return output
    if held > desired + 1e-6:
        output.update(instruction="REDUCE" if desired else "EXIT", executable_sleeve_target=desired,
                      next_condition="Use a sell limit and recheck unfilled shares")
    elif held + 1e-6 >= desired:
        output.update(instruction="HOLD" if held else "CASH", executable_sleeve_target=held,
                      next_condition="Recalculate after next completed US session")
    else:
        ask = float(snapshot.get("ask", 0))
        fair = float(snapshot.get("fair_value", 0))
        if (snapshot.get("fair_value_verified") is not True
                or not all(isfinite(x) and x > 0 for x in (ask, fair))):
            output["next_condition"] = "Obtain verified RMB per-share fair value and executable ask"
            return output
        premium = ask / fair - 1
        output["premium"] = premium
        cap = desired if premium <= 0.01 + 1e-12 else desired / 2
        if premium > 0.02 + 1e-12 or cap <= held + 1e-6:
            output["next_condition"] = "Wait for premium at or below the next tranche threshold"
            return output
        output.update(instruction="BUY", executable_sleeve_target=cap,
                      maximum_limit_price=fair * (1.01 if cap == desired else 1.02),
                      next_condition="Recheck premium and tradability before any unfilled tranche")
    return output


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data", type=Path, default=Path(__file__).parent / "data")
    parser.add_argument("--session", required=True, type=date.fromisoformat)
    parser.add_argument("--spx", default="hold")
    parser.add_argument("--ndx", default="hold")
    parser.add_argument("--primary-spx", choices=[k for k,v in FUNDS.items() if v == "spx"], default="513500")
    parser.add_argument("--primary-ndx", choices=[k for k,v in FUNDS.items() if v == "ndx"], default="513100")
    parser.add_argument("--snapshots", type=Path)
    parser.add_argument("--operator-qualified", action="store_true")
    args = parser.parse_args()
    snapshots = json.loads(args.snapshots.read_text(encoding="utf-8-sig")) if args.snapshots else {}
    rules = {"spx": args.spx, "ndx": args.ndx}
    primary = {args.primary_spx, args.primary_ndx}
    rows = []
    for code, index in FUNDS.items():
        sleeve = 0.5 if code in primary else 0.0
        row = decision(code, args.session, args.data / f"{index}.csv", rules[index],
                       sleeve, snapshots.get(code), args.operator_qualified and code in primary)
        row["primary"] = code in primary
        row["assigned_sleeve"] = sleeve
        rows.append(row)
    print(json.dumps(rows, indent=2, allow_nan=False))


if __name__ == "__main__":
    main()

