"""Fixed, read-only ETF evidence shipped or archived alongside the project."""
import csv
import hashlib
import io
import json
import math
import re
from statistics import fmean

STAGES = {2: "etf-entry-phase2", 3: "etf-exit-phase3-close"}
# These closed studies have fixed inputs. The optional stage 2 CSV is held
# locally. A missing or changed CSV cannot override the signed-off report.
ARCHIVE_SHA256_LF = {
    (2, 'REPORT.md'): '6bfd0ca0b299e094cb2592df71d22ad20c65a17b019546c5461ea74e1af696ea',
    (2, 'CONTRACT.json'): '5e63ff84bc059bdb1a01aaa3416c8a7bef64de3905e089de5240bacf0fe89a2c',
    (2, 'CANDIDATE_FREEZE.json'): 'dc48f6aabc1acd12f23d480a83d93ec91e307b96c3e88f0719053d1a990e52dc',
    (2, 'SEQUENTIAL_TRACE.json'): '3a4f75d7c37ecb833e77eee165283d8debc18a33a580c85eba22f868e21a057f',
    (2, 'CROSS_FUND.json'): 'de627f6524dc1e7770df7d655b5a23020707ec9207cb1e8409771e1c94d986de',
    (2, 'ROLLING_DEVELOPMENT.json'): 'f5704b95475ebc14601e7ed707569c6afbdca231bc237187b88738e0a7f39af5',
    (2, 'ACCEPTANCE.json'): '50c6870d3f8804d7dab3534be054f202ce1b05980f68caeced39b1ff9b33e46c',
    (2, 'VALIDATION.csv'): '0bb0170755ede79e8ec7999f867ea38d658446a4efcdc8b2ca3809e75dee71be',
    (3, 'REPORT.md'): '9731b73772c082ff5386845cf2e5a5c5335f7ac25f770af265abc7cebaa78724',
    (3, 'CONTRACT.json'): '71ced38641f124f60ba35a892c98fd27bd0ae82998c937a4db54d267d280cab8',
    (3, 'CANDIDATE_FREEZE.json'): '98edccac7be6076909e8eb7f1c6f8def575cfb83bd5ccb8e4058dc145839a531',
    (3, 'CROSS_FUND.json'): '7e083a34bcf57c186e31611ef33549489796c1ca83f1a28a834e23cf2fe321ff',
    (3, 'ROLLING_DEVELOPMENT.json'): 'cfac8f64f790919ed67f3b649601b2fafaf34d22aeb7c91045cf16b68ca7ec67',
    (3, 'ACCEPTANCE.json'): 'f81f22be77ff023f1a303812262ae2d104fa13a4ae2207156c886e2915e07fa6',
    (3, 'VALIDATION.csv'): '4e1e6212a4a9d008b59865cc4982a589fc4347e3d760a62e4a2b45a5853e7206',
}
FILES = (
    "REPORT.md", "CONTRACT.json", "CANDIDATE_FREEZE.json", "SEQUENTIAL_TRACE.json",
    "CROSS_FUND.json", "ROLLING_DEVELOPMENT.json", "ACCEPTANCE.json", "VALIDATION.csv",
)
SLICES = (
    ("development", 1), ("historical_review", 1), ("historical_review", 2), ("full", 1),
)


def _variants(stage, freeze):
    if stage == 2:
        return {
            role: hashlib.sha256(json.dumps(freeze[role], sort_keys=True).encode()).hexdigest()[:12]
            for role in ("baseline", "return_candidate", "risk_candidate")
        }
    return {"baseline": freeze["baseline"], "return_candidate": freeze["return_candidate"]["label"]}


def _reported_percentages(stage, report, variants, freeze):
    results = {}
    # Each stage's signed-off report contains a single four-column percentage table.
    for line in report.splitlines():
        cols = [column.strip() for column in line.strip().strip("|").split("|")]
        if len(cols) != 5 or not all(re.fullmatch(r"-?\d+(?:\.\d+)?%", cell) for cell in cols[1:]):
            continue
        if cols[0].startswith("原"):
            role = "baseline"
        elif stage == 3:
            role = "return_candidate"
        else:
            role = next((name for name in ("return_candidate", "risk_candidate")
                         if cols[0].endswith(f'{freeze[name]["cooldown"]}根')), None)
        if role is None:
            continue
        cells = cols[1:] if stage == 2 else [cols[1], cols[2], cols[4], cols[3]]
        for pair, val in zip(SLICES, cells, strict=True):
            results[(variants[role], *pair)] = float(val[:-1]) / 100
    return results


def _account_summary(stage, validation):
    groups = {}
    reader = csv.DictReader(io.StringIO(validation, newline=""), strict=True)
    for record in reader:
        identity = record["config_key" if stage == 2 else "label"]
        key = (identity, record["period"], int(record["cost_multiplier"]))
        by_symbol = groups.setdefault(key, {})
        symbol = record["symbol"]
        fees, annual = float(record["fees"]), float(record["annual_return"])
        if symbol in by_symbol or not math.isfinite(annual) or not math.isfinite(fees) or fees < 0:
            raise ValueError("invalid history account")
        by_symbol[symbol] = (annual, fees)
    return groups


def history(root):
    stages = []
    for stage, folder in STAGES.items():
        sources, content, missing = [], {}, []
        for name in FILES:
            if stage == 3 and name == "SEQUENTIAL_TRACE.json":
                continue
            relative = f"docs/research/{folder}/{name}"
            try:
                path = root / relative
                if path.resolve(strict=True) != root.resolve() / relative:
                    raise OSError("out of directory")
                raw = path.read_bytes()
                if hashlib.sha256(raw.replace(b"\r\n", b"\n")).hexdigest() != ARCHIVE_SHA256_LF[stage, name]:
                    missing.append(f"{relative}（摘要不符）")
                    continue
                text = raw.decode("utf-8-sig")
                content[name] = json.loads(text) if name.endswith(".json") else text
            except (OSError, RuntimeError, ValueError):
                missing.append(relative)
                continue
            sources.append({"path": relative, "sha256": hashlib.sha256(raw).hexdigest(), "bytes": len(raw)})
        freeze = content.get("CANDIDATE_FREEZE.json")
        cross = content.get("CROSS_FUND.json") or []
        metrics = []
        validation = content.get("VALIDATION.csv")
        groups = {}
        if validation:
            try:
                groups = _account_summary(stage, validation)
            except (KeyError, TypeError, ValueError, csv.Error):
                missing.append(f"docs/research/{folder}/VALIDATION.csv（格式无效）")
        if freeze:
            variants = _variants(stage, freeze)
            reported = _reported_percentages(stage, content.get("REPORT.md", ""), variants, freeze)
            for role, variant in variants.items():
                for period, multiplier in SLICES:
                    key = (variant, period, multiplier)
                    row = next((item for item in cross if item["period"] == period and
                                item.get("config_key" if stage == 2 else "label") == variant), {})
                    differences = row.get("per_fund_return_difference", row.get("annual_return_difference", {}))
                    accounts = groups.get(key, {})
                    # Reconcile the account universe with its period cross-fund evidence.
                    matched = bool(differences) and set(accounts) == set(differences)
                    metrics.append({
                        "role": role, "variant": variant, "period": period, "cost_multiplier": multiplier,
                        "annual_return": fmean(v[0] for v in accounts.values()) if matched else reported.get(key),
                        "fees_total": math.fsum(v[1] for v in accounts.values()) if matched else None,
                        "source": "VALIDATION.csv" if matched else "REPORT.md" if key in reported else None,
                        "fund_count": len(differences) or None,
                        "return_wins": sum(value > 0 for value in differences.values()) if differences and multiplier == 1 else None,
                        "drawdown_wins": row.get("funds_drawdown_improved", row.get("drawdown_improved_funds")) if multiplier == 1 else None,
                        "worst_fund_drawdown": row.get("worst_fund_drawdown") if multiplier == 1 else None,
                    })
        stages.append({
            "stage": stage, "classification": "historical_review", "sources": sources, "missing": missing,
            "metrics": metrics, "freeze": freeze, "cross_fund": cross, "trace": content.get("SEQUENTIAL_TRACE.json"),
            "rolling": content.get("ROLLING_DEVELOPMENT.json"), "contract": content.get("CONTRACT.json"),
            "acceptance": content.get("ACCEPTANCE.json"), "report": content.get("REPORT.md"),
        })
    return {"schema_version": 1, "stages": stages}
