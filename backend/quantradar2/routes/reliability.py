from datetime import date
import json
from ..core.errors import DomainValidationError
import uuid
import zipfile

from fastapi import APIRouter, HTTPException
from fastapi.responses import FileResponse
from filelock import Timeout
from pydantic import BaseModel, Field
from starlette.background import BackgroundTask

from .. import acquisition, calendar_archive, offline_validation, source_drift
from ..data_health import check
from ..prepared import requirements
from ..projects import PROTOCOL
from ..snapshot_bundle import export


class Scope(BaseModel):
    securities: list[str] = Field(min_length=1, max_length=100)
    start: date
    end: date
    reference: date
    warmup_bars: int = Field(default=84, ge=60, le=5000)
    benchmark: str | None = Field(default=None, pattern=r"^\d{6}\.(XSHG|XSHE)$")
    archive_run: str | None = Field(default=None, pattern="^[0-9a-f]{32}$")

    def checked(self):
        body = self.model_dump(mode="json")
        try:
            requirements("", {"securities":self.securities, "warmup_bars":self.warmup_bars})
        except ValueError as error:
            raise DomainValidationError(str(error)) from error
        if self.start > self.end or max(self.end,self.reference).isoformat() > calendar_archive.closed_through():
            raise DomainValidationError("请选择已收市的历史日期区间")
        return body


def router(runtime):
    api = APIRouter(prefix="/api/v2")
    base = runtime.root/"data-health"

    @api.get("/data/reliability")
    def overview():
        def read(name):
            path = base/name
            return json.loads(path.read_bytes()) if path.is_file() else None
        calendars = sorted((runtime.root/"calendars").glob("*.json"),key=lambda p:p.stat().st_mtime,reverse=True)
        latest = None
        if calendars:
            start,end,_ = calendars[0].stem.split("_")
            result = calendar_archive.lookup(runtime,start,end)
            if result:
                latest = dict(start=start,end=end,sessions=len(result[0]),**result[2])
        return dict(job=acquisition.state(runtime),calendar=latest,coverage=read("latest.json"),
                    validation=read("offline-validation/latest.json"), drift=read("source-drift.json"),
                    weekly_symbols=[s.replace(".SH",".XSHG").replace(".SZ",".XSHE") for s in PROTOCOL["symbols"]])

    @api.post("/data/reliability/acquire",status_code=202)
    def acquire(scope: Scope):
        try:
            return acquisition.submit(runtime,scope.checked())
        except Timeout:
            raise HTTPException(409,"另一个采集任务正在运行") from None
        except ValueError as error:
            raise HTTPException(400,str(error)) from error

    @api.post("/data/reliability/calendar")
    def calendar(scope: Scope):
        scope.checked()
        try:
            provider = acquisition.verified_connection(runtime)
            try:
                start,end=scope.start.isoformat(),scope.end.isoformat()
                sessions=provider.get_trade_days(start,end)
                identity=calendar_archive.archive(runtime,start,end,sessions)
                if not identity:
                    raise ValueError("该区间未取得可归档交易日")
                for security in scope.securities:
                    info = provider.get_security_info(security,date=end)
                    if isinstance(info,dict):
                        calendar_archive.archive_info(runtime,security,end,info)
                return dict(sha256=identity,sessions=len(sessions))
            finally:
                provider._connection.close()
        except Exception as error:
            raise HTTPException(503,"官方日历刷新失败："+type(error).__name__) from error

    @api.post("/data/reliability/coverage")
    def coverage(scope: Scope):
        scope.checked()
        return check(runtime,scope.securities,scope.start.isoformat(),scope.end.isoformat())

    @api.post("/data/reliability/validate")
    def validate(scope: Scope):
        scope.checked()
        return offline_validation.validate(runtime,scope.start.isoformat(),scope.end.isoformat(),
                                           scope.securities,scope.archive_run)

    @api.post("/data/reliability/drift")
    def drift():
        try:
            return source_drift.scan(runtime)
        except (OSError,ValueError) as error:
            raise HTTPException(409,"无法扫描周度项目快照："+str(error)) from error

    @api.post("/project-runs/{run}/bundle")
    def bundle(run: str):
        directory = runtime.root/"export-cache/weekly"
        path = directory/(uuid.uuid4().hex+".zip")
        try:
            fingerprint = export(runtime,run,path)
        except (OSError,ValueError,KeyError,zipfile.BadZipFile) as error:
            raise HTTPException(409,"无法导出该次运行："+str(error)) from error
        return FileResponse(path,filename="weekly-"+run+".zip",media_type="application/zip",
                            headers={"X-Content-SHA256":fingerprint},background=BackgroundTask(path.unlink,missing_ok=True))

    return api
