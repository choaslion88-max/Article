"""환산 EPS — Yahoo 분기 표에 발표 EPS 행('Diluted EPS'·'Basic EPS')이 없을 때 순이익 ÷ 주식 수로 계산한다.

2026-12 실데이터(OKTA·DELL·MU 등): 분기 열 5개와 'Net Income Common Stockholders'·'Ordinary Shares Number' 는 있는데
EPS 행만 없다. 예전에는 분기 EPS 증가율이 비어 CAN SLIM 의 C 는 0점·'EPS 데이터 없음', 실적 모멘텀의 'EPS 성장'은 0점이었다.
"""
import os
import sys
import types

import pandas as pd
import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import buypoint
import earnmom as em
import krfin
import screener
import ydata

Q5 = ["2025-07-31", "2025-10-31", "2026-01-31", "2026-04-30", "2026-07-31"]      # 1월 결산 회사의 분기 말 (오래된 → 최신)
NI = "Net Income Common Stockholders"
SH = "Ordinary Shares Number"
DERIVED = "순이익÷기말 주식 수"


def stmt(rows: dict, dates=Q5):
    """yfinance 분기 손익 표와 같은 모양: index = 항목 이름, columns = 기간 말 날짜(최신이 왼쪽). 값 None 은 빈 칸."""
    df = pd.DataFrame({k: pd.Series(v, index=pd.to_datetime(dates), dtype=float) for k, v in rows.items()}).T
    return df[sorted(df.columns, reverse=True)]


def no_eps_row(ni=(67, 43, 63, 74, 116), shares=(176.3, 177.2, 177.4, 175.3, 174.8), **more):
    """실제 OKTA 분기 표(2026-12, 백만 단위)와 같은 모양 — EPS 행 없음."""
    return stmt({NI: ni, "Net Income": ni, SH: shares, "Operating Income": (41, 23, 50, 56, 107), **more})


# ---------------------------------------------------------------- 환산 함수
def test_reported_eps_row_is_used_as_is():
    q = stmt({"Diluted EPS": (1.0, 1.1, 1.2, 1.3, 1.5), NI: (67, 43, 63, 74, 116), SH: (176, 177, 177, 175, 175)})
    r = screener.quarterly_eps_growth(q)
    assert r["q_growth"] == pytest.approx(0.5) and r["q_eps_derived"] is None        # 발표값이 있으면 환산하지 않는다
    assert r["q_growth_prev"] is None                                                 # 6개 분기가 없으면 직전 분기 비교 없음
    six = stmt({"Diluted EPS": (0.8, 1.0, 1.1, 1.2, 1.3, 1.5)}, ["2025-04-30"] + Q5)
    assert screener.quarterly_eps_growth(six)["q_growth_prev"] == pytest.approx(1.3 / 0.8 - 1)
    assert screener.derived_mark(r) == "" and screener.derived_mark({"q_eps_derived": float("nan")}) == ""


def test_missing_eps_row_is_derived_from_net_income_and_shares():
    r = screener.quarterly_eps_growth(no_eps_row())
    eps_now, eps_then = 116 / 174.8, 67 / 176.3
    assert r["q_growth"] == pytest.approx(eps_now / eps_then - 1) and r["q_eps_note"] is None
    assert r["q_eps_derived"] == DERIVED and r["q_growth_prev"] is None
    # 순이익 증가율(+73.1%)을 그대로 쓴 것이 아니다 — 주식 수가 줄어든 만큼 EPS 증가율(+74.6%)이 더 높다
    assert r["q_growth"] > 116 / 67 - 1
    assert screener.derived_mark(r) == f"환산 EPS({DERIVED} · 발표값 아님)" and screener.derived_mark(r, short=True) == "환산"


def test_share_count_matters_dilution_lowers_derived_growth():
    r = screener.quarterly_eps_growth(no_eps_row(ni=(100, 100, 100, 100, 130), shares=(100, 105, 110, 115, 120)))
    assert r["q_growth"] == pytest.approx((130 / 120) / (100 / 100) - 1)             # 순이익 +30% 지만 EPS 는 +8.3% → C 미충족
    assert r["q_growth"] < 0.25


def test_diluted_average_shares_preferred_over_period_end_shares():
    q = no_eps_row(**{"Diluted Average Shares": (180, 181, 182, 181, 180)})
    r = screener.quarterly_eps_growth(q)
    assert r["q_eps_derived"] == "순이익÷희석 평균 주식 수"
    assert r["q_growth"] == pytest.approx((116 / 180) / (67 / 180) - 1)
    # 희석 평균 주식 수가 일부 분기에만 있으면(전년 동기 비교 불가) 5개 분기가 다 있는 기말 주식 수를 쓴다
    part = no_eps_row(**{"Diluted Average Shares": (None, None, 182, 181, 180)})
    assert screener.quarterly_eps_growth(part)["q_eps_derived"] == DERIVED
    # 희석 평균 주식 수가 최신 분기에만 없어도 마찬가지 — 최신 분기를 계산할 수 있는 기준을 쓴다
    late = stmt({NI: (50, 67, 43, 63, 74, 116), "Diluted Average Shares": (180, 180, 181, 182, 181, None),
                 SH: (176, 176.3, 177.2, 177.4, 175.3, 174.8)}, ["2025-04-30"] + Q5)
    r = screener.quarterly_eps_growth(late)
    assert r["q_eps_derived"] == DERIVED and r["q_growth"] == pytest.approx((116 / 174.8) / (67 / 176.3) - 1)


def test_common_stockholders_income_preferred_over_net_income():
    q = stmt({"Net Income": (70, 45, 65, 76, 150), NI: (67, 43, 63, 74, 116), SH: (100, 100, 100, 100, 100)})
    assert screener.quarterly_eps_growth(q)["q_growth"] == pytest.approx(116 / 67 - 1)   # 우선주 배당을 뺀 보통주 순이익
    only = stmt({"Net Income": (70, 45, 65, 76, 140), SH: (100, 100, 100, 100, 100)})
    assert screener.quarterly_eps_growth(only)["q_growth"] == pytest.approx(1.0)


def test_turnaround_and_loss_labels_come_from_derived_eps():
    r = screener.quarterly_eps_growth(no_eps_row(ni=(-20, 5, 10, 15, 30)))
    assert r["q_growth"] is None and r["q_eps_note"] == "흑자전환" and r["q_eps_derived"] == DERIVED
    r = screener.quarterly_eps_growth(no_eps_row(ni=(-20, 5, 10, 15, -5)))
    assert r["q_growth"] is None and r["q_eps_note"] == "적자지속" and r["q_eps_derived"] == DERIVED
    r = screener.quarterly_eps_growth(no_eps_row(ni=(20, 5, 10, 15, -5)))
    assert r["q_growth"] < -1 and r["q_eps_note"] == "적자전환"


def test_not_derived_when_it_cannot_be_trusted():
    none = {"q_growth": None, "q_eps_note": None, "q_growth_prev": None, "q_eps_derived": None}
    assert screener.quarterly_eps_growth(stmt({NI: (67, 43, 63, 74, 116)})) == none            # 주식 수 없음
    assert screener.quarterly_eps_growth(stmt({SH: (176, 177, 177, 175, 175)})) == none        # 순이익 없음
    assert screener.quarterly_eps_growth(None) == none and screener.quarterly_eps_growth(pd.DataFrame()) == none
    # 1년 전 분기가 없다 (4개 분기뿐) → 연간 EPS 로 대신하지 않고 비워 둔다
    four = stmt({NI: (43, 63, 74, 116), SH: (177, 177, 175, 175)}, Q5[1:])
    assert screener.quarterly_eps_growth(four) == none
    # 분기가 5개여도 1년 전 분기가 빠져 있으면(가장 오래된 값이 15개월 전) 엉뚱한 분기와 비교하지 않는다
    gap = stmt({NI: (67, 43, 63, 74, 116), SH: (176, 177, 177, 175, 175)},
               ["2025-04-30", "2025-10-31", "2026-01-31", "2026-04-30", "2026-07-31"])
    assert screener.quarterly_eps_growth(gap) == none
    # 최신 분기에 순이익은 있는데 주식 수가 없다 (실데이터 PHM) → 한 분기 전 증가율을 최신인 것처럼 내지 않는다
    stale = stmt({NI: (50, 67, 43, 63, 74, 116), SH: (100, 100, 100, 100, 100, None)}, ["2025-04-30"] + Q5)
    assert screener.quarterly_eps_growth(stale) == none
    # 주식 수가 1년 새 25% 넘게 달라짐 — 실데이터 WAT(59.5M → 196.5M: 합병 + 소급 안 된 분할), RKT(주식 종류 통합)
    jump = no_eps_row(shares=(59.5, 59.5, 98.2, 196.4, 196.5))
    assert screener.quarterly_eps_growth(jump) == none
    ok = no_eps_row(shares=(100, 105, 110, 115, 124))                                          # +24% 는 환산한다
    assert screener.quarterly_eps_growth(ok)["q_eps_derived"] == DERIVED


def test_previous_quarter_growth_is_derived_with_six_quarters():
    q = stmt({NI: (50, 67, 43, 63, 74, 116), SH: (100, 100, 100, 100, 100, 100)}, ["2025-04-30"] + Q5)
    r = screener.quarterly_eps_growth(q)
    assert r["q_growth"] == pytest.approx(116 / 67 - 1) and r["q_growth_prev"] == pytest.approx(74 / 50 - 1)
    assert r["q_eps_derived"] == DERIVED


def test_partial_eps_row_is_not_mixed_with_derived_values():
    """발표 EPS 가 4개 분기뿐(1년 전 분기가 빈 칸)이면 두 분기 모두 환산값으로 비교한다 — 발표값과 환산값을 섞지 않는다."""
    q = stmt({"Diluted EPS": (None, 0.24, 0.35, 0.42, 0.65), NI: (67, 43, 63, 74, 116), SH: (176.3, 177.2, 177.4, 175.3, 174.8)})
    r = screener.quarterly_eps_growth(q)
    assert r["q_eps_derived"] == DERIVED and r["q_growth"] == pytest.approx((116 / 174.8) / (67 / 176.3) - 1)


def test_year_ago_quarter_is_matched_by_date_not_position():
    # 7개 분기(실데이터에 6~7개 열인 종목이 있음): 최신 분기의 1년 전은 4칸 앞 — 날짜로 찾는다
    dates = ["2025-01-31", "2025-04-30"] + Q5
    q = stmt({NI: (10, 20, 67, 43, 63, 74, 116), SH: (100,) * 7}, dates)
    assert screener.quarterly_eps_growth(q)["q_growth"] == pytest.approx(116 / 67 - 1)
    # 53주 회계연도처럼 1년이 371일이어도 같은 분기로 본다
    w53 = stmt({NI: (67, 43, 63, 74, 116), SH: (100,) * 5}, ["2025-07-26", "2025-10-25", "2026-01-31", "2026-05-02", "2026-08-01"])
    assert screener.quarterly_eps_growth(w53)["q_growth"] == pytest.approx(116 / 67 - 1)


# ---------------------------------------------------------------- Yahoo 원자료 → 표 → 증가율
def _yahoo_result(with_eps: bool):
    def item(name, vals):
        return {"meta": {"symbol": ["OKTA"], "type": [name]}, "timestamp": [1],
                name: [{"asOfDate": d, "periodType": "3M", "reportedValue": {"raw": v, "fmt": str(v)}} for d, v in zip(Q5, vals)]}
    res = [item("quarterlyNetIncomeCommonStockholders", (67e6, 43e6, 63e6, 74e6, 116e6)),
           item("quarterlyNetIncome", (67e6, 43e6, 63e6, 74e6, 116e6)),
           item("quarterlyOrdinarySharesNumber", (176264000, 177228000, 177357000, 175347471, 174817000)),
           {"meta": {"symbol": ["OKTA"], "type": ["quarterlyBasicEPS"]}},            # Yahoo 는 값이 없는 항목을 이렇게 준다
           {"meta": {"symbol": ["OKTA"], "type": ["quarterlyDilutedAverageShares"]}},
           {"meta": {"symbol": ["OKTA"], "type": ["annualDilutedEPS"]}}]
    res.append(item("quarterlyDilutedEPS", (0.37, 0.24, 0.35, 0.42, 0.65)) if with_eps
               else {"meta": {"symbol": ["OKTA"], "type": ["quarterlyDilutedEPS"]}})
    return res


def _fake_yahoo(monkeypatch, with_eps: bool, info=None):
    class Data:
        def get_raw_json(self, url, params=None, timeout=30):
            if "timeseries" in url:
                return {"timeseries": {"result": _yahoo_result(with_eps), "error": None}}
            return {"quoteSummary": {"result": [info or {"quoteType": {"shortName": "Okta, Inc."},
                                                         "assetProfile": {"sector": "Technology"},
                                                         "defaultKeyStatistics": {"heldPercentInstitutions": 0.86}}]}}

    class Ticker:
        def __init__(self, t):
            self._analysis = types.SimpleNamespace(_data=Data())
    monkeypatch.setitem(sys.modules, "yfinance", types.SimpleNamespace(Ticker=Ticker))


def test_canslim_fundamentals_from_raw_yahoo_response_without_eps_row(monkeypatch):
    _fake_yahoo(monkeypatch, with_eps=False)
    q = ydata.q_income("OKTA")
    assert "Diluted EPS" not in q.index and "Basic EPS" not in q.index and len(q.columns) == 5   # 열은 5개인데 EPS 행만 없음
    f = screener.fundamentals("OKTA")
    want = (116e6 / 174817000) / (67e6 / 176264000) - 1
    assert f["q_growth"] == pytest.approx(want) and f["q_eps_derived"] == DERIVED and f["fin_src"] == "Yahoo"
    assert f["ni_q_growth"] == pytest.approx(116 / 67 - 1)                # 순이익 증가율 칸은 그대로 따로 둔다
    assert f["a_growth"] is None and f["a_eps_note"] is None             # 연간 EPS 는 환산하지 않는다 (A 는 그대로 비어 있음)


def test_canslim_fundamentals_keep_reported_eps_when_present(monkeypatch):
    _fake_yahoo(monkeypatch, with_eps=True)
    f = screener.fundamentals("OKTA")
    assert f["q_growth"] == pytest.approx(0.65 / 0.37 - 1) and f["q_eps_derived"] is None


# ---------------------------------------------------------------- CAN SLIM 점수·판단 사유
BASE = {"from_high": -0.02, "ud_ratio": 1.3, "vol_surge": 1.0, "rs": 92, "inst": 0.5, "market": "US",
        "price": 102, "ma50": 95, "ma200": 80, "a_growth": 0.3}
BP = {"bp_status": "매수 구간", "pattern": "평평한 베이스", "pivot": 100.0}
UP = {"buy_ok": True, "state": "상승 추세"}


def test_before_fix_missing_row_meant_no_c_points_and_blocked_buy():
    """환산 전의 동작(기록용): 분기 EPS 가 비면 연간 EPS 로 대신하지 않고 C 0점·'–', 판단은 '🔵 C 미충족(EPS 데이터 없음)'."""
    row = {**BASE, "q_growth": None, "q_eps_note": None}
    sc, flags = screener.score_leader(row, 1.0)
    assert flags["C"] == "–" and flags["A"] == "O" and flags["score_detail"].startswith("C0 A15 ")
    act, why = buypoint.decide(BP, UP, row)
    assert act == "🔵 기술적 매수 후보(C 미충족)" and "EPS 데이터 없음" in why and "환산" not in why


def test_derived_c_scores_and_is_marked_in_score_detail_and_reason():
    row = {**BASE, **screener.quarterly_eps_growth(no_eps_row())}                 # 환산 +74.6%
    sc, flags = screener.score_leader(row, 1.0)
    assert flags["C"] == "O" and sc == 96
    assert flags["score_detail"] == f"C20※ A15 N15 S6 L25 I5 M10 = 96 · ※C: 환산 EPS({DERIVED} · 발표값 아님)"
    act, why = buypoint.decide(BP, UP, row)
    assert act == buypoint.BUY_NOW and why.endswith(f"※ C(+75%)는 환산 EPS({DERIVED} · 발표값 아님)")
    # 같은 숫자가 발표 EPS 면 표시가 붙지 않는다
    rep = {**row, "q_eps_derived": None}
    assert "※" not in screener.score_leader(rep, 1.0)[1]["score_detail"] and "환산" not in buypoint.decide(BP, UP, rep)[1]
    # 돌파 전 종목(자격 충족)도 사유에 환산 표시
    act, why = buypoint.decide({**BP, "bp_status": "피벗 근접"}, UP, row)
    assert act == buypoint.WATCH_OK and "자격 충족" in why and "환산 EPS" in why


def test_derived_c_shortfall_says_derived_instead_of_no_data():
    row = {**BASE, **screener.quarterly_eps_growth(no_eps_row(ni=(100, 100, 100, 100, 112), shares=(100,) * 5))}
    sc, flags = screener.score_leader(row, 1.0)
    assert flags["C"] == "X" and flags["score_detail"].startswith("C0※ ")
    act, why = buypoint.decide(BP, UP, row)
    assert act == "🔵 기술적 매수 후보(C 미충족)"
    assert f"+12% (기준 +25% 이상 · 환산 EPS({DERIVED} · 발표값 아님))" in why and "EPS 데이터 없음" not in why
    act, why = buypoint.decide({**BP, "bp_status": "피벗 근접"}, UP, row)
    assert act == buypoint.OBSERVE and "C +12%(환산)" in why
    turn = {**BASE, **screener.quarterly_eps_growth(no_eps_row(ni=(-20, 5, 10, 15, 30)))}
    assert screener.score_leader(turn, 1.0)[1]["C"] == "X"                        # 흑자전환은 환산이어도 증가율이 아니다
    assert "흑자전환(증가율 산정 불가)" in buypoint.decide(BP, UP, turn)[1] and "환산 EPS" in buypoint.decide(BP, UP, turn)[1]


def test_scan_carries_derived_flag_into_result_rows():
    import numpy as np
    idx = pd.bdate_range(end="2026-11-27", periods=500)
    prices, uni = {}, []
    for i in range(12):
        c = pd.Series(100 * np.exp(np.linspace(0, 0.6 + 0.05 * i, 500)), index=idx)
        prices[f"L{i}"] = pd.DataFrame({"Close": c, "Volume": 1_000_000.0})
        uni.append({"ticker": f"L{i}", "code": f"L{i}", "name": f"L{i}", "market": "US"})
    g = screener.quarterly_eps_growth(no_eps_row())
    fake = lambda ts, progress=None: {t: {**g, "a_growth": 0.3, "inst": 0.5, "fin_src": "Yahoo"} for t in ts}  # noqa: E731
    ldf, _ = screener.run_scan(uni, {"US": prices["L0"]}, top_n=5, prices=prices, fundamentals_fn=fake, log=lambda m: None)
    assert not ldf.empty and (ldf["q_eps_derived"] == DERIVED).all() and ldf["score_detail"].str.contains("※C: 환산 EPS").all()


# ---------------------------------------------------------------- 국장: 네이버 발표 EPS 와 Yahoo 환산값을 섞지 않는다
def _kr(monkeypatch, naver: dict, yahoo_q):
    monkeypatch.setattr(krfin, "fundamentals_kr", lambda code, flows=True: {"fin_src": "네이버", **naver})
    monkeypatch.setattr(ydata, "q_income", lambda *a, **k: yahoo_q)
    monkeypatch.setattr(ydata, "a_income", lambda *a, **k: pd.DataFrame())
    monkeypatch.setattr(ydata, "info", lambda *a, **k: {})


def test_kr_naver_reported_quarter_is_not_overwritten_or_marked_by_yahoo_derived(monkeypatch):
    six = stmt({NI: (50, 67, 43, 63, 74, 116), SH: (100,) * 6}, ["2025-04-30"] + Q5)
    _kr(monkeypatch, {"q_growth": 0.40, "q_eps_note": None, "q_growth_prev": None, "a_growth": None, "a_eps_note": None}, six)
    f = screener.fundamentals("000001.KS")                    # 연간 EPS 가 없어 Yahoo 를 조회하지만 분기는 네이버 값 그대로
    assert f["q_growth"] == 0.40 and f.get("q_eps_derived") is None and f["q_growth_prev"] is None
    assert screener.derived_mark(f) == ""
    # 네이버가 '흑자전환' 라벨만 준 종목(증가율 없음)에도 Yahoo 환산 증가율을 끼워 넣지 않는다
    _kr(monkeypatch, {"q_growth": None, "q_eps_note": "흑자전환", "q_growth_prev": None, "a_growth": None, "a_eps_note": None}, six)
    f = screener.fundamentals("000002.KS")
    assert f["q_growth"] is None and f["q_eps_note"] == "흑자전환" and f.get("q_eps_derived") is None


def test_kr_without_naver_eps_gets_yahoo_derived_with_mark(monkeypatch):
    _kr(monkeypatch, {"q_growth": None, "q_eps_note": None, "q_growth_prev": None, "a_growth": 0.3, "a_eps_note": None},
        no_eps_row())
    f = screener.fundamentals("000001.KS")
    assert f["q_growth"] == pytest.approx((116 / 174.8) / (67 / 176.3) - 1) and f["q_eps_derived"] == DERIVED
    assert f["fin_src"] == "네이버+Yahoo" and f["a_growth"] == 0.3


# ---------------------------------------------------------------- 실적 모멘텀 (earnmom)
def _em_yahoo(monkeypatch, q, a=None):
    e = pd.DataFrame()
    tr = pd.DataFrame({"current": [5.5, 6.6], "7daysAgo": [5.5, 6.6], "30daysAgo": [5.0, 6.0], "60daysAgo": [5.0, 6.0],
                       "90daysAgo": [5.0, 6.0]}, index=["0y", "+1y"])
    rv = pd.DataFrame({"upLast30days": [6, 5], "downLast30days": [0, 0]}, index=["0y", "+1y"])
    ee = pd.DataFrame({"numberOfAnalysts": [10, 9], "avg": [5.5, 6.6]}, index=["0y", "+1y"])
    eh = pd.DataFrame({"surprisePercent": [0.05, 0.08, 0.1, 0.12]}, index=pd.to_datetime(Q5[1:]))
    monkeypatch.setattr(ydata, "estimates", lambda t, retries=4: (
        types.SimpleNamespace(), {"tr": tr, "rv": rv, "ee": ee, "re": e, "ends": {}, "fetched": True},
        {"currency": "USD", "shortName": t, "freeCashflow": 1e9, "debtToEquity": 50.0}, eh))
    monkeypatch.setattr(ydata, "q_income", lambda *x, **k: q)
    monkeypatch.setattr(ydata, "a_income", lambda *x, **k: pd.DataFrame() if a is None else a)
    monkeypatch.setattr(ydata, "statements", lambda *x, **k: {"q": q, "a": pd.DataFrame() if a is None else a})


def test_earnmom_fetch_before_fix_left_quarter_growth_empty(monkeypatch):
    """환산 전의 동작(기록용): 분기 EPS 행이 없으면 q_growth 가 비고 'EPS 성장' 0점 — 연간 EPS 로 대신하지 않았다."""
    monkeypatch.setattr(screener, "derived_eps", lambda s: (None, None))
    _em_yahoo(monkeypatch, no_eps_row(), stmt({"Diluted EPS": (1.0, 2.0, 4.0)}, ["2024-01-31", "2025-01-31", "2026-01-31"]))
    rec = em.fetch_one("OKTA", "US")
    assert "q_growth" not in rec and "q_eps_derived" not in rec and rec["a_growth"] == pytest.approx(1.0)
    r = em.add_metrics({**rec, "market": "US", "price": 100.0, "rs": 92})
    total, pts, detail = em.score(r)
    assert pts["EPS성장"] == 0 and "※" not in detail                     # 연간 +100% 가 있어도 분기 점수를 주지 않는다


def test_earnmom_fetch_derives_quarter_growth_and_marks_it(monkeypatch):
    _em_yahoo(monkeypatch, no_eps_row())
    rec = em.fetch_one("OKTA", "US")
    assert rec["q_growth"] == pytest.approx((116 / 174.8) / (67 / 176.3) - 1) and rec["q_eps_derived"] == DERIVED
    assert "q_growth_prev" not in rec and "a_growth" not in rec           # 연간 EPS 는 환산하지 않는다
    r = em.add_metrics({**rec, "market": "US", "price": 100.0, "rs": 92})
    total, pts, detail = em.score(r)
    assert pts["EPS성장"] == 12                                           # 성장 +25%↑ 12점, 가속(직전 분기·연간 비교)은 자료 없음
    assert "EPS성장12※" in detail and detail.endswith(f"= {total:.0f} · ※분기 EPS: 환산 EPS({DERIVED} · 발표값 아님)")
    assert em.eps_mark(r, short=True) == "환산"


def test_earnmom_reported_row_unchanged_and_unmarked(monkeypatch):
    _em_yahoo(monkeypatch, stmt({"Diluted EPS": (0.30, 0.37, 0.24, 0.35, 0.42, 0.65), NI: (50, 67, 43, 63, 74, 116),
                                 SH: (100,) * 6}, ["2025-04-30"] + Q5))
    rec = em.fetch_one("OKTA", "US")
    assert rec["q_growth"] == pytest.approx(0.65 / 0.37 - 1) and rec["q_growth_prev"] == pytest.approx(0.42 / 0.30 - 1)
    assert "q_eps_derived" not in rec
    _, _, detail = em.score(em.add_metrics({**rec, "market": "US", "price": 100.0, "rs": 92}))
    assert "※" not in detail and detail.endswith("= 100")


def test_earnmom_grade_reason_says_derived(monkeypatch):
    def row(t, **kw):
        r = {"ticker": t, "name": t, "market": "US", "price": 100.0, "fy1_eps": 5.5, "fy1_eps_30d": 5.0, "fy2_eps": 6.6,
             "fy2_eps_30d": 6.0, "fy1_up30": 6, "fy1_down30": 0, "fy2_up30": 5, "fy2_down30": 0, "fy1_analysts": 10,
             "fy2_analysts": 9, "q_growth": 0.30, "q_growth_prev": 0.20, "surprise_last": 0.12, "surprise_beats": 4,
             "rs": 92, "fcf": 1e9, "de_ratio": 50.0, "verdict": em.NOW_BUY, **kw}
        em.add_metrics(r)
        r["score"], _, r["score_detail"] = em.score(r)
        return r
    df = em.apply_rules([row("REP"), row("DER", q_eps_derived=DERIVED)]).set_index("ticker")
    assert df.loc["REP", "grade"] == df.loc["DER", "grade"] == "S"        # 환산이라고 등급을 깎지는 않는다 — 표시만 한다
    assert "환산" not in df.loc["REP", "grade_reason"]
    assert df.loc["DER", "grade_reason"].endswith(f"※분기 EPS는 환산 EPS({DERIVED} · 발표값 아님)")
    out = em.apply_rules([row("LOW", q_eps_derived=DERIVED, fy1_analysts=1, fy2_analysts=1)]).set_index("ticker")
    assert out.loc["LOW", "grade"] == "-" and out.loc["LOW", "grade_reason"] == ""   # 후보가 아닌 종목에는 사유를 만들지 않는다


def test_inflection_does_not_read_the_quarterly_eps_row(monkeypatch):
    """실적 변곡점은 분기 EPS 행을 쓰지 않는다 (최근 4개 분기 EPS = 실적 발표 이력) — EPS 행이 있든 없든 결과가 같다."""
    import inflection as ei
    e = pd.DataFrame()
    eh = pd.DataFrame({"epsActual": [0.5, 0.6, 0.7, 0.8]}, index=pd.to_datetime(Q5[1:]))
    monkeypatch.setattr(ydata, "estimates", lambda t, retries=4: (
        types.SimpleNamespace(), {"tr": e, "rv": e, "ee": e, "re": e, "ends": {}, "fetched": True},
        {"currency": "USD", "trailingEps": 1.7, "shortName": t}, eh))
    got = []
    for q in (no_eps_row(), no_eps_row(**{"Diluted EPS": (0.37, 0.24, 0.35, 0.42, 0.65)})):
        monkeypatch.setattr(ydata, "statements", lambda *x, q=q, **k: {"q": q, "a": pd.DataFrame()})
        got.append(ei.fetch_one("OKTA", "US"))
    assert got[0] == got[1] and got[0]["ttm_eps"] == pytest.approx(2.6) and "q_growth" not in got[0]
