from types import SimpleNamespace
from quantradar2 import data_overview as module
from quantradar2.prepared import encode_frame
import pandas as pd


def test_overview_uses_actual_rows_not_requested_bounds(tmp_path, monkeypatch):
    folder = tmp_path / 'SH' / '86400'
    folder.mkdir(parents=True)
    (folder / '600519.DAT').touch()
    (folder / '999999.DAT').touch()  # discovered, not parsed or counted as coverage
    monkeypatch.setattr(module, 'qmt_roots', lambda: [tmp_path])
    monkeypatch.setattr(module, 'read_file', lambda *args: [{'date':'2024-01-03'}, {'date':'2024-01-05'}])
    monkeypatch.setattr(module, 'latest_prepared', lambda runtime: 'a' * 32)
    frame = pd.DataFrame({k:[1.] for k in ['open','high','low','close','volume','money','paused']}, index=pd.to_datetime(['2024-01-04']))
    dataset = {'lower':'1990-01-01', 'upper':'2099-01-01', 'prices':{'600519.XSHG':{'raw':encode_frame(frame)}},
               'calendar':['2024-01-04'], 'info':{}, 'events':{}}
    monkeypatch.setattr(module, 'load_snapshot', lambda path:(dataset, {}))
    result = module.overview(SimpleNamespace(run_dir=lambda identity:tmp_path))
    daily = result['offline'][0]
    assert daily['files'] == 2 and daily['parsed_files'] == 1
    assert (daily['start'], daily['end']) == ('2024-01-03', '2024-01-05')
    assert result['native'][0]['start'] == result['native'][0]['end'] == '2024-01-04'
    assert result['native'][1]['start'] is None
    assert result['network_used'] is False


def test_failed_parser_is_reported_not_usable(tmp_path, monkeypatch):
    folder = tmp_path / 'SH' / '86400'; folder.mkdir(parents=True)
    (folder / '600519.DAT').touch()
    monkeypatch.setattr(module, 'qmt_roots', lambda:[tmp_path])
    monkeypatch.setattr(module, 'latest_prepared', lambda runtime:None)
    def fail(*args): raise ValueError('invalid file')
    monkeypatch.setattr(module, 'read_file', fail)
    result = module.overview(None)
    assert result['offline'][0]['parsed_files'] == 0
    assert result['offline'][0]['start'] is None
    assert result['errors'][0]['error'] == 'invalid file'
    assert result['native'] == []
