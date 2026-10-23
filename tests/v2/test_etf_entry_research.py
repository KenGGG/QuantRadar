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
