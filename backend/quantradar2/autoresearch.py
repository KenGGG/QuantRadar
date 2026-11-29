"""Persistent bounded research jobs. Hermes proposes; QuantRadar executes."""
from .core.errors import DomainValidationError
from .core.errors import NotFoundError
import json
import threading
import time
import uuid
from . import hermes
from .storage import encode, now, TERMINAL


class AutoResearch:
    def __init__(self, research, prepare_request, manager):
        self.research, self.store = research, research.store
        self.prepare_request, self.manager = prepare_request, manager
        self.halt = threading.Event()
        self.threads = []
        with self.store.connection() as db:
            db.execute('''CREATE TABLE IF NOT EXISTS research_jobs (
                id TEXT PRIMARY KEY, study_id TEXT NOT NULL REFERENCES research_studies(id),
                kind TEXT NOT NULL, status TEXT NOT NULL, body_json TEXT NOT NULL,
                created_at TEXT NOT NULL, updated_at TEXT NOT NULL)''')

    def start(self):
        with self.store.connection() as db:
            interrupted=db.execute("SELECT id,study_id FROM research_jobs WHERE status='RUNNING'").fetchall()
            db.execute("UPDATE research_jobs SET status='INTERRUPTED',updated_at=? WHERE status='RUNNING'", (now(),))
        for job in interrupted:
            hermes.terminate_owned(self.research.runtime.root/'research'/job['study_id']/'jobs'/job['id'])

    def close(self):
        self.halt.set()
        for thread in self.threads:
            thread.join(timeout=3)
        with self.store.connection() as db:
            running=db.execute("SELECT id,study_id FROM research_jobs WHERE status='RUNNING'").fetchall()
        for job in running:
            hermes.terminate_owned(self.research.runtime.root/'research'/job['study_id']/'jobs'/job['id'])

    def jobs(self, study_id):
        self.research.study(study_id)
        with self.store.connection() as db:
            ids=[r[0] for r in db.execute('SELECT id FROM research_jobs WHERE study_id=? ORDER BY created_at DESC',(study_id,))]
        return [self.job(identity) for identity in ids]

    def job(self, identity):
        with self.store.connection() as db:
            row=db.execute('SELECT * FROM research_jobs WHERE id=?',(identity,)).fetchone()
        if not row:
            raise NotFoundError(identity)
        return dict(json.loads(row['body_json']),id=identity,study_id=row['study_id'],kind=row['kind'],status=row['status'],created_at=row['created_at'])

    def _update(self, identity, status=None, **updates):
        with self.store.connection() as db:
            db.execute('BEGIN IMMEDIATE')
            row=db.execute('SELECT * FROM research_jobs WHERE id=?',(identity,)).fetchone()
            body=json.loads(row['body_json']);body.update(updates)
            # Cancellation always wins a race with a model response.
            effective=row['status'] if row['status']=='CANCELLED' else status or row['status']
            db.execute('UPDATE research_jobs SET status=?,body_json=?,updated_at=? WHERE id=?',(effective,encode(body),now(),identity))

    def cancel(self, identity):
        job=self.job(identity)
        if job['status']=='RUNNING':
            self._update(identity,'CANCELLED')
        return self.job(identity)

    def submit(self, study_id, kind='analysis', max_experiments=3, max_seconds=1800,
               allowed_parameters=None, criteria=None, submission_key=None):
        self.research.study(study_id)
        if kind=='auto':
            from .research_check import assess,require
            study=self.research.study(study_id)
            require(assess(self.store.revision(study['revision_id'])['source'],study['run_config']))
        if kind not in {'analysis','auto'}:
            raise DomainValidationError('Unknown research job kind')
        if type(max_experiments) is not int or not 1<=max_experiments<=10 or type(max_seconds) is not int or not 30<=max_seconds<=7200:
            raise DomainValidationError('Research budget out of range')
        allowed=allowed_parameters or {'allocation':[.99,.9,.8,.7,.5]}
        if not isinstance(allowed,dict) or not allowed or len(allowed)>7:
            raise DomainValidationError('Allowed parameters must be a bounded map')
        for name,values in allowed.items():
            if not isinstance(values,list) or not 1<=len(values)<=20:
                raise DomainValidationError('Each parameter requires 1 to 20 allowed values')
            for value in values:self.research.validate_parameters({name:value})
        criteria=criteria or {}
        if set(criteria)-{'max_drawdown','minimum_annual_return'}:
            raise DomainValidationError('Unknown evaluation criterion')
        for key,value in criteria.items():
            import math
            if type(value) not in (float,int) or not math.isfinite(value) or not (-1<=value<=1 if key=='minimum_annual_return' else 0<value<=1):
                raise DomainValidationError('Invalid evaluation criterion')
        # Fail before making a job if Hermes has not been installed.
        hermes.executable()
        config=dict(max_experiments=max_experiments,max_seconds=max_seconds,allowed_parameters=allowed,
                    criteria=criteria,submission_key=submission_key or uuid.uuid4().hex)
        with self.store.connection() as db:
            db.execute('BEGIN IMMEDIATE')
            rows=db.execute('SELECT * FROM research_jobs WHERE study_id=?',(study_id,)).fetchall()
            existing=next((r for r in rows if json.loads(r['body_json']).get('submission_key')==config['submission_key']),None)
            if existing:
                old=json.loads(existing['body_json'])
                if existing['kind']!=kind or any(old.get(k)!=v for k,v in config.items()):
                    raise DomainValidationError('Job submission key reused for different inputs')
                identity=existing['id']
            else:
                if db.execute("SELECT 1 FROM research_jobs WHERE status='RUNNING'").fetchone():
                    raise DomainValidationError('A Hermes research job is already running')
                identity=uuid.uuid4().hex
                db.execute('INSERT INTO research_jobs VALUES (?,?,?,?,?,?,?)',
                           (identity,study_id,kind,'RUNNING',encode(dict(config,experiments=[],analyses=[],error=None)),now(),now()))
        if not existing:
            thread=threading.Thread(target=self._work,args=(identity,),daemon=True,name='research-'+identity[:8])
            self.threads.append(thread);thread.start()
        return self.job(identity)

    def _cancelled(self, identity):
        return self.halt.is_set() or self.job(identity)['status']!='RUNNING'

    @staticmethod
    def evaluate(metrics,criteria):
        if not metrics:return {'outcome':'INSUFFICIENT','checks':{}}
        checks={}
        if 'max_drawdown' in criteria:checks['max_drawdown']=metrics['max_drawdown']<criteria['max_drawdown']
        if 'minimum_annual_return' in criteria:checks['minimum_annual_return']=metrics['annual_return']>=criteria['minimum_annual_return']
        return {'outcome':('PASS' if all(checks.values()) else 'FAIL') if checks else 'OBSERVED','checks':checks}

    def _work(self, identity):
        job=self.job(identity);deadline=time.monotonic()+job['max_seconds']
        active_run=None
        try:
            # Do not analyze a partial batch as if its queued experiments had finished.
            while any(e['run'] and e['run']['status'] not in TERMINAL for e in self.research.study(job['study_id'])['experiments']):
                if self._cancelled(identity):return
                if time.monotonic()>=deadline:raise ValueError('Time budget exhausted waiting for existing experiments')
                self.halt.wait(.5)
            while not self._cancelled(identity):
                remaining=deadline-time.monotonic()
                if remaining<5:raise ValueError('Research time budget exhausted')
                report=self.research.report(job['study_id'])+'\n固定评价条件（仅历史检验）：'+encode(job['criteria'])
                response=hermes.analyze(report,self.research.runtime.root/'research'/job['study_id']/'jobs'/identity/str(len(job['analyses'])),
                    allowed=job['allowed_parameters'],timeout=min(180,int(remaining)),cancelled=lambda:self._cancelled(identity))
                if self._cancelled(identity):break
                job['analyses'].append(response)
                evidence=[e['id'] for e in self.research.study(job['study_id'])['experiments'] if e['run'] and e['run']['status'] in TERMINAL]
                self.research.add_note(job['study_id'],response['conclusion'],response['next_step'],evidence,'hermes')
                self._update(identity,analyses=job['analyses'])
                if job['kind']=='analysis' or response['decision']!='continue':
                    self._update(identity,'SUCCEEDED',stop_reason=response['decision']);return
                if len(job['experiments'])>=job['max_experiments']:
                    self._update(identity,'SUCCEEDED',stop_reason='experiment_budget_exhausted');return
                parameters=response['parameters']
                self.research.validate_parameters(parameters)
                if len(parameters)!=1 or any(k not in job['allowed_parameters'] or v not in job['allowed_parameters'][k] for k,v in parameters.items()):
                    raise ValueError('Hermes proposal must change one permitted parameter to an allowed value')
                study=self.research.study(job['study_id'])
                if any(e['parameters']==parameters for e in study['experiments']):
                    self._update(identity,'SUCCEEDED',stop_reason='duplicate_proposal');return
                experiment=self.research.create_experiment(job['study_id'],'AutoResearch '+str(len(job['experiments'])+1),response['next_step'],parameters,identity+':'+str(len(job['experiments'])))
                experiment=self.research.start(experiment['id'],self.prepare_request)
                active_run=experiment['run_id'];job['experiments'].append(experiment['id'])
                self._update(identity,experiments=job['experiments'],active_run=active_run)
                while not self._cancelled(identity):
                    run=self.store.run(active_run)
                    if run['status'] in TERMINAL:break
                    if time.monotonic()>=deadline:raise ValueError('Research time budget exhausted')
                    self.halt.wait(.5)
                if self._cancelled(identity):break
                if run['status']!='SUCCEEDED':raise ValueError('Experiment ended '+run['status']+': '+str(run.get('error')))
                result=self.research.result(experiment['id'])
                evaluation=self.evaluate(result['metrics'],job['criteria'])
                self.research.add_note(job['study_id'],'QuantRadar固定条件检查：'+encode(evaluation),'交给 Hermes 分析；检查通过不代表未来有效。',[experiment['id']],'human')
                self._update(identity,last_evaluation=evaluation,active_run=None)
                active_run=None
                # Always let Hermes analyze the final result, even at the experiment budget.
        except Exception as error:
            self._update(identity,'FAILED',error=str(error))
        finally:
            if active_run and self.store.run(active_run)['status'] not in TERMINAL:
                self.manager.stop_run(active_run)
            if self.halt.is_set():self._update(identity,'INTERRUPTED')
            elif self._cancelled(identity) and self.job(identity)['status']=='RUNNING':self._update(identity,'CANCELLED')
