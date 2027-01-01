"""Read-only API and descriptive statistics for the frozen White Horse study."""
from __future__ import annotations

from collections import Counter
from datetime import date
from functools import lru_cache
from hashlib import sha256
from pathlib import Path
from statistics import correlation, fmean
from tempfile import NamedTemporaryFile
from typing import Literal
import gzip
import json
import zlib

from fastapi import APIRouter, HTTPException
from fastapi.responses import JSONResponse

from .runtime import ROOT
from .validation_white_replay import HORIZONS, STATES, WhiteEvidenceError, json_bytes, replay_white, require, warning_workpaper


SAMPLE_RUN_ID = "a8989c9637df4641a0404c77b510668a"
CACHE = Path("validation/white-horse.json.gz")
SCHEMA = 1
COHORTS = ("top_five", "other_qualified", "full_pool")
CHANGES = ("up", "flat", "down", "entered_rank", "exited_rank", "unranked", "new_pool", "missing_facts", "no_prior")
METHOD = {
    "schedule": "首个交易日建立初始净值，第二个交易日首次选股，此后每月首个交易日选股。",
    "decision": "D 日 09:31 用日线开盘近似。指数温度窗口和财务、估值截至 D−1，成分、ST 和停牌标记使用 D 日快照。",
    "ranking": "基础池为沪深 300 主板成分，排除 ST 及停牌或日线缺失标记。实际排名仅覆盖财务齐全且通过当期阈值的股票，按评分降序、同分按证券代码升序。冷市 PB 取两位。",
    "return": "D 日未复权开盘至第 N 个后续交易日（D+N）未复权收盘。持有期间税前分红计现金，送转计股数，均从 D 之后开始计入。特殊权益事件单列，收益不含成本、涨跌停成交约束或现金再投资。",
    "coverage": "价格缺失、停牌或行情缺失标记、权益档案缺失、特殊权益事件与未到期单独计数。冻结日线无法区分停牌和部分缺失 K 线。区间内停牌或缺失时保留持有，终点缺有效日线时不顺延。",
    "cohorts": "前五和其余均来自合资格排序。全池含基础池内未合资格或财务缺项的股票。按月对有效个股等权，对具备结果的月份等权。前五减其余仅使用两组都有收益的同月差。",
    "ic": "Rank IC 是因子分值与未来收益的 Spearman 相关，用并列平均名次，至少三个有效且非恒定的配对。全池按当期公式试算；同样本的 ROA、ROA/PB 和当期公式对照均要求财务齐全及 PB 为正。ROA/PB 使用当期 PB 取整口径。",
    "migration": "只比较原始时间线相邻自然月的月调。名次以当期合资格集合为基准，升降方向可能受入围数和温度切换影响。离开基础池仅计数，财务缺项不判为升降。",
    "scope": "历史排序研究是无成本的个股假设表现。原模拟账户另有交易限制、保留第六名、费用、手数及现金分配。盘后预警是独立观察证据。重叠窗口和历史样本只用于描述。",
}


def average(values):
    values = [value for value in values if value is not None]
    return fmean(values) if values else None


def coverage(rows, horizon):
    outcomes = [row["returns"][horizon] for row in rows]
    counts = dict(Counter(outcome["status"] for outcome in outcomes))
    observed = counts.get("observed", 0)
    return dict(total=len(outcomes), observed=observed, statuses=counts,
                mean_return=average(outcome.get("return_pct") for outcome in outcomes if outcome["status"] == "observed"))


def rank_ic(pairs):
    if len(pairs) < 3:
        return {"n": len(pairs), "value": None}

    # Spearman with mean ranks for ties, independent of the code tie-breaker.
    def midranks(values):
        order = sorted(range(len(values)), key=values.__getitem__)
        result = [0.0] * len(values)
        i = 0
        while i < len(order):
            j = i + 1
            while j < len(order) and values[order[j]] == values[order[i]]:
                j += 1
            for idx in order[i:j]:
                result[idx] = (i + j + 1) / 2
            i = j
        return result

    scores, returns = zip(*pairs, strict=True)
    if len(set(scores)) < 2 or len(set(returns)) < 2:
        return {"n": len(pairs), "value": None}
    return {"n": len(pairs), "value": correlation(midranks(scores), midranks(returns))}


def factor_ics(rows, horizon):
    unique = [row for row in rows if row["returns"][horizon]["status"] == "observed"
              and row["factor_score"] is not None]
    paired = [row for row in unique if row["roa"] is not None and row["roa_pb"] is not None]
    outcomes = {
        label: rank_ic([(row[field], row["returns"][horizon]["return_pct"]) for row in sample])
        for label, field, sample in (
            ("strategy", "factor_score", unique), ("paired_strategy", "factor_score", paired),
            ("roa", "roa", paired), ("roa_pb", "roa_pb", paired),
        )
    }
    return outcomes


def describe_month(month, horizon):
    pool = [row for row in month["rows"] if "returns" in row]
    qualified = [row for row in pool if row["rank"] is not None]
    cohorts = {
        "top_five": coverage([row for row in qualified if row["rank"] <= 5], horizon),
        "other_qualified": coverage([row for row in qualified if row["rank"] > 5], horizon),
        "full_pool": coverage(pool, horizon),
    }
    top, rest = (cohorts[key]["mean_return"] for key in COHORTS[:2])
    return dict(
        date=month["date"], asof=month["asof"], temperature=month["temperature"], pool=month["pool"],
        complete=month["complete"], qualified=month["qualified"], target=month["targets"][horizon],
        audit_matched=month["audit"]["matched"], cohorts=cohorts,
        spread=top - rest if top is not None and rest is not None else None,
        ic={"full_pool": factor_ics(pool, horizon), "qualified": factor_ics(qualified, horizon)},
        changes={key: coverage([row for row in pool if row["change"] == key], horizon) for key in CHANGES},
        left_pool=len(month["migration"]["left_pool"]),
    )


def merge_coverage(values):
    statuses = Counter()
    for value in values:
        statuses.update(value["statuses"])
    return dict(statuses=dict(statuses), total=sum(value["total"] for value in values),
                observed=sum(value["observed"] for value in values),
                dates_with_returns=sum(value["mean_return"] is not None for value in values),
                mean_return=average(value["mean_return"] for value in values))


def aggregate(months, category):
    ic = {}
    for scope in ("full_pool", "qualified"):
        ic[scope] = {}
        for factor in ("strategy", "paired_strategy", "roa", "roa_pb"):
            samples = [month["ic"][scope][factor] for month in months]
            ic[scope][factor] = dict(
                n=sum(sample["n"] for sample in samples),
                dates_with_ic=sum(sample["value"] is not None for sample in samples),
                value=average(sample["value"] for sample in samples),
            )
    return dict(
        temperature=category, months=len(months), matured=sum(month["target"] is not None for month in months),
        pool=sum(month["pool"] for month in months), complete=sum(month["complete"] for month in months),
        qualified=sum(month["qualified"] for month in months),
        cohorts={key: merge_coverage([month["cohorts"][key] for month in months]) for key in COHORTS},
        changes={key: merge_coverage([month["changes"][key] for month in months]) for key in CHANGES},
        left_pool=sum(month["left_pool"] for month in months),
        spread=average(month["spread"] for month in months),
        spread_months=sum(month["spread"] is not None for month in months), ic=ic,
    )


def generator_sha():
    digest = sha256()
    for path in (Path(__file__), Path(__file__).with_name("validation_white_replay.py"),
                 ROOT / "examples/v2/white_horse_rotation.py"):
        digest.update(path.read_bytes().replace(b"\r\n", b"\n"))
    return digest.hexdigest()


def build_cache(source, runtime_root, workpapers=()):
    months, evidence = replay_white(source)
    warnings = [warning_workpaper(path, evidence["strategy_sha256"], source.parent) for path in workpapers]
    require(len({paper["trade_date"] for paper in warnings}) == len(warnings), "盘后预警底稿存在重复日期")
    evidence.update(
        methodology=METHOD, generator_sha256=generator_sha(),
        replay_adapter_sha256={
            name: sha256(Path(__file__).with_name(name).read_bytes().replace(b"\r\n", b"\n")).hexdigest()
            for name in ("dynamic_prepared.py", "qmt_history.py", "fundamental_query.py")
        },
        after_close_warnings=sorted(warnings, key=lambda item: item["trade_date"]),
        checks=[
            {"date": month["date"], "asof": month["asof"], "temperature": month["temperature"],
             "qualified": month["qualified"], "window": [month["start_window"], month["close_window_end"]],
             **month["audit"]}
            for month in months
        ],
    )
    payload = {"schema": SCHEMA, "evidence": evidence, "months": months}
    encoded = json_bytes(payload)
    checksum = sha256(encoded).hexdigest()
    envelope = gzip.compress(checksum.encode("ascii") + b"\n" + encoded, compresslevel=6, mtime=0)
    directory = runtime_root.resolve() / CACHE.parent
    require(directory.resolve() == directory, "研究缓存目录不应指向工作树之外")
    directory.mkdir(parents=True, exist_ok=True)
    destination = directory / CACHE.name
    pending = None
    try:
        with NamedTemporaryFile(dir=directory, prefix="white-horse-", suffix=".tmp", delete=False) as target:
            pending = Path(target.name)
            target.write(envelope)
        pending.replace(destination)
    finally:
        if pending is not None:
            pending.unlink(missing_ok=True)
    return destination, checksum, len(months), len(warnings)


@lru_cache(maxsize=2)
def parse_cache(compressed, expected_generator):
    checksum, encoded = gzip.decompress(compressed).split(b"\n", 1)
    require(sha256(encoded).hexdigest().encode("ascii") == checksum, "白马研究缓存校验失败")
    payload = json.loads(encoded)
    require(payload["schema"] == SCHEMA and payload["evidence"]["generator_sha256"] == expected_generator,
            "白马研究缓存版本已变更，需重新生成")
    return payload, checksum.decode("ascii")


def build_router(runtime, data_root, store, research):
    router = APIRouter(prefix="/api/v2/validation")
    path = runtime.root / CACHE
    headers = {"Cache-Control": "private, no-store", "X-Content-Type-Options": "nosniff"}
    generation = (
        f"python -B scripts/v2_validation_white.py --source-run <冻结运行目录/{SAMPLE_RUN_ID}> "
        "[--workpaper <已导出预警底稿.json>]"
    )

    def load(*, allow_missing=False):
        try:
            return parse_cache(path.read_bytes(), generator_sha())
        except FileNotFoundError as error:
            if allow_missing:
                return None
            raise HTTPException(404, "缺少已校验的白马历史因子缓存") from error
        except WhiteEvidenceError as error:
            raise HTTPException(409, str(error)) from error
        except (OSError, ValueError, KeyError, TypeError, EOFError, zlib.error) as error:
            raise HTTPException(409, "白马研究缓存无法读取，请重新生成") from error

    def respond(payload, filename=None):
        response_headers = headers | ({"Content-Disposition": f'attachment; filename="{filename}"'} if filename else {})
        return JSONResponse(payload, headers=response_headers)

    def select(payload, temperature, start, end):
        if start is not None and end is not None and start > end:
            raise HTTPException(422, "开始日期不能晚于结束日期")
        lower = start.isoformat() if start else ""
        upper = end.isoformat() if end else "9999-12-31"
        return [month for month in payload["months"] if lower <= month["date"] <= upper
                and (temperature == "all" or temperature == month["temperature"])]

    def summarize(months, horizon):
        stats = [describe_month(month, str(horizon)) for month in months]
        return {
            "horizon": horizon,
            "months": stats,
            "groups": [aggregate(stats, "all"), *(
                aggregate([month for month in stats if month["temperature"] == state], state) for state in STATES
            )],
        }

    @router.get("/white")
    def overview(
        horizon: int = 20, temperature: Literal["all", "cold", "warm", "hot"] = "all",
        start: date | None = None, end: date | None = None,
    ):
        if horizon not in HORIZONS:
            raise HTTPException(422, "请选择 5、20 或 60 个交易日")
        cached = load(allow_missing=True)
        if cached is None:
            return respond({"status": "missing", "message": "缺少已校验的白马历史因子缓存", "generation": generation})
        payload, checksum = cached
        evidence = payload["evidence"]
        return respond({
            "status": "ready", "result_sha256": checksum, "methodology": METHOD,
            "source": {key: evidence[key] for key in (
                "run_id", "snapshot_key", "run_start", "run_end", "price_cutoff", "files_verified", "limitations",
                "missing_input_counts",
            )},
            "range": [payload["months"][0]["date"], payload["months"][-1]["date"]],
            "warning_count": len(evidence["after_close_warnings"]),
            "warnings": evidence["after_close_warnings"],
            **summarize(select(payload, temperature, start, end), horizon),
        })

    @router.get("/white/months/{day}")
    def month_detail(day: date):
        payload, checksum = load()
        month = next((row for row in payload["months"] if row["date"] == day.isoformat()), None)
        if month is None:
            raise HTTPException(404, "该日没有经过核验的月调截面")
        return respond({"result_sha256": checksum, **month})

    @router.get("/white/evidence")
    def evidence():
        payload, checksum = load()
        return respond({"result_sha256": checksum, **payload["evidence"]}, "white-horse-evidence.json")

    @router.get("/white/results")
    def results(
        horizon: int = 20, temperature: Literal["all", "cold", "warm", "hot"] = "all",
        start: date | None = None, end: date | None = None,
    ):
        if horizon not in HORIZONS:
            raise HTTPException(422, "请选择 5、20 或 60 个交易日")
        payload, checksum = load()
        selected = select(payload, temperature, start, end)
        return respond({
            "schema": SCHEMA, "result_sha256": checksum, "run_id": payload["evidence"]["run_id"],
            "temperature": temperature, "start": start.isoformat() if start else None,
            "end": end.isoformat() if end else None, "methodology": METHOD,
            **summarize(selected, horizon), "cross_sections": selected,
        }, "white-horse-results.json")

    return router
