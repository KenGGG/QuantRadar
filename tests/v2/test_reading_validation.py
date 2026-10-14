from quantradar2.reading_validation import compare,tables_to_rows

def test_missing_rows_and_units_cannot_be_hidden():
    row=dict(date='2024-01-02',open=1,high=1,low=1,close=1,volume=100,amount=1000)
    assert compare([row],[row])['status']=='passed'
    assert compare([row],[])['status']=='failed'
    assert compare([row],[dict(row,amount=10)])['mismatches'][0]['field']=='amount'
    assert compare([],[])['status']=='unverified'

def test_official_nan_fill_rows_excluded():
    table={'index':['600001.SH'],'columns':['20240102','20240103'],'data':[[1,None]]}
    assert tables_to_rows({'close':table},'600001.SH')==[{'date':'2024-01-02','close':1}]
