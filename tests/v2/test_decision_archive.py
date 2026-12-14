"""C 研究档案：临时库、FastAPI 隔离路由、幂等导入与无效文件隔离。"""
import json

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from quantradar2.decision_archive import DB_NAME, STAGES, build_router
from quantradar2.runtime import Runtime


def _entry(number, title="研究条目", **overrides):
    row = {
        "id": f"Q{number:03d}",
        "title": title,
        "topic": "基础、工具与背景",
        "medium": "背景与生活",
        "status": "原文待核",
        "paper": "未确认原始题名",
        "result": "原始描述：逐条整理的操作要点。",
        "limit": "视频转录与自动摘要，未核对每项表述。",
        "data": "无新增投资数据需求。",
        "link": "",
        "video": "",
        "pair": "",
        "source": "158条笔记索引",
        "line": number + 6,
    }
    row.update(overrides)
    return row


def _manifest(*entries, sha="fingerprint-1"):
    return {"sha": sha, "entries": list(entries)}


def _setup(tmp_path, manifest):
    research = tmp_path / "research"
    target = research / "focus-20261213" / "library.json"
    target.parent.mkdir(parents=True, exist_ok=True)
    if manifest is not None:
        target.write_text(json.dumps(manifest, ensure_ascii=False), encoding="utf-8")
    runtime = Runtime(tmp_path, tmp_path / "absent.env")
    app = FastAPI()
    app.include_router(build_router(runtime, research))
    return TestClient(app), target, runtime


def test_empty_state_and_missing_manifest(tmp_path):
    client, target, runtime = _setup(tmp_path, None)
    with client:
        response = client.get("/api/v2/decision/archive")
        assert response.status_code == 200
        body = response.json()
        assert body["items"] == [] and body["total"] == 0
        assert body["source"]["available"] is False
        assert body["source"]["sha"] is None and body["source"]["entries"] == 0
        assert "不存在" in body["source"]["warning"]
        assert body["stages"] == list(STAGES)
        assert body["stage_notice"]
        assert "索引" in body["index_notice"] and "非论文原文" in body["index_notice"]
        assert client.post("/api/v2/decision/archive/import").status_code == 409
    assert (runtime.root / DB_NAME).is_file()
    assert not (runtime.root / "metadata.sqlite3").exists()


def test_idempotent_import_preserves_raw_fields_and_annotations(tmp_path):
    manifest = _manifest(
        _entry(1, "泰拳绷带缠绕", link="https://arxiv.org/html/2509.25055v3"),
        _entry(2, "另一条研究"),
    )
    client, target, runtime = _setup(tmp_path, manifest)
    with client:
        first = client.post("/api/v2/decision/archive/import")
        assert first.status_code == 200
        assert first.json()["inserted"] == 2 and first.json()["total"] == 2
        after = client.get("/api/v2/decision/archive").json()
        assert after["source"]["sha"] == "fingerprint-1"
        assert after["source"]["entries"] == 2
        assert after["total"] == 2
        one = next(row for row in after["items"] if row["id"] == "Q001")
        assert one["title"] == "泰拳绷带缠绕"
        assert one["limit"].startswith("视频转录")  # 原始证据限制字段
        assert one["result"].startswith("原始描述")  # 原始描述
        assert one["source"] == "158条笔记索引" and one["line"] == 7  # 来源行
        assert one["source_sha"] == "fingerprint-1"
        assert one["stage"] == STAGES[0] and one["note"] == ""

        saved = client.patch(
            "/api/v2/decision/archive/Q001", json={"note": "个人标注", "stage": "有证据"}
        )
        assert saved.status_code == 200
        assert saved.json()["note"] == "个人标注" and saved.json()["stage"] == "有证据"

        repeat = client.post("/api/v2/decision/archive/import").json()
        assert repeat["inserted"] == 0 and repeat["unchanged"] == 2 and repeat["total"] == 2
        rows = client.get("/api/v2/decision/archive").json()["items"]
        annotated = next(row for row in rows if row["id"] == "Q001")
        assert annotated["note"] == "个人标注" and annotated["stage"] == "有证据"

        # 来源内容变化只更新来源字段，个人标注继续保留。
        changed = _manifest(
            _entry(1, "泰拳绷带缠绕", link="https://arxiv.org/html/2509.25055v3",
                   result="修订后的描述"),
            _entry(2, "另一条研究"),
        )
        target.write_text(json.dumps(changed, ensure_ascii=False), encoding="utf-8")
        updated = client.post("/api/v2/decision/archive/import").json()
        assert updated["updated"] == 1 and updated["unchanged"] == 1
        rows = client.get("/api/v2/decision/archive").json()["items"]
        annotated = next(row for row in rows if row["id"] == "Q001")
        assert annotated["note"] == "个人标注" and annotated["stage"] == "有证据"
        assert annotated["result"] == "修订后的描述"
    assert (runtime.root / DB_NAME).is_file()
    assert not (runtime.root / "metadata.sqlite3").exists()


def test_invalid_manifests_never_damage_existing_records(tmp_path):
    client, target, runtime = _setup(tmp_path, _manifest(_entry(1, "原始记录")))
    with client:
        assert client.post("/api/v2/decision/archive/import").status_code == 200
        client.patch("/api/v2/decision/archive/Q001", json={"note": "保留我", "stage": "研读中"})

        bad_cases = [
            _manifest(_entry(1, "重复甲"), _entry(1, "重复乙")),
            _manifest(_entry(1, "   ")),
            _manifest(_entry(1, "不安全链接", link="javascript:alert(1)")),
            _manifest(_entry(1, "不安全链接", video="file:///etc/passwd")),
            {"sha": "x", "entries": "not-a-list"},
            {"sha": "x", "entries": [3]},
        ]
        for bad in bad_cases:
            target.write_text(json.dumps(bad, ensure_ascii=False), encoding="utf-8")
            response = client.post("/api/v2/decision/archive/import")
            assert response.status_code == 409, response.text
            rows = client.get("/api/v2/decision/archive").json()["items"]
            assert len(rows) == 1
            assert rows[0]["title"] == "原始记录"
            assert rows[0]["note"] == "保留我" and rows[0]["stage"] == "研读中"

        target.write_text("{ broken json", encoding="utf-8")
        assert client.post("/api/v2/decision/archive/import").status_code == 409
        broken = client.get("/api/v2/decision/archive").json()
        assert broken["total"] == 1 and broken["source"]["available"] is False
        assert broken["source"]["warning"]
        assert broken["items"][0]["note"] == "保留我"


def test_search_filter_paging_and_patch_input_rejection(tmp_path):
    manifest = _manifest(
        _entry(1, "轮动强弱", topic="策略", medium="论文"),
        _entry(2, "均线趋势", topic="策略", medium="视频"),
        _entry(3, "债券常持", topic="工具", medium="笔记"),
    )
    client, target, _ = _setup(tmp_path, manifest)
    with client:
        assert client.post("/api/v2/decision/archive/import").status_code == 200
        assert len(client.get("/api/v2/decision/archive", params={"q": "均线"}).json()["items"]) == 1
        assert len(client.get("/api/v2/decision/archive", params={"q": "债券", "topic": "策略"}).json()["items"]) == 0
        assert len(client.get("/api/v2/decision/archive", params={"topic": "策略"}).json()["items"]) == 2
        assert len(client.get("/api/v2/decision/archive", params={"medium": "笔记"}).json()["items"]) == 1
        page = client.get("/api/v2/decision/archive", params={"limit": 1, "offset": 1}).json()
        assert page["total"] == 3 and len(page["items"]) == 1
        assert page["items"][0]["id"] == "Q002"

        client.patch("/api/v2/decision/archive/Q003", json={"stage": "证据不足"})
        assert len(client.get("/api/v2/decision/archive", params={"stage": "证据不足"}).json()["items"]) == 1

        assert client.patch("/api/v2/decision/archive/Q001", json={"stage": "可交易"}).status_code == 422
        assert client.patch("/api/v2/decision/archive/Q001", json={"title": "篡改"}).status_code == 422
        assert client.patch("/api/v2/decision/archive/Q404", json={"note": "x"}).status_code == 404
        assert client.get("/api/v2/decision/archive", params={"limit": 0}).status_code == 422
        assert client.patch("/api/v2/decision/archive/Q001", json={"note": 3}).status_code == 422
        rows = client.get("/api/v2/decision/archive").json()["items"]
        assert all(row["title"] != "篡改" for row in rows)


def test_manual_note_is_searchable_and_paging_reaches_every_entry(tmp_path):
    entries = [_entry(i, f"研究{i:03d}") for i in range(1, 26)]
    client, _, _ = _setup(tmp_path, _manifest(*entries))
    with client:
        assert client.post("/api/v2/decision/archive/import").status_code == 200
        saved = client.patch(
            "/api/v2/decision/archive/Q001", json={"note": "独家备注关键词"}
        )
        assert saved.status_code == 200

        found = client.get("/api/v2/decision/archive", params={"q": "独家备注关键词"}).json()
        assert found["total"] == 1 and found["items"][0]["id"] == "Q001"
        # 原始描述与证据限制仍按提示可搜。
        assert client.get("/api/v2/decision/archive", params={"q": "原始描述"}).json()["total"] == 25
        assert client.get("/api/v2/decision/archive", params={"q": "视频转录"}).json()["total"] == 25

        seen = []
        for page in range(1, 4):
            body = client.get(
                "/api/v2/decision/archive", params={"limit": 10, "offset": (page - 1) * 10}
            ).json()
            assert body["total"] == 25
            assert len(body["items"]) == min(10, 25 - (page - 1) * 10)
            seen.extend(item["id"] for item in body["items"])
        assert seen == [f"Q{i:03d}" for i in range(1, 26)]
        assert client.get(
            "/api/v2/decision/archive", params={"limit": 10, "offset": 25}
        ).json()["items"] == []


def test_only_locatable_ids_and_valid_field_types(tmp_path):
    client, target, _ = _setup(tmp_path, _manifest(_entry(1, "原始")))
    with client:
        assert client.post("/api/v2/decision/archive/import").status_code == 200

        for bad_id in ["", "Q 002", "Q001/x", "../Q001", "Q001?", 3]:
            bad = _manifest(_entry(1, "原始", id=bad_id))
            target.write_text(json.dumps(bad, ensure_ascii=False), encoding="utf-8")
            response = client.post("/api/v2/decision/archive/import")
            assert response.status_code == 409, (bad_id, response.text)
            rows = client.get("/api/v2/decision/archive").json()["items"]
            assert len(rows) == 1 and rows[0]["title"] == "原始"

        for bad_path in ["Q 002", "Q001|x", "bad/id"]:
            assert client.patch(
                "/api/v2/decision/archive/" + bad_path, json={"note": "x"}
            ).status_code in (404, 422)
        for bad_body in [
            {"note": ["x"]},
            {"note": {"a": 1}},
            {"stage": 3},
            {"note": "x", "title": "篡改"},
        ]:
            assert client.patch(
                "/api/v2/decision/archive/Q001", json=bad_body
            ).status_code == 422
        assert client.patch("/api/v2/decision/archive/Q999", json={"note": "x"}).status_code == 404
        final = client.patch(
            "/api/v2/decision/archive/Q001", json={"note": "", "stage": STAGES[-1]}
        )
        assert final.status_code == 200
        rows = client.get("/api/v2/decision/archive").json()["items"]
        assert rows[0]["note"] == "" and rows[0]["stage"] == STAGES[-1]
