"""Personal research records, Markdown handoff and existing backtest execution."""
from .core.errors import DomainValidationError
from .core.errors import NotFoundError
import csv
import hashlib
import json
import math
import re
import statistics
import uuid
from pathlib import Path
from .storage import encode, now


def metrics(path):
    with Path(path).open(encoding='utf-8-sig', newline='') as stream:
        rows = list(csv.DictReader(stream))
    if not rows:
        raise ValueError('Daily results are empty')
    returns, dates, years = [], [], {}
    previous = peak = nav = 1.0
    drawdown = 0.0
    for row in rows:
        date = row['date'][:10]
        if dates and date <= dates[-1]:
            raise ValueError('Daily dates must be unique and increasing')
        current = 1 + float(row['returns_pct']) / 100
        if not math.isfinite(current) or current <= 0:
            raise ValueError('Invalid daily net value')
        value = current / previous - 1
        returns.append(value); dates.append(date)
        years[date[:4]] = years.get(date[:4], 1.0) * (1 + value)
        nav = previous = current
        peak = max(peak, nav); drawdown = max(drawdown, 1 - nav / peak)
    annual = nav ** (250 / len(returns)) - 1
    if not math.isfinite(annual):raise ValueError('Annualized result is not finite')
    volatility = statistics.stdev(returns) * math.sqrt(250) if len(returns) > 1 else None
    return dict(version=1, total_return=nav - 1, annual_return=annual,
                max_drawdown=drawdown, volatility=volatility,
                sharpe=(annual - .04) / volatility if volatility else None,
                calmar=annual / drawdown if drawdown else None,
                yearly_returns={k: v - 1 for k, v in years.items()},
                trading_days=len(returns), start=dates[0], end=dates[-1],
                annualization_days=250, risk_free_rate=.04,
                annual_return_extrapolated=len(returns)<250,
                evidence_kind='historical_backtest')


class Research:
    def __init__(self, store, runtime):
        self.store, self.runtime = store, runtime
        with store.connection() as db:
            db.executescript('''
                CREATE TABLE IF NOT EXISTS research_studies (
                    id TEXT PRIMARY KEY, body_json TEXT NOT NULL,
                    created_at TEXT NOT NULL, updated_at TEXT NOT NULL);
                CREATE TABLE IF NOT EXISTS research_experiments (
                    id TEXT PRIMARY KEY, study_id TEXT NOT NULL REFERENCES research_studies(id),
                    body_json TEXT NOT NULL, run_id TEXT UNIQUE REFERENCES runs(id),
                    submission_key TEXT NOT NULL, created_at TEXT NOT NULL,
                    UNIQUE(study_id, submission_key));
            ''')

    def create_study(self, title, question, hypothesis, revision_id, run_config):
        if not all(v.strip() for v in [title, question, hypothesis]):
            raise DomainValidationError('Title, question and hypothesis are required')
        self.store.revision(revision_id)
        body = dict(title=title, question=question, hypothesis=hypothesis,
                    revision_id=revision_id, run_config=run_config, notes=[])
        identity, timestamp = uuid.uuid4().hex, now()
        with self.store.connection() as db:
            db.execute('INSERT INTO research_studies VALUES (?,?,?,?)', (identity, encode(body), timestamp, timestamp))
        return self.study(identity)

    def studies(self):
        with self.store.connection() as db:
            rows = db.execute('SELECT * FROM research_studies ORDER BY created_at DESC').fetchall()
        return [dict(json.loads(r['body_json']), id=r['id'], created_at=r['created_at']) for r in rows]

    def study(self, identity):
        with self.store.connection() as db:
            row = db.execute('SELECT * FROM research_studies WHERE id=?', (identity,)).fetchone()
            if not row:
                raise NotFoundError(identity)
            experiments = db.execute('SELECT * FROM research_experiments WHERE study_id=? ORDER BY created_at,rowid', (identity,)).fetchall()
        return dict(json.loads(row['body_json']), id=identity,
                    experiments=[self._experiment(r) for r in experiments])

    def update_text(self, identity, title, question, hypothesis):
        if not all(v.strip() for v in [title,question,hypothesis]):
            raise DomainValidationError('Research text must not be blank')
        with self.store.connection() as db:
            db.execute('BEGIN IMMEDIATE')
            row=db.execute('SELECT body_json FROM research_studies WHERE id=?',(identity,)).fetchone()
            if not row:raise NotFoundError(identity)
            body=json.loads(row[0]);body.update(title=title,question=question,hypothesis=hypothesis)
            db.execute('UPDATE research_studies SET body_json=?,updated_at=? WHERE id=?',(encode(body),now(),identity))
        return self.study(identity)

    def attach(self, identity, run_id):
        experiment=self.experiment(identity);study=self.study(experiment['study_id'])
        run=self.store.run(run_id)
        if run['revision_id']!=study['revision_id']:
            raise DomainValidationError('Run uses a different strategy revision')
        fixed=study['run_config']
        for key in ['start_date','end_date','frequency','initial_cash','benchmark','reference_date','data_requirements']:
            if run['request'].get(key)!=fixed.get(key):raise DomainValidationError('Run configuration differs: '+key)
        if run['request'].get('extras',{})!=dict(fixed.get('extras',{}),**experiment['parameters']):
            raise DomainValidationError('Run parameters differ')
        with self.store.connection() as db:
            db.execute('BEGIN IMMEDIATE')
            current=db.execute('SELECT run_id FROM research_experiments WHERE id=?',(identity,)).fetchone()[0]
            if current and current!=run_id:raise DomainValidationError('Experiment already has a run')
            other=db.execute('SELECT id FROM research_experiments WHERE run_id=? AND id!=?',(run_id,identity)).fetchone()
            if other:raise DomainValidationError('Run is already associated with an experiment')
            db.execute('UPDATE research_experiments SET run_id=? WHERE id=?',(run_id,identity))
        return self.experiment(identity)

    def _experiment(self, row):
        return dict(json.loads(row['body_json']), id=row['id'], study_id=row['study_id'],
                    run_id=row['run_id'], created_at=row['created_at'],
                    run=self.store.run(row['run_id']) if row['run_id'] else None)

    def experiment(self, identity):
        with self.store.connection() as db:
            row = db.execute('SELECT * FROM research_experiments WHERE id=?', (identity,)).fetchone()
        if not row:
            raise NotFoundError(identity)
        return self._experiment(row)

    @staticmethod
    def validate_parameters(parameters):
        if set(parameters) - {'allocation', 'bias_n', 'momentum_n', 'slope_n', 'efficiency_n', 'weights', 'switch_ratio'}:
            raise DomainValidationError('Unknown ETF research parameter')
        for name, value in parameters.items():
            if name.endswith('_n'):
                if type(value) is not int or not 2 <= value <= 252:
                    raise DomainValidationError('Window must be an integer between 2 and 252')
            elif name == 'weights':
                if not isinstance(value, list) or len(value) != 3 or any(type(v) not in (int, float) or not math.isfinite(v) or v < 0 for v in value) or not math.isclose(sum(value), 1):
                    raise DomainValidationError('Weights must sum to one')
            elif type(value) not in (int, float) or not math.isfinite(value) or not (0 < value <= 1 if name == 'allocation' else 1 <= value <= 5):
                raise DomainValidationError('Invalid ' + name)

    def create_experiment(self, study_id, label, reason, parameters, submission_key):
        self.study(study_id); self.validate_parameters(parameters)
        if not all(v.strip() for v in [label, reason, submission_key]):
            raise DomainValidationError('Label, reason and submission key are required')
        body = dict(label=label, reason=reason, parameters=parameters)
        with self.store.connection() as db:
            db.execute('BEGIN IMMEDIATE')
            row = db.execute('SELECT * FROM research_experiments WHERE study_id=? AND submission_key=?', (study_id, submission_key)).fetchone()
            if row:
                if json.loads(row['body_json']) != body:
                    raise DomainValidationError('Submission key already used for different inputs')
                identity = row['id']
            else:
                identity = uuid.uuid4().hex
                db.execute('INSERT INTO research_experiments VALUES (?,?,?,NULL,?,?)', (identity, study_id, encode(body), submission_key, now()))
        return self.experiment(identity)

    def start(self, identity, prepare_request):
        experiment = self.experiment(identity)
        if experiment['run_id']:
            return experiment
        study = self.study(experiment['study_id'])
        from .research_check import assess,require
        require(assess(self.store.revision(study['revision_id'])['source'],study['run_config']))
        revision_id = study['revision_id']
        source = self.store.revision(revision_id)['source']
        if experiment['parameters'] and not all(v in source for v in ['context.params', 'Unknown research parameter']):
            raise DomainValidationError('Revision lacks the ETF research extras contract')
        config = dict(study['run_config'], extras=dict(study['run_config'].get('extras', {}), **experiment['parameters']), revision_id=revision_id)
        request = prepare_request(config)
        with self.store.connection() as db:
            db.execute('BEGIN IMMEDIATE')
            row = db.execute('SELECT run_id FROM research_experiments WHERE id=?', (identity,)).fetchone()
            run_id = row['run_id']
            if not run_id:
                run_id = uuid.uuid4().hex
                db.execute("INSERT INTO runs(id,revision_id,request_json,status,created_at) VALUES (?,?,?,'QUEUED',?)", (run_id, revision_id, self.store.pack_request(request), now()))
                db.execute('UPDATE research_experiments SET run_id=? WHERE id=?', (run_id, identity))
        return self.experiment(identity)

    def result(self, identity):
        experiment = self.experiment(identity)
        result = dict(experiment, metrics=None)
        result['data_check']=experiment['run']['request'].get('data_check',{'status':'unassessed'}) if experiment['run'] else None
        if experiment['run']:
            path=self.runtime.run_dir(experiment['run_id'])/'data_health.json'
            if path.is_file():result['data_check']=json.loads(path.read_text(encoding='utf-8'))
        if experiment['run'] and experiment['run']['status'] == 'SUCCEEDED':
            item = next((a for a in self.store.artifacts(experiment['run_id']) if a['name'] == 'daily_records.csv'), None)
            if not item:
                raise DomainValidationError('Run lacks registered daily results')
            path = self.runtime.run_dir(experiment['run_id']) / item['name']
            if hashlib.sha256(path.read_bytes()).hexdigest() != item['sha256']:
                raise DomainValidationError('Daily artifact checksum mismatch')
            result['metrics'] = metrics(path)
        return result

    def add_note(self, identity, conclusion, next_step, experiment_ids, author='human'):
        if not conclusion.strip():
            raise DomainValidationError('Conclusion is required')
        for eid in experiment_ids:
            if self.experiment(eid)['study_id'] != identity:
                raise DomainValidationError('Evidence belongs to a different study')
        note = dict(conclusion=conclusion, next_step=next_step, experiment_ids=experiment_ids, author=author, created_at=now())
        with self.store.connection() as db:
            db.execute('BEGIN IMMEDIATE')
            row = db.execute('SELECT body_json FROM research_studies WHERE id=?', (identity,)).fetchone()
            if not row:
                raise NotFoundError(identity)
            body = json.loads(row[0]); body['notes'].append(note)
            db.execute('UPDATE research_studies SET body_json=?,updated_at=? WHERE id=?', (encode(body), now(), identity))
        self.export(identity)
        return self.study(identity)

    def report(self, identity):
        study = self.study(identity)
        lines = [f"# {study['title']}", '', '## 研究问题', study['question'], '', '## 假设', study['hypothesis'], '',
                 '## 固定配置', '```json', encode(dict(study['run_config'], revision_id=study['revision_id'])), '```', '', '## 全部实验']
        for experiment in study['experiments']:
            result = self.result(experiment['id'])
            lines += ['', f"### {experiment['label']} · {experiment['id']}", experiment['reason'], '```json',
                      encode(dict(parameters=experiment['parameters'], run_id=experiment['run_id'],
                                  status=experiment['run']['status'] if experiment['run'] else 'DRAFT',
                                  error=experiment['run'].get('error') if experiment['run'] else None,
                                  data_check=result['data_check'],
                                  metrics=result['metrics'])), '```']
        lines += ['', '## 研究结论与下一步']
        for note in study['notes']:
            lines += ['', f"{note['author']} · {note['created_at']}", note['conclusion'], '下一步：' + note['next_step'], '证据：' + ', '.join(note['experiment_ids'])]
        lines += ['', '历史回测不是前瞻样本外验证。运行成功不等于假设成立。', '', '## 给 Hermes 的任务',
                  '阅读全部实验和失败记录，区分观察与推断。分析假设是否获得支持、局限是什么，并提出只改变一个变量的下一轮实验。不得虚构结果。']
        return '\n'.join(lines) + '\n'

    def export(self, identity):
        if not re.fullmatch('[0-9a-f]{32}', identity):
            raise DomainValidationError('Invalid study id')
        directory = self.runtime.root / 'research' / identity
        directory.mkdir(parents=True, exist_ok=True)
        path = directory / 'research.md'
        pending = directory / ('research.' + uuid.uuid4().hex + '.tmp')
        pending.write_text(self.report(identity), encoding='utf-8'); pending.replace(path)
        return path
