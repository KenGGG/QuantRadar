from quantradar2.offline_validation import format_diagnostic

def test_format_loss_is_explicit_and_does_not_mutate_raw_values():
    raw=dict(date='2024-01-02',open=1,high=1.1,low=.9,close=1,volume=100,amount=123.45)
    official=dict(raw,volume=10000,amount=12345.9)
    result=format_diagnostic([raw],[official],'etf')
    assert result['status']=='compatible_with_declared_losses'
    assert result['volume_scale']==100 and result['max_absolute_errors']['amount']>.8
    assert raw['volume']==100 and raw['amount']==123.45
    assert format_diagnostic([raw],[dict(official,close=1.2)],'etf')['status']=='failed'
    assert format_diagnostic([raw],[],'etf')['status']=='failed'
    assert format_diagnostic([raw],[official],'stock')['status']=='compatible_with_declared_losses'
