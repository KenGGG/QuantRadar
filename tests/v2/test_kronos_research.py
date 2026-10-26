import numpy as np
import pandas as pd
import pytest
from quantradar2.kronos_research import backtest, mature_validation_dates, prediction_metrics, validate_bars, research_view


def bars():
    dates=pd.bdate_range('2024-11-01',periods=100).strftime('%Y-%m-%d')
    close=np.arange(100.,200.)
    return pd.DataFrame(dict(date=dates,open=close-.5,high=close+1,low=close-1,close=close,volume=1.,amount=100.))


def predictions(frame):
    return pd.DataFrame([dict(signal_date=frame.date.iloc[i],target_date=frame.date.iloc[i+5],horizon=5,
                              predicted_close=frame.close.iloc[i]*1.01) for i in range(len(frame)-5)])


def test_exact_five_sessions_next_open_and_cost_ledger():
    frame=bars();preds=predictions(frame)
    start,end=frame.date.iloc[10],frame.date.iloc[19]
    result=backtest(frame,preds,start,end,5)
    assert len(result['trades'])==2
    first=result['trades'][0]
    assert first['signal_date']==frame.date.iloc[9]
    assert first['entry_date']==start and first['exit_date']==frame.date.iloc[14]
    expected=frame.close.iloc[14]/frame.open.iloc[10]*.9995/1.0005
    assert first['net_return']==pytest.approx(expected-1)
    assert result['daily'][4]['nav']==pytest.approx(expected)
    for row in result['daily']:
        close=frame.set_index('date').loc[row['date'],'close']
        assert row['nav']==pytest.approx(row['cash']+row['units']*close)
    assert first['holding_sessions']==5


def test_future_prices_do_not_change_earlier_account():
    frame=bars();preds=predictions(frame)
    original=backtest(frame,preds,frame.date.iloc[10],frame.date.iloc[29])
    later=frame.copy();later.loc[30:,['open','high','low','close']]*=2
    changed=backtest(later,preds,frame.date.iloc[10],frame.date.iloc[29])
    assert original==changed


def test_strict_threshold_no_short_and_no_same_day_execution():
    frame=bars();preds=predictions(frame)
    preds.predicted_close=preds.signal_date.map(frame.set_index('date').close)*.99
    result=backtest(frame,preds,frame.date.iloc[10],frame.date.iloc[29])
    assert result['summary']['total_return']==0 and result['fills']==[]


def test_reject_misaligned_target_duplicate_and_bad_bars():
    frame=bars();preds=predictions(frame)
    wrong=preds.copy();wrong.loc[0,'target_date']=frame.date.iloc[4]
    with pytest.raises(ValueError,match='horizon'):backtest(frame,wrong)
    with pytest.raises(ValueError,match='Duplicate'):backtest(frame,pd.concat([preds,preds]))
    frame.loc[0,'high']=0
    with pytest.raises(ValueError):validate_bars(frame)


def test_month_selection_purges_unmatured_labels():
    frame=bars();indices=mature_validation_dates(frame,'2025-01')
    assert indices
    assert all(frame.date.iloc[i].startswith('2024-12') and frame.date.iloc[i+5]<'2025-01-01' for i in indices)
    assert max(indices)<frame.index[frame.date=='2024-12-31'][0]


def test_metrics_and_absent_results(tmp_path):
    frame=bars();preds=predictions(frame)
    preds.predicted_close=preds.target_date.map(frame.set_index('date').close)
    metrics=prediction_metrics(frame,preds)[0]
    assert metrics['price_mae']==0 and metrics['price_spearman']==pytest.approx(1)
    assert research_view(tmp_path)==dict(status='not_run',variants=[])


def test_partial_last_position_is_marked_and_not_forced_closed():
    frame=bars();result=backtest(frame,predictions(frame),frame.date.iloc[10],frame.date.iloc[11])
    assert result['summary']['closed_trades']==0
    assert result['summary']['open_position']['entry_date']==frame.date.iloc[10]
    assert len(result['fills'])==1


def test_inference_inputs_stop_at_signal_date():
    import importlib.util
    from pathlib import Path
    path=Path(__file__).resolve().parents[2]/'scripts/v2_kronos_reproduce.py'
    spec=importlib.util.spec_from_file_location('kronos_cli',path)
    cli=importlib.util.module_from_spec(spec);spec.loader.exec_module(cli)
    original=bars();mutated=original.copy()
    mutated.loc[51:,['open','high','low','close','volume','amount']]*=100
    pd.testing.assert_frame_equal(cli.input_frame(original,50,30),cli.input_frame(mutated,50,30))


def test_readonly_api_exports_only_research_evidence(tmp_path,monkeypatch):
    import io,json,zipfile
    from fastapi.testclient import TestClient
    from quantradar2 import api
    from quantradar2.runtime import Runtime
    monkeypatch.setattr(api,'ROOT',tmp_path)
    directory=tmp_path/'var/kronos/reproduction';directory.mkdir(parents=True)
    app=api.create_app(Runtime(tmp_path/'runtime',tmp_path/'none.env'),worker=False)
    with TestClient(app) as client:
        assert client.get('/api/v2/report-reproduction/kronos/export').status_code==404
        (directory/'result.json').write_text(json.dumps({'variants':[],'full_reproduction':False}))
        (directory/'bars.csv').write_text('date,close\n2025-01-02,100\n')
        (directory/'secret.env').write_text('not research evidence')
        (tmp_path/'scripts').mkdir();(tmp_path/'scripts/v2_kronos_reproduce.py').write_text('# cli')
        (tmp_path/'backend/quantradar2').mkdir(parents=True)
        (tmp_path/'backend/quantradar2/kronos_research.py').write_text('# ledger')
        assert client.get('/api/v2/report-reproduction/kronos').json()['full_reproduction'] is False
        response=client.get('/api/v2/report-reproduction/kronos/export');assert response.status_code==200
        with zipfile.ZipFile(io.BytesIO(response.content)) as archive:
            assert archive.testzip() is None
            assert 'bars.csv' in archive.namelist() and 'secret.env' not in archive.namelist()
        assert client.post('/api/v2/report-reproduction/kronos').status_code==405
        assert client.get('/api/v2/report-reproduction/kronos',headers={'origin':'http://127.0.0.1:9999'}).status_code==403
    with TestClient(app,base_url='http://127.0.0.1:7243') as client:
        assert client.get('/api/v2/report-reproduction/kronos',headers={'origin':'http://127.0.0.1:7243'}).status_code==200
