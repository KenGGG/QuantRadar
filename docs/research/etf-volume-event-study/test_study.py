"""Synthetic fixtures only, never historical evidence."""
import importlib.util
from pathlib import Path
import pytest

SPEC=importlib.util.spec_from_file_location('event_study',Path(__file__).with_name('study.py'))
m=importlib.util.module_from_spec(SPEC) if SPEC else None
if SPEC and Path(SPEC.origin).exists(): SPEC.loader.exec_module(m)


def test_signal_excludes_current_amount_and_cooldown():
    assert hasattr(m,'signals'), 'missing signal implementation'
    import pandas as pd
    df=pd.DataFrame({'amount':[10.]*20+[20.,30.,10.,30.], 'open':[1.]*24,'high':[1.]*24,'low':[1.]*24,'close':[1.]*24,'volume':[1.]*24})
    out=m.signals(df,2,0)
    assert out.index.tolist()==[20,21,23]
    assert out.loc[20,'ratio']==2
    assert m.signals(df,2,2).index.tolist()==[20,23]
    df.loc[20,'volume']=0
    assert m.signals(df,2,0).index.tolist()==[21,23]


def test_forward_uses_next_open_h_sessions_and_separate_drawdowns():
    assert hasattr(m,'forward'), 'missing forward implementation'
    import pandas as pd
    df=pd.DataFrame({'date':['2020-01-01','2020-01-02','2020-01-03','2020-01-06'],
        'amount':[10.]*4,'volume':[1.]*4,
        'open':[5.,10.,12.,11.], 'high':[6.,13.,13.,12.],
        'low':[4.,9.,10.,10.], 'close':[5.,12.,11.,11.5]})
    out=m.forward(df,0,2)
    assert out['entry_date']=='2020-01-02'
    assert out['exit_date']=='2020-01-03'
    assert out['gross_return']==pytest.approx(.1)
    assert out['net_return']==pytest.approx(.099)
    assert out['mae']==pytest.approx(-.1)
    assert out['close_mdd']==pytest.approx(11/12-1)
    assert out['hit_5pct']==1
    assert m.forward(df,2,2)['status']=='tail_incomplete'
    df.loc[1,'open']=0
    assert m.forward(df,0,2)['status']=='invalid_window'


def test_analyze_keeps_tail_and_groups_after_global_dedup():
    assert hasattr(m,'analyze'), 'missing event panel implementation'
    import pandas as pd
    df=pd.DataFrame({'date':pd.bdate_range('2020-01-01',periods=90).strftime('%Y-%m-%d'),
       'amount':[10.]*20+[30.]+[10.]*9+[30.]+[10.]*54+[30.]+[10.]*4,
       'volume':[1.]*90,'open':[10.]*90,'high':[10.]*90,'low':[9.]*90,'close':[10.]*90})
    df.loc[20,'close']=9.
    rows=m.analyze({'TEST':df},start='2020-01-01',thresholds=[2.],cooldowns=[60])
    main=rows[(rows.kind=='signal') & (rows.horizon==60)]
    assert main.signal_index.tolist()==[20,85]
    assert main.status.tolist()==['ok','tail_incomplete']
    assert main.after_decline.tolist()==[True,False]
    assert len(rows[(rows.kind=='baseline') & (rows.horizon==5)])==70
    assert main.iloc[0].entry_date==df.iloc[21].date


def test_summary_matches_group_baseline_and_counts_missing():
    assert hasattr(m,'summarize'), 'missing summary implementation'
    import pandas as pd
    records=[]
    for kind,ret,down in [('baseline',.1,False),('baseline',-.2,True),('signal',.05,True)]:
        records.append(dict(symbol='TEST',kind=kind,threshold=2 if kind=='signal' else 0,cooldown=60 if kind=='signal' else 0,
         horizon=5,status='ok',gross_return=ret,net_return=ret-.001,after_decline=down,signal_up=not down,
         ratio=2.5 if kind=='signal' else 1.,mae=-.1,close_mdd=-.1,hit_5pct=int(ret>=.05),hit_10pct=int(ret>=.1),
         signal_date='2020-01-02',entry_date='2020-01-03',exit_date='2020-01-09'))
    records.append(dict(records[-1],status='tail_incomplete',gross_return=None,net_return=None,entry_date=None,exit_date=None))
    s=m.summarize(pd.DataFrame(records))
    a=s[(s.group=='all') & (s.period=='full')].iloc[0]
    assert a.n==1 and a.missing==1
    assert a.baseline_mean==pytest.approx(-.05)
    assert a.excess_mean==pytest.approx(.1)
    d=s[(s.group=='after_decline') & (s.period=='full')].iloc[0]
    assert d.baseline_mean==pytest.approx(-.2)
    assert d.excess_mean==pytest.approx(.25)


def test_export_reproducible_csv_pipeline(tmp_path):
    assert hasattr(m,'export'), 'missing reproducible output pipeline'
    import pandas as pd
    df=pd.DataFrame({'symbol':['TEST']*30,'date':pd.bdate_range('2020-01-01',periods=30).strftime('%Y-%m-%d'),
        'amount':[10.]*20+[30.]+[10.]*9,'volume':[1.]*30,'open':[10.]*30,'high':[11.]*30,'low':[9.]*30,'close':[10.]*30})
    source=tmp_path/'prices.csv';df.to_csv(source,index=False)
    out=tmp_path/'output'
    m.export(source,out)
    events=pd.read_csv(out/'events.csv')
    assert len(events[(events.threshold==2)&(events.cooldown==60)])==4
    assert len(events[(events.threshold==2)&(events.cooldown==60)&(events.status=='ok')])==1
    assert (out/'summary.csv').exists()
    assert (out/'baseline.csv').exists()
    import hashlib
    old=hashlib.sha256((out/'events.csv').read_bytes()).hexdigest()
    m.export(source,out)
    assert hashlib.sha256((out/'events.csv').read_bytes()).hexdigest()==old


def test_missing_official_session_quarantines_signal_and_holding():
    assert hasattr(m,'calendar_complete'), 'missing calendar gap quarantine'
    import pandas as pd
    df=pd.DataFrame({'date':pd.bdate_range('2020-01-01',periods=50).strftime('%Y-%m-%d'),
        'amount':[10.]*20+[30.]+[10.]*29,'volume':[1.]*50,'open':[10.]*50,'high':[11.]*50,'low':[9.]*50,'close':[10.]*50,
        'official_session':list(range(22))+list(range(23,51))})
    assert m.forward(df,20,5)['status']=='calendar_gap'
    assert m.forward(df,20,1)['status']=='ok'
    df.loc[25,'amount']=40.
    p=m.analyze({'TEST':df},start='2020-01-01',thresholds=[2.],cooldowns=[0])
    assert 25 not in p[p.kind=='signal'].signal_index.tolist()
    assert 25 not in p[p.kind=='baseline'].signal_index.tolist()
