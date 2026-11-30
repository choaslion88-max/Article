import os, sys
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import krfin, screener, buypoint


def test_growth_note_labels():
    assert krfin.growth_note(130, 100) == (0.30000000000000004, None)
    assert krfin.growth_note(50, -20) == (None, "흑자전환")
    assert krfin.growth_note(-5, -20) == (None, "적자지속")
    g, n = krfin.growth_note(-10, 100)
    assert n == "적자전환" and g < -1
    assert krfin.growth_note(None, 100) == (None, None)


def test_annual_eps_strict():
    assert abs(krfin.annual_growth([100, 121, 146.41]) - 0.21) < 1e-9
    assert krfin.annual_growth([-50, -10, 30]) is None and krfin.annual_note([-50, -10, 30]) == "흑자전환"
    assert abs(krfin.annual_growth([-49, 901, 2026]) - (2026 / 901 - 1)) < 1e-9   # 흑자 기준연도부터


def _table_json(rows):
    keys = ["202509", "202512", "202603", "202606", "202609"]
    return {"financeInfo": {"trTitleList": [{"key": k, "isConsensus": "N"} for k in keys],
                            "rowList": [{"title": t, "columns": {k: {"value": str(v)} for k, v in zip(keys, vals)}}
                                        for t, vals in rows.items()]}}


def test_kr_eps_not_replaced_by_net_income(monkeypatch):
    # EPS 행이 없고 순이익만 있는 경우 → C(q_growth)는 비워 두고 순이익 증가율은 따로
    q = _table_json({"매출액": [100, 110, 120, 130, 150], "지배주주순이익": [10, 11, 12, 13, 20]})
    a = {"financeInfo": {"trTitleList": [], "rowList": []}}
    monkeypatch.setattr(krfin, "_get", lambda code, path, timeout=8: q if path.endswith("quarter")
                        else a if path.endswith("annual") else {})
    r = krfin.fundamentals_kr("000000")
    assert r["q_growth"] is None and r["q_eps_note"] is None
    assert abs(r["ni_q_growth"] - 1.0) < 1e-9


def test_kr_turnaround_flagged(monkeypatch):
    q = _table_json({"EPS": [-100, 50, 60, 70, 300], "지배주주순이익": [-5, 3, 4, 5, 20]})
    monkeypatch.setattr(krfin, "_get", lambda code, path, timeout=8: q if path.endswith("quarter") else {})
    r = krfin.fundamentals_kr("000000")
    assert r["q_growth"] is None and r["q_eps_note"] == "흑자전환" and r["ni_q_note"] == "흑자전환"


def test_turnaround_not_counted_as_c_and_reason_shown():
    base = {"from_high": -0.02, "ud_ratio": 1.3, "vol_surge": 1.0, "rs": 92, "inst": 0.5, "market": "US"}
    sc, flags = screener.score_leader({**base, "q_growth": None, "q_eps_note": "흑자전환", "a_growth": None}, 1.0)
    assert flags["C"] == "X" and flags["score_detail"].startswith("C0 ")
    r = {"bp_status": "매수 구간", "pattern": "평평한 베이스"}
    row = {"price": 102, "ma50": 95, "ma200": 80, "rs": 90, "q_growth": None, "q_eps_note": "흑자전환", "a_growth": 0.3}
    act, why = buypoint.decide(r, {"buy_ok": True, "state": "상승 추세"}, row)
    assert act == "🔵 기술적 매수 후보(C 미충족)" and "흑자전환" in why
