import json
import struct
from datetime import datetime
from pathlib import Path
import pytest
from quantradar2.qmt_files import read_file,PARSER_REVISION,provenance
from quantradar2.data_health import CHINA,check
from quantradar2.runtime import Runtime
from test_data_health import bars


def test_actual_upstream_parser_preserves_file_reference_and_source_bytes(tmp_path):
    path=bars(tmp_path,'600001',['2024-01-02'])
    data=bytearray(path.read_bytes());struct.pack_into('<I',data,60,1234);path.write_bytes(data)
    original=path.read_bytes()
    rows=read_file(path)
    assert rows[0]['file_pre_close']==1.234
    assert rows[0]['close']==1 and rows[0]['volume']==10 and rows[0]['amount']==1000
    assert path.read_bytes()==original
    assert provenance()['revision']==PARSER_REVISION


def test_actual_parser_rejects_partial_record_and_duplicate_dates(tmp_path):
    path=bars(tmp_path,'600001',['2024-01-02','2024-01-02'])
    with pytest.raises(ValueError,match='Duplicate'):read_file(path)
    path.write_bytes(b'bad')
    with pytest.raises(ValueError,match='layout'):read_file(path)


def test_big_qmt_metadata_sentinel_is_not_a_quote(tmp_path):
    path=bars(tmp_path,'600001',['2024-01-02','2024-01-03'])
    quotes=path.read_bytes()
    header=bytearray(64)
    struct.pack_into('<Q',header,0,0x7ffffffffffffffe)
    struct.pack_into('<I',header,8,2254583040)
    struct.pack_into('<I',header,36,400)
    struct.pack_into('<2f',header,52,1.,1.)
    path.write_bytes(header+quotes)
    original=path.read_bytes()
    assert [r['date'] for r in read_file(path)]==['2024-01-02','2024-01-03']
    assert path.read_bytes()==original
    broken=bytearray(quotes);struct.pack_into('<I',broken,8,2254583040)
    path.write_bytes(broken)
    with pytest.raises(ValueError,match='timestamp'):read_file(path)


def test_financial_columns_keep_unknowns_nulls_and_announcement_date(tmp_path):
    path=tmp_path/'600001_7001.DAT';block=bytearray(1264)
    report=int(datetime(2024,6,30,tzinfo=CHINA).timestamp()*1000)
    announce=int(datetime(2024,8,20,tzinfo=CHINA).timestamp()*1000)
    struct.pack_into('<2q',block,0,report,announce)
    struct.pack_into('<Q',block,16,0x7FEFFFFFFFFFFFFF)
    path.write_bytes(block)
    row=read_file(path,'finance')[0]
    assert row['report_date'].startswith('2024-06-30') and row['announce_date'].startswith('2024-08-20')
    assert len(row['data']['values'])==156 and row['data']['values'][0] is None
    assert len(row['data']['column_names'])==156


def test_health_operates_without_sdk_or_running_data_service(tmp_path,monkeypatch):
    root=tmp_path/'qmt';bars(root/'datadir','600001',['2024-01-02'])
    monkeypatch.setenv('QUANTRADAR2_QMT_ROOT',str(root))
    monkeypatch.setattr('quantradar2.data_health.connect',lambda *_:pytest.fail('No SDK/service call allowed'))
    report=check(Runtime(tmp_path/'runtime',tmp_path/'absent.env'),['600001.XSHG'],'2024-01-02','2024-01-02')
    assert report['securities'][0]['records']==1
    assert report['expected_trade_date'] is None and report['daily_price']['status']=='limited'
    assert report['parser']['sdk_required'] is False
