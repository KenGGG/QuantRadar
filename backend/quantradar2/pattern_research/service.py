"""Single-writer bounded RD-style coordinator, outside the BulletTrade slot."""
from ..core.errors import DomainValidationError
from ..core.errors import NotFoundError
import hashlib
import json
from pathlib import Path
import threading
import time
import uuid
import csv
import os
import psutil
import optuna
import pandas as pd
from .. import hermes
from ..research import metrics
from ..storage import encode,now,TERMINAL
from .contracts import Hypothesis,ExperimentFeedback,Trace
from dataclasses import asdict
from .data import capture
from .features import compute
from .learning import rolling
from .matching import search
from .execution import source,schedule,State,decide
from .progress import progress
from .securities import SecurityCatalog

DEFAULT_SECURITIES=['600519.XSHG','000001.XSHE','600036.XSHG','000333.XSHE','601318.XSHG','600900.XSHG']


class PatternResearch:
    def __init__(self,store,runtime,prepare_request,manager):
        self.store,self.runtime,self.prepare_request,self.manager=store,runtime,prepare_request,manager
        self.catalog=SecurityCatalog(runtime)
        self.halt=threading.Event();self.thread=None;self.lock=threading.RLock()
        with store.connection() as db:
            db.execute('CREATE TABLE IF NOT EXISTS pattern_sessions (id TEXT PRIMARY KEY, body_json TEXT NOT NULL, updated_at TEXT NOT NULL)')

    def directory(self,identity):
        if len(identity)!=32 or any(c not in '0123456789abcdef' for c in identity):raise DomainValidationError('Invalid session ID')
        return self.runtime.root/'pattern-research'/identity

    def sessions(self):
        with self.store.connection() as db:
            return [dict(json.loads(r[0])) for r in db.execute('SELECT body_json FROM pattern_sessions ORDER BY updated_at DESC')]

    def get(self,identity):
        self.directory(identity)
        with self.store.connection() as db:
            row=db.execute('SELECT body_json FROM pattern_sessions WHERE id=?',(identity,)).fetchone()
        if not row:raise NotFoundError(identity)
        body=json.loads(row[0]);body['progress']=progress(body)
        return body

    def save(self,body):
        with self.store.connection() as db:
            db.execute('UPDATE pattern_sessions SET body_json=?,updated_at=? WHERE id=?',(encode(body),now(),body['id']))
        path=self.directory(body['id']);path.mkdir(parents=True,exist_ok=True)
        pending=path/'session.tmp';pending.write_text(encode(body),encoding='utf-8');pending.replace(path/'session.json')

    def update(self,identity,**values):
        with self.lock:
            body=self.get(identity);body.update(values);self.save(body);return body

    def log(self,identity,stage,message):
        with self.lock:
            body=self.get(identity)
            body.setdefault('logs',[]).append(dict(time=now(),stage=stage,message=message))
            body['stage']=stage;self.save(body)

    def create(self,config,submission_key):
        from datetime import date
        securities=config.get('securities',sorted(set(DEFAULT_SECURITIES+[config.get('seed_security','600519.XSHG')])))
        import re
        if not isinstance(securities,list) or not 2<=len(securities)<=30 or any(not re.fullmatch(r'\d{6}\.(XSHG|XSHE)',s) for s in securities):
            raise DomainValidationError('Declare 2 to 30 valid securities')
        defaults=dict(securities=sorted(set(securities)),seed_security='600519.XSHG',seed_start='2020-03-20',seed_end='2020-07-15',
                      data_start='2014-01-01',data_end='2026-10-16',development_start='2021-01-01',development_end='2023-12-29',
                      sealed_start='2024-01-01',rounds=2,initial_cash=500000,horizon=60,target_return=.15,max_drawdown=.15,
                      objective='annual_return - max_drawdown',max_seconds=7200)
        defaults['purpose']='研究指定形态的早期量价条件与持有退出策略'
        if set(config)-set(defaults):raise DomainValidationError('Unknown research setting')
        defaults.update(config);defaults['securities']=sorted(set(securities))
        c=defaults
        if c['seed_security'] not in securities:raise DomainValidationError('Seed must be in declared pool')
        try:
            dates=[date.fromisoformat(c[k]) for k in ['data_start','seed_start','seed_end','development_start','development_end','sealed_start','data_end']]
        except (TypeError, ValueError) as error:
            raise DomainValidationError("Research dates must use YYYY-MM-DD") from error
        if not dates[0]<=dates[1]<dates[2]<dates[3]<dates[4]<dates[5]<=dates[6]:raise DomainValidationError('Invalid temporal boundaries')
        if type(c['rounds']) is not int or not 2<=c['rounds']<=6:raise DomainValidationError('Round budget must be 2 to 6')
        if c['objective']!='annual_return - max_drawdown':raise DomainValidationError('Objective is frozen')
        if not 0<c['target_return']<2 or not 0<c['max_drawdown']<1 or not 2<=c['horizon']<=252:raise DomainValidationError('Invalid target label')
        if not 30<=c['max_seconds']<=28800 or not 0<c['initial_cash']<=1e9:raise DomainValidationError('Invalid resource budget')
        hermes.executable()
        with self.lock,self.store.connection() as db:
            for row in db.execute('SELECT body_json FROM pattern_sessions'):
                old=json.loads(row[0])
                if old['submission_key']==submission_key:
                    if old['config']!=c:raise DomainValidationError('Submission key reused with different settings')
                    return old
                if old['status']=='RUNNING':raise DomainValidationError('A pattern research session is already running')
            identity=uuid.uuid4().hex
            body=dict(id=identity,submission_key=submission_key,config=c,status='DRAFT',stage='TARGET',
                      created_at=now(),rounds=[],logs=[],error=None,elapsed_seconds=0)
            db.execute('INSERT INTO pattern_sessions VALUES (?,?,?)',(identity,encode(body),now()))
        self.save(body)
        return body

    def recover(self):
        with self.store.connection() as db:
            db.execute("BEGIN IMMEDIATE")
            self.recover_sessions(db)

    def recover_sessions(self, db, starting=False):
        for record in db.execute("SELECT body_json FROM pattern_sessions").fetchall():
            session = json.loads(record[0])
            if session["status"] != "RUNNING":
                continue
            owner = session.get("owner")
            alive = False
            if owner:
                try:
                    alive = abs(psutil.Process(owner["pid"]).create_time() - owner["created"]) < .001
                except psutil.NoSuchProcess:
                    pass
                except psutil.AccessDenied:
                    alive = True
            if alive:
                if starting:
                    raise DomainValidationError("A research coordinator already owns a running session")
                continue
            session["status"] = "INTERRUPTED"
            db.execute("UPDATE pattern_sessions SET body_json=?,updated_at=? WHERE id=?",
                       (encode(session), now(), session["id"]))

    def start(self,identity):
        with self.lock:
            if self.thread and self.thread.is_alive():raise DomainValidationError('Coordinator is busy')
            body=self.get(identity)
            if body['status']=='SUCCEEDED':return body
            with self.store.connection() as db:
                db.execute('BEGIN IMMEDIATE')
                self.recover_sessions(db, starting=True)
                body.update(status='RUNNING',error=None,owner=dict(pid=os.getpid(),created=psutil.Process().create_time()))
                db.execute('UPDATE pattern_sessions SET body_json=?,updated_at=? WHERE id=?',(encode(body),now(),identity))
            self.halt.clear()
            self.thread=threading.Thread(target=self.work,args=(identity,),daemon=True,name='pattern-research')
            self.thread.start()
        return self.get(identity)

    def stop(self,identity):
        body=self.update(identity,status='STOPPED')
        # Owned active account is stopped explicitly, then reconciled on resume.
        for row in body['rounds']:
            if row.get('run_id') and self.store.run(row['run_id'])['status'] not in TERMINAL:
                self.manager.stop_run(row['run_id'])
        return self.get(identity)

    def close(self):
        self.halt.set()
        if self.thread:self.thread.join(timeout=3)

    def check(self,identity):
        body=self.get(identity)
        if self.halt.is_set() or body['status']!='RUNNING':raise InterruptedError('Research stopped')
        if body['elapsed_seconds']+time.monotonic()-self.began>body['config']['max_seconds']:
            raise TimeoutError('Research time budget exhausted')

    def submit(self,identity,key,revision,config):
        """Run ID and session link commit atomically; a retry finds this exact run."""
        run_id=hashlib.sha256((identity+':'+key).encode()).hexdigest()[:32]
        request=self.prepare_request(dict(config,revision_id=revision))
        with self.store.connection() as db:
            db.execute('BEGIN IMMEDIATE')
            previous=db.execute('SELECT request_json,revision_id FROM runs WHERE id=?',(run_id,)).fetchone()
            if previous:
                clean=lambda value:{k:v for k,v in value.items() if k!='data_check'}
                if clean(self.store.unpack_request(json.loads(previous[0])))!=clean(request) or previous[1]!=revision:raise ValueError('Run idempotency conflict')
            else:
                db.execute("INSERT INTO runs(id,revision_id,request_json,status,created_at) VALUES (?,?,?,'QUEUED',?)",(run_id,revision,self.store.pack_request(request),now()))
        return run_id

    def wait(self,identity,run_id):
        while True:
            self.check(identity);run=self.store.run(run_id)
            if run['status'] in TERMINAL:
                if run['status']!='SUCCEEDED':raise ValueError('BulletTrade '+run['status']+': '+str(run['error']))
                result=metrics(self.runtime.run_dir(run_id)/'daily_records.csv')
                native=json.loads((self.runtime.run_dir(run_id)/'metrics.json').read_text(encoding='utf-8'))['metrics']
                result['closed_trades']=int(native.get('交易盈利次数',0))+int(native.get('交易亏损次数',0))
                result['eligible']=result['closed_trades']>=10 and result['max_drawdown']<=.3
                result['run_id']=run_id
                return result
            self.halt.wait(.5)

    def work(self,identity):
        self.began=time.monotonic()
        try:
            self._work(identity)
        except InterruptedError:
            if self.get(identity)['status']=='RUNNING':self.update(identity,status='INTERRUPTED')
        except Exception as error:
            if self.get(identity)['status']=='RUNNING' or (self.get(identity)['status']=='SUCCEEDED' and self.get(identity)['stage']=='OUTPUT'):
                self.update(identity,status='FAILED',error=str(error))
                self.log(identity,'ERROR',str(error))
        finally:
            body=self.get(identity)
            self.update(identity,elapsed_seconds=body['elapsed_seconds']+time.monotonic()-self.began)

    def recover_trial(self,identity,row):
        """Resume a definitively failed/cancelled account as an explicit retry.

        Completed/running accounts keep their identity. A retry has its own trial
        and account, preserves prior failures, and consumes the bounded budget.
        """
        if not row.get('run_id') or row.get('metrics'):return row
        run=self.store.run(row['run_id'])
        if run['status'] not in {'FAILED','CANCELLED','INTERRUPTED'}:return row
        prior=row.get('prior_attempts',[])
        if len(prior)>=2:raise ValueError('Account retry budget exhausted; prior failures retained')
        study=optuna.load_study(study_name=row['study'],storage='sqlite:///'+str(self.directory(identity)/'optuna.sqlite3'))
        old=study.trials[row['trial']]
        if old.state==optuna.trial.TrialState.RUNNING:study.tell(old.number,state=optuna.trial.TrialState.FAIL)
        study.enqueue_trial(old.params)
        retry=study.ask()
        for name,distribution in old.distributions.items():
            if isinstance(distribution,optuna.distributions.IntDistribution):
                retry.suggest_int(name,distribution.low,distribution.high,step=distribution.step,log=distribution.log)
            elif isinstance(distribution,optuna.distributions.FloatDistribution):
                retry.suggest_float(name,distribution.low,distribution.high,step=distribution.step,log=distribution.log)
            else:raise ValueError('Unsupported retry distribution')
        row=dict(row,prior_attempts=prior+[dict(run_id=row['run_id'],trial=old.number,status=run['status'])],
                 trial=retry.number,run_id=None,status='PROPOSED',attempt=len(prior)+1)
        body=self.get(identity);body['rounds'][row['number']]=row;self.save(body)
        return row

    def _work(self,identity):
        c=self.get(identity)['config'];directory=self.directory(identity)
        self.log(identity,'DATA','固定会话行情，复用现有只读数据适配')
        panel,data_info=capture(self.runtime,c['securities'],c['data_start'],c['data_end'],directory/'data')
        self.check(identity)
        # No post-development data reaches matching, training, proposal or feedback.
        development={s:f.loc[:c['development_end']] for s,f in panel.items()}
        seed=development[c['seed_security']].loc[c['seed_start']:c['seed_end'],'close']
        self.log(identity,'MATCH','正在按证券独立检索指定形态')
        matches=search(seed.to_numpy(),development,limit=10,minimum_return=c['target_return'])
        self.update(identity,data=data_info,matches=matches,seed_bars=len(seed))
        self.log(identity,'MATCH',f'STUMPY逐证券检索完成，共{sum(map(len,matches.values()))}个非重叠结果窗口')
        if not self.get(identity).get('revision_id'):
            strategy=self.store.save_strategy('自动研究 '+identity[:8],source(c['securities']))
            self.update(identity,revision_id=strategy['revision_id'])
        revision=self.get(identity)['revision_id']
        previous={}
        for n in range(c['rounds']):
            self.update(identity,active_iteration=n+1)
            self.check(identity);body=self.get(identity)
            row=body['rounds'][n] if n<len(body['rounds']) else None
            if row is not None:row=self.recover_trial(identity,row)
            if row and row.get('metrics'):
                previous=row;continue
            if row is None:
                self.log(identity,'MODEL',f'第{n+1}轮：真实模型根据开发证据提出假设')
                response_path=directory/'model'/str(n)/'response.json'
                if response_path.exists():response=json.loads(response_path.read_text(encoding='utf-8'))
                else:
                    response=hermes.analyze(encode(dict(task='提出下一轮可检验的特征/模型/退出家族假设。至少比较两轮，只有证据不足或无合法方向才停止；parameters可选feature_set/model/exit。具体数字由Optuna选择。',
                        target=dict(horizon=c['horizon'],target_return=c['target_return'],max_drawdown=c['max_drawdown'],purpose=c['purpose']),
                        development_period=[c['development_start'],c['development_end']],
                        matching_counts={s:len(rows) for s,rows in matches.items()},
                        parent={k:previous.get(k) for k in ['number','hypothesis','direction','rules','metrics','objective','feedback']} if previous else {})),directory/'model'/str(n),
                        allowed=dict(feature_set=['price','volume','all'],model=['tree','hist'],exit=['fixed','ma','trailing']),
                        timeout=max(1,min(180,int(c['max_seconds']-self.get(identity)['elapsed_seconds']-time.monotonic()+self.began))),
                        cancelled=lambda:self.halt.is_set() or self.get(identity)['status']!='RUNNING' or
                            self.get(identity)['elapsed_seconds']+time.monotonic()-self.began>c['max_seconds'])
                    response_path.write_text(encode(response),encoding='utf-8')
                if response['decision']!='continue':
                    self.update(identity,status='PAUSED_MODEL',error='Model declined further experiments',last_response=response);return
                direction=dict(feature_set='all',model='tree',exit='fixed');direction.update(response['parameters'])
                allowed=dict(feature_set=['price','volume','all'],model=['tree','hist'],exit=['fixed','ma','trailing'])
                if set(direction)!=set(allowed) or any(direction[k] not in allowed[k] for k in direction):raise ValueError('Invalid model research direction')
                study=optuna.create_study(study_name=f'{identity}-{n}',direction='maximize',
                    storage='sqlite:///'+str(directory/'optuna.sqlite3'),load_if_exists=True,sampler=optuna.samplers.TPESampler(seed=17+n))
                for orphan in study.get_trials(states=(optuna.trial.TrialState.RUNNING,)):
                    # No saved round owns this trial: ask completed before the
                    # coordinator checkpoint, and no account was submitted.
                    study.tell(orphan.number,state=optuna.trial.TrialState.FAIL)
                # One study per outer hypothesis; parameter meaning never changes.
                trial=study.ask()
                rule=dict(exit=direction['exit'],threshold=trial.suggest_float('threshold',.35,.7),
                          hold=trial.suggest_int('hold',10,40,step=10),trail=trial.suggest_float('trail',.04,.12),
                          max_hold=90,max_positions=3,allocation=.9,cooldown=5,max_wait=3)
                depth=trial.suggest_int('depth',2,4)
                row=dict(number=n,parent=n-1 if n else None,hypothesis=response['next_step'],model_call=response,
                         direction=direction,rules=rule,depth=depth,trial=trial.number,study=study.study_name,status='PROPOSED')
                hypothesis=Hypothesis(response['next_step'],response['conclusion'])
                row['hypothesis_contract']=asdict(hypothesis)
                body=self.get(identity);body['rounds'].append(row);self.save(body)
            direction=row['direction']
            self.log(identity,'FEATURE',f'第{n+1}轮：构造已选择的量价特征与成熟标签')
            all_features=list(compute(next(iter(development.values()))).columns)
            feature_names=[f for f in all_features if (direction['feature_set']=='all' or
                           (f.startswith('V') if direction['feature_set']=='volume' else not f.startswith('V')))]
            self.log(identity,'TRAIN',f'第{n+1}轮：{direction["model"]}滚动训练，标签按到期时点截断')
            model_config=dict(horizon=c['horizon'],target_return=c['target_return'],max_drawdown=c['max_drawdown'],
                              features=feature_names,model=direction['model'],depth=row['depth'],
                              predict_start=c['development_start'],predict_end=c['development_end'],
                              exclude_train=[c['seed_security'],c['securities'][-1]],
                              pattern_query=seed.astype(float).tolist(),pattern_pre_window=30)
            prediction=rolling(development,model_config,directory/'predictions')
            if not prediction['prediction_count']:raise ValueError('No mature rolling predictions')
            predictions=json.loads((Path(prediction['path'])/'predictions.json').read_bytes())
            run_config=dict(start_date=c['development_start'],end_date=c['development_end'],initial_cash=c['initial_cash'],
                            benchmark=c['seed_security'],reference_date=c['data_end'],data_mode='prepared',
                            extras=dict(rules=row['rules'],schedule=schedule(development,predictions)))
            self.log(identity,'BACKTEST',f'第{n+1}轮：提交既有BulletTrade FIFO，预测缓存命中={prediction["cache_hit"]}')
            key='round-'+str(n)+(('-retry-'+str(row['attempt'])) if row.get('attempt') else '')
            run_id=self.submit(identity,key,revision,run_config)
            row.update(run_id=run_id,prediction=prediction,status='BACKTEST')
            body=self.get(identity);body['rounds'][n]=row;self.save(body)
            result=self.wait(identity,run_id)
            objective=result['annual_return']-result['max_drawdown']
            study=optuna.load_study(study_name=row['study'],storage='sqlite:///'+str(directory/'optuna.sqlite3'))
            trial=study.trials[row['trial']]
            if trial.state==optuna.trial.TrialState.RUNNING:study.tell(row['trial'],objective)
            feedback=ExperimentFeedback(
                reason='扣成本开发成绩；不代表前瞻有效性',decision=objective>previous.get('objective',float('-inf')),
                code_change_summary=encode(direction))
            row.update(metrics=result,objective=objective,status='COMPLETE',feedback=asdict(feedback))
            body=self.get(identity);body['rounds'][n]=row;self.save(body);previous=row
            self.log(identity,'FEEDBACK',f'第{n+1}轮完成，真实run_id={run_id}，开发目标值={objective:.4f}')
        self.log(identity,'VALIDATION','自动迭代完成，冻结开发候选，比较退出与普通趋势基线')
        self.finalize(identity,panel,revision)

    def finalize(self,identity,panel,revision):
        body=self.get(identity);c=body['config'];directory=self.directory(identity)
        eligible=[r for r in body['rounds'] if r['metrics'].get('eligible',False)]
        best=max(eligible or body['rounds'],key=lambda r:r['objective'])
        if not body.get('frozen_candidate'):
            self.update(identity,frozen_candidate=dict(round=best['number'],rules=best['rules'],
                prediction=best['prediction'],frozen_at=now(),development_eligible=bool(eligible)),validation={})
        frozen=self.get(identity)['frozen_candidate']
        development={s:f.loc[:c['development_end']] for s,f in panel.items()}
        predictions=json.loads((Path(frozen['prediction']['path'])/'predictions.json').read_bytes())
        dev_schedule=schedule(development,predictions)
        configs={}
        for family in ['fixed','ma','trailing']:
            configs['exit_'+family]=dict(rules=dict(frozen['rules'],exit=family),schedule=dev_schedule)
        # Controlled feature ablation uses the first round's exact trade settings.
        ablation_config=dict(body['rounds'][0]['prediction']['config'],features=list(compute(next(iter(development.values()))).columns))
        ablation=rolling(development,ablation_config,directory/'predictions')
        ablation_rows=json.loads((Path(ablation['path'])/'predictions.json').read_bytes())
        configs['controlled_all_features']=dict(rules=body['rounds'][0]['rules'],schedule=schedule(development,ablation_rows))
        baseline={}
        for s,frame in development.items():
            for i in range(60,len(frame)-1):
                day=str(frame.index[i].date());execution=str(frame.index[i+1].date())
                if not c['development_start']<=execution<=c['development_end']:continue
                history=frame.iloc[:i+1]
                score=float(history.close.iloc[-1]>history.close.tail(60).mean() and history.close.iloc[-1]>history.close.iloc[-21])
                baseline.setdefault(execution,{})[s]=dict(as_of=day,trained_until='1990-01-01',
                    score=score,close=float(history.close.iloc[-1]),ma=float(history.close.tail(20).mean()))
        configs['trend_baseline']=dict(rules=dict(frozen['rules'],threshold=.5,exit='ma'),schedule=baseline)
        for name,extras in configs.items():
            self.check(identity)
            if self.get(identity)['validation'].get(name,{}).get('metrics'):continue
            run_id=self.submit(identity,name,revision,dict(start_date=c['development_start'],end_date=c['development_end'],
                initial_cash=c['initial_cash'],benchmark=c['seed_security'],reference_date=c['data_end'],data_mode='prepared',extras=extras))
            self.log(identity,'VALIDATION',f'{name}真实账户 {run_id}，复用历史预测')
            result=self.wait(identity,run_id)
            with self.lock:
                body=self.get(identity);body['validation'][name]=dict(run_id=run_id,metrics=result);self.save(body)
        # Final choice is entirely determined before reading sealed account results.
        body=self.get(identity)
        exit_keys=[k for k in configs if k.startswith('exit_')]
        eligible_exits=[k for k in exit_keys if body['validation'][k]['metrics'].get('eligible',False)]
        chosen=max(eligible_exits or exit_keys,key=lambda k:body['validation'][k]['metrics']['annual_return']-body['validation'][k]['metrics']['max_drawdown'])
        if not body.get('sealed_choice'):
            self.update(identity,sealed_choice=dict(name=chosen,rules=configs[chosen]['rules'],frozen_at=now()))
        chosen_rules=self.get(identity)['sealed_choice']['rules']
        sealed_config=dict(frozen['prediction']['config'],predict_start=c['sealed_start'],predict_end=c['data_end'])
        self.log(identity,'VALIDATION','冻结后滚动封存评估：不将封存结果交给模型或Optuna')
        sealed_prediction=rolling(panel,sealed_config,directory/'predictions')
        sealed_rows=json.loads((Path(sealed_prediction['path'])/'predictions.json').read_bytes())
        sealed_schedule=schedule(panel,sealed_rows)
        sealed_trend={}
        for s,frame in panel.items():
            for i in range(60,len(frame)-1):
                day=str(frame.index[i].date());execution=str(frame.index[i+1].date())
                if execution<c['sealed_start']:continue
                history=frame.iloc[:i+1]
                sealed_trend.setdefault(execution,{})[s]=dict(as_of=day,trained_until='1990-01-01',
                    score=float(history.close.iloc[-1]>history.close.tail(60).mean() and history.close.iloc[-1]>history.close.iloc[-21]),
                    close=float(history.close.iloc[-1]),ma=float(history.close.tail(20).mean()))
        for name,sched in [('sealed',sealed_schedule),('security_holdout',
            {d:{s:r for s,r in rows.items() if s==c['securities'][-1]} for d,rows in sealed_schedule.items()}),('sealed_trend_baseline',sealed_trend)]:
            self.check(identity)
            if self.get(identity)['validation'].get(name,{}).get('metrics'):continue
            run_id=self.submit(identity,name,revision,dict(start_date=c['sealed_start'],end_date=c['data_end'],
                initial_cash=c['initial_cash'],benchmark=c['seed_security'],reference_date=c['data_end'],data_mode='prepared',
                extras=dict(rules=dict(chosen_rules,threshold=.5,exit='ma') if name=='sealed_trend_baseline' else chosen_rules,schedule=sched)))
            self.log(identity,'VALIDATION',f'{name}真实账户 {run_id}')
            result=self.wait(identity,run_id)
            with self.lock:
                body=self.get(identity);body['validation'][name]=dict(run_id=run_id,metrics=result);self.save(body)
        self.log(identity,'OUTPUT','对照与封存账户已完成，生成冻结模型扫描和研究导出包')
        # Scan uses the latest lawful rolling model, never overwrites its history.
        import joblib
        fold=sealed_prediction['folds'][-1]
        model=joblib.load(Path(sealed_prediction['path'])/(fold['model_id']+'.joblib'))
        scan=[]
        for s,frame in panel.items():
            features=compute(frame)
            score=float(model.predict_proba(features[sealed_config['features']].tail(1))[0,1])
            obs=dict(score=score,close=float(frame.close.iloc[-1]),ma=float(frame.close.tail(20).mean()))
            action,state=decide(State(),obs,chosen_rules,held=False)
            scan.append(dict(security=s,as_of=str(frame.index[-1].date()),earliest_execution_time='next_actual_tradable_session',
                score=score,action=action,model_id=fold['model_id'],trained_until=fold['trained_until'],
                label_available_until=fold['label_available_until'],data_identity=sealed_prediction['cache_id']))
        body=self.get(identity)
        baseline_value=body['validation']['trend_baseline']['metrics']['annual_return']-body['validation']['trend_baseline']['metrics']['max_drawdown']
        selected_value=body['validation'][chosen]['metrics']['annual_return']-body['validation'][chosen]['metrics']['max_drawdown']
        sealed_metrics=body['validation']['sealed']['metrics']
        sealed_trend_metrics=body['validation']['sealed_trend_baseline']['metrics']
        evidence_pass=(frozen.get('development_eligible',False) and bool(eligible_exits) and selected_value>baseline_value and sealed_metrics['annual_return']>0 and sealed_metrics.get('eligible',False)
                       and sealed_metrics['annual_return']-sealed_metrics['max_drawdown']>
                       sealed_trend_metrics['annual_return']-sealed_trend_metrics['max_drawdown'])
        conclusion='候选通过当前有限研究条件，仍需前瞻验证' if evidence_pass else '未发现可确认的稳定优势；保留全部失败与对照结果'
        self.update(identity,scan=scan,conclusion=conclusion,sealed_prediction=sealed_prediction,
            qualification=dict(formal_performance='limited_historical_simulation',
                formal_account_result=None,minimum_closed_trades=10,
                costs=dict(open_commission=.0003,close_commission=.0003,min_commission=5,close_tax=.001,fixed_slippage=.001,
                           convention='fixed research assumptions across all comparisons; not a historical tax schedule'),
                limitations=['固定存续证券池存在幸存者偏差','历史ST与精确涨跌停资格未获完整验证','封存为流程隔离的历史检验，非真实未来样本'],
                deployable=False),stage='OUTPUT')
        self.export(identity,finalizing=True)
        self.update(identity,status='SUCCEEDED')
        self.log(identity,'COMPLETE',conclusion)

    def export(self,identity,finalizing=False):
        body=self.get(identity);directory=self.directory(identity)
        if finalizing and body['status']=='RUNNING' and body['stage']=='OUTPUT':
            # Publish success only after the ZIP closes. Its frozen metadata
            # describes the completed artifact, without prematurely updating DB.
            body.update(status='SUCCEEDED',stage='COMPLETE')
            body['progress']=progress(body)
        elif body['status']!='SUCCEEDED':
            raise DomainValidationError('Complete the research session before exporting its frozen package')
        trace=Trace()
        for row in body['rounds']:
            if row.get('metrics'):
                feedback=dict(row['feedback'])
                if isinstance(feedback.get('code_change_summary'),dict):feedback['code_change_summary']=encode(feedback['code_change_summary'])
                trace.record(dict(row,hypothesis=Hypothesis(row['hypothesis'],row['model_call']['conclusion'])),ExperimentFeedback(**feedback))
        body['trace_parents']=[list(p) for p in trace.dag_parent]
        package={k:body.get(k) for k in ['id','config','data','rounds','frozen_candidate','sealed_choice','validation','scan','conclusion','qualification']}
        (directory/'research-export.json').write_text(encode(package),encoding='utf-8')
        (directory/'strategy.py').write_text(self.store.revision(body['revision_id'])['source'],encoding='utf-8')
        lines=['# 自动研究结果',body.get('conclusion','未完成'),'','## 原始实验']
        for r in body['rounds']:
            lines.extend([f'### 第{r["number"]+1}轮',r['hypothesis'],f'模型会话：{r["model_call"]["session_id"]}',
                          f'BulletTrade run_id：{r.get("run_id")}',encode(r.get('metrics',{}))])
        lines.extend(['','## 限制',encode(body.get('qualification',{}))])
        (directory/'REPORT.md').write_text('\n\n'.join(lines),encoding='utf-8')
        import zipfile
        target=directory/'research-export.zip'
        with zipfile.ZipFile(target,'w',compression=zipfile.ZIP_DEFLATED) as archive:
            for name in ['research-export.json','REPORT.md','strategy.py']:
                if (directory/name).exists():archive.write(directory/name,name)
            archive.writestr('session.json',encode(body))
            for path in sorted((directory/'data').glob('*')):
                if path.is_file():archive.write(path,'data/'+path.name)
            for path in sorted((directory/'predictions').rglob('*')):
                if path.is_file():archive.write(path,str(path.relative_to(directory)))
            for path in sorted((directory/'model').rglob('*')):
                if path.is_file() and path.suffix in ['.json','.jsonl','.txt']:archive.write(path,str(path.relative_to(directory)))
            run_ids={r['run_id'] for r in body['rounds'] if r.get('run_id')}
            run_ids.update(r['run_id'] for r in body.get('validation',{}).values())
            datasets={};run_datasets={}
            for run_id in sorted(run_ids):
                for path in sorted(self.runtime.run_dir(run_id).glob('*')):
                    if path.is_file() and path.suffix in ['.csv','.json','.py']:archive.write(path,'runs/'+run_id+'/'+path.name)
                prepared=self.runtime.run_dir(run_id)/'prepared'
                if (prepared/'dataset-manifest.json').exists():
                    manifest=json.loads((prepared/'dataset-manifest.json').read_bytes());digest=manifest['sha256']
                    run_datasets[run_id]=digest
                    if digest not in datasets:
                        datasets[digest]=True
                        archive.write(prepared/'dataset.json','prepared/'+digest+'/dataset.json')
                    archive.write(prepared/'dataset-manifest.json','runs/'+run_id+'/prepared/dataset-manifest.json')
            archive.writestr('prepared/run-datasets.json',encode(run_datasets))
        return target

    def view(self,identity):
        body=self.get(identity);directory=self.directory(identity)
        data_file=directory/'data/market.json'
        result=dict(candles=[],equity=[],feature_importance=[],samples=[])
        names=self.catalog.cached()
        result['security_names']={s:names[s] for s in body['config']['securities'] if s in names}
        if data_file.exists():
            from ..prepared import decode_frame
            market=json.loads(data_file.read_bytes())
            seed=body['config']['seed_security']
            frame=decode_frame(market['frames'][seed])
            year=body['config']['seed_start'][:4]
            visible=frame.loc[year+'-01-01':year+'-12-31']
            result['candles']=[dict(date=str(d.date()),**{k:float(r[k]) for k in ['open','high','low','close','volume']}) for d,r in visible.iterrows()]
            for security,rows in body.get('matches',{}).items():
                f=decode_frame(market['frames'][security])
                for r in rows[:1]:
                    result['samples'].append(dict(security=security,name=names.get(security),**r,
                        close=f.close.iloc[r['start']:r['end']+1].astype(float).tolist()))
        completed=[r for r in body['rounds'] if r.get('metrics')]
        if completed:
            eligible=[r for r in completed if r['metrics'].get('eligible',False)]
            best=max(eligible or completed,key=lambda r:r['objective'])
            path=self.runtime.run_dir(best['run_id'])/'daily_records.csv'
            if path.exists():
                with path.open(encoding='utf-8-sig') as f:
                    result['equity']=[dict(date=r['date'][:10],strategy=float(r['returns_pct']),benchmark=float(r['benchmark_returns_pct'] or 0)) for r in csv.DictReader(f)]
            prediction=best['prediction']
            import joblib
            model_files=[Path(prediction['path'])/(prediction['folds'][-1]['model_id']+'.joblib')] if prediction['folds'] else []
            if model_files:
                model=joblib.load(model_files[-1])[-1]
                if hasattr(model,'feature_importances_'):
                    result['feature_importance']=sorted([dict(name=name,value=float(v)) for name,v in zip(prediction['config']['features'],model.feature_importances_)],key=lambda r:-r['value'])[:10]
        return result
