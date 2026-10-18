"""Offline BulletTrade research extensions: receivables, exact split and A-E exits."""
import argparse
from copy import deepcopy
from dataclasses import fields
from datetime import date
import hashlib
import json
import math
import os
from pathlib import Path
import subprocess
import sys

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'backend'))
from quantradar2.prepared import PreparedProvider,load_snapshot,save_snapshot
from quantradar2.compat_engine import JoinQuantBacktestEngine
from bullet_trade.core.models import Portfolio

OUT=ROOT/'docs/research/hj-etf-02'
PRIOR=ROOT/'docs/research/hj-etf-01-phase2'
S='510500.XSHG'


def write(path,value):
    path.parent.mkdir(parents=True,exist_ok=True)
    path.write_text(json.dumps(value,ensure_ascii=False,indent=2,default=str),encoding='utf-8')


class ReceivablePortfolio(Portfolio):
    def update_value(self):
        super().update_value()
        self.total_value+=sum(item['amount'] for item in getattr(self,'receivables',[]))


class SettlementEngine(JoinQuantBacktestEngine):
    """Research-owned subclass. Native engine source/globals stay unchanged."""
    def _apply_dividends_for_day(self,trade_day):
        p=self.context.portfolio
        if not isinstance(p,ReceivablePortfolio):
            self.context.portfolio=ReceivablePortfolio(**{f.name:getattr(p,f.name) for f in fields(Portfolio)})
            p=self.context.portfolio;p.receivables=[]
        due=[r for r in p.receivables if r['payment_date']<=str(trade_day.date())]
        for r in due:
            p.available_cash+=r['amount']
            self.events.append(dict(event_type='dividend_payment',strategy_time=self.context.current_dt,**r))
            p.receivables.remove(r)
        super()._apply_dividends_for_day(trade_day)
        p.update_value()

    def _apply_cash_dividend(self,**kwargs):
        p=kwargs['portfolio'];before=p.available_cash
        super()._apply_cash_dividend(**kwargs)
        amount=p.available_cash-before
        if amount<=0:return
        ex=str(kwargs['eff_date'])
        action=next(a for a in self.context.run_params['extras']['actions'] if a['date']==ex)
        if action['payment_date']<ex:raise ValueError('Invalid payment date')
        p.available_cash-=amount
        p.receivables.append({'ex_date':ex,'payment_date':action['payment_date'],'amount':amount})
        self.events[-1]['cash_available_on_ex_date']=False
        self.events[-1]['payment_date']=action['payment_date']
        p.update_value()

    def _apply_split(self,**kwargs):
        old=kwargs['pos'].total_amount
        exact=kwargs['split_ratio']
        new=math.ceil(old*exact-1e-10)
        # Native bookkeeping uses nearest-share rounding. Delegate with the
        # effective per-account ratio to obtain the verified ceiling result.
        super()._apply_split(**dict(kwargs,split_ratio=new/old))
        self.events[-1]['official_split_ratio']=exact
        self.events[-1]['rounding']='ceil per issuer announcement'

    def _record_daily(self):
        super()._record_daily()
        p=self.context.portfolio
        self.daily_records[-1]['dividend_receivable']=sum(r['amount'] for r in p.receivables)


class OfflineProvider(PreparedProvider):
    def get_split_dividend(self,*args,**kwargs):
        events=super().get_split_dividend(*args,**kwargs)
        for e in events:e['date']=date.fromisoformat(str(e['date'])[:10])
        return events

    def get_price(self,security,**kwargs):
        import numpy as np
        import pandas as pd
        ref=kwargs.get('pre_factor_ref_date')
        if kwargs.get('fq','pre')=='pre' and ref is not None:
            frame=super().get_price(security,**dict(kwargs,fq='none',pre_factor_ref_date=None))
            factor=np.ones(len(frame))
            for a in self.dataset['events'][self.security(security)]:
                t=pd.Timestamp(a['date'])
                if t<=pd.Timestamp(ref).normalize():factor[frame.index<t]/=float(a['qmt_dr'])
                else:factor[frame.index>=t]*=float(a['qmt_dr'])
            for c in ['open','high','low','close']:
                if c in frame:frame[c]=np.round(frame[c].to_numpy()*factor,3)
            if 'volume' in frame:frame['volume']=np.round(frame.volume/factor)
            return frame
        return super().get_price(security,**kwargs)


def case_list():
    cases=[dict(key=v,version=v,cap=20 if v in ['A','B'] else 120 if v=='E' else 60) for v in 'ABCDE']
    cases += [dict(key=f'{v}_cost{m}',version=v,cap=20 if v=='A' else 60,cost_multiplier=m) for v in ['A','D'] for m in [2,3]]
    for k,values in [('activation',[.08,.12]),('trail',[.06,.10])]:
        for x in values:
            cases.append(dict(key=f'D_{k}{x}',version='D',cap=60,**{k:x}))
    cases += [dict(key=f'{v}_delay1',version=v,cap=20 if v=='B' else 60,extra_delay=1) for v in ['B','D']]
    return cases


def load_design():
    d=json.loads((OUT/'DESIGN.json').read_text(encoding='utf-8'))
    if (OUT/'EXECUTION_CORRECTIONS.json').exists():
        changes=json.loads((OUT/'EXECUTION_CORRECTIONS.json').read_text(encoding='utf-8'))['case_corrections']
        for c in d['cases']:
            c.update(changes.get(c['key'],{}))
    return d


def freeze():
    import pandas as pd
    from quantradar2.runtime import engine_identity
    if (OUT/'DESIGN.json').exists():raise RuntimeError('Design already frozen')
    actions=json.loads((OUT/'verified_actions.json').read_text(encoding='utf-8'))
    dataset,meta=load_snapshot(PRIOR/'prepared')
    dataset['events'][S]=actions
    # Keep the original prices untouched; only verified event facts change.
    prior_calendar,calmeta=load_snapshot(ROOT/'var/quantradar2/runs/64732f339486429ab8f624c60c85f834/prepared')
    dataset['calendar']=sorted(set(dataset['calendar']+[d for d in prior_calendar['calendar'] if d<dataset['lower']]))
    dataset['lower']=dataset['calendar'][0]
    source=(ROOT/'examples/v2/hj_etf02.py').read_bytes()
    signals=pd.read_csv(PRIOR/'runs/signal_no_stop/trades.csv')
    entries=signals.loc[signals.iloc[:,2]>0].iloc[:,0].str[:10].tolist()
    design={'frozen_at':pd.Timestamp.now(tz='Asia/Shanghai').isoformat(),'cases':case_list(),
        'source_sha256':hashlib.sha256(source).hexdigest(),'input_prior_sha256':meta['sha256'],
        'earlier_calendar_sha256':calmeta['sha256'],'engine':engine_identity(),
        'sessions':[d for d in dataset['calendar'] if '2019-01-01'<=d<='2026-10-14'],
        'entry_dates':entries,'signal_policy':'same 19 candidate dates; occupied portfolio skips entries, no forced overlap',
        'close_rules':'all price barriers confirmed at close -> next open; expiry known -> cap-day close',
        'profit_wealth':'position raw marked value plus earned cash dividends / actual entry notional; split-adjusted shares',
        'A_D_gate':'D annual > A and drawdown deterioration <= 2 percentage points; exploratory, not independent significance',
        'cash_payment':'ex-date receivable, available only on verified payment date',
        'development_cutoff':'2026-10-16','future_samples':0,'actions':actions}
    save_snapshot(OUT/'prepared',dataset,{'study':'HJ-ETF-02','parent':meta['sha256']})
    write(OUT/'DESIGN.json',design)


def run(key,replay=False):
    from bullet_trade.data.api import set_data_provider
    from bullet_trade.core.analysis import generate_report
    from quantradar2.runner import plain
    from bullet_trade.core.settings import get_settings
    d=load_design();case=next(c for c in d['cases'] if c['key']==key)
    target=OUT/('replay' if replay else 'runs')/key
    if target.exists():
        if (target/'DONE.json').exists():raise RuntimeError('Successful run preserved')
        import time
        archive=OUT/'failed'/(key+'-'+str(time.time_ns()));archive.parent.mkdir(exist_ok=True)
        assert target.resolve().is_relative_to(OUT.resolve()) and archive.resolve().is_relative_to(OUT.resolve())
        target.rename(archive)
    target.mkdir(parents=True)
    source=(ROOT/'examples/v2/hj_etf02.py').read_bytes()
    if hashlib.sha256(source).hexdigest()!=d['source_sha256']:raise ValueError('Strategy changed after freeze')
    (target/'strategy.py').write_bytes(source)
    extras=dict(case,sessions=d['sessions'],entry_dates=d['entry_dates'],actions=d['actions'])
    write(target/'request.json',extras)
    provider=OfflineProvider(OUT/'prepared',None);set_data_provider(provider)
    bootstrap=target/'bootstrap.py'
    bootstrap.write_text('exec(compile(open('+repr(str(target/'strategy.py'))+",encoding='utf-8').read(),'hj02','exec'),globals())\n"
        +"_init=initialize\ndef initialize(context):\n    from datetime import date\n    set_option('fq_ref_date',date(2026,10,14))\n    _init(context)\n",encoding='utf-8')
    result=SettlementEngine(strict_data=True,strategy_file=str(bootstrap),start_date='2019-01-01',end_date='2026-10-14',
        frequency='day',initial_cash=500000,benchmark=S,extras=extras,log_file=str(target/'backtest.log')).run()
    if provider._connection.errors:raise RuntimeError(provider._connection.errors)
    if '[ERROR]' in (target/'backtest.log').read_text(encoding='utf-8'):raise RuntimeError('Inspect preserved engine errors')
    generate_report(result,output_dir=str(target),gen_images=False,gen_csv=True,gen_html=False)
    write(target/'corporate_events.json',plain(result.get('events',[])))
    settings=get_settings();write(target/'settings.json',{k:plain(getattr(settings,k,None)) for k in ['options','order_cost','slippage']})
    write(target/'DONE.json',{'run_id':'HJ02-'+key,'offline':True,'case':case})


def all_cases():
    d=load_design()
    for c in d['cases']:
        if (OUT/'runs'/c['key']/'DONE.json').exists():continue
        path=OUT/'console'/(c['key']+'.log');path.parent.mkdir(exist_ok=True)
        with path.open('wb') as log:
            p=subprocess.run([sys.executable,__file__,'case','--key',c['key']],stdout=log,stderr=subprocess.STDOUT,
                creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))
        if p.returncode:raise RuntimeError('Preserved failure '+c['key'])
        print('DONE',c['key'],flush=True)


if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('action',choices=['freeze','all','case','replay']);p.add_argument('--key');a=p.parse_args()
    {'freeze':freeze,'all':all_cases,'case':lambda:run(a.key),'replay':lambda:run(a.key,True)}[a.action]()
