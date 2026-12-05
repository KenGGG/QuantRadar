import hashlib
import json
import zipfile
from pathlib import Path
from unittest.mock import Mock

import pandas as pd
import pytest
from fastapi.testclient import TestClient

from quantradar2 import acquisition, calendar_archive, snapshot_bundle, source_drift
from quantradar2.api import create_app
from quantradar2.offline_validation import adjustment_diagnostic
from quantradar2.prepared import FIELDS, load_snapshot, prepare
from quantradar2.runtime import Runtime
from test_prepared import DataSource


def test_official_calendar_closed_interval_and_corruption(tmp_path, monkeypatch):
    r=Runtime(tmp_path, tmp_path/"missing")
    monkeypatch.setattr(calendar_archive,"closed_through",lambda:"2024-01-04")
    dates=["2024-01-02","2024-01-03","2024-01-04","2024-01-05"]
    sha=calendar_archive.archive(r,dates[0],dates[-1],dates)
    assert calendar_archive.lookup(r,dates[0],dates[-1]) is None
    days,_,source=calendar_archive.lookup(r,dates[0],"2024-01-04")
    assert days==dates[:-1] and source["sha256"]==sha
    path=next((r.root/"calendars").glob("*.json"))
    path.write_bytes(path.read_bytes()+b" ")
    with pytest.raises(ValueError,match="校验失败"):
        calendar_archive.lookup(r,dates[0],"2024-01-04")


def test_resume_then_native_cache_hit_without_service(tmp_path):
    rt=Runtime(tmp_path,tmp_path/"data.env")
    source=DataSource()
    source._connection=Mock()
    original=source.get_security_info
    def disconnect(security,date):
        if date=="2024-01-03":
            raise ConnectionError("disconnected")
        return original(security,date)
    source.get_security_info=disconnect
    body=dict(start="2024-01-02",end="2024-01-05",reference="2024-01-05",
              securities=["510300.XSHG"],warmup_bars=84)
    env={k:"test" for k in ("adapter_fingerprint","source_fingerprint","native_config_fingerprint","dependency_versions")}
    def run():
        return acquisition.acquire(rt,body,Mock(),provider_factory=lambda r:source,environment=env)
    with pytest.raises(ConnectionError):
        run()
    assert not list((tmp_path/"data-cache").glob("*/dataset-manifest.json"))
    source.get_security_info=original
    result=run()
    assert result["reused"]>0
    plan=result["scope"]
    req=dict(result["request"],refresh_data=False)
    offline=prepare(Mock(side_effect=AssertionError("network")),req,plan,tmp_path/"offline",
                    tmp_path/"data-cache",env,{"task":"offline"})
    assert offline["cache_hit"]
    data,_=load_snapshot(tmp_path/"offline")
    prepare(DataSource(),req,plan,tmp_path/"direct",tmp_path/"control-cache",env,{})
    direct,_=load_snapshot(tmp_path/"direct")
    data.pop("acquired_at")
    direct.pop("acquired_at")
    assert data==direct


def test_extension_corrects_drift_and_rejects_missing_day(tmp_path):
    src=DataSource()
    p=acquisition.ResumeProvider(src,Runtime(tmp_path,tmp_path/"none"),tmp_path/"parts",Mock())
    p.get_trade_days("2024-01-01","2024-02-29")
    args=dict(start_date="2024-01-01",end_date="2024-01-31",frequency="daily",fq="none",fields=FIELDS)
    p.get_price("510300.XSHG",**args)
    src.frame.loc["2024-01-30","close"]=2
    args["end_date"]="2024-02-29"
    with pytest.raises(ValueError,match="边界已变更"):
        p.get_price("510300.XSHG",**args)
    src.frame=src.frame.drop(pd.Timestamp("2024-02-06"))
    with pytest.raises(ValueError,match="2024-02-06"):
        p.get_price("510300.XSHG",**args)
    assert not (tmp_path/"parts/510300.XSHG/raw-2024-02-01.json").exists()


def test_tail_history_and_unexplained_adjustment():
    a=[dict(date="2024-01-01",close=10),dict(date="2024-01-02",close=9)]
    tail=a+[dict(date="2024-01-03",close=9)]
    assert source_drift.compare_rows(a,tail,"2024-01-02")["status"]=="tail_extended"
    modified=[dict(a[0],close=11),*tail[1:]]
    assert source_drift.compare_rows(a,modified,"2024-01-02")["historical_dates"]==["2024-01-01"]
    adjusted=[dict(r,close=9) for r in a]
    actions=[dict(date="2024-01-02",interest=1)]
    assert adjustment_diagnostic(a,adjusted,actions)["status"]=="checked"
    assert adjustment_diagnostic(a,adjusted,[])["status"]=="failed"


def test_restore_rejects_unexpected_member_before_creating_target(tmp_path):
    path=tmp_path/"bundle.zip"
    with zipfile.ZipFile(path,"w") as z:
        z.writestr("../outside","bad")
    sha=hashlib.sha256(path.read_bytes()).hexdigest()
    with pytest.raises(ValueError,match="清单"):
        snapshot_bundle.restore(path,tmp_path/"clean",sha)
    assert not (tmp_path/"outside").exists() and not (tmp_path/"clean").exists()
    with pytest.raises(ValueError,match="SHA-256"):
        snapshot_bundle.restore(path,tmp_path/"clean","0"*64)


def test_reliability_overview_read_only_and_bad_scope(tmp_path):
    r=Runtime(tmp_path,tmp_path/"absent")
    with TestClient(create_app(r,worker=False)) as client:
        assert client.get("/api/v2/data/reliability").json()["job"]["status"]=="not_started"
        assert not (tmp_path/"calendars").exists() and not (tmp_path/"data-cache").exists()
        bad=dict(securities=["../foo"], start="2024-01-01",end="2024-01-02",reference="2024-01-02")
        for action in ["calendar","acquire","coverage","validate"]:
            assert client.post("/api/v2/data/reliability/"+action,json=bad).status_code==400
