"""Frozen, offline attribution and predeclared execution stress study."""
from __future__ import annotations
from collections import defaultdict,deque
from dataclasses import replace
from functools import wraps
import hashlib,json,math,time
from pathlib import Path
import numpy as np
import pandas as pd
from .runtime import ROOT,engine_identity
from .dynamic_prepared import DynamicProvider,sha,dump
from .compat_engine import JoinQuantBacktestEngine

BASE_RUN='5b4f252d14284a66b70da1b6e50905b6'
FUNDS=['511220.XSHG','518880.XSHG','513500.XSHG']
STUDY_ROOT=ROOT/'var/quantradar2/research/small-three-positive-evaluation'
BASE_ROOT=ROOT/'var/quantradar2/runs'/BASE_RUN
REFERENCE_RUN='dfc158406517427ab99cd9e77e04b8b8'
REFERENCE_ROOT=ROOT/'var/quantradar2/runs'/REFERENCE_RUN
IMPLEMENTATION_SHA=sha(Path(__file__))
CASES=[
    dict(id='baseline',label='原策略基线',kind='baseline'),
    dict(id='etf_equal_hold',label='三ETF初始等权持有',kind='control',mode='equal_hold'),
    dict(id='etf_original_funding',label='ETF原资金规则（取消股票）',kind='control',mode='etf_funding'),
    dict(id='commission_2x',label='佣金2倍',kind='stress',commission_multiplier=2),
    dict(id='commission_3x',label='佣金3倍',kind='stress',commission_multiplier=3),
    dict(id='slippage_10bp',label='价格滑点额外10bp',kind='stress',extra_slippage_bp=10),
    dict(id='slippage_20bp',label='价格滑点额外20bp',kind='stress',extra_slippage_bp=20),
    dict(id='friction_20bp',label='全资产额外20bp成交成本',kind='stress',extra_cost_bp=20),
    dict(id='delay_1d',label='决策延迟1交易日执行',kind='stress',delay_days=1),
    dict(id='delay_2d',label='决策延迟2交易日执行',kind='stress',delay_days=2),
    dict(id='combined',label='组合：佣金3倍＋额外20bp成本＋延迟1日',kind='stress',commission_multiplier=3,extra_cost_bp=20,delay_days=1),
]

def freeze_plan():
    STUDY_ROOT.mkdir(parents=True,exist_ok=True)
    source=(BASE_ROOT/'strategy.py').read_text(encoding='utf-8')
    identity={'source_sha256':hashlib.sha256(source.encode()).hexdigest(),
        'snapshot_manifest_sha256':sha(BASE_ROOT/'prepared/dynamic-manifest.json'),
        'base_request_sha256':sha(BASE_ROOT/'request.json'),
        'implementation_sha256':sha(Path(__file__)),'native_environment':engine_identity()}
    diagnostic=STUDY_ROOT.with_name('small-three-positive-evaluation-v1-diagnostic')/'plan.json'
    if diagnostic.exists():assert json.loads(diagnostic.read_text(encoding='utf-8'))['cases']==CASES
    plan={'version':2,'base_run':REFERENCE_RUN,'input_source_run':BASE_RUN,'initial_cash':100000,'start':'2019-01-01','end':'2025-12-31',
        'stock_scope':'sh_sz_a_shares_only','live_trading':False,'cases':CASES,'identity':identity,
        'superseded_diagnostic_plan_sha256':sha(diagnostic) if diagnostic.exists() else None,
        'case_parameters_unchanged':True,'execution_correction':'301 ChiNext and689 STAR included in20% board limits; old diagnostics preserved, all scenarios rerun',
        'attribution':'market value + cumulative sales - purchases - costs + distributions; percentage points of initial capital',
        'equal_hold':'one third initial budget per ETF at first session; whole lots/fees; cash dividends retained; no rebalancing',
        'delay':'freeze candidates/funds/1% budget, execute original trader 1/2 official sessions later; recheck current prices, cash and positions; discard final pending signals',
        'price_slippage':'base one-way12.3bp plus10/20bp, original protective prices still bind, especially ETF buys',
        'extra_cost':'additional20bp on all traded notionals as cash execution friction, separated from base stamp tax in exports',
        'fees':'multiply commissions and minimum commission only; base stamp tax unchanged',
        'limitations':json.loads((BASE_ROOT/'approximation.json').read_text(encoding='utf-8'))['limitations']}
    path=STUDY_ROOT/'plan.json'
    if path.exists():
        if json.loads(path.read_text(encoding='utf-8'))!=plan:raise ValueError('Frozen study plan differs; create a new version')
    else:dump(path,plan)
    return plan


class EvaluationEngine(JoinQuantBacktestEngine):
    def __init__(self,*args,study_case=None,**kwargs):
        self.study_case=study_case or {};self.signal_queue=deque();self.delay_audit=[]
        super().__init__(*args,**kwargs)

    def _inject_globals(self,module):
        super()._inject_globals(module);self.study_module=module
        register=module.run_daily;lag=self.study_case.get('delay_days',0)
        def run_daily(func,*args,**kwargs):
            if lag and func.__name__=='iTrader':
                @wraps(func)
                def delayed(context):
                    from bullet_trade.core.globals import g
                    today=dict(date=str(context.current_dt.date()),stocks=list(g.stocks),funds=list(g.funds),position_size=g.position_size)
                    self.signal_queue.append(today)
                    if len(self.signal_queue)<=lag:return
                    due=self.signal_queue.popleft()
                    self.delay_audit.append(dict(origin=due['date'],execution=today['date'],stocks=due['stocks'],funds=due['funds'],position_size=due['position_size']))
                    try:
                        g.stocks,g.funds,g.position_size=due['stocks'],due['funds'],due['position_size']
                        func(context)
                    finally:g.stocks,g.funds,g.position_size=today['stocks'],today['funds'],today['position_size']
                return register(delayed,*args,**kwargs)
            return register(func,*args,**kwargs)
        module.run_daily=run_daily

    def load_strategy(self):
        result=super().load_strategy()
        if self.study_case.get('mode')=='etf_funding':self.study_module._choice_small=lambda context,nchoice:[]
        original=self.initialize_func
        def initialize(context):
            from bullet_trade.core.settings import set_option,set_benchmark,get_settings,PriceRelatedSlippage,set_slippage
            set_option('fq_ref_date',pd.Timestamp('2026-11-08').date())
            original(context)
            if get_settings().benchmark is None:set_benchmark('000300.XSHG')
            extra=self.study_case.get('extra_slippage_bp',0)
            if extra:set_slippage(PriceRelatedSlippage(2*(.00123+extra/10000)))
        self.initialize_func=initialize
        return result

    def _get_order_cost_config(self,security):
        config=super()._get_order_cost_config(security)
        if config is None:return config
        multiplier=self.study_case.get('commission_multiplier',1)
        extra=self.study_case.get('extra_cost_bp',0)/10000
        # Linear tax slots provide exact extra-cost reservation/accounting even
        # when minimum commission binds. Exports split this back out as friction.
        return replace(config,open_commission=config.open_commission*multiplier,
            close_commission=config.close_commission*multiplier,min_commission=config.min_commission*multiplier,
            open_tax=config.open_tax+extra,close_tax=config.close_tax+extra)


EQUAL_SOURCE='''def initialize(context):
    set_option('use_real_price',True)
    set_option('avoid_future_data',True)
    g.entered=False
    run_daily(enter,'09:35')
def enter(context):
    if g.entered:return
    g.entered=True
    cdata=get_current_data()
    for s in ['511220.XSHG','518880.XSHG','513500.XSHG']:
        if not cdata[s].paused:
            order_value(s,context.portfolio.starting_cash/3,MarketOrderStyle(cdata[s].last_price))
'''

def metrics(frame):
    nav=np.r_[100000.,frame.total_value.to_numpy()];ret=nav[1:]/nav[:-1]-1
    draw=1-nav/np.maximum.accumulate(nav);annual=(nav[-1]/nav[0])**(250/len(frame))-1
    vol=float(np.std(ret,ddof=1)*np.sqrt(250))
    return dict(ending_value=float(nav[-1]),net_profit=float(nav[-1]-100000),return_pct=float((nav[-1]/nav[0]-1)*100),
        annual_pct=float(annual*100),max_drawdown_pct=float(draw.max()*100),sharpe=float((annual-.04)/vol) if vol else None,days=len(frame))

def attribution(directory):
    """Cashflow attribution includes open P&L, fees and distributions."""
    directory=Path(directory);daily=pd.read_csv(directory/'daily_records.csv');daily['day']=daily.date.str[:10]
    positions=pd.read_csv(directory/'daily_positions.csv');positions['day']=positions.date.str[:10]
    trades=pd.read_csv(directory/'trades.csv');trades['day']=trades.iloc[:,0].str[:10]
    events_path=directory/'dividend_split_events.csv';events=pd.read_csv(events_path) if events_path.exists() else pd.DataFrame()
    flows=defaultdict(float);totals=defaultdict(lambda:dict(purchases=0.,sales=0.,fees=0.,distributions=0.))
    for _,t in trades.iterrows():
        symbol=t.iloc[1];buy=t.iloc[2]>0;value=float(t.iloc[4]);fee=float(t['cost'])
        flows[(t.day,symbol)]+=(-value if buy else value)-fee
        totals[symbol]['purchases' if buy else 'sales']+=value;totals[symbol]['fees']+=fee
    for _,event in events.iterrows():
        value=event.get('cash_in',0)
        if pd.notna(value):
            flows[(str(event.strategy_time)[:10],event.code)]+=float(value);totals[event.code]['distributions']+=float(value)
    last=positions[positions.day==daily.day.iloc[-1]].set_index('code').value.to_dict()
    assets=[]
    for symbol,values in sorted(totals.items()):
        profit=last.get(symbol,0)+values['sales']-values['purchases']-values['fees']+values['distributions']
        assets.append(dict(code=symbol,group='ETF' if symbol in FUNDS else '股票',ending_value=last.get(symbol,0),net_profit=profit,contribution_pp=profit/1000,**values))
    asset=pd.DataFrame(assets);groups=asset.groupby('group')[['purchases','sales','fees','distributions','ending_value','net_profit','contribution_pp']].sum().reset_index()
    group_flows=defaultdict(float)
    for (day,symbol),value in flows.items():group_flows[(day,'ETF' if symbol in FUNDS else '股票')]+=value
    mv=positions.assign(group=positions.code.map(lambda s:'ETF' if s in FUNDS else '股票')).groupby(['day','group']).value.sum().to_dict()
    cumulative=defaultdict(float);rows=[];errors=[]
    for _,record in daily.iterrows():
        row={'date':record.day}
        for group in ['股票','ETF']:
            cumulative[group]+=group_flows[(record.day,group)]
            row[group]=mv.get((record.day,group),0)+cumulative[group]
        errors.append(abs(row['股票']+row['ETF']-(record.total_value-100000)))
        rows.append(row)
    if max(errors)>.00001:raise ValueError('Attribution does not reconcile: '+str(max(errors)))
    return asset,groups,pd.DataFrame(rows),dict(days=len(daily),max_error=max(errors),status='PASSED')

def audit_case(directory,provider,case):
    directory=Path(directory);daily=pd.read_csv(directory/'daily_records.csv');pos=pd.read_csv(directory/'daily_positions.csv')
    trades=pd.read_csv(directory/'trades.csv');trades['day']=trades.iloc[:,0].str[:10];pos['day']=pos.date.str[:10]
    assert len(daily)==1699 and not any(s.endswith(('.BJ','.XBJE')) for s in trades.iloc[:,1])
    path=directory/'dividend_split_events.csv';events=pd.read_csv(path) if path.exists() else pd.DataFrame()
    event_days={d:g for d,g in events.groupby(events.strategy_time.str[:10])} if not events.empty else {}
    td={d:g for d,g in trades.groupby('day')};pdaily={d:g for d,g in pos.groupby('day')}
    cash=100000.;amount=defaultdict(int);cash_error=nav_error=0.;quote_error=0.
    for _,record in daily.iterrows():
        day=record.date[:10]
        for _,event in event_days.get(day,pd.DataFrame()).iterrows():
            if pd.notna(event.get('new_amount')):amount[event.code]=int(event.new_amount)
            if pd.notna(event.get('cash_in')):cash+=float(event.cash_in)
        for _,trade in td.get(day,pd.DataFrame()).iterrows():
            symbol=trade.iloc[1];quantity=int(trade.iloc[2]);notional=float(trade.iloc[4])
            amount[symbol]+=quantity;cash+=(-notional if quantity>0 else notional)-float(trade.cost)
        snapshot=pdaily.get(day,pd.DataFrame())
        assert {r.code:int(r.amount) for _,r in snapshot.iterrows()}=={s:a for s,a in amount.items() if a},day
        value=0.
        for _,p in snapshot.iterrows():
            source=float(provider._frame(p.code).loc[pd.Timestamp(day),'close'])
            quote_error=max(quote_error,abs(source-p.price));value+=p.amount*p.price
        cash_error=max(cash_error,abs(cash-record.cash));nav_error=max(nav_error,abs(value+cash-record.total_value))
        assert cash>=-.00001
    assert max(cash_error,nav_error,quote_error)<.00001
    lag=case.get('delay_days',0);delay= json.loads((directory/'delay_audit.json').read_text(encoding='utf-8'))
    sessions={d:i for i,d in enumerate(provider.dataset['calendar'])}
    for signal in delay:assert sessions[signal['execution']]-sessions[signal['origin']]==lag and signal['origin']<signal['execution']
    return dict(days=len(daily),trades=len(trades),cash_max_error=cash_error,nav_max_error=nav_error,
        quote_max_error=quote_error,beijing_trades=0,delay_executions=len(delay),pending_signals_discarded=lag,status='PASSED')

def run_case(provider,case):
    from bullet_trade.data.api import set_data_provider
    from bullet_trade.core.analysis import generate_report
    path=STUDY_ROOT/'cases'/case['id'];path.mkdir(parents=True,exist_ok=True)
    provider.query_audit=[];provider._connection.errors.clear();set_data_provider(provider)
    source=EQUAL_SOURCE if case.get('mode')=='equal_hold' else (BASE_ROOT/'strategy.py').read_text(encoding='utf-8')
    (path/'strategy.py').write_text(source,encoding='utf-8');dump(path/'case.json',case)
    engine=EvaluationEngine(strict_data=True,strategy_file=str(path/'strategy.py'),start_date='2019-01-01',end_date='2025-12-31',
        initial_cash=100000.0,frequency='day',log_file=str(path/'backtest.log'),study_case=case)
    result=engine.run()
    assert not provider._connection.errors
    log=(path/'backtest.log').read_text(encoding='utf-8')
    assert not any('执行失败' in line for line in log.splitlines())
    generate_report(result,output_dir=str(path),gen_images=False,gen_csv=True,gen_html=False)
    dump(path/'delay_audit.json',engine.delay_audit)
    dump(path/'selection_audit.json',list(getattr(engine,'dynamic_selection_audit',{}).values()))
    dump(path/'financial_queries.json',provider.query_audit)
    audit=audit_case(path,provider,case);dump(path/'audit.json',audit)
    asset,groups,contributions,check=attribution(path)
    asset.to_csv(path/'attribution_assets.csv',index=False,encoding='utf-8-sig');groups.to_csv(path/'attribution_groups.csv',index=False,encoding='utf-8-sig')
    contributions.to_csv(path/'attribution_daily.csv',index=False,encoding='utf-8-sig');dump(path/'attribution_audit.json',check)
    frame=pd.read_csv(path/'daily_records.csv');summary=dict(case,**metrics(frame),fees=float(pd.read_csv(path/'trades.csv').cost.sum()),audit=audit)
    if case['id']=='baseline':
        names=['daily_records.csv','daily_positions.csv','trades.csv','dividend_split_events.csv','selection_audit.json','financial_queries.json']
        deadline=time.monotonic()+900
        while not all((REFERENCE_ROOT/name).exists() for name in names):
            if (REFERENCE_ROOT/'completion.json').exists() and json.loads((REFERENCE_ROOT/'completion.json').read_text(encoding='utf-8'))['status']!='SUCCEEDED':raise ValueError('Corrected reference failed')
            if time.monotonic()>deadline:raise TimeoutError('Corrected reference artifacts not ready')
            time.sleep(1)
        equal={name:sha(path/name)==sha(REFERENCE_ROOT/name) for name in names}
        assert all(equal.values()),equal
        summary['original_run_byte_identity']=equal
        summary['reference_run']=REFERENCE_RUN
        summary['prior_S01_byte_identity']={name:sha(path/name)==sha(BASE_ROOT/name) for name in names}
    dump(path/'summary.json',summary)
    files={str(p.relative_to(path)):sha(p) for p in path.iterdir() if p.is_file() and p.name!='complete.json'}
    dump(path/'complete.json',dict(status='SUCCEEDED',files=files,plan_sha256=sha(STUDY_ROOT/'plan.json'),implementation_sha256=IMPLEMENTATION_SHA))
    return summary
