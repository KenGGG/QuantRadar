from pathlib import Path
import sys
import pandas as pd
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2]/'backend'))
from quantradar2.etf_entry_research import turnover_signals


def test_prior_mean_excludes_signal_and_next_record_executes():
    f=pd.DataFrame({'amount':[10.,10.,20.,10.]},index=['a','b','c','d'])
    rows=turnover_signals(f,window=2,start='a')
    assert len(rows)==1 and rows[0]['ratio']==2
    assert rows[0]['signal_date']=='c' and rows[0]['entry_date']=='d'


def test_strict_gap_and_rejection_does_not_reset():
    f=pd.DataFrame({'amount':[1.,2.,4.,8.,16.,32.]},index=list('abcdef'))
    rows=turnover_signals(f,window=1,cooldown=2,start='a')
    assert [r['signal_date'] for r in rows if r['accepted']]==['b','e']
    assert [r['gap_from_accepted'] for r in rows]==[None,1,2,3,1]
    assert rows[-1]['entry_date'] is None


def test_future_amount_cannot_change_earlier_signals():
    f=pd.DataFrame({'amount':[1.,2.,4.,8.,16.]},index=list('abcde'))
    first=turnover_signals(f,window=1,start='a')
    f.loc['e','amount']=0
    assert turnover_signals(f,window=1,start='a')==first[:-1]


def test_reject_unordered_or_duplicate_records():
    for index in [['b','a'],['a','a']]:
        with pytest.raises(ValueError):
            turnover_signals(pd.DataFrame({'amount':[1,2]},index=index))


def test_direction_condition_precedes_cooldown_anchor():
    f=pd.DataFrame({'amount':[1.,2.,4.,8.], 'close':[10.,9.,10.,11.]},index=list('abcd'))
    up=turnover_signals(f,window=1,cooldown=2,start='a',direction='up')
    assert [r['signal_date'] for r in up if r['accepted']]==['c']
    down=turnover_signals(f,window=1,cooldown=2,start='a',direction='down')
    assert [r['signal_date'] for r in down if r['accepted']]==['b']


def test_ma_condition_requires_mature_history_and_is_causal():
    f=pd.DataFrame({'amount':[2.**i for i in range(22)],'close':range(22)},index=[f'{i:02d}' for i in range(22)])
    rows=turnover_signals(f,window=1,cooldown=0,start='00',above_ma20=True)
    assert rows[0]['signal_date']=='19'
    f.loc['21','close']=-999
    assert turnover_signals(f,window=1,cooldown=0,start='00',above_ma20=True)==rows[:-1]
