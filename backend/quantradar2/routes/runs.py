from fastapi import APIRouter, HTTPException, Query
from fastapi.responses import FileResponse, HTMLResponse
from pathlib import Path
from ..api_models import RunInput
import json


def build_router(store, runtime, manager, prepare_request):
    router = APIRouter(prefix="/api/v2")
    @router.get("/runs")
    def runs(limit:int=Query(default=100,ge=1,le=1000),strategy_id:str|None=None):
        if strategy_id:store.strategy(strategy_id)
        return store.runs(limit,strategy_id,summary=True)
    @router.post("/runs",status_code=202)
    def run_create(body:RunInput):
        return store.create_run(body.revision_id,prepare_request(body))
    @router.get("/runs/{run_id}")
    def run(run_id:str):return store.run(run_id)
    @router.post("/runs/{run_id}/stop")
    def stop(run_id:str):return manager.stop_run(run_id)
    @router.post("/runs/{run_id}/replay",status_code=202)
    def replay_run(run_id:str):
        source=store.run(run_id)
        if source["status"]!="SUCCEEDED" or source["request"].get("data_mode") not in {"record","prepared"}:raise HTTPException(400,"A successful recorded or prepared run is required")
        if not (source.get("effective") or {}).get("engine_policy",{}).get("strict_data"):
            raise HTTPException(400,"Experimental snapshot lacks the strict engine policy; record a new run")
        request=dict(source["request"],data_mode="replay",frozen_source_run_id=run_id)
        return store.create_run(source["revision_id"],request)
    @router.get("/runs/{run_id}/logs")
    def logs(run_id:str,offset:int=Query(default=0,ge=0),limit:int=Query(default=65536,ge=4,le=262144)):
        store.require_run(run_id);path=runtime.run_dir(run_id)/"stdout.log"
        if not path.exists():return {"text":"","offset":0}
        with path.open("rb") as file:
            file.seek(offset);data=file.read(limit)
            import codecs
            decoder=codecs.getincrementaldecoder("utf-8")(errors="replace")
            text=decoder.decode(data,final=file.tell()>=path.stat().st_size)
            pending,_=decoder.getstate()
            return {"text":text,"offset":offset+len(data)-len(pending)}
    @router.get("/runs/{run_id}/artifacts")
    def artifacts(run_id:str):return store.artifacts(run_id)
    @router.get("/runs/{run_id}/artifacts/{name}")
    def artifact(run_id:str,name:str):
        registered={x["name"] for x in store.artifacts(run_id)}
        if name == "frozen_data.zip" and name not in registered and "prepared_archive.json" in registered:
            from ..exports import prepared_download
            return prepared_download(runtime.run_dir(run_id), next(
                row["sha256"] for row in store.artifacts(run_id) if row["name"] == "prepared_archive.json"))
        if name not in registered or Path(name).name!=name:raise HTTPException(404,"Artifact not found")
        path=runtime.run_dir(run_id)/name
        if path.is_symlink() or not path.is_file():raise HTTPException(404,"Artifact not found")
        return FileResponse(path,filename=name)
    @router.get("/runs/{run_id}/report")
    def report(run_id:str):
        if "standard_report.html" not in {x["name"] for x in store.artifacts(run_id)}:raise HTTPException(404,"Report not ready")
        import html,re
        directory=runtime.run_dir(run_id)
        metrics=json.loads((directory/"metrics.json").read_text(encoding="utf-8"))
        initial=(metrics.get("meta") or {}).get("initial_total_value")
        content=(directory/"standard_report.html").read_text(encoding="utf-8")
        if isinstance(initial,(int,float)):
            note=("<div style='padding:16px;margin:16px;background:#fff9e6;border:1px solid #ffe58f;border-radius:8px'>"
                "\u5b9e\u9645\u521d\u59cb\u6743\u76ca\uff08\u5f15\u64ce\u7ed3\u679c\uff09\uff1a<b>"+html.escape(f"{initial:,.2f}")+" \u5143</b>\u3002"
                "\u539f\u751f\u6982\u89c8\u4e2d\u7684\u201c\u521d\u59cb\u8d44\u91d1\u201d\u53d6\u9996\u65e5\u6536\u76d8\u6743\u76ca\u3002"
                "\u6307\u6807\u4e0e\u56fe\u8868\u4fdd\u7559\u539f\u751f\u7ed3\u679c\u3002</div>")
            content=re.sub(r"(<body[^>]*>)",lambda match:match.group(1)+note,content,count=1,flags=re.I)
        return HTMLResponse(content,headers={"Content-Security-Policy":"sandbox allow-scripts; default-src 'self' data: https://cdn.jsdelivr.net https://cdnjs.cloudflare.com; style-src 'self' 'unsafe-inline' https://cdn.jsdelivr.net; script-src 'self' 'unsafe-inline' https://cdn.jsdelivr.net https://cdnjs.cloudflare.com"})
    return router
