"""Read the predeclared ETF study, independently of the currently installed run database."""

import hashlib
import json

from fastapi import APIRouter

from .core.errors import DomainValidationError
from .runtime import ROOT


# These two tracked JSON files have CRLF in a Windows checkout. No other normalization.
EVIDENCE = {
    "manifest": "a9902aabe7c0925a6309f8bf60268f303e2c659bbee1dc1dc3f8386be30af976",
    "results": "c5ead56e38c0809326a2808e866f6aa9712779c98c3e3afad6e8b43194fecf0c",
}
# Verified against each of the 25 completion-pinned effective_config.json files.
# FixedSlippage is a price argument in CNY per share, never a percentage.
ARCHIVED_COSTS = {
    1: dict(commission_rate=0.0003, minimum_cny=5, fixed_slippage_cny_per_share=0.001),
    2: dict(commission_rate=0.0006, minimum_cny=10, fixed_slippage_cny_per_share=0.002),
    3: dict(commission_rate=0.0009, minimum_cny=15, fixed_slippage_cny_per_share=0.003),
}


def _load(directory, name):
    try:
        data = (directory / (name + ".json")).read_bytes().replace(b"\r\n", b"\n")
    except OSError as exc:
        raise DomainValidationError("三因子研究档案不完整，请恢复对应版本的验收文件。") from exc
    if hashlib.sha256(data).hexdigest() != EVIDENCE[name]:
        raise DomainValidationError("三因子档案校验失败，已暂停比较。")
    return json.loads(data)


def study(directory):
    manifest = _load(directory, "manifest")
    report = _load(directory, "results")
    rows = []
    for design, outcome in zip(manifest["cases"], report["results"], strict=True):
        if (any(outcome.get(k) != v for k, v in design.items())
                or outcome["status"] != "SUCCEEDED" or not outcome["coverage_matches_prepared_calendar"]):
            raise DomainValidationError("实验设计、运行版本或交易日覆盖不一致。")
        key = design["key"]
        if key.startswith("followup_"):
            group = "review"
        elif key == "original_start_2022":
            group = "start"
        elif design["kind"] == "original" and design["extras"]:
            group = "sensitivity"
        else:
            group = design["kind"]
        stats = outcome["statistics"]
        rows.append(dict(
            key=key, group=group, parameters=design["submitted_extras"],
            revision=design["revision_id"], source_sha256=design["source_sha256"], run_id=design["run_id"],
            start=outcome["first_date"][:10], end=outcome["last_date"][:10],
            warmup_bars=design["bars"], earliest=design["submitted_extras"].get("earliest"),
            costs=ARCHIVED_COSTS[design.get("multiplier", 1)].copy(),
            first_trade=outcome["first_trade"][:10], days=outcome["days"], trades=outcome["trades"],
            annual_pct=stats["策略年化收益"], return_pct=stats["策略收益"],
            drawdown_pct=stats["最大回撤"], sharpe=stats["夏普比率"], fees=outcome["fees"],
            yearly_pct={year: result["return_pct"] for year, result in outcome["years"].items()},
        ))
    base = {r["key"]: r for r in rows}
    for row in rows:
        anchor = base["followup_original" if row["group"] == "review" else "original_full"]
        paired = all(row[k] == anchor[k] for k in ("start", "end", "days"))
        row["annual_delta_pp"] = row["annual_pct"] - anchor["annual_pct"] if paired else None
        row["anchor"] = anchor["key"] if paired else None
    return dict(rows=rows, convention=report["convention"], retrospective=report["followup_is_retrospective"],
                evidence_sha256_lf=EVIDENCE)


router = APIRouter(prefix="/api/v2/validation")


@router.get("/etf")
def etf_comparison():
    return study(ROOT / "docs/acceptance/quantradar2-etf-evidence")
