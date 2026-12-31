"""The card explains archived scores. It must never trade, repair or reinterpret them."""
from copy import deepcopy

import pytest

from quantradar2.advisory import PORTFOLIO_ID, feishu, rank_changes, workpaper
from quantradar2.advisory.engine import SOURCE_SHA
from quantradar2.advisory.store import AdvisoryStore


PREVIOUS, DAY = "2026-12-31", "2027-01-04"


def paper(day, measurements, *, regime="cold", complete=True):
    rows = {}
    for n in range(300):
        code = f"60{n:04}.SH"
        rows[code] = dict(symbol=code, name=f"股票{n}", close=10.0, status="excluded", rank=None,
                          exclusion="st", score=None, facts=None, checks=None, pb_used=None)
    facts = {}
    for n, overrides in enumerate(measurements):
        code = f"60{n:04}.SH"
        values = dict(pb_mrq=.5, quarterly_roa=10 - n / 10, quarterly_roe=5, quarterly_profit_growth=21,
                      quarterly_adjusted_profit=1, quarterly_operating_inflow=4,
                      report_period=20260930, publication_date=20261028)
        facts[code] = values | overrides
        rows[code]["facts"] = facts[code]
        rows[code]["exclusion"] = None
    workpaper.rankings(facts, regime, trace=rows)
    cash, roe, growth = workpaper.THRESHOLDS[regime]
    prior = PREVIOUS if day == DAY else "2026-12-30"
    return dict(schema_version=1, trade_date=day, next_session=DAY if day == PREVIOUS else "2027-01-05",
                run_id="run-" + day, strategy_sha256=SOURCE_SHA, index={"regime": regime},
                counts=dict(members=300), holdings=[], rows=list(rows.values()),
                rules=dict(cash=cash, roe=roe, growth=growth, score="单季 ROA" if regime == "hot" else "单季 ROA ÷ PB"),
                complete_for_delivery=complete, closes=[dict(day=prior), dict(day=day)])


def save(store, p, accepted=False, stamp=17):
    pf = store.portfolio()
    report = dict(run_id=p["run_id"], title="模拟仓", body="只用于核验", items=[], workpaper=p,
                  kind="hold" if p["complete_for_delivery"] else "warning")
    ts = p["trade_date"] + f"T{stamp}:30:00+08:00"
    signal = store.add_signal(pf, p["trade_date"], ts, report)
    if accepted:
        attempt, owner, _ = store.claim_delivery(signal, ts)
        store.receipt(attempt, owner, ts, "accepted", 0, None)
    return signal


def test_cold_exit_and_other_stock_rises_despite_score_decline():
    a = paper(PREVIOUS, [dict(pb_mrq=.9846, quarterly_roa=2.08), dict(pb_mrq=.78, quarterly_roa=.92)])
    b = paper(DAY, [dict(pb_mrq=.99894, quarterly_roa=2.08), dict(pb_mrq=.79, quarterly_roa=.92)])
    a["rows"][0].update(name="上港集团", close=6.29)
    b["rows"][0].update(name="上港集团", close=6.39)
    before = deepcopy((a, b))
    result = rank_changes.explain(a, b, delivered=True)
    assert "飞书正式名单" in result["summary"]
    exit_, rise = result["lines"]
    assert "第 1 名→未入选" in exit_ and "PB 0.98→1.00" in exit_ and "财务指标未变" in exit_
    assert "股价 6.29→6.39" in exit_ and "低于 1" in exit_
    assert "第 2 名→第 1 名" in rise and "上港集团落榜" in rise and "1.1795→1.1646" in rise
    assert (a, b) == before


def test_hot_ignores_price_as_a_score_and_stable_list_is_explicit():
    a = paper(PREVIOUS, [dict(pb_mrq=3.01), dict(pb_mrq=4)], regime="hot")
    b = paper(DAY, [dict(pb_mrq=4.4), dict(pb_mrq=7)], regime="hot")
    result = rank_changes.explain(a, b)
    assert "未变" in result["summary"] and not result["lines"]
    b = paper(DAY, [dict(pb_mrq=4.4, quarterly_roa=8.2), dict(pb_mrq=7)], regime="hot")
    lines = rank_changes.explain(a, b)["lines"]
    assert "ROA" in "".join(lines) and "PB" not in "".join(lines)
    assert any("超过股票0" in line and "自身得分未变" in line for line in lines)


def test_regime_change_ties_and_financial_thresholds():
    a = paper(PREVIOUS, [{}, dict(pb_mrq=4)])
    b = paper(DAY, [{}, dict(pb_mrq=4)], regime="hot")
    changes = rank_changes.explain(a, b)
    assert "冷市→热市" in changes["summary"] and "单季 ROA" in changes["summary"]
    assert any("热市须高于 3" in line for line in changes["lines"])
    assert any("上日未达标" in line for line in changes["lines"])
    c = paper(DAY, [dict(quarterly_roe=1.5, quarterly_profit_growth=-15,
                         quarterly_operating_inflow=2, report_period=20261231)])
    line = rank_changes.explain(a, c)["lines"][0]
    assert all(x in line for x in ["ROE", "净利同比", "现金流入比", "20260930→20261231"])
    d = paper(PREVIOUS, [dict(quarterly_roa=8), dict(quarterly_roa=9)])
    e = paper(DAY, [dict(quarterly_roa=9), dict(quarterly_roa=9)])
    assert "同分按代码排序" in rank_changes.explain(d, e)["lines"][0]


@pytest.mark.parametrize(("reason", "note"), [
    ("paused", "停牌或无成交"), ("st", "ST 风险"), ("removed", "调出沪深 300"),
    ("missing", "数据不齐"), ("unknown", "数据不齐")
])
def test_no_valuation_invented_for_exclusions_and_off_index_holding(reason, note):
    a = paper(PREVIOUS, [{}], complete=False)
    b = paper(DAY, [], complete=False)
    b["holdings"] = [{"symbol": "600000.SH"}]
    if reason == "removed":
        b["rows"][0]["symbol"] = "601111.SH"
    elif reason in ("missing", "unknown"):
        b["rows"][0]["status"] = reason
    else:
        b["rows"][0]["exclusion"] = reason
    line = rank_changes.explain(a, b)["lines"][0]
    assert note in line and "PB" not in line and "得分" not in line


def test_verified_previous_session_prefers_sent_and_never_searches_older(tmp_path):
    store = AdvisoryStore(tmp_path, import_legacy=False)
    pf = store.portfolio()
    now = paper(DAY, [{}, {}])
    save(store, paper("2026-12-30", [{}]))
    assert "缺少上一交易日 2026-12-31" in rank_changes.comparison(store, pf, now)["summary"]
    sent = save(store, paper(PREVIOUS, [{}]), accepted=True)
    save(store, paper(PREVIOUS, [{}, {}]), stamp=18)
    result = rank_changes.comparison(store, pf, now)
    assert result["basis_digest"] == sent["workpaper_digest"] and "飞书正式名单" in result["summary"]
    assert store.rank_baseline(PORTFOLIO_ID, "other-version", PREVIOUS) == (None, False)
    assert store.rank_baseline("other-portfolio", pf["revision_id"], PREVIOUS) == (None, False)
    with store.connection(write=True) as db:
        db.execute("UPDATE advisory_workpapers SET payload=? WHERE digest=?", (b"{}", result["basis_digest"]))
    bad = rank_changes.comparison(store, pf, now)
    assert not bad["lines"] and "未通过核验" in bad["summary"]


def test_prior_partial_never_enters_formal_and_incompatible_source_is_rejected(tmp_path):
    store = AdvisoryStore(tmp_path, import_legacy=False)
    pf = store.portfolio()
    now = paper(DAY, [{}, {}])
    save(store, paper(PREVIOUS, [{}], complete=False), accepted=True)
    assert "数据未齐" in rank_changes.comparison(store, pf, now)["summary"]
    observation = rank_changes.comparison(store, pf, now | {"complete_for_delivery": False})
    assert "仅含可核实样本" in observation["summary"] and observation["lines"]
    save(store, paper(PREVIOUS, [{}]) | {"strategy_sha256": "other"}, stamp=19)
    assert "未通过核验" in rank_changes.comparison(store, pf, now)["summary"]


def test_card_groups_order_escape_determinism_and_size_for_large_change():
    a = paper(PREVIOUS, [{}] * 10 + [dict(pb_mrq=4)] * 10)
    b = paper(DAY, [{}] * 10 + [dict(pb_mrq=4)] * 10, regime="hot")
    for row in b["rows"]:
        row["name"] = "<at @all>" + "超长" * 50
    changes = rank_changes.explain(a, b)
    assert len(changes["lines"]) == 20
    fragment = rank_changes.card_lines(changes)
    assert fragment == rank_changes.card_lines(rank_changes.explain(a, b))
    assert "另有" in fragment[-1] and len(fragment) <= rank_changes.LIMIT + 3
    text = "\n".join(["白马 · 模拟仓 · 日期", "评分前五 · 甲", *fragment, "600001.SH 示例", "仅作策略模拟"])
    signal = dict(kind="plan", strategy_name="白马", trade_date=DAY)
    prepared = feishu.validate_card(text, signal)
    assert [g["label"] for g in prepared.preview["groups"]] == ["候选排名", "排名变化原因", "模拟仓明细", "说明"]
    payload = feishu.payload(prepared, "test", 123)
    assert b"<at" not in payload and b"@all" not in payload and len(payload) < 10_000
