import json
from pathlib import Path
import numpy as np
import pandas as pd
import pytest
from quantradar2.fundamental_query import namespace, query
from quantradar2.dynamic_prepared import financial_series, report_values, FEATURES, DynamicProvider, dump, sha
from quantradar2.auto_plan import resolve_requirements
from quantradar2.research_check import assess


def test_user_scope_excludes_beijing_before_decile_and_trades(tmp_path):
    from quantradar2.dynamic_prepared import allowed_stock
    assert allowed_stock('000001.SZ') and allowed_stock('688001.XSHG')
    assert not allowed_stock('430017.BJ') and not allowed_stock('920002.XBJE')
    assert not allowed_stock('200001.SZ') and not allowed_stock('900901.SH')
    provider=fixture_provider(tmp_path)
    from quantradar2.qmt_history import IndexHistory
    events=provider.history['indexes']['399317.XSHE']+[['20050203','430017.BJ',1]]
    provider.indexes['399317.XSHE']=IndexHistory([['399317.SZ',s,d,str(a)] for d,s,a in events],'399317.SZ')
    assert len(provider.get_index_stocks('399317.XSHE','2019-01-02'))==10
    assert all(not s.endswith('.XBJE') for s in provider.get_index_stocks('399317.XSHE','2019-01-02'))


def test_original_query_sort_limit_then_dropna():
    ns=namespace();v=ns['valuation'];i=ns['indicator']
    frame=pd.DataFrame({'code':['A','B','C','D'],'valuation.market_cap':[2.,1.,3.,4.],
        'valuation.pb_ratio':[1.,1.,1.,1.],'indicator.inc_return':[np.nan,-1.,2.,3.],
        'indicator.ocf_to_revenue':[1.,1.,1.,1.]})
    q=query(v.code,v.market_cap,v.pb_ratio,i.inc_return,i.ocf_to_revenue).filter(v.code.in_(['A','B','C','D'])).order_by(v.market_cap.asc()).limit(2)
    result=q.execute(frame).dropna()
    result=result[(result.pb_ratio>0)&(result.inc_return>0)&(result.ocf_to_revenue>0)]
    assert result.empty  # C/D cannot be pulled in to replace missing A or negative B.
    assert query(v.code).filter(v.market_cap>=3).order_by(v.market_cap.desc()).execute(frame).code.tolist()==['D','C']
    with pytest.raises(ValueError,match='尚未支持'): v.unknown


def row(table,period,pub,values):
    return dict(file_type=table,report_date=period,announce_date=pub,data=values)


def test_publication_alignment_deducted_profit_and_negative_sign():
    def report(**kw): return dict(kind='report',column_names=list(kw),values=list(kw.values()))
    ratios=[0.]*41;ratios[16]=10.;ratios[39]=20.;ratios[40]=-5.
    names=['x'+str(i) for i in range(41)];names[16]='equity_roe'
    tables={7001:[row(7001,'2018-12-31','2019-04-19',report(tot_shrhldr_eqy_excl_min_int=200.))],
        7002:[row(7002,'2018-12-31','2019-04-19',report(revenue_inc=100.,net_profit_excl_min_int_inc=20.,net_profit_incl_min_int_inc=20.))],
        7003:[row(7003,'2018-12-31','2019-04-19',report(net_cash_flows_oper_act=30.))],
        7008:[row(7008,'2018-12-31','2018-12-31',dict(kind='ratios',column_names=names,values=ratios))],
        7004:[row(7004,'2018-01-01','2018-01-01',dict(kind='capital',total_share=100.))]}
    result=financial_series(tables,['2019-01-02','2019-04-18','2019-04-19'],np.array([5.,5.,5.]))
    assert np.isnan(result[:2,1:4]).all()
    assert result[2,1]==2.5 and result[2,2]==-2.5 and result[2,3]==30.
    assert result[0,0]==500/1e8  # market cap doesn't require unreleased financials.
    modified={**tables,7008:[row(7008,'2018-12-31','2018-12-31',dict(kind='ratios',column_names=names,values=ratios[:-1]+[100000.]))]}
    np.testing.assert_equal(result[:2],financial_series(modified,['2019-01-02','2019-04-18','2019-04-19'],np.array([5.,5.,5.]))[:2])


def test_bounded_dynamic_plan_and_explicit_approximation():
    source=(Path(__file__).resolve().parents[2]/'examples/v2/small_three_positive_joinquant.py').read_text(encoding='utf-8')
    plan,origin=resolve_requirements(source,benchmark='000300.XSHG')
    assert plan['kind']=='historical_equity' and plan['indexes']==['399317.XSHE']
    assert '511220.XSHG' in plan['securities']
    assert assess(source,{'execution_model':'daily_open_approximation','frequency':'day'},plan)['status']=='limited'
    assert assess(source,{'execution_model':'native','frequency':'day'},plan)['status']=='blocked'


def fixture_provider(tmp_path):
    days=['2019-01-01','2019-01-02','2019-01-03','2019-01-04']
    stocks=[f'600{i:03d}.XSHG' for i in range(100,110)]
    symbols=stocks+['511220.XSHG','518880.XSHG','513500.XSHG','000300.XSHG']
    meta={s:dict(first='2000-01-01',kind='stock' if s in stocks else 'index' if s.startswith('000300') else 'fund') for s in symbols}
    tmp_path.mkdir(exist_ok=True);(tmp_path/'market').mkdir(exist_ok=True)
    for j,s in enumerate(symbols):
        values=np.array([[5.+j,5.5+j,4.5+j,5.2+j,1e8,1e9,0.,5.2+j] for _ in days])
        np.savez_compressed(tmp_path/'market'/(s+'.npz'),values=values)
    financial=np.ones((len(symbols),len(days),len(FEATURES)))
    for j in range(len(symbols)): financial[j,:,0]=j+1
    np.save(tmp_path/'financial.npy',financial)
    dump(tmp_path/'dataset.json',dict(kind='historical_equity',symbols=symbols,metadata=meta,calendar=days,
        execution_model='daily_open_approximation',limitations=[],missing=[]))
    dump(tmp_path/'history.json',dict(indexes={'399317.XSHE':[['20050203',s.replace('.XSHG','.SH'),1] for s in stocks]},
        st={'600100.SH':[['20200101',1]]}))
    dump(tmp_path/'corporate-actions.json',dict(rows=[dict(symbol=s.replace('.XSHG','.SH'),events=[]) for s in symbols]))
    dump(tmp_path/'dynamic-manifest.json',dict(files={str(p.relative_to(tmp_path)):sha(p) for p in tmp_path.rglob('*') if p.is_file()}))
    return DynamicProvider(tmp_path)


def test_synthetic_intraday_is_open_not_future_close_and_snapshot_checksum(tmp_path):
    provider=fixture_provider(tmp_path)
    stamp=pd.Timestamp('2019-01-02 09:35')
    item=provider.current(stamp)['600100.XSHG']
    assert not item.is_st and item.last_price==5.
    assert provider.get_price('600100.XSHG',end_date=stamp,frequency='minute',fields=['close']).iloc[0,0]==5.
    assert provider.get_price('600100.XSHG',end_date='2019-01-02',frequency='daily',fields=['close']).iloc[-1,0]==5.2
    (tmp_path/'history.json').write_text('{}')
    with pytest.raises(ValueError,match='checksum'): DynamicProvider(tmp_path)


def test_exday_limits_use_adjusted_reference_and_empty_metadata_is_valid(tmp_path):
    provider=fixture_provider(tmp_path);security='600100.XSHG'
    path=tmp_path/'market'/(security+'.npz');values=np.load(path)['values']
    values[1,:4]=[3.6,3.65,3.55,3.62];values[1,7]=5.2
    np.savez_compressed(path,values=values)
    provider.actions[security]=[{'date':'2019-01-02','stock_bonus':0.,'stock_gift':.4,'allot_num':0.,'allot_price':0.,'interest':.15}]
    result=provider.get_price(security,end_date='2019-01-02 09:35',frequency='minute',fields=['close','high_limit','low_limit'],fq='none').iloc[-1]
    assert result.low_limit==3.25 and result.high_limit==3.97
    assert result.low_limit<result.close<result.high_limit
    assert provider.get_all_securities('lof','2019-01-02').empty
    assert len(provider.get_all_securities('etf','2019-01-02'))==3
    from bullet_trade.data.api import set_data_provider
    from quantradar2.compat_engine import JoinQuantBacktestEngine
    set_data_provider(provider);source=tmp_path/'exday.py'
    source.write_text('''def initialize(context):
    set_option('use_real_price',True)
    run_daily(trade,'09:35')
def trade(context):
    order_value('600100.XSHG',1000,MarketOrderStyle(3.636))
''',encoding='utf-8')
    result=JoinQuantBacktestEngine(strict_data=True,strategy_file=str(source),start_date='2019-01-02',end_date='2019-01-02',
        initial_cash=100000,frequency='day',log_file=str(tmp_path/'exday.log')).run()
    assert len(result['trades'])==1 and result['trades'][0].price<=3.636


def test_original_strategy_native_engine_executes_locally(tmp_path):
    from bullet_trade.data.api import set_data_provider
    from quantradar2.compat_engine import JoinQuantBacktestEngine
    provider=fixture_provider(tmp_path/'snapshot');set_data_provider(provider)
    # Force an original-source sell while it iterates portfolio.positions.
    provider.financial=np.array(provider.financial)
    provider.financial[0,2:,0]=100
    source=Path(__file__).resolve().parents[2]/'examples/v2/small_three_positive_joinquant.py'
    engine=JoinQuantBacktestEngine(strict_data=True,strategy_file=str(source),start_date='2019-01-02',end_date='2019-01-04',
        initial_cash=100000,frequency='day',log_file=str(tmp_path/'native.log'))
    result=engine.run()
    assert len(result['daily_records'])==3
    assert len(provider.query_audit)==3
    assert any(trade.amount<0 for trade in result['trades'])
    assert abs(engine.context.portfolio.returns-(result['daily_records'].total_value.iloc[-1]/100000-1))<1e-10
    text=(tmp_path/'native.log').read_text(encoding='utf-8')
    assert '函数执行失败' not in text and '任务执行失败' not in text
    assert not provider._connection.errors


def test_star_minimum_200_and_single_share_increment_without_extra_budget(tmp_path):
    from bullet_trade.data.api import set_data_provider
    from quantradar2.compat_engine import JoinQuantBacktestEngine
    provider=fixture_provider(tmp_path/'snapshot');security='688100.XSHG'
    provider.dataset['metadata'][security]={'first':'2000-01-01','kind':'stock'}
    values=np.array([[10.,10.,10.,10.,1e8,1e9,0.,10.] for _ in provider.calendar])
    np.savez_compressed(provider.directory/'market'/(security+'.npz'),values=values)
    set_data_provider(provider)
    source=tmp_path/'star.py'
    source.write_text('''def initialize(context):
    set_option('use_real_price', True)
    run_daily(trade, '09:35')
def trade(context):
    if context.current_dt.day == 2: order_value('688100.XSHG',1990,MarketOrderStyle(10.1))
    elif context.current_dt.day == 3: order_value('688100.XSHG',2010,MarketOrderStyle(10.1))
    else: order_target('688100.XSHG',0,MarketOrderStyle(9.9))
''',encoding='utf-8')
    result=JoinQuantBacktestEngine(strict_data=True,strategy_file=str(source),start_date='2019-01-02',end_date='2019-01-04',
        initial_cash=100000,frequency='day',log_file=str(tmp_path/'star.log')).run()
    assert [(t.time.day,t.amount) for t in result['trades']]==[(3,201),(4,-201)]


def test_301_chinext_gap_up_does_not_use_main_board_ten_percent_limit(tmp_path):
    from bullet_trade.data.api import set_data_provider
    from quantradar2.compat_engine import JoinQuantBacktestEngine
    provider=fixture_provider(tmp_path/'snapshot');security='301010.XSHE'
    provider.calendar=pd.DatetimeIndex(['2025-01-02','2025-01-03','2025-01-06','2025-01-07'])
    provider.dataset['calendar']=provider.calendar.strftime('%Y-%m-%d').tolist()
    provider.dataset['metadata'][security]={'first':'2000-01-01','kind':'stock'}
    values=np.array([[10.,10.,10.,10.,1e8,1e9,0.,10.],[11.5,11.6,11.4,11.5,1e8,1e9,0.,10.],
        [13.2,13.3,13.1,13.2,1e8,1e9,0.,11.5],[13.2,13.3,13.1,13.2,1e8,1e9,0.,13.2]])
    np.savez_compressed(provider.directory/'market'/(security+'.npz'),values=values)
    quote=provider.get_price(security,end_date='2025-01-03 09:35',frequency='minute',fields=['high_limit','low_limit'],fq='none').iloc[-1]
    assert quote.high_limit==12 and quote.low_limit==8
    set_data_provider(provider);source=tmp_path/'chinext.py'
    source.write_text('''def initialize(context):
    set_option('use_real_price',True)
    run_daily(trade,'09:35')
def trade(context):
    if context.current_dt.day==3:order_value('301010.XSHE',1150,MarketOrderStyle(11.615))
    else:order_target('301010.XSHE',0,MarketOrderStyle(13.068))
''',encoding='utf-8')
    result=JoinQuantBacktestEngine(strict_data=True,strategy_file=str(source),start_date='2025-01-03',end_date='2025-01-06',
        initial_cash=100000,frequency='day',log_file=str(tmp_path/'chinext.log')).run()
    assert len(result['trades'])==2
    assert result['trades'][0].price<=11.615 and result['trades'][1].price>=13.068
