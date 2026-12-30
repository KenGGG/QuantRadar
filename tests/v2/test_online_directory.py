from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from quantradar2.provider import ResearchQmtProvider


@pytest.mark.parametrize("explicit", [False, True])
def test_online_directory_preserves_security_index(explicit):
    payload = {"dtype": "dataframe", "columns": ["display_name", "qmt_code"],
               "records": [["000001.XSHE", "Ping An", "000001.SZ"]]}
    if explicit:
        payload.update(columns=["code", *payload["columns"]], index_columns=["code"], index_names=["security"])
    provider = SimpleNamespace(_connection=Mock())
    provider._connection.request.return_value = payload
    frame = ResearchQmtProvider.get_all_securities(provider)
    assert frame.loc["000001.XSHE"].to_dict() == {"display_name": "Ping An", "qmt_code": "000001.SZ"}
