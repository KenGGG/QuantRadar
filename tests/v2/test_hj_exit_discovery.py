import importlib.util
from pathlib import Path
import sys
import numpy as np
import pandas as pd
import pytest
from datetime import datetime
from types import SimpleNamespace

ROOT=Path(__file__).resolve().parents[2]
sys.path[:0]=[str(ROOT/'backend'),str(ROOT/'scripts')]


def load(name,path):
    spec=importlib.util.spec_from_file_location(name,ROOT/path);m=importlib.util.module_from_spec(spec);spec.loader.exec_module(m);return m


strategy=load('exitstrategy','examples/v2/hj_etf_exit_discovery.py')
paths=load('exitpaths','scripts/v2_hj_exit_paths.py')


def test_exit_family_has_no_hidden_overall_holding_cap():
    for rule in ['profit_0.2','trail_0.08','ma_20','nohigh_20','stall_1.5']:
        assert strategy.decide(rule,500,1.05,1.06,0,105,100,False,False) is None


def test_trailing_uses_prior_peak_and_not_today_high():
    assert strategy.decide('trail_0.08',8,1.03,1.10,0,103,100,False,False) is None
    assert strategy.decide('trail_0.08',8,1.01,1.10,0,101,100,False,False)=='trailing'


def test_new_high_today_prevents_stagnation_exit():
    assert strategy.decide('nohigh_10',15,1.20,1.10,14,120,100,False,False) is None
    assert strategy.decide('nohigh_10',15,1.09,1.10,14,109,100,False,False)=='no_new_high'


def arrays():
    op=np.array([100.,100.,110.,108.,98.,200.]);cl=np.array([100.,110.,108.,100.,101.,220.])
    hi=np.maximum(op,cl)+1;lo=np.minimum(op,cl)-1
    ma={10:np.full(6,99.),20:np.full(6,99.),30:np.full(6,99.)};ratio=np.ones(6)
    return op,hi,lo,cl,ma,ratio


def test_confirmed_signal_executes_next_open_and_ignores_later_huge_peak():
    op,hi,lo,cl,ma,ratio=arrays()
    actual=paths.raw_exit('trail_0.08',0,op,hi,lo,cl,ma,ratio,False)
    assert actual==(4,98.,'next_open',3)
    cl[-1]=10000;hi[-1]=11000
    assert paths.raw_exit('trail_0.08',0,op,hi,lo,cl,ma,ratio,False)==actual


def test_intraday_touch_is_not_confused_with_close_confirmation():
    op,hi,lo,cl,ma,ratio=arrays();lo[0]=80
    assert paths.raw_exit('profit_0.2',0,op,hi,lo,cl,ma,ratio,True)[3]==5


def test_peak_day_close_does_not_pollute_pre_peak_drawdown():
    f=pd.DataFrame({'close':[100.,110.,70.],'low':[99.,109.,60.]})
    risk=paths.pre_peak_risk(f,0,2,100.)
    assert risk['pre_peak_close_mdd']==0
    assert risk['peak_day_low_relative_entry']==pytest.approx(-.4)


def test_original_stop_off_switch_changes_only_risk_protection():
    assert strategy.decide('profit_0.2',3,.90,1,0,90,100,False,True)=='initial_stop'
    assert strategy.decide('profit_0.2',3,.90,1,0,90,100,False,False) is None


def test_split_comparable_ma_uses_public_raw_api_without_future_anchor():
    observed=[]
    def price(security,end_date,count,frequency,fields,fq):
        observed.append(fq)
        return pd.DataFrame({'close':[20.]*20+[10.],'money':[100.]*21},index=pd.bdate_range(end='2026-07-15',periods=21))
    strategy.get_price=price
    strategy.order_target=lambda *a:pytest.fail('Neutral split must not trigger a false MA exit')
    ctx=SimpleNamespace(current_dt=datetime(2026,7,15,15),sessions=['2026-07-14','2026-07-15'],
        p={'rule':'ma_20','actions':[{'date':'2026-07-15','qmt_dr':2.}],'hard_stop':True},
        portfolio=SimpleNamespace(positions={strategy.S:SimpleNamespace(total_amount=200,avg_cost=10.)}),
        entry_index=0,entry_notional=2000.,income=0.,peak=1.,last_peak_index=0,exit_pending=False)
    strategy.on_close(ctx)
    assert observed==['none'] and not ctx.exit_pending
