"""JSON API for the unified after-close advisory and execution ledger."""

import re
from datetime import datetime
from decimal import Decimal, ROUND_HALF_UP
from typing import Annotated, Literal

from fastapi import APIRouter, HTTPException, Query
from fastapi.responses import JSONResponse, Response
from pydantic import BaseModel, ConfigDict, Field, field_validator

from ..advisory import PORTFOLIO_ID, Conflict
from ..advisory import calendar_rules as calendar, feishu, tracking
from ..advisory.engine import AdvisoryEngine, performance
from ..advisory.store import AdvisoryStore
from ..advisory.trends import monthly_trends
from ..advisory.workpaper_export import csv_bytes, workbook_bytes

Money = Annotated[float, Field(ge=0, allow_inf_nan=False, le=1e15)]
Positive = Annotated[float, Field(gt=0, allow_inf_nan=False, le=1e10)]
Shares = Annotated[int, Field(gt=0, le=10**10, strict=True)]
Side = Literal["BUY", "SELL", "CASH_IN", "CASH_OUT", "DIVIDEND"]
Status = Literal["FILLED", "PARTIAL", "SKIPPED"]
Symbol = Annotated[str, Field(pattern=r"^[0-9]{6}\.(SH|SZ|BJ)$")]


class Input(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


class PortfolioCreate(Input):
    strategy_id: Annotated[str, Field(min_length=1, max_length=64)]
    revision_id: Annotated[str, Field(min_length=1, max_length=64)]
    name: Annotated[str, Field(min_length=1, max_length=120)] | None = None
    initial_cash: Money = 1_000_000.0


class PortfolioPatch(Input):
    portfolio_id: str = PORTFOLIO_ID
    name: Annotated[str, Field(min_length=1, max_length=120)] | None = None
    initial_cash: Money | None = None
    auto_push_enabled: bool | None = None
    push_time: str | None = None

    @field_validator("push_time")
    @classmethod
    def valid_time(cls, value):
        if value is not None and (not re.fullmatch(r"(?:[01][0-9]|2[0-3]):[0-5][0-9]", value)
                                  or not "15:00" <= value <= "23:30"):
            raise ValueError("推送时间须在 15:00 至 23:30 之间")
        return value


class RunInput(Input):
    portfolio_id: str = PORTFOLIO_ID
    send_feishu: bool = False
    refresh_data: bool = False


class ExecutionEdit(Input):
    portfolio_id: str | None = None
    executed_at: datetime | None = None
    side: Side | None = None
    symbol: Symbol | None = None
    name: Annotated[str, Field(max_length=120)] | None = None
    price: Positive | None = None
    shares: Shares | None = None
    amount: Positive | None = None
    fee: Money | None = None
    execution_status: Status | None = None
    note: Annotated[str, Field(max_length=4000)] | None = None
    signal_id: str | None = None

    @field_validator("executed_at", mode="before")
    @classmethod
    def valid_execution_time(cls, value):
        if value is None:
            return value
        if not isinstance(value, str) or not re.match(r"^\d{4}-\d{2}-\d{2}[T ]\d{2}:\d{2}", value):
            raise ValueError("请填写成交日期和时间")
        return value


class ExecutionCreate(ExecutionEdit):
    portfolio_id: str = PORTFOLIO_ID
    executed_at: datetime
    side: Side


def estimate_fee(row):
    if row["execution_status"] == "SKIPPED" or row["side"] not in {"BUY", "SELL"}:
        return 0.0
    turnover = Decimal(str(row["price"])) * row["shares"]
    commission = max(Decimal("5"), turnover * Decimal("0.0003"))
    stamp = Decimal("0")
    fund = re.fullmatch(r"(?:5\d{5}\.SH|1[568]\d{4}\.SZ)", row.get("symbol") or "")
    if row["side"] == "SELL" and not fund:
        stamp = turnover * Decimal("0.0005" if row["executed_at"][:10] >= "2023-08-28" else "0.001")
    return float((commission + stamp).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP))


def normalize_execution(changes, before):
    defaults = dict(symbol=None, name="", price=None, shares=None, amount=None, fee=None,
                    execution_status="FILLED", note="", signal_id=None)
    row = defaults | (before or {}) | changes
    if row["executed_at"] is None or row["side"] is None or row["execution_status"] is None:
        raise ValueError("成交时间、方向与状态不能为空")
    stamp = calendar.local_time(row["executed_at"]) if isinstance(row["executed_at"], datetime) else (
        calendar.local_time(datetime.fromisoformat(row["executed_at"])))
    if stamp.year < 1990 or stamp > calendar.local_time():
        raise ValueError("补录时间须为已发生的日期与时间")
    row["executed_at"] = stamp.isoformat()
    row["signal_id"] = row["signal_id"] or None
    row["name"] = row["name"] or ""
    row["note"] = row["note"] or ""
    if row["side"] in {"BUY", "SELL"}:
        if not row["symbol"] or (row["execution_status"] != "SKIPPED" and
                                 (not row["price"] or not row["shares"])):
            raise ValueError("买卖记录须填写证券代码、正数成交价及股数")
        row["amount"] = None
    else:
        if not row["amount"]:
            raise ValueError("资金或分红记录须填写正数金额")
        row.update(price=None, shares=None)
        if row["side"] != "DIVIDEND":
            row.update(symbol=None, name="")
    if row["fee"] is None:
        row["fee"] = estimate_fee(row)
    return row


def build_router(store, runtime, scheduler=None):
    if scheduler is not None:
        engine = scheduler.engine
        advisory = scheduler.store
    elif isinstance(store, AdvisoryStore):
        advisory = store
        engine = AdvisoryEngine(advisory, runtime)
    else:
        advisory = AdvisoryStore(runtime.root / "advisory.sqlite3")
        engine = AdvisoryEngine(advisory, runtime, store)
    router = APIRouter(prefix="/api/v2/advisory", tags=["advisory"])

    def checked(call, *args, **kwargs):
        try:
            return call(*args, **kwargs)
        except KeyError:
            raise HTTPException(404, "未找到组合、建议或执行记录") from None
        except Conflict as error:
            raise HTTPException(409, str(error)) from None
        except ValueError as error:
            raise HTTPException(422, str(error)) from None

    def compare(row):
        reference = None
        if row["signal_id"] and row["side"] in {"BUY", "SELL"}:
            items = advisory.signal(row["signal_id"])["items"]
            matching = [item for item in items if item["symbol"] == row["symbol"] and item.get("reference_price")]
            if matching:
                reference = matching[0]["reference_price"]
        delta = (row["price"] - reference) if reference and row["price"] is not None else None
        return row | dict(reference_price=reference, price_difference=delta,
                          price_difference_pct=100 * delta / reference if delta is not None else None)

    @router.get("/portfolios")
    def portfolios():
        return advisory.summaries()

    @router.get("/strategy-options")
    def strategy_options():
        research = checked(engine.research)
        return [{key: row[key] for key in ("id", "name", "revision", "revision_id", "run_count")}
                for row in research.strategies()]

    @router.post("/portfolios", status_code=201)
    def add_portfolio(body: PortfolioCreate):
        return checked(tracking.connect_strategy, advisory, checked(engine.research), **body.model_dump())

    @router.get("/portfolios/{portfolio_id}/history")
    def portfolio_history(portfolio_id: str):
        portfolio = checked(advisory.portfolio, portfolio_id)
        try:
            runs = tracking.watch_runs(engine.research(), portfolio)
        except (ValueError, KeyError):
            runs = []
        return dict(changes=advisory.portfolio_history(portfolio_id), runs=runs)

    @router.get("/overview")
    def overview(portfolio_id: str = PORTFOLIO_ID):
        portfolio = checked(advisory.portfolio, portfolio_id)
        latest = advisory.signals(portfolio_id, 1)
        schedule = scheduler.status(portfolio_id) if scheduler else dict(
            running=False, auto_push_enabled=portfolio["auto_push_enabled"],
            push_time=portfolio["push_time"], last_checked_at=None, last_result=None)
        return dict(portfolio=portfolio, portfolios=advisory.portfolios(), market_status=calendar.market_status(),
                    feishu=feishu.binding_status(), scheduler=schedule, latest_signal=latest[0] if latest else None,
                    performance=performance(portfolio, advisory.executions(portfolio_id)))

    @router.patch("/portfolio")
    def patch_portfolio(body: PortfolioPatch, portfolio_id: str | None = None):
        if portfolio_id and "portfolio_id" in body.model_fields_set and body.portfolio_id != portfolio_id:
            raise HTTPException(409, "跟踪组合不一致")
        return checked(advisory.update_portfolio, portfolio_id or body.portfolio_id,
                       body.model_dump(exclude={"portfolio_id"}, exclude_none=True))

    @router.get("/signals")
    def signals(portfolio_id: str = PORTFOLIO_ID, limit: int = Query(50, ge=1, le=1000)):
        checked(advisory.portfolio, portfolio_id)
        return advisory.signals(portfolio_id, limit)

    @router.post("/signals/run")
    def run_signal(body: RunInput):
        return checked(engine.run, body.portfolio_id, send_feishu=body.send_feishu, refresh_data=body.refresh_data)

    @router.get("/signals/{signal_id}/workpaper")
    def read_workpaper(signal_id: str, portfolio_id: str = PORTFOLIO_ID,
                       download: Literal["csv", "json", "xlsx"] | None = None):
        paper = checked(advisory.workpaper, signal_id, portfolio_id)
        headers = {"Cache-Control": "private, no-store", "X-Content-Type-Options": "nosniff"}
        if download:
            date = datetime.strptime(paper["trade_date"], "%Y-%m-%d").strftime("%Y%m%d")
            name = f"white-horse-{date}-{paper['digest'][:10]}.{download}"
            headers["Content-Disposition"] = f'attachment; filename="{name}"'
        if download == "csv":
            return Response(csv_bytes(paper), headers=headers, media_type="text/csv")
        if download == "xlsx":
            return Response(checked(workbook_bytes, runtime, paper), headers=headers,
                            media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")
        return JSONResponse(paper, headers=headers)

    @router.get("/signals/{signal_id}/trends")
    def read_trends(signal_id: str, portfolio_id: str = PORTFOLIO_ID):
        paper = checked(advisory.workpaper, signal_id, portfolio_id)
        data = checked(monthly_trends, runtime, signal_id, paper)
        return JSONResponse(data, headers={"Cache-Control": "private, no-store", "X-Content-Type-Options": "nosniff"})

    @router.get("/signals/{signal_id}/card")
    def card_preview(signal_id: str, portfolio_id: str = PORTFOLIO_ID):
        body = checked(advisory.preview_body, signal_id, portfolio_id)
        return checked(feishu.validate_card, body, checked(advisory.signal, signal_id)).preview

    @router.post("/signals/{signal_id}/push")
    def push_signal(signal_id: str, portfolio_id: str = PORTFOLIO_ID):
        return checked(engine.push, signal_id, portfolio_id=portfolio_id)

    @router.get("/executions")
    def executions(portfolio_id: str = PORTFOLIO_ID):
        checked(advisory.portfolio, portfolio_id)
        return [compare(row) for row in advisory.executions(portfolio_id)]

    def write_execution(body=None, execution_id=None, portfolio_id=PORTFOLIO_ID):
        normalize = None
        if body is not None:
            changes = body.model_dump(exclude={"portfolio_id"}, exclude_unset=True)

            def normalize(before):
                return normalize_execution(changes, before)

        execution, portfolio_id, rows = checked(advisory.write_execution,
            portfolio_id=getattr(body, "portfolio_id", None) or portfolio_id, execution_id=execution_id, normalize=normalize)
        result = performance(advisory.portfolio(portfolio_id), rows)
        if execution is None:
            return dict(deleted=True, performance=result)
        return dict(execution=compare(execution), performance=result)

    @router.post("/executions")
    def create_execution(body: ExecutionCreate):
        return write_execution(body)

    @router.put("/executions/{execution_id}")
    def update_execution(execution_id: str, body: ExecutionEdit):
        return write_execution(body, execution_id)

    @router.delete("/executions/{execution_id}")
    def delete_execution(execution_id: str, portfolio_id: str = PORTFOLIO_ID):
        return write_execution(execution_id=execution_id, portfolio_id=portfolio_id)

    @router.get("/executions/{execution_id}/history")
    def history(execution_id: str, portfolio_id: str = PORTFOLIO_ID):
        return checked(advisory.history, execution_id, portfolio_id)

    return router
