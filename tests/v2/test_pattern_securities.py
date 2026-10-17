import pytest
from quantradar2.pattern_research.securities import SecurityCatalog


def test_display_directory_implicit_security_index():
    payload=dict(dtype='dataframe',columns=['display_name','name','qmt_code'],
                 records=[['000001.XSHE','平安银行','000001','000001.SZ'],
                          ['002594.XSHE','比亚迪','002594','002594.SZ']])
    assert SecurityCatalog.decode(payload)=={'000001.XSHE':'平安银行','002594.XSHE':'比亚迪'}


def test_rejects_ambiguous_metadata_instead_of_shifting_names():
    with pytest.raises(ValueError):
        SecurityCatalog.decode(dict(dtype='dataframe',columns=['display_name'],records=[['平安银行']]))
    assert SecurityCatalog.name(dict(name='000001'),'000001.XSHE') is None
