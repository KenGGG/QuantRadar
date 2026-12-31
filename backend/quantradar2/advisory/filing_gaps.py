"""Explain verified financial coverage gaps. No data here enters the ranking."""
from datetime import date
from hashlib import sha256
import json
from math import isfinite

from .. import qmt_files
from . import workpaper


def rebalance_missing(provider, run, audit):
    """Use the actual archived monthly query, not today's pool or today's ST flags."""
    from .engine import verified_files

    if audit["complete"] == audit["pool"] or not audit.get("asof"):
        return []
    try:
        name = "financial_queries.json"
        queries = json.loads(verified_files(run, [name])[name])
        records = [q for q in queries if q["asof"] == audit["asof"]]
        if len(records) != 1:
            return []
        row = records[0]
        codes = set(row["codes"])
        expected = audit["pool"] - audit["complete"]
        if (row["rows"] != len(codes) or len(codes) != audit["pool"] or row["missing_rows"] != expected
                or {field.split(".")[-1] for field in provider.dataset["features"]} != set(workpaper.FIELDS)):
            return []
        day = provider.dataset["financial_calendar"].index(audit["asof"])
        missing = [s for s in sorted(codes)
                   if not all(isfinite(v) for v in provider.financial[provider.symbol_index[s], day])]
        return missing if len(missing) == expected else []
    except (KeyError, ValueError, AttributeError, IndexError, TypeError, OSError):
        # Older runs have no per-query audit. The recorded coverage still blocks delivery.
        return []


def _income_dates(data, symbol, cutoff):
    """Only explain a missing period if the local income file matches this run."""
    from ..data_health import qmt_roots
    from ..dynamic_prepared import qmt
    from ..qmt_quarterly import records, previous_quarter

    code, exchange = qmt(symbol).split(".")
    path = qmt_roots()[0] / "Finance" / exchange / "86400" / f"{code}_7002.DAT"
    digest = data.get("source_hashes", {}).get(str(path))
    if not digest or sha256(path.read_bytes()).hexdigest() != digest:
        return ""
    rows = records(7002, path, qmt_files.read_file(path, "finance"), "1990-01-01")
    if sha256(path.read_bytes()).hexdigest() != digest:
        return ""
    period = date.fromisoformat(str(workpaper.minimum_period(cutoff))).isoformat()
    year_ago = str(int(period[:4]) - 1) + period[4:]
    for target in (period, year_ago):
        required = [target] if target.endswith("-03-31") else [target, previous_quarter(target)]
        for key in required:
            known = [stamp for stamp, _, d, _ in rows if d == key]
            if not known:
                return f"本地利润表缺 {key}" + ("，无法核算上年同期利润" if target == year_ago else "")
            if min(known) > cutoff:
                return f"{key} 利润表在本地标记为 {min(known)} 可用，晚于取数日 {cutoff}"
    return ""


def details(data, symbols, cutoff):
    """Summarize only a bounded set of exceptions; never include a candidate ranking."""
    result = []
    for symbol in symbols[:3]:
        try:
            note = _income_dates(data, symbol, cutoff)
        except (KeyError, ValueError, TypeError, OSError, IndexError, OverflowError):
            note = ""
        result.append(f"{symbol[:6]} · {note or '财报或估值未通过核验'}")
    if len(symbols) > 3:
        result.append(f"另有 {len(symbols) - 3} 只待核验，详见工作台")
    return result
