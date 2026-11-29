from fastapi import APIRouter, HTTPException
from fastapi.responses import FileResponse
from ..core.errors import NotFoundError
from ..runtime import kronos_root
import json


def build_router(runtime, ROOT):
    kronos = kronos_root(runtime.root)
    router = APIRouter(prefix="/api/v2")
    @router.get('/report-reproduction')
    def report_catalog():
        from ..report_reproduction import catalog
        return catalog(ROOT,runtime.root)
    @router.get('/hmm-papers/{paper}')
    def hmm_paper_view(paper:int):
        from ..hmm_study import overview
        if paper not in [1,2]:raise HTTPException(404,'Unknown HMM paper')
        return overview(ROOT,paper,runtime.root)
    @router.get('/hmm-papers/{paper}/accounts/{identity}')
    def hmm_account_series(paper:int,identity:str):
        from ..hmm_study import series
        if paper not in [1,2]:raise HTTPException(404,'Unknown HMM paper')
        try:return series(ROOT,paper,identity,runtime.root)
        except NotFoundError:raise HTTPException(404,'Unknown HMM account') from None
    @router.get('/hmm-papers/{paper}/accounts/{identity}/files/{kind}')
    def hmm_account_download(paper:int,identity:str,kind:str):
        from ..hmm_study import account_file
        if paper not in [1,2]:raise HTTPException(404,'Unknown HMM paper')
        try:path=account_file(ROOT,paper,identity,kind,runtime.root)
        except NotFoundError:raise HTTPException(404,'Unknown HMM account file') from None
        return FileResponse(path,filename=identity+'-'+path.name)
    @router.get('/hmm-papers/{paper}/export')
    def hmm_evidence_export(paper:int):
        if paper not in [1,2]:raise HTTPException(404,'Unknown HMM paper')
        path=runtime.root/'research/hmm-papers'/f'paper{paper}-evidence.zip'
        if not path.is_file():raise HTTPException(404,'HMM evidence archive is not available yet')
        return FileResponse(path,media_type='application/zip',filename=path.name)
    @router.get('/report-reproduction/reports/{identity}')
    def report_comparison(identity:str):
        from ..report_reproduction import detail
        return detail(ROOT,identity,runtime.root)
    @router.get('/report-reproduction/reports/{identity}/evidence/{key}')
    def paper_evidence(identity: str, key: int):
        from ..report_reproduction import evidence_path
        try:
            path = evidence_path(ROOT, identity, key)
        except NotFoundError:
            raise HTTPException(404, 'Unknown report evidence') from None
        if not path.is_file():
            raise HTTPException(404, 'Report evidence unavailable')
        return FileResponse(path, filename=path.name)
    @router.get('/report-reproduction/reports/{identity}/source')
    def supplied_report_source(identity:str):
        from ..report_reproduction import source_path
        try:path=source_path(ROOT,identity)
        except NotFoundError:raise HTTPException(404,'Unknown supplied report')
        except ValueError as error:raise HTTPException(409,str(error))
        return FileResponse(path,media_type='application/pdf',filename=path.name)
    @router.get('/report-reproduction/kronos')
    def kronos_reproduction():
        from ..kronos_research import research_view
        directory=kronos/'reproduction'
        result=research_view(directory)
        for filename,key in [('independent-audit.json','audit'),('hardware-benchmark.json','hardware_benchmark'),
                             ('offline-inspection.json','offline_inspection'),('qmt-membership-audit.json','qmt_membership'),
                             ('002605-parser-repair.json','parser_repair'),('replication-status.json','replication_status')]:
            evidence=directory/filename
            if evidence.exists():result[key]=json.loads(evidence.read_text(encoding='utf-8'))
        from ..kronos_training_view import extend_result
        return extend_result(result,kronos)
    @router.get('/report-reproduction/kronos/source')
    def kronos_source():
        path=kronos/'source.pdf'
        if not path.is_file():raise HTTPException(404,'Source report unavailable')
        return FileResponse(path,media_type='application/pdf',filename='kronos-a-share-timing.pdf')
    @router.get('/report-reproduction/kronos/export')
    def kronos_export():
        from ..exports import cached_zip
        directory=kronos/'reproduction'
        if not (directory/'result.json').is_file():
            raise HTTPException(404,'No completed Kronos results')
        entries = []
        def include(path, name):
            entries.append((path, name))
        report=ROOT/'docs/KRONOS_REPRODUCTION.md'
        if report.is_file():include(report,'REPORT.md')
        correction=ROOT/'docs/KRONOS_CANONICAL_REPAIR.md'
        if correction.is_file():include(correction,'REPAIR.md')
        from ..kronos_revision import evidence_files,export_groups
        for folder,prefix in export_groups(kronos):
            for path in evidence_files(folder):
                include(path,('/'.join([prefix,path.relative_to(folder).as_posix()])).lstrip('/'))
        repair=kronos/'reproduction-v3'
        if repair.is_dir():
            for path in repair.iterdir():
                if path.is_file() and path.suffix in {'.json','.csv','.md'}:include(path,'repair/'+path.name)
        include(ROOT/'scripts/v2_kronos_reproduce.py','code/v2_kronos_reproduce.py')
        include(ROOT/'backend/quantradar2/kronos_research.py','code/kronos_research.py')
        for name in ['v2_kronos_install.py','v2_kronos_finetune.py','v2_kronos_audit.py','v2_kronos_snapshot_qmt.py','v2_kronos_prepare_panel.py','v2_kronos_audit_panel.py','v2_kronos_verify_adjustment.py','v2_kronos_train_full.py','v2_kronos_evaluate_finetuned.py','v2_kronos_audit_finetuned.py','v2_kronos_reproduce_v3.py','v2_kronos_audit_v3.py','v2_kronos_parallel_seed.py','v2_kronos_complete_v3.py']:
            path=ROOT/'scripts'/name
            if path.exists():include(path,'code/'+name)
        for name in ['kronos_panel.py','kronos_training_view.py','kronos_canonical.py','kronos_revision.py']:
            path=ROOT/'backend/quantradar2'/name
            if path.is_file():include(path,'code/'+name)
        for folder in ['finetune-v2','panel/qualified-v1','dividend-snapshots']:
            source=kronos/folder
            for name in (['manifest.json','membership.csv','coverage.json','audit.json','invalid-ohlc.json','membership-count-audit.json','implementation-identity.json','adjustment-implementation.py'] if folder=='panel/qualified-v1' else
                         ['manifest.json','adjustment-parity.json','native-events.json','sample.json'] if folder=='dividend-snapshots' else
                         ['config.json','progress.json','evidence.json','sampling-check.json','tokenizer-selection.json','predictor-selection.json','tokenizer-complete.json','predictor-complete.json']):
                path=source/name
                if path.is_file():include(path,'training/'+folder+'/'+name)
        archive = cached_zip(runtime.root/'export-cache/kronos', entries)
        return FileResponse(archive, media_type='application/zip', filename='kronos-reproduction.zip')
    return router
