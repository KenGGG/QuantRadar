import hashlib
import json
import numpy as np
import pytest

from quantradar2.hmm_native import HMMNativeProvider


def snapshot(tmp_path):
    (tmp_path/'market').mkdir()
    symbol='600001.XSHG'
    values=np.array([[10,12,9,11,1000,11000,0,10],[11,13,10,12,2000,24000,0,11]],dtype=float)
    np.savez(tmp_path/'market'/(symbol+'.npz'),values=values)
    data={'symbols':[symbol],'metadata':{symbol:{'first':'2007-01-31','kind':'stock'}},
          'calendar':['2007-02-01','2007-02-02']}
    (tmp_path/'dataset.json').write_text(json.dumps(data),encoding='utf-8')
    (tmp_path/'st-transitions.csv').write_text('600001.SH,600001.SH,20060101,0\n',encoding='gb18030')
    (tmp_path/'corporate-actions.json').write_text(json.dumps({'rows':[{'symbol':'600001.SH','events':[]}]}),encoding='utf-8')
    files={str(p.relative_to(tmp_path)).replace('\\','/'):hashlib.sha256(p.read_bytes()).hexdigest()
           for p in tmp_path.rglob('*') if p.is_file()}
    (tmp_path/'manifest.json').write_text(json.dumps({'files':files}),encoding='utf-8')
    return tmp_path


def test_native_open_bar_cannot_reveal_same_day_close(tmp_path):
    p=HMMNativeProvider(snapshot(tmp_path))
    opening=p.get_price('600001.XSHG',end_date='2007-02-02 09:30',frequency='minute',fq='none',fields=['open','close','high','low'])
    assert opening.iloc[0].tolist()==[11,11,11,11]
    close=p.get_price('600001.XSHG',end_date='2007-02-02 15:00',frequency='minute',fq='none',fields=['close'])
    assert close.close.iloc[0]==12
    with pytest.raises(Exception,match='exceeds frozen interval'):
        p.get_price('600001.XSHG',end_date='2007-02-05',fq='none')


def test_native_provider_fails_closed_on_snapshot_tamper_and_unavailable_requests(tmp_path):
    directory=snapshot(tmp_path)
    p=HMMNativeProvider(directory)
    with pytest.raises(Exception,match='not financial queries'):
        p.get_fundamentals(None)
    with pytest.raises(Exception,match='No frozen daily history'):
        p.get_price('600002.XSHG',end_date='2007-02-01',fq='none')
    (directory/'st-transitions.csv').write_text('tampered',encoding='utf-8')
    with pytest.raises(ValueError,match='Altered HMM native snapshot'):
        HMMNativeProvider(directory)


def test_native_limit_uses_exchange_half_up_at_half_cent_boundary(tmp_path):
    directory=snapshot(tmp_path)
    path=directory/'market/600001.XSHG.npz'
    values=np.load(path)['values'];values[1,7]=10.75
    np.savez(path,values=values)
    manifest=json.loads((directory/'manifest.json').read_text())
    manifest['files']['market/600001.XSHG.npz']=hashlib.sha256(path.read_bytes()).hexdigest()
    (directory/'manifest.json').write_text(json.dumps(manifest))
    p=HMMNativeProvider(directory)
    result=p.get_price('600001.XSHG',end_date='2007-02-02 09:30',frequency='minute',fq='none',fields=['high_limit'])
    assert result.high_limit.iloc[0]==11.83
