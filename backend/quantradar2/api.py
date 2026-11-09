"""Loopback research API, no legacy bootstrap and no trading endpoints."""
from contextlib import asynccontextmanager
from datetime import date
import json
from pathlib import Path
from fastapi import FastAPI,HTTPException,Query
from fastapi.responses import FileResponse,JSONResponse,HTMLResponse
from pydantic import BaseModel,Field,model_validator,ValidationError
from .runtime import Runtime,ROOT,engine_identity
from .storage import Store
from .manager import Manager

class StrategyInput(BaseModel):
    name:str=Field(min_length=1,max_length=200)
    source:str=Field(max_length=500000)

class StudyInput(BaseModel):
    title:str=Field(min_length=1,max_length=200)
    question:str=Field(min_length=1,max_length=10000)
    hypothesis:str=Field(min_length=1,max_length=10000)
    revision_id:str=Field(pattern=r'^[0-9a-f]{32}$')
    run_config:dict

class ExperimentInput(BaseModel):
    label:str=Field(min_length=1,max_length=200)
    reason:str=Field(min_length=1,max_length=10000)
    parameters:dict=Field(default_factory=dict)
    submission_key:str=Field(min_length=1,max_length=200)

class NoteInput(BaseModel):
    conclusion:str=Field(min_length=1,max_length=20000)
    next_step:str=Field(default='',max_length=20000)
    experiment_ids:list[str]=Field(default_factory=list,max_length=100)
    author:str=Field(default='human',pattern=r'^(human|hermes)$')

class ResearchJobInput(BaseModel):
    kind:str=Field(default='analysis',pattern=r'^(analysis|auto)$')
    max_experiments:int=Field(default=3,ge=1,le=10)
    max_seconds:int=Field(default=1800,ge=30,le=7200)
    allowed_parameters:dict=Field(default_factory=lambda:{'allocation':[.99,.9,.8,.7,.5]})
    criteria:dict=Field(default_factory=dict)
    submission_key:str=Field(min_length=1,max_length=200)

class StudyTextInput(BaseModel):
    title:str=Field(min_length=1,max_length=200)
    question:str=Field(min_length=1,max_length=10000)
    hypothesis:str=Field(min_length=1,max_length=10000)

class PatternSessionInput(BaseModel):
    config:dict=Field(default_factory=dict)
    submission_key:str=Field(min_length=1,max_length=200)

class AttachRunInput(BaseModel):
    run_id:str=Field(pattern=r'^[0-9a-f]{32}$')

class RunInput(BaseModel):
    revision_id:str=Field(pattern=r"^[0-9a-f]{32}$")
    start_date:date
    end_date:date
    frequency:str=Field(default="day",pattern=r"^(day|minute)$")
    execution_model:str=Field(default='native',pattern=r'^(native|daily_open_approximation)$')
    initial_cash:float=Field(default=500000,gt=0,le=1e12,allow_inf_nan=False)
    benchmark:str|None=Field(default="000300.XSHG",max_length=50)
    extras:dict=Field(default_factory=dict)
    data_mode:str=Field(default="prepared",pattern=r"^(auto|live|record|prepared)$")
    data_requirements:dict|None=None
    research_requirements:list[str]=Field(default_factory=list,max_length=20)
    refresh_data:bool=False
    reference_date:date=Field(default_factory=date.today)
    @model_validator(mode="after")
    def dates(self):
        if self.end_date<self.start_date:raise ValueError("End date precedes start date")
        return self

class DataCheckInput(BaseModel):
    securities:list[str]=Field(default_factory=lambda:['600519.XSHG','000001.XSHE','510300.XSHG','000300.XSHG'],min_length=1,max_length=100)
    start_date:date|None=None
    end_date:date|None=None
    scope:str=Field(default='explicit',max_length=100)


def create_app(runtime=None,worker=True):
    runtime=runtime or Runtime.from_env()
    store=Store(runtime.root/"metadata.sqlite3")
    manager=Manager(store,runtime)
    from .research import Research
    research=Research(store,runtime)
    @asynccontextmanager
    async def lifespan(app):
        if worker:
            automation.start()
            manager.start()
        try:yield
        finally:
            if worker:
                pattern_automation.close()
                automation.close()
                manager.close()
    app=FastAPI(title="QuantRadar2 research",lifespan=lifespan)
    app.state.store=store;app.state.manager=manager
    @app.exception_handler(KeyError)
    async def missing(request,error):return JSONResponse(status_code=404,content={"detail":"Record not found"})
    @app.exception_handler(ValueError)
    async def invalid(request,error):return JSONResponse(status_code=400,content={"detail":str(error)})
    @app.middleware("http")
    async def local_only(request,call_next):
        # Browser pages may use the same-origin V2 proxy. Refuse other origins.
        origin=request.headers.get("origin")
        if origin:
            from urllib.parse import urlparse
            url=urlparse(origin)
            if url.hostname not in {"127.0.0.1","localhost"} or url.port not in {7242,5174,request.url.port}:
                return JSONResponse(status_code=403,content={"detail":"Local research origin required"})
        response=await call_next(request)
        response.headers["X-Content-Type-Options"]="nosniff"
        return response
    @app.get("/api/v2/health")
    def health():return {"status":"ok","trading":False,"engine":engine_identity(),"worker_error":manager.last_error}
    @app.get('/api/v2/strategy-evaluations/small-three-positive')
    def strategy_evaluation():
        from .evaluation_view import summary
        return summary(runtime)
    @app.get('/api/v2/strategy-evaluations/small-three-positive/artifacts/{name:path}')
    def strategy_evaluation_artifact(name:str):
        from .evaluation_view import artifact
        path=artifact(runtime,name)
        return FileResponse(path,filename=path.name)
    @app.get("/api/v2/strategies")
    def strategies(include_archived:bool=False):return store.strategies(include_archived)
    @app.post("/api/v2/strategies")
    def create_strategy(body:StrategyInput):return store.save_strategy(body.name,body.source)
    @app.get("/api/v2/strategies/{strategy_id}")
    def strategy(strategy_id:str):return store.strategy(strategy_id)
    @app.put("/api/v2/strategies/{strategy_id}")
    def save(strategy_id:str,body:StrategyInput):return store.save_strategy(body.name,body.source,strategy_id)
    @app.delete("/api/v2/strategies/{strategy_id}")
    def archive(strategy_id:str):return store.archive_strategy(strategy_id)
    @app.post("/api/v2/strategies/{strategy_id}/restore")
    def restore(strategy_id:str):return store.archive_strategy(strategy_id,False)
    @app.post("/api/v2/strategies/{strategy_id}/copy")
    def copy(strategy_id:str):
        old=store.strategy(strategy_id)
        return store.save_strategy(old["name"]+" copy",old["source"])
    @app.get("/api/v2/strategies/{strategy_id}/revisions")
    def revisions(strategy_id:str):
        store.strategy(strategy_id)
        with store.connection() as db:return [dict(r) for r in db.execute("SELECT * FROM revisions WHERE strategy_id=? ORDER BY revision DESC",(strategy_id,))]
    @app.get("/api/v2/revisions/{revision_id}")
    def revision(revision_id:str):return store.revision(revision_id)
    @app.get("/api/v2/runs")
    def runs(limit:int=Query(default=100,ge=1,le=1000),strategy_id:str|None=None):
        if strategy_id:store.strategy(strategy_id)
        return store.runs(limit,strategy_id,summary=True)
    def prepare_request(body:RunInput):
        revision=store.revision(body.revision_id)
        if not revision['source'].strip():raise ValueError('Write strategy code before running a backtest')
        from .run_config import data_mode
        mode,reason=data_mode(revision['source'],body.data_mode,body.frequency,body.data_requirements,body.benchmark,body.extras)
        from .auto_plan import resolve_requirements
        plan,origin=resolve_requirements(revision['source'],body.data_requirements,body.extras,body.benchmark)
        if body.execution_model=='daily_open_approximation' and plan.get('kind')!='historical_equity':
            raise ValueError('日线开盘近似目前用于历史指数动态选股；固定池策略请使用标准行情撮合')
        strategy=store.strategy(revision["strategy_id"])
        request=body.model_dump(mode="json",exclude={"revision_id"})
        request['data_mode']=mode
        request['data_requirements']=plan
        request['data_requirements_origin']=origin
        if reason:
            request['requested_data_mode']=body.data_mode
            request['data_mode_reason']=reason
        request["strategy_name"]=strategy["name"]
        from .research_check import assess,require
        request['data_check']=require(assess(revision['source'],request,plan))
        return request
    @app.post("/api/v2/runs",status_code=202)
    def run_create(body:RunInput):
        return store.create_run(body.revision_id,prepare_request(body))

    from .autoresearch import AutoResearch
    def prepare_research_request(config):
        try:body=RunInput.model_validate(config)
        except ValidationError as error:raise ValueError('Invalid research run configuration: '+str(error)) from error
        return prepare_request(body)
    automation=AutoResearch(research,prepare_research_request,manager)
    from .pattern_research.service import PatternResearch
    pattern_automation=PatternResearch(store,runtime,prepare_research_request,manager)
    app.state.pattern_automation=pattern_automation
    @app.get('/api/v2/report-reproduction')
    def report_catalog():
        from .report_reproduction import catalog
        return catalog(ROOT)

    @app.get('/api/v2/hmm-papers/{paper}')
    def hmm_paper_view(paper:int):
        from .hmm_study import overview
        if paper not in [1,2]:raise HTTPException(404,'Unknown HMM paper')
        return overview(ROOT,paper)

    @app.get('/api/v2/hmm-papers/{paper}/accounts/{identity}')
    def hmm_account_series(paper:int,identity:str):
        from .hmm_study import series
        if paper not in [1,2]:raise HTTPException(404,'Unknown HMM paper')
        try:return series(ROOT,paper,identity)
        except KeyError:raise HTTPException(404,'Unknown HMM account') from None

    @app.get('/api/v2/hmm-papers/{paper}/accounts/{identity}/files/{kind}')
    def hmm_account_download(paper:int,identity:str,kind:str):
        from .hmm_study import account_file
        if paper not in [1,2]:raise HTTPException(404,'Unknown HMM paper')
        try:path=account_file(ROOT,paper,identity,kind)
        except KeyError:raise HTTPException(404,'Unknown HMM account file') from None
        return FileResponse(path,filename=identity+'-'+path.name)

    @app.get('/api/v2/hmm-papers/{paper}/export')
    def hmm_evidence_export(paper:int):
        if paper not in [1,2]:raise HTTPException(404,'Unknown HMM paper')
        path=ROOT/'var/quantradar2/research/hmm-papers'/f'paper{paper}-evidence.zip'
        if not path.is_file():raise HTTPException(404,'HMM evidence archive is not available yet')
        return FileResponse(path,media_type='application/zip',filename=path.name)

    @app.get('/api/v2/report-reproduction/reports/{identity}')
    def report_comparison(identity:str):
        from .report_reproduction import detail
        return detail(ROOT,identity)

    @app.get('/api/v2/report-reproduction/reports/{identity}/evidence/{key}')
    def paper_evidence(identity: str, key: int):
        from .report_reproduction import evidence_path
        try:
            path = evidence_path(ROOT, identity, key)
        except KeyError:
            raise HTTPException(404, 'Unknown report evidence') from None
        if not path.is_file():
            raise HTTPException(404, 'Report evidence unavailable')
        return FileResponse(path, filename=path.name)

    @app.get('/api/v2/report-reproduction/reports/{identity}/source')
    def supplied_report_source(identity:str):
        from .report_reproduction import source_path
        try:path=source_path(ROOT,identity)
        except KeyError:raise HTTPException(404,'Unknown supplied report')
        except ValueError as error:raise HTTPException(409,str(error))
        return FileResponse(path,media_type='application/pdf',filename=path.name)

    @app.get('/api/v2/report-reproduction/kronos')
    def kronos_reproduction():
        from .kronos_research import research_view
        directory=ROOT/'var/kronos/reproduction'
        result=research_view(directory)
        for filename,key in [('independent-audit.json','audit'),('hardware-benchmark.json','hardware_benchmark'),
                             ('offline-inspection.json','offline_inspection'),('qmt-membership-audit.json','qmt_membership'),
                             ('002605-parser-repair.json','parser_repair'),('replication-status.json','replication_status')]:
            evidence=directory/filename
            if evidence.exists():result[key]=json.loads(evidence.read_text(encoding='utf-8'))
        from .kronos_training_view import extend_result
        return extend_result(result,ROOT/'var/kronos')

    @app.get('/api/v2/report-reproduction/kronos/source')
    def kronos_source():
        path=ROOT/'var/kronos/source.pdf'
        if not path.is_file():raise HTTPException(404,'Source report unavailable')
        return FileResponse(path,media_type='application/pdf',filename='kronos-a-share-timing.pdf')

    @app.get('/api/v2/report-reproduction/kronos/export')
    def kronos_export():
        import io
        import zipfile
        from fastapi.responses import Response
        directory=ROOT/'var/kronos/reproduction'
        if not (directory/'result.json').is_file():
            raise HTTPException(404,'No completed Kronos results')
        buffer=io.BytesIO()
        with zipfile.ZipFile(buffer,'w',compression=zipfile.ZIP_DEFLATED) as archive:
            report=ROOT/'docs/KRONOS_REPRODUCTION.md'
            if report.is_file():archive.write(report,'REPORT.md')
            correction=ROOT/'docs/KRONOS_CANONICAL_REPAIR.md'
            if correction.is_file():archive.write(correction,'REPAIR.md')
            from .kronos_revision import evidence_files,export_groups
            for folder,prefix in export_groups(ROOT/'var/kronos'):
                for path in evidence_files(folder):
                    archive.write(path,('/'.join([prefix,path.relative_to(folder).as_posix()])).lstrip('/'))
            repair=ROOT/'var/kronos/reproduction-v3'
            if repair.is_dir():
                for path in repair.iterdir():
                    if path.is_file() and path.suffix in {'.json','.csv','.md'}:archive.write(path,'repair/'+path.name)
            archive.write(ROOT/'scripts/v2_kronos_reproduce.py','code/v2_kronos_reproduce.py')
            archive.write(ROOT/'backend/quantradar2/kronos_research.py','code/kronos_research.py')
            for name in ['v2_kronos_install.py','v2_kronos_finetune.py','v2_kronos_audit.py','v2_kronos_snapshot_qmt.py','v2_kronos_prepare_panel.py','v2_kronos_audit_panel.py','v2_kronos_verify_adjustment.py','v2_kronos_train_full.py','v2_kronos_evaluate_finetuned.py','v2_kronos_audit_finetuned.py','v2_kronos_reproduce_v3.py','v2_kronos_audit_v3.py','v2_kronos_parallel_seed.py','v2_kronos_complete_v3.py']:
                path=ROOT/'scripts'/name
                if path.exists():archive.write(path,'code/'+name)
            for name in ['kronos_panel.py','kronos_training_view.py','kronos_canonical.py','kronos_revision.py']:
                path=ROOT/'backend/quantradar2'/name
                if path.is_file():archive.write(path,'code/'+name)
            for folder in ['finetune-v2','panel/qualified-v1','dividend-snapshots']:
                source=ROOT/'var/kronos'/folder
                for name in (['manifest.json','membership.csv','coverage.json','audit.json','invalid-ohlc.json','membership-count-audit.json','implementation-identity.json','adjustment-implementation.py'] if folder=='panel/qualified-v1' else
                             ['manifest.json','adjustment-parity.json','native-events.json','sample.json'] if folder=='dividend-snapshots' else
                             ['config.json','progress.json','evidence.json','sampling-check.json','tokenizer-selection.json','predictor-selection.json','tokenizer-complete.json','predictor-complete.json']):
                    path=source/name
                    if path.is_file():archive.write(path,'training/'+folder+'/'+name)
        return Response(buffer.getvalue(),media_type='application/zip',
            headers={'Content-Disposition':'attachment; filename="kronos-reproduction.zip"'})

    @app.get('/api/v2/etf-volume-research')
    def etf_volume_research():
        from .etf_research_view import phase1_view
        return phase1_view(ROOT/'docs/research/etf-cooldown-phase1')

    @app.get('/api/v2/etf-volume-research/export')
    def etf_volume_research_export():
        from .etf_research_view import phase1_view
        return JSONResponse(phase1_view(ROOT/'docs/research/etf-cooldown-phase1'),
            headers={'Content-Disposition':'attachment; filename="etf-volume-research.json"'})

    @app.get('/api/v2/etf-volume-research/account')
    def etf_volume_account(stage:int, identity:str, period:str, cost:int, symbol:str):
        from .etf_research_view import account_view
        try:
            return account_view(ROOT/'docs/research/etf-cooldown-phase1',stage,identity,period,cost,symbol)
        except (ValueError,FileNotFoundError):
            raise HTTPException(404,'Unknown research account')

    @app.get('/api/v2/pattern-research')
    def pattern_sessions():return pattern_automation.sessions()
    @app.post('/api/v2/pattern-research',status_code=201)
    def pattern_create(body:PatternSessionInput):return pattern_automation.create(body.config,body.submission_key)
    @app.get('/api/v2/pattern-research/securities')
    def pattern_securities(q:str=Query(default='',max_length=60)):return pattern_automation.catalog.search(q)
    @app.get('/api/v2/pattern-research/{identity}')
    def pattern_get(identity:str):return pattern_automation.get(identity)
    @app.get('/api/v2/pattern-research/{identity}/view')
    def pattern_view(identity:str):return pattern_automation.view(identity)
    @app.get('/api/v2/pattern-research/{identity}/export')
    def pattern_export(identity:str):
        return FileResponse(pattern_automation.export(identity),media_type='application/zip',filename='research-'+identity[:8]+'.zip')
    @app.post('/api/v2/pattern-research/{identity}/start',status_code=202)
    def pattern_start(identity:str):return pattern_automation.start(identity)
    @app.post('/api/v2/pattern-research/{identity}/stop')
    def pattern_stop(identity:str):return pattern_automation.stop(identity)
    app.state.research=research;app.state.automation=automation

    @app.get('/api/v2/research/{study_id}/jobs')
    def research_jobs(study_id:str):return automation.jobs(study_id)
    @app.post('/api/v2/research/{study_id}/jobs',status_code=202)
    def research_job(study_id:str,body:ResearchJobInput):return automation.submit(study_id,**body.model_dump())
    @app.get('/api/v2/research/jobs/{job_id}')
    def get_research_job(job_id:str):return automation.job(job_id)
    @app.post('/api/v2/research/jobs/{job_id}/stop')
    def stop_research_job(job_id:str):return automation.cancel(job_id)
    @app.get('/api/v2/research/hermes/status')
    def hermes_status():
        from .hermes import executable
        try:return {'available':True,'command':str(executable())}
        except ValueError as error:return {'available':False,'error':str(error)}

    @app.get('/api/v2/research')
    def studies():return research.studies()
    @app.post('/api/v2/research',status_code=201)
    def create_study(body:StudyInput):
        if body.run_config.get('refresh_data'):raise ValueError('Research comparisons must reuse prepared data; refresh data before creating a study')
        # Validate without queuing; retain the exact effective request.
        try:validated=RunInput.model_validate(dict(body.run_config,revision_id=body.revision_id))
        except ValidationError as error:raise ValueError('Invalid research run configuration: '+str(error)) from error
        from .research_check import assess
        draft=validated.model_dump(mode='json',exclude={'revision_id'})
        checked=assess(store.revision(body.revision_id)['source'],draft)
        # Keep an insufficient research question as a draft; only execution is
        # blocked. This lets Hermes read the exact missing conditions.
        config=dict(draft,data_check=checked) if checked['status'] in {'pending','blocked'} else prepare_research_request(dict(body.run_config,revision_id=body.revision_id))
        return research.create_study(body.title,body.question,body.hypothesis,body.revision_id,config)
    @app.get('/api/v2/research/{study_id}')
    def study(study_id:str):return research.study(study_id)
    @app.get('/api/v2/research/{study_id}/data-check')
    def study_check(study_id:str):
        from .research_check import assess
        study=research.study(study_id)
        return assess(store.revision(study['revision_id'])['source'],study['run_config'])
    @app.patch('/api/v2/research/{study_id}')
    def update_study_text(study_id:str,body:StudyTextInput):return research.update_text(study_id,**body.model_dump())
    @app.post('/api/v2/research/experiments/{experiment_id}/attach')
    def attach_research_run(experiment_id:str,body:AttachRunInput):return research.attach(experiment_id,body.run_id)
    @app.post('/api/v2/research/{study_id}/experiments',status_code=201)
    def create_experiment(study_id:str,body:ExperimentInput):
        return research.create_experiment(study_id,**body.model_dump())
    @app.post('/api/v2/research/experiments/{experiment_id}/run',status_code=202)
    def research_run(experiment_id:str):
        return research.start(experiment_id,prepare_research_request)
    @app.get('/api/v2/research/experiments/{experiment_id}/result')
    def research_result(experiment_id:str):return research.result(experiment_id)
    @app.post('/api/v2/research/{study_id}/notes')
    def research_note(study_id:str,body:NoteInput):return research.add_note(study_id,**body.model_dump())
    @app.get('/api/v2/research/{study_id}/report')
    def research_report(study_id:str):
        from fastapi.responses import PlainTextResponse
        return PlainTextResponse(research.report(study_id),media_type='text/markdown')
    @app.post('/api/v2/research/{study_id}/export')
    def research_export(study_id:str):
        research.export(study_id)
        return {'report_url':f'/api/v2/research/{study_id}/report'}
    @app.get("/api/v2/runs/{run_id}")
    def run(run_id:str):return store.run(run_id)
    @app.post("/api/v2/runs/{run_id}/stop")
    def stop(run_id:str):return manager.stop_run(run_id)
    @app.post("/api/v2/runs/{run_id}/replay",status_code=202)
    def replay_run(run_id:str):
        source=store.run(run_id)
        if source["status"]!="SUCCEEDED" or source["request"].get("data_mode") not in {"record","prepared"}:raise HTTPException(400,"A successful recorded or prepared run is required")
        if not (source.get("effective") or {}).get("engine_policy",{}).get("strict_data"):
            raise HTTPException(400,"Experimental snapshot lacks the strict engine policy; record a new run")
        request=dict(source["request"],data_mode="replay",frozen_source_run_id=run_id)
        return store.create_run(source["revision_id"],request)
    @app.get("/api/v2/runs/{run_id}/logs")
    def logs(run_id:str,offset:int=Query(default=0,ge=0),limit:int=Query(default=65536,ge=4,le=262144)):
        store.run(run_id);path=runtime.run_dir(run_id)/"stdout.log"
        if not path.exists():return {"text":"","offset":0}
        with path.open("rb") as file:
            file.seek(offset);data=file.read(limit)
            import codecs
            decoder=codecs.getincrementaldecoder("utf-8")(errors="replace")
            text=decoder.decode(data,final=file.tell()>=path.stat().st_size)
            pending,_=decoder.getstate()
            return {"text":text,"offset":offset+len(data)-len(pending)}
    @app.get("/api/v2/runs/{run_id}/artifacts")
    def artifacts(run_id:str):return store.artifacts(run_id)
    @app.get("/api/v2/runs/{run_id}/artifacts/{name}")
    def artifact(run_id:str,name:str):
        registered={x["name"] for x in store.artifacts(run_id)}
        if name not in registered or Path(name).name!=name:raise HTTPException(404,"Artifact not found")
        path=runtime.run_dir(run_id)/name
        if path.is_symlink() or not path.is_file():raise HTTPException(404,"Artifact not found")
        return FileResponse(path,filename=name)
    @app.get("/api/v2/runs/{run_id}/report")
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

    @app.get('/api/v2/data/overview')
    def data_overview():
        from .data_overview import overview
        return overview(runtime)

    @app.get("/api/v2/data/capabilities")
    def capabilities():return {"source":"big_qmt","trading":False,"periods":["day","minute"],
        "historical_limits":"estimated; board/ST rules in daily approximation",
        "historical_constituents":"frozen QMT historical-index transitions",
        "stock_scope":"Shanghai/Shenzhen A shares only; Beijing Exchange excluded before universe ranking",
        "financial_point_in_time":"report-publication aligned; QMT stored report vintage, no revision-vintage guarantee",
        "dynamic_execution_models":["daily_open_approximation"],
        "financial_query":{"methods":["query","filter","order_by","limit"],
            "tables":["valuation","indicator","income","balance","cash_flow"]},"tick":"unqualified"}
    @app.get('/api/v2/data/check')
    def last_data_check():
        path=runtime.root/'data-health'/'latest.json'
        return json.loads(path.read_text(encoding='utf-8')) if path.exists() else {'status':'unchecked'}
    @app.post('/api/v2/data/check')
    def check_data(body:DataCheckInput):
        from .data_health import check
        return check(runtime,body.securities,str(body.start_date) if body.start_date else None,
                     str(body.end_date) if body.end_date else None,body.scope)
    @app.post('/api/v2/data/research-check')
    def check_research_request(body:RunInput):
        from .research_check import assess
        return assess(store.revision(body.revision_id)['source'],body.model_dump(mode='json'))
    @app.get('/api/v2/data/offline-preview')
    def offline_preview(security:str=Query(pattern=r'^[0-9]{6}\.(XSHG|XSHE)$'),start:date=Query(),end:date=Query(),frequency:str=Query(default='daily',pattern=r'^(daily|minute)$')):
        from .qmt_files import read_file,provenance
        from .data_health import qmt_roots,normalize
        if end<start or (end-start).days>(366 if frequency=='daily' else 0):raise ValueError('Offline preview is limited to one daily year or one minute day')
        code,market=normalize(security).split('.')
        paths=[root/market/('86400' if frequency=='daily' else '60')/(code+'.DAT') for root in qmt_roots()]
        matches=[(p,read_file(p,'daily' if frequency=='daily' else 'minute')) for p in paths if p.is_file()]
        if not matches:raise ValueError('No local daily file for '+security)
        path,rows=max(matches,key=lambda pair:pair[1][-1]['date'] if pair[1] else '')
        rows=[r for r in rows if str(start)<=r['date']<=str(end)]
        return {'security':security,'parser':provenance(),'file':str(path),'count':len(rows),'records':rows,
                'adjustment':'none','suspension':'unverified','usage':'raw preview only; existing backtest pricing unchanged'}
    @app.get("/api/v2/data/health")
    def data_health():
        from dotenv import dotenv_values
        from .provider import ResearchQmtProvider
        values=dotenv_values(runtime.data_config)
        if not values.get("QMT_SERVER_TOKEN"):raise HTTPException(503,"Data service is not configured")
        p=ResearchQmtProvider({"host":"127.0.0.1","port":int(values.get("QMT_SERVER_PORT",58621)),"token":values["QMT_SERVER_TOKEN"]})
        try:
            result=p._connection.request("admin.health",{},timeout=10)
            return result.get("value",result)
        except Exception:raise HTTPException(503,"Data service unavailable; inspect local service log")
        finally:p._connection.close()
    @app.get("/api/v2/data/preview")
    def preview(security:str=Query(pattern=r"^[0-9]{6}\.(XSHG|XSHE)$"),start:date=Query(),end:date=Query(),frequency:str=Query(default="daily",pattern=r"^(daily|minute)$")):
        if end<start or (end-start).days>=(31 if frequency=="daily" else 1):raise HTTPException(400,"Preview range is limited to 31 daily days or one minute day")
        from dotenv import dotenv_values
        from .provider import ResearchQmtProvider
        from .runner import plain
        values=dotenv_values(runtime.data_config)
        if not values.get("QMT_SERVER_TOKEN"):raise HTTPException(503,"Data service is not configured")
        provider=ResearchQmtProvider({"host":"127.0.0.1","port":int(values.get("QMT_SERVER_PORT",58621)),"token":values["QMT_SERVER_TOKEN"]})
        try:
            frame=provider.get_price(security,start_date=str(start),end_date=str(end)+(" 15:00:00" if frequency=="minute" else ""),frequency=frequency,fields=["open","high","low","close","volume","money"],fq="none")
            data=json.loads(frame.reset_index().to_json(orient="records",date_format="iso"))
            return {"source":"big_qmt","count":len(frame),"columns":list(frame.columns),"records":data[:250]}
        except Exception as error:raise HTTPException(502,str(error))
        finally:provider._connection.close()
    build=ROOT/"frontend/dist-v2"
    if (build/"v2.html").exists():
        from fastapi.staticfiles import StaticFiles
        app.mount("/assets",StaticFiles(directory=build/"assets"),name="v2-assets")
        @app.get("/")
        def index():return FileResponse(build/"v2.html",media_type="text/html")
    return app
