from ..core.errors import DomainValidationError
from fastapi import APIRouter, HTTPException
from fastapi.responses import FileResponse, JSONResponse
from ..api_models import AttachRunInput, ExperimentInput, NoteInput, ResearchJobInput, RunInput, StudyInput, StudyTextInput
from pydantic import ValidationError


def build_router(store, runtime, ROOT, automation, research, prepare_research_request):
    router = APIRouter(prefix="/api/v2")
    @router.get('/strategy-evaluations/small-three-positive')
    def strategy_evaluation():
        from ..studies.evaluation_view import summary
        return summary(runtime)
    @router.get('/strategy-evaluations/small-three-positive/artifacts/{name:path}')
    def strategy_evaluation_artifact(name:str):
        from ..studies.evaluation_view import artifact
        path=artifact(runtime,name)
        return FileResponse(path,filename=path.name)
    @router.get('/etf-volume-research')
    def etf_volume_research():
        from ..etf_research_view import phase1_view
        return phase1_view(ROOT/'docs/research/etf-cooldown-phase1')
    @router.get('/etf-volume-research/export')
    def etf_volume_research_export():
        from ..etf_research_view import phase1_view
        return JSONResponse(phase1_view(ROOT/'docs/research/etf-cooldown-phase1'),
            headers={'Content-Disposition':'attachment; filename="etf-volume-research.json"'})
    @router.get('/etf-volume-research/account')
    def etf_volume_account(stage:int, identity:str, period:str, cost:int, symbol:str):
        from ..etf_research_view import account_view
        try:
            return account_view(ROOT/'docs/research/etf-cooldown-phase1',stage,identity,period,cost,symbol)
        except (ValueError,FileNotFoundError):
            raise HTTPException(404,'Unknown research account')
    @router.get('/research/{study_id}/jobs')
    def research_jobs(study_id:str):return automation.jobs(study_id)
    @router.post('/research/{study_id}/jobs',status_code=202)
    def research_job(study_id:str,body:ResearchJobInput):return automation.submit(study_id,**body.model_dump())
    @router.get('/research/jobs/{job_id}')
    def get_research_job(job_id:str):return automation.job(job_id)
    @router.post('/research/jobs/{job_id}/stop')
    def stop_research_job(job_id:str):return automation.cancel(job_id)
    @router.get('/research/hermes/status')
    def hermes_status():
        from ..hermes import executable
        try:return {'available':True,'command':str(executable())}
        except ValueError as error:return {'available':False,'error':str(error)}
    @router.get('/research')
    def studies():return research.studies()
    @router.post('/research',status_code=201)
    def create_study(body:StudyInput):
        if body.run_config.get('refresh_data'):raise DomainValidationError('Research comparisons must reuse prepared data; refresh data before creating a study')
        # Validate without queuing; retain the exact effective request.
        try:validated=RunInput.model_validate(dict(body.run_config,revision_id=body.revision_id))
        except ValidationError as error:raise DomainValidationError('Invalid research run configuration: '+str(error)) from error
        from ..research_check import assess
        draft=validated.model_dump(mode='json',exclude={'revision_id'})
        checked=assess(store.revision(body.revision_id)['source'],draft)
        # Keep an insufficient research question as a draft; only execution is
        # blocked. This lets Hermes read the exact missing conditions.
        config=dict(draft,data_check=checked) if checked['status'] in {'pending','blocked'} else prepare_research_request(dict(body.run_config,revision_id=body.revision_id))
        return research.create_study(body.title,body.question,body.hypothesis,body.revision_id,config)
    @router.get('/research/{study_id}')
    def study(study_id:str):return research.study(study_id)
    @router.get('/research/{study_id}/data-check')
    def study_check(study_id:str):
        from ..research_check import assess
        study=research.study(study_id)
        return assess(store.revision(study['revision_id'])['source'],study['run_config'])
    @router.patch('/research/{study_id}')
    def update_study_text(study_id:str,body:StudyTextInput):return research.update_text(study_id,**body.model_dump())
    @router.post('/research/experiments/{experiment_id}/attach')
    def attach_research_run(experiment_id:str,body:AttachRunInput):return research.attach(experiment_id,body.run_id)
    @router.post('/research/{study_id}/experiments',status_code=201)
    def create_experiment(study_id:str,body:ExperimentInput):
        return research.create_experiment(study_id,**body.model_dump())
    @router.post('/research/experiments/{experiment_id}/run',status_code=202)
    def research_run(experiment_id:str):
        return research.start(experiment_id,prepare_research_request)
    @router.get('/research/experiments/{experiment_id}/result')
    def research_result(experiment_id:str):return research.result(experiment_id)
    @router.post('/research/{study_id}/notes')
    def research_note(study_id:str,body:NoteInput):return research.add_note(study_id,**body.model_dump())
    @router.get('/research/{study_id}/report')
    def research_report(study_id:str):
        from fastapi.responses import PlainTextResponse
        return PlainTextResponse(research.report(study_id),media_type='text/markdown')
    @router.post('/research/{study_id}/export')
    def research_export(study_id:str):
        research.export(study_id)
        return {'report_url':f'/research/{study_id}/report'}
    return router
