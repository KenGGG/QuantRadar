from fastapi import APIRouter, Query
from fastapi.responses import FileResponse
from ..api_models import PatternSessionInput


def build_router(pattern_automation):
    router = APIRouter(prefix="/api/v2")
    @router.get('/pattern-research')
    def pattern_sessions():return pattern_automation.sessions()
    @router.post('/pattern-research',status_code=201)
    def pattern_create(body:PatternSessionInput):return pattern_automation.create(body.config,body.submission_key)
    @router.get('/pattern-research/securities')
    def pattern_securities(q:str=Query(default='',max_length=60)):return pattern_automation.catalog.search(q)
    @router.get('/pattern-research/{identity}')
    def pattern_get(identity:str):return pattern_automation.get(identity)
    @router.get('/pattern-research/{identity}/view')
    def pattern_view(identity:str):return pattern_automation.view(identity)
    @router.get('/pattern-research/{identity}/export')
    def pattern_export(identity:str):
        return FileResponse(pattern_automation.export(identity),media_type='application/zip',filename='research-'+identity[:8]+'.zip')
    @router.post('/pattern-research/{identity}/start',status_code=202)
    def pattern_start(identity:str):return pattern_automation.start(identity)
    @router.post('/pattern-research/{identity}/stop')
    def pattern_stop(identity:str):return pattern_automation.stop(identity)
    return router
