"""Independent cash/units replay over actual frozen data, through the real FastAPI router.

Uses a temporary store. Never opens the working metadata or a broker connection.
Run from repository root using the project's Python, without -O.
"""
import hashlib
import json
import math
from pathlib import Path
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))


def reconcile(result, frames):
    cash = high = result["initial_cash"]
    units = dict.fromkeys(result["instruments"], 0)
    pending = {}
    fees = fills = blocked = 0
    high_dd = 0.0
    largest_error = 0
    for i, (frame, day) in enumerate(zip(frames, result["days"], strict=True)):
        assert day["date"] == frame["date"]
        prices = frame["bars"]
        for symbol, qty in units.items():
            cash += qty * prices[symbol]["dividend"]
        assert len(day["fills"]) == len(pending)
        for tx in day["fills"]:
            symbol = tx["symbol"]
            assert i and tx["signal_date"] == frames[i - 1]["date"]
            assert pending.pop(symbol) == tx["requested"]
            size = tx["shares"]
            assert abs(size) <= abs(tx["requested"]) and size * tx["requested"] >= 0
            if not size:
                assert tx["status"] == "rejected" and tx["fee"] == 0
                blocked += 1
                continue
            assert tx["price"] == prices[symbol]["open"] and size % 100 == 0
            assert i >= 20
            lots = sum(f["bars"][symbol]["volume"] for f in frames[i-20:i]) / 20
            assert abs(size) <= math.floor(lots / 100) * 100
            units[symbol] += size
            fee = abs(size) * tx["price"] * .001
            assert abs(fee - tx["fee"]) < 0.0051
            fees += tx["fee"]
            cash -= size * tx["price"] + tx["fee"]
            assert cash > -1e-6 and units[symbol] >= 0
            fills += 1
        assert not pending
        value = cash + sum(q * prices[s]["close"] for s, q in units.items())
        largest_error = max(largest_error, abs(value - day["equity"]), abs(cash - day["cash"]))
        assert largest_error < 0.01
        high = max(high, value)
        high_dd = max(high_dd, 1 - value/high)
        assert abs(1-value/high-day["drawdown"]) < 1e-6
        held = {p["symbol"]: p["shares"] for p in day["positions"] if p["shares"]}
        assert held == {s: q for s, q in units.items() if q}
        for order in day["orders"]:
            assert order["symbol"] not in pending and order["shares"] != 0
            pending[order["symbol"]] = order["shares"]
        assert (day["state"] == "plan") == bool(pending)
    m = result["metrics"]
    assert fills == m["fill_count"]
    assert abs(fees-m["fees"]) < .01 and abs(high_dd - m["max_drawdown"]) < 1e-6
    assert abs(value / result["initial_cash"] - 1 - m["total_return"]) < 1e-6
    assert result["screen"]["within_limit"] == (high_dd <= .2)
    assert not result["screen"]["eligible_for_live_trading"]
    return dict(key=result["run_id"], budgets=result["budgets"], days=len(frames),
                signals=sum(bool(t["signals"]) for t in frames),
                plan_days=sum(d["state"] == "plan" for d in result["days"]),
                filled=fills, rejected=blocked, end_equity=value,
                cash_plus_units_error_yuan=largest_error, metrics=m)


def main():
    if not __debug__:
        raise SystemExit("Run this acceptance check without -O.")
    from fastapi.testclient import TestClient
    from quantradar2.runtime import Runtime
    from quantradar2.api import create_app
    from quantradar2.decision_market import load_snapshot
    from quantradar2.decision_book import simulate
    from quantradar2.routes.decision import INITIAL

    frames, source = load_snapshot(ROOT / "var")
    signature = hashlib.sha256(json.dumps(frames, sort_keys=True).encode()).digest()
    cases = [(0.70, 0, 0.30), (0.4, 0.4, 0.2), (0.7, 0, 0), (1, 0, 0), (0, 0, 0)]
    reports = []
    with tempfile.TemporaryDirectory(prefix="quant-decision-") as tmp:
        env = Runtime(Path(tmp), Path(tmp)/"no-service.env")
        with TestClient(create_app(env, worker=False)) as api:
            url = "/api/v2/decision"
            first = api.get(url)
            assert first.status_code == 200, first.text[:200]
            assert first.json()["mode"] == "historical_simulation"
            assert first.json()["initial_cash"] == 100000
            ids = []
            for profile in cases:
                budgets = dict(zip(["rotation", "trend", "bond"], profile))
                response = api.post(url, json={"budgets": budgets})
                assert response.status_code == 200, response.text[:200]
                payload = response.json()
                assert payload["budgets"] == budgets
                reports.append(reconcile(payload, frames))
                assert payload["source"]["hash"] == source["hash"]
                ids.append(payload["run_id"])
                assert api.get(url+"/runs/"+ids[-1]).json() == payload
                assert api.get(url).json() == payload
                for cut in (40, len(frames)//2, len(frames)-1):
                    prefix = simulate(frames[:cut], budgets, INITIAL)
                    assert payload["days"][:cut] == prefix["days"], cut
            assert api.post(url, json={"budgets": dict(rotation=1, trend=.5, bond=0)}).status_code == 422
            assert api.get(url).json()["run_id"] == ids[-1]
            assert len(api.get(url+"/runs").json()) == len(cases)
            assert api.get("/api/v2/runs").json() == []
        with TestClient(create_app(env, worker=False, decision_data=Path(tmp))) as offline:
            assert offline.get(url).status_code == 409
            assert offline.get(url+"/runs/"+ids[0]).status_code == 200
        with TestClient(create_app(env, worker=False)) as reopened:
            assert reopened.get(url).json()["run_id"] == ids[-1]
    assert hashlib.sha256(json.dumps(frames, sort_keys=True).encode()).digest() == signature
    print(json.dumps(dict(source=source, scenarios=reports), indent=2, ensure_ascii=False))


if __name__ == "__main__":
    main()
