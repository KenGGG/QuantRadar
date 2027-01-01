"""Local and LAN research API, with no trading endpoints."""
from .core.errors import DomainValidationError
from .core.errors import NotFoundError
from contextlib import asynccontextmanager
from fastapi import FastAPI
from fastapi.responses import FileResponse,JSONResponse,RedirectResponse
from pydantic import ValidationError
from .runtime import Runtime,ROOT,engine_identity
from .storage import Store
from .manager import Manager
from .auth import AdminAuth, is_allowed_host, is_allowed_source, is_lan_request, verify_origin
from .advisory.scheduler import AdvisoryScheduler
from .routes import advisory as advisory_routes, auth as auth_routes

from .api_models import AttachRunInput, DataCheckInput, ExperimentInput, NoteInput, PatternSessionInput, ResearchJobInput, RunInput, StrategyInput, StudyInput, StudyTextInput
from .routes import research as research_routes, strategies as strategies_routes, runs as runs_routes, reproduction as reproduction_routes, pattern as pattern_routes, data as data_routes

PUBLIC_API_PATHS = {
    "/api/v2/health", "/api/v2/auth/me", "/api/v2/auth/login", "/api/v2/auth/logout",
}

def create_app(runtime=None,worker=True,*,decision_data=None,ui_build=None,hub_runtime=None):
    runtime=runtime or Runtime.from_env()
    store=Store(runtime.root/"metadata.sqlite3")
    admin_auth = AdminAuth(runtime)
    manager=Manager(store,runtime)
    advisory_scheduler=AdvisoryScheduler(store,runtime)
    from .research import Research
    research=Research(store,runtime)
    @asynccontextmanager
    async def lifespan(app):
        if worker:
            try:
                import bullet_trade  # noqa: F401 - avoid multi-thread import lock race on first tick
            except Exception:
                pass
            pattern_automation.recover()
            automation.start()
            manager.start()
            advisory_scheduler.start()
        try:yield
        finally:
            if worker:
                advisory_scheduler.close()
                pattern_automation.close()
                automation.close()
                manager.close()
    app=FastAPI(title="QuantRadar2 research",lifespan=lifespan)
    app.state.store=store;app.state.manager=manager;app.state.advisory_scheduler=advisory_scheduler
    @app.exception_handler(NotFoundError)
    async def missing(request,error):return JSONResponse(status_code=404,content={"detail":"Record not found"})
    @app.exception_handler(DomainValidationError)
    async def invalid(request,error):return JSONResponse(status_code=400,content={"detail":str(error)})
    @app.middleware("http")
    async def lan_and_auth_guard(request,call_next):
        if not is_allowed_source(request):
            return JSONResponse(status_code=403, content={"detail": "仅允许本机或家庭局域网访问"})
        if not is_allowed_host(request):
            return JSONResponse(status_code=403, content={"detail": "Invalid research host"})
        if not verify_origin(request):
            return JSONResponse(status_code=403, content={"detail": "Invalid research origin"})
        path = request.scope["path"]
        if (
            path.startswith("/api/v2/") and path not in PUBLIC_API_PATHS
            and is_lan_request(request) and admin_auth.session_username(request) is None
        ):
            return JSONResponse(status_code=401, content={"detail": "请先使用管理员账号登录"})
        response=await call_next(request)
        response.headers["X-Content-Type-Options"]="nosniff"
        return response
    @app.get("/api/v2/health")
    def health():return {"status":"ok","trading":False,"engine":engine_identity(),"worker_error":manager.last_error}
    @app.get("/after-close")
    def after_close():
        return RedirectResponse("/?section=advisory", status_code=302)
    def prepare_request(body:RunInput):
        revision=store.revision(body.revision_id)
        if not revision['source'].strip():raise DomainValidationError('Write strategy code before running a backtest')
        from .run_config import data_mode
        mode,reason=data_mode(revision['source'],body.data_mode,body.frequency,body.data_requirements,body.benchmark,body.extras)
        from .auto_plan import resolve_requirements
        plan,origin=resolve_requirements(revision['source'],body.data_requirements,body.extras,body.benchmark)
        if body.execution_model=='daily_open_approximation' and plan.get('kind')!='historical_equity':
            raise DomainValidationError('日线开盘近似目前用于历史指数动态选股；固定池策略请使用标准行情撮合')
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

    from .autoresearch import AutoResearch
    def prepare_research_request(config):
        try:body=RunInput.model_validate(config)
        except ValidationError as error:raise DomainValidationError('Invalid research run configuration: '+str(error)) from error
        return prepare_request(body)
    automation=AutoResearch(research,prepare_research_request,manager)
    from .pattern_research.service import PatternResearch
    pattern_automation=PatternResearch(store,runtime,prepare_research_request,manager)
    app.state.pattern_automation=pattern_automation

    app.state.research=research;app.state.automation=automation

    app.include_router(auth_routes.build_router(runtime, auth=admin_auth))
    app.include_router(advisory_routes.build_router(store, runtime, advisory_scheduler))
    app.include_router(research_routes.build_router(store, runtime, ROOT, automation, research, prepare_research_request))
    app.include_router(strategies_routes.build_router(store))
    app.include_router(runs_routes.build_router(store, runtime, manager, prepare_request))
    app.include_router(reproduction_routes.build_router(runtime, ROOT))
    from .routes.projects import build_router as project_routes
    app.include_router(project_routes(store, runtime, research))
    app.include_router(pattern_routes.build_router(pattern_automation))
    app.include_router(data_routes.build_router(store, runtime))
    from .routes.reliability import router as reliability_router
    app.include_router(reliability_router(runtime))
    from .routes import hub as data_hub
    app.include_router(data_hub.build_router(hub_runtime or runtime))
    from .routes import decision as decision_routes
    from . import decision_archive
    data_root = ROOT/"var" if decision_data is None else decision_data
    app.include_router(decision_routes.build_router(runtime, data_root))
    app.include_router(decision_archive.build_router(runtime, data_root/"quantradar2"/"research"))
    from . import (validation_book, validation_etf, validation_execution, validation_ledger,
                   validation_robustness, validation_white)
    app.include_router(validation_etf.router)
    for module in (validation_robustness, validation_white, validation_execution, validation_book, validation_ledger):
        app.include_router(module.build_router(runtime, data_root, store, research))
    build=ROOT/"frontend/dist-v2" if ui_build is None else ui_build
    if (build/"v2.html").exists():
        from fastapi.staticfiles import StaticFiles
        app.mount("/assets",StaticFiles(directory=build/"assets"),name="v2-assets")
        @app.get("/")
        def index():
            # A bookmarked dashboard must pick up the current hashed assets after a release.
            return FileResponse(build/"v2.html", media_type="text/html", headers={"Cache-Control": "no-cache"})
        if (build/"favicon.ico").is_file():
            @app.get("/favicon.ico")
            def favicon():return FileResponse(build/"favicon.ico")
    return app
