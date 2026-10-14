import struct
from datetime import datetime
from quantradar2.data_health import CHINA,inspect,daily_records

def bars(root,code,days):
    path=root/'SH'/'86400'/(code+'.DAT');path.parent.mkdir(parents=True,exist_ok=True)
    with path.open('wb') as f:
        for day in days:
            row=bytearray(64);struct.pack_into('<I',row,8,int(datetime.fromisoformat(day).replace(tzinfo=CHINA).timestamp()))
            struct.pack_into('<4I',row,12,1000,1100,900,1000);struct.pack_into('<I',row,32,10);struct.pack_into('<Q',row,40,100000)
            f.write(row)
        f.write(b'12345678')
    return path

def test_listing_gap_stale_and_unknown_suspension(tmp_path):
    bars(tmp_path,'600001',['2024-01-03','2024-01-05'])
    bars(tmp_path,'600002',['2024-01-02'])
    report=inspect(['600001.XSHG','600002.XSHG','600003.XSHG'],'2024-01-02','2024-01-05',
        ['2024-01-02','2024-01-03','2024-01-04','2024-01-05'],{'600001.XSHG':{'start_date':'2024-01-03'}},[tmp_path])
    assert report['securities'][0]['gap_dates']==['2024-01-04']
    assert report['securities'][0]['status']=='limited'
    assert report['daily_price']['stale_symbols']==1
    assert report['daily_price']['missing_symbols']==1
    assert report['historical_state']['st']=='unverified'

def test_trailer_and_no_calendar_do_not_claim_ready(tmp_path):
    path=bars(tmp_path,'600001',['2024-01-02'])
    assert daily_records(path)[0]['amount']==1000
    report=inspect(['600001.XSHG'],roots=[tmp_path])
    assert report['expected_trade_date'] is None
    assert report['securities'][0]['status']=='unverified'

def test_corrupt_file_is_reported(tmp_path):
    path=bars(tmp_path,'600001',['2024-01-02']);path.write_bytes(b'bad')
    assert inspect(['600001.XSHG'],roots=[tmp_path])['securities'][0]['status']=='invalid'
