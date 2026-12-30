from ..core.errors import DomainValidationError
from fastapi import APIRouter, HTTPException, Query
from datetime import date
from ..api_models import DataCheckInput, RunInput
import json


def build_router(store, runtime):
    router = APIRouter(prefix="/api/v2")
    @router.get('/data/overview')
    def data_overview():
        from ..data_overview import overview
        return overview(runtime)
    @router.get("/data/capabilities")
    def capabilities():return {"source":"big_qmt","trading":False,"periods":["day","minute"],
        "historical_limits":"estimated; board/ST rules in daily approximation",
        "historical_constituents":"frozen QMT historical-index transitions",
        "stock_scope":"Shanghai/Shenzhen A shares only; Beijing Exchange excluded before universe ranking",
        "financial_point_in_time":"report-publication aligned; QMT stored report vintage, no revision-vintage guarantee",
        "dynamic_execution_models":["daily_open_approximation"],
        "financial_query":{"methods":["query","filter","order_by","limit"],
            "tables":["valuation","indicator","income","balance","cash_flow"]},"tick":"unqualified"}
    @router.get('/data/check')
    def last_data_check():
        path=runtime.root/'data-health'/'latest.json'
        return json.loads(path.read_text(encoding='utf-8')) if path.exists() else {'status':'unchecked'}
    @router.post('/data/check')
    def check_data(body:DataCheckInput):
        from ..data_health import check
        return check(runtime,body.securities,str(body.start_date) if body.start_date else None,
                     str(body.end_date) if body.end_date else None,body.scope)
    @router.post('/data/research-check')
    def check_research_request(body:RunInput):
        from ..research_check import assess
        return assess(store.revision(body.revision_id)['source'],body.model_dump(mode='json'))
    @router.get('/data/offline-preview')
    def offline_preview(security:str=Query(pattern=r'^[0-9]{6}\.(XSHG|XSHE)$'),start:date=Query(),end:date=Query(),frequency:str=Query(default='daily',pattern=r'^(daily|minute)$')):
        from ..qmt_files import read_file,provenance
        from ..data_health import qmt_roots,normalize
        if end<start or (end-start).days>(366 if frequency=='daily' else 0):raise DomainValidationError('Offline preview is limited to one daily year or one minute day')
        code,market=normalize(security).split('.')
        paths=[root/market/('86400' if frequency=='daily' else '60')/(code+'.DAT') for root in qmt_roots()]
        matches=[(p,read_file(p,'daily' if frequency=='daily' else 'minute')) for p in paths if p.is_file()]
        if not matches:raise DomainValidationError('No local daily file for '+security)
        path,rows=max(matches,key=lambda pair:pair[1][-1]['date'] if pair[1] else '')
        rows=[r for r in rows if str(start)<=r['date']<=str(end)]
        return {'security':security,'parser':provenance(),'file':str(path),'count':len(rows),'records':rows,
                'adjustment':'none','suspension':'unverified','usage':'raw preview only; existing backtest pricing unchanged'}
    @router.get("/data/health")
    def data_health():
        from ..data_service import connect
        try:
            p = connect(runtime)
        except ValueError as error:
            raise HTTPException(503, str(error)) from error
        try:
            result=p._connection.request("admin.health",{},timeout=10)
            return result.get("value",result)
        except Exception:raise HTTPException(503,"Data service unavailable; inspect local service log")
        finally:p._connection.close()
    @router.get("/data/quote-health")
    def quote_health():
        from datetime import timedelta
        from math import isfinite
        from ..acquisition import verified_connection
        from ..calendar_archive import closed_through
        provider = None
        try:
            end = date.fromisoformat(closed_through())
            provider = verified_connection(runtime)
            sessions = provider.get_trade_days(str(end - timedelta(days=21)), str(end))
            if not len(sessions):
                raise ValueError("empty trading calendar")
            day = sessions[-1].date()
            frame = provider.get_price("510300.XSHG", start_date=str(day), end_date=str(day),
                                       frequency="daily", fq="none", fields=["close", "volume"])
            if len(frame) != 1 or frame.index[0].date() != day:
                raise ValueError("missing daily bar")
            close, volume = (float(frame.iloc[0][key]) for key in ("close", "volume"))
            if not all(isfinite(value) and value > 0 for value in (close, volume)):
                raise ValueError("invalid daily bar")
            return {"security": "510300.XSHG", "date": day, "close": close}
        except Exception as error:
            raise HTTPException(503, "Latest closed-session quote unavailable") from error
        finally:
            if provider is not None:
                provider._connection.close()
    @router.get("/data/preview")
    def preview(security:str=Query(pattern=r"^[0-9]{6}\.(XSHG|XSHE)$"),start:date=Query(),end:date=Query(),frequency:str=Query(default="daily",pattern=r"^(daily|minute)$")):
        if end<start or (end-start).days>=(31 if frequency=="daily" else 1):raise HTTPException(400,"Preview range is limited to 31 daily days or one minute day")
        from ..data_service import connect
        try:
            provider = connect(runtime)
        except ValueError as error:
            raise HTTPException(503, str(error)) from error
        try:
            frame=provider.get_price(security,start_date=str(start),end_date=str(end)+(" 15:00:00" if frequency=="minute" else ""),frequency=frequency,fields=["open","high","low","close","volume","money"],fq="none")
            data=json.loads(frame.reset_index().to_json(orient="records",date_format="iso"))
            return {"source":"big_qmt","count":len(frame),"columns":list(frame.columns),"records":data[:250]}
        except Exception as error:raise HTTPException(502,str(error))
        finally:provider._connection.close()
    return router
