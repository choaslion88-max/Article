import datetime as dt
import os
import sys

import numpy as np
import pandas as pd

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import earnmom as em  # noqa: E402
import earnscan  # noqa: E402
import inflection as ei  # noqa: E402
import quality as ql  # noqa: E402

TODAY = dt.date(2026, 12, 2)


def _px(n=120, close=100.0, vol=1e6):
    idx = pd.bdate_range(end="2026-12-01", periods=n)
    return pd.DataFrame({"Open": close, "High": close * 1.01, "Low": close * 0.99, "Close": close, "Volume": vol}, index=idx)


def _stmt(shares, rev, op, a_rev=(100, 110, 120, 130), a_op=(10, 11, 12, 13)):
    q = pd.to_datetime(["2025-09-30", "2025-12-31", "2026-03-31", "2026-06-30", "2026-09-30"])
    a = pd.to_datetime(["2022-12-31", "2023-12-31", "2024-12-31", "2025-12-31"])
    qd = pd.DataFrame({"Ordinary Shares Number": shares, "Total Revenue": rev, "Operating Income": op}, index=q).T
    ad = pd.DataFrame({"Total Revenue": a_rev, "Operating Income": a_op, "Operating Cash Flow": (5, 6, 7, 8),
                       "Net Income": (4, 5, 6, 7)}, index=a).T
    return {"q": qd, "a": ad}


def _keys(r, **kw):
    return set(filter(None, ql.assess(r, today=TODAY, **kw)["risk_keys"].split(",")))


# ---------------------------------------------------------------- 원자료 → 점검용 값
def test_raw_fields_from_yahoo():
    ts = dt.datetime(2026, 12, 5, tzinfo=dt.timezone.utc).timestamp()
    info = {"_earn_ts": ts, "_earn_est": True, "shortPercentOfFloat": 0.16, "sharesShort": 120, "sharesShortPriorMonth": 100,
            "operatingCashflow": -50.0, "netIncomeToCommon": 100.0}
    ee = pd.DataFrame({"avg": [10.0], "low": [6.0], "high": [13.0], "numberOfAnalysts": [12]}, index=["0y"])
    tr = pd.DataFrame({"current": [10.0], "30daysAgo": [9.0]}, index=["0y"])
    rv = pd.DataFrame({"upLast30days": [1]}, index=["0y"])
    f = ql.raw_fields(info, {"ee": ee, "tr": tr, "rv": rv},
                      _stmt((100, 100, 105, 110, 115), (10, 11, 12, 13, 9), (1, 1.1, 1.2, 1.3, 1.4)))
    assert f["rk_earn_date"] == "2026-12-05" and f["rk_earn_est"] is True
    assert f["rk_short_pct"] == 0.16 and abs(f["rk_short_chg"] - 0.2) < 1e-9
    assert abs(f["rk_disp"] - 0.7) < 1e-9 and abs(f["rk_rev30"] - 1 / 9) < 1e-9 and f["rk_up30"] == 1 and f["rk_n"] == 12
    assert abs(f["rk_shares_yoy"] - 0.15) < 1e-9 and abs(f["rk_rev_yoy"] + 0.1) < 1e-9
    assert abs(f["rk_opm_ttm"] - 5.0 / 45) < 1e-9 and f["rk_opm_hist"] == [0.1, 0.1, 0.1, 0.1]
    assert f["rk_ocf"] == -50.0 and f["rk_ni"] == 100.0
    assert f["rk_op_q"] == 1.4 and abs(f["rk_rev_a_yoy"] - (130 / 120 - 1)) < 1e-9      # 최근 분기 영업손익 · 직전 연도 매출 증가율
    loss = ql.raw_fields({}, {}, _stmt((100,) * 5, (10, 11, 12, 13, 14), (1, 1, 1, 1, -0.5)))
    assert loss["rk_op_q"] == -0.5 and loss["rk_opm_ttm"] > 0                           # 최근 분기만 적자 (4개 분기 합은 흑자)
    assert ql.raw_fields(None, None, None) == {} and ql.raw_fields({}, {}, {"q": pd.DataFrame(), "a": pd.DataFrame()}) == {}


def test_share_count_is_used_as_yahoo_reports_it():
    """Yahoo 주식 수는 이미 분할이 반영된 값 — 분할 비율로 다시 나누지 않는다 (실데이터: KLA 10:1 분할, 변화율 −0.9%)."""
    st = _stmt((100, 100, 100, 100, 101), (10,) * 5, (1,) * 5)
    split = {"lastSplitFactor": "10:1", "lastSplitDate": dt.datetime(2026, 5, 20, tzinfo=dt.timezone.utc).timestamp()}
    f = ql.raw_fields(split, {}, st)
    assert abs(f["rk_shares_yoy"] - 0.01) < 1e-9 and f["rk_split"] == "10:1"          # 기간 중 분할은 참고 표시만
    old = {"lastSplitFactor": "10:1", "lastSplitDate": dt.datetime(2020, 5, 20, tzinfo=dt.timezone.utc).timestamp()}
    assert "rk_split" not in ql.raw_fields(old, {}, st)
    a_only = {"q": pd.DataFrame(), "a": pd.DataFrame({"Ordinary Shares Number": (100, 120)},
                                                     index=pd.to_datetime(["2024-12-31", "2025-12-31"])).T}
    assert abs(ql.raw_fields({}, {}, a_only)["rk_shares_yoy"] - 0.2) < 1e-9           # 분기 자료가 없으면 연간


# ---------------------------------------------------------------- 판정
def test_earnings_date_rules():
    base = {"market": "US"}
    assert "earn_soon" in _keys({**base, "rk_earn_date": "2026-12-05"})              # D-3 → 매수 보류
    assert "earn_soon" in _keys({**base, "rk_earn_date": "2026-12-09"})              # D-7
    assert _keys({**base, "rk_earn_date": "2026-12-12"}) == {"earn_near"}            # D-10 → 주의
    assert _keys({**base, "rk_earn_date": "2027-01-20"}) == set()
    r = ql.assess({**base, "rk_earn_date": "2026-12-05", "rk_earn_est": True}, today=TODAY)
    assert "실적 발표 D-3(추정)" in r["risk_block"] and r["days_to_earn"] == 3 and ql.blocked(r)
    past = ql.assess({**base, "rk_earn_date": "2026-11-01"}, today=TODAY)            # 지난 날짜는 모름으로
    assert not ql.blocked(past) and "실적 발표일" in past["risk_miss"]


def test_dilution_rules():
    us = {"market": "US"}
    r = ql.assess({**us, "rk_shares_yoy": 0.12}, today=TODAY)
    assert ql.blocked(r) and "주식 수 +12%(1년)" in r["risk_block"]                   # 미장: 10% 이상이면 매수 보류
    assert ql.blocked(ql.assess({**us, "rk_shares_yoy": 1.0}, today=TODAY))           # 분할은 이미 반영된 값이라 큰 증가도 실제 발행
    assert _keys({**us, "rk_shares_yoy": 0.07}) == {"shares_up_small"}
    assert not ql.blocked(ql.assess({**us, "rk_shares_yoy": 0.07}, today=TODAY))
    assert "자사주" in ql.assess({**us, "rk_shares_yoy": -0.04}, today=TODAY)["risk_good"]
    kr = {"market": "KOSDAQ"}
    w = ql.assess({**kr, "rk_shares_yoy": 0.2}, today=TODAY)                          # 국장: 주식 수만으로는 주의 (삼성전자 +11.7% 같은 자료 흔들림)
    assert not ql.blocked(w) and "공시 미조회" in w["risk_warn"]
    w = ql.assess({**kr, "rk_shares_yoy": 0.2, "rk_s2": True}, today=TODAY)
    assert not ql.blocked(w) and "유상증자 여부 공시로 확인" in w["risk_warn"] and "미조회" not in w["risk_warn"]
    assert _keys({**kr, "rk_shares_yoy": 0.2, "rk_s2": True, "rk_bonus": True}) == set()     # 무상증자·분할 공시가 있으면 제외
    r = ql.assess({**kr, "rk_s2": True, "rk_dil_issue": "유상증자 결정(2026-10-12)", "rk_dil_bond": "전환사채 발행 결정(2026-09-01)"},
                  today=TODAY)                                                         # 국장: 유상증자 결정 공시가 있어야 매수 보류
    assert ql.blocked(r) and "유상증자 결정(2026-10-12)" in r["risk_block"] and "전환사채 발행 결정" in r["risk_warn"]


def test_dilution_filing_titles():
    f = lambda *t: ql.dilution_filings([{"date": dt.date(2026, 10, 12), "title": x} for x in t])  # noqa: E731
    assert f("주요사항보고서(유상증자결정)") == (["유상증자 결정(2026-10-12)"], [], False)
    assert f("[기재정정]주요사항보고서(전환사채권발행결정)")[1] == ["전환사채 발행 결정(2026-10-12)"]
    assert f("주요사항보고서(신주인수권부사채권발행결정)")[1] == ["신주인수권부사채 발행 결정(2026-10-12)"]
    assert f("주요사항보고서(무상증자결정)") == ([], [], True) and f("주식분할결정")[2] is True
    assert f("주요사항보고서(유무상증자결정)") == (["유상증자 결정(2026-10-12)"], [], True)
    assert f("유상증자결정(종속회사의주요경영사항)", "단일판매ㆍ공급계약체결", "분기보고서 (2026.09)") == ([], [], False)


def test_cash_margin_liquidity_market_rules():
    us = {"market": "US"}
    r = ql.assess({**us, "rk_ocf": -50.0, "rk_ni": 100.0}, today=TODAY)
    assert ql.blocked(r) and "영업현금흐름 적자" in r["risk_block"]
    assert _keys({**us, "rk_ocf": 30.0, "rk_ni": 100.0}) == {"cash_low"}
    assert _keys({**us, "rk_ocf": 90.0, "rk_ni": 100.0}) == set()
    assert _keys({**us, "rk_ocf": -50.0, "rk_ni": 100.0, "sector": "Financial Services"}) == set()   # 금융은 제외
    assert _keys({**us, "rk_ocf": -50.0, "rk_ni": -10.0}) == set()                   # 적자 기업은 이 규칙 대상 아님
    assert "rev_down" in _keys({**us, "rk_rev_yoy": -0.05, "q_growth": 0.4})
    assert "rev_down" in _keys({**us, "rk_rev_yoy": -0.05, "ntm_growth": 0.4})       # 변곡점 행은 향후 4분기 증가율로
    assert "margin_down" in _keys({**us, "rk_opm_ttm": 0.08, "rk_opm_hist": [0.10, 0.12]})
    assert "동반 개선" in ql.assess({**us, "rk_opm_ttm": 0.15, "rk_opm_hist": [0.10, 0.12], "rk_rev_yoy": 0.2}, today=TODAY)["risk_good"]
    # 거래대금: 미장 $5M, 국장 10억원
    assert "illiquid" in _keys(us, price_df=_px(close=10.0, vol=1e5))                # $1M
    assert "thin_trade" in _keys(us, price_df=_px(close=10.0, vol=7e5))              # $7M (하한의 2배 미만)
    assert _keys(us, price_df=_px(close=100.0, vol=1e6)) == set()
    kr = ql.assess({"market": "KOSDAQ"}, price_df=_px(close=5000.0, vol=1e5), today=TODAY)      # 5억원
    assert ql.blocked(kr) and "5억원" in kr["risk_block"] and abs(kr["avg_value"] - 5e8) < 1
    assert ql.avg_value(None) is None and ql.avg_value(_px().drop(columns=["Volume"])) is None
    # 시장 국면
    assert "market_down" in _keys(us, market={"state": "하락 추세", "score": 0.0})
    weak = ql.assess(us, market={"state": "조정/혼조", "score": 0.5}, today=TODAY)
    assert weak["risk_keys"] == "market_weak" and weak["risk_warn"] == "" and weak["market_note"] == "시장 조정/혼조"
    assert _keys(us, market={"state": "상승 추세", "score": 1.0}) == set()
    assert _keys(us, market={"state": "알수없음", "score": 0.5}) == set()


def test_flows_short_insider_estimates_cyclical_rules():
    kr, us = {"market": "KOSPI"}, {"market": "US"}
    assert "flow_out" in _keys({**kr, "rk_flow_days": "2/10", "rk_flow_net": -1e6})
    assert "외국인·기관 순매수" in ql.assess({**kr, "rk_flow_days": "8/10", "rk_flow_net": 1e6}, today=TODAY)["risk_good"]
    assert _keys({**kr, "rk_flow_days": "5/10", "rk_flow_net": -1e6}) == set()
    assert "short_high" in _keys({**us, "rk_short_pct": 0.16})
    assert "short_rise" in _keys({**us, "rk_short_pct": 0.06, "rk_short_chg": 0.3})
    assert _keys({**us, "rk_short_pct": 0.02, "rk_short_chg": 0.5}) == set()
    assert _keys({**us, "rk_ins_net_pct": -35.6}) == set()                           # 내부자 요약은 쓰지 않는다 (자료가 신호로 못 씀)
    assert "est_wide" in _keys({**us, "rk_disp": 0.7}) and _keys({**us, "rk_disp": 0.2}) == set()
    assert "est_thin" in _keys({**us, "rk_rev30": 0.08, "rk_up30": 1, "rk_n": 12})
    assert _keys({**us, "rk_rev30": 0.08, "rk_up30": 6, "rk_n": 12}) == set()
    assert "group_weak" in _keys({**us, "group_rs": 20.0, "group_n": 5})
    assert "업종 강세" in ql.assess({**us, "group_rs": 85.0, "group_n": 5}, today=TODAY)["risk_good"]
    cyc = {**us, "industry": "Semiconductors", "rk_opm_ttm": 0.45, "rk_opm_hist": [0.20, 0.15, 0.30, 0.35]}   # 중앙값 25% 의 1.8배
    assert "cyclical_peak" in _keys(cyc)
    assert "cyclical_peak" not in _keys({**cyc, "industry": "Software - Application"})          # 경기순환 업종만
    assert "cyclical_peak" not in _keys({**cyc, "rk_opm_ttm": 0.30})                             # 과거 최고가 아니면 해당 없음
    assert "cyclical_peak" in _keys({**us, "sector": "Energy", "rk_opm_hist": [0.05, 0.08, 0.06, 0.20]})   # 분기 자료 없으면 연간


def test_group_rs_and_text():
    rows = [{"market": "US", "industry": "X", "rs": v} for v in (10, 20, 90)] + [{"market": "US", "industry": "Y", "rs": 50},
                                                                                 {"market": "KOSPI", "industry": "X", "rs": 99}]
    ql.add_group_rs(rows)
    assert rows[0]["group_rs"] == 20 and rows[0]["group_n"] == 3 and rows[3]["group_rs"] is None and rows[4]["group_rs"] is None
    clean = ql.assess({"market": "US", "rk_earn_date": "2027-02-01", "rk_shares_yoy": 0.0, "rk_ocf": 9.0, "rk_ni": 10.0},
                      price_df=_px(), today=TODAY)
    assert clean["risk_txt"] == "✔ 특이사항 없음" and not ql.blocked(clean)
    assert ql.assess({"market": "US"}, today=TODAY)["risk_txt"].startswith("자료 부족")
    mix = ql.assess({"market": "US", "rk_earn_date": "2026-12-04", "rk_short_pct": 0.2, "rk_shares_yoy": -0.05}, today=TODAY)
    assert mix["risk_txt"].startswith("⛔ ") and " | △ " in mix["risk_txt"] and " | ✚ " in mix["risk_txt"]
    assert not ql.blocked({"risk_block": float("nan")}) and not ql.blocked({}) and not ql.blocked(None)


# ---------------------------------------------------------------- 등급·종합 판단 반영
def test_blocked_stock_is_downgraded_to_review_grade():
    r = {"ticker": "A", "market": "US", "covered": True, "aaii_pass": True, "score": 90, "verdict": em.NOW_BUY}
    assert em.grade_of(r)[0] == "S"
    g, why = em.grade_of({**r, "risk_block": "실적 발표 D-3 — 발표 뒤 매수 검토"})
    assert g == "C" and "위험 신호: 실적 발표 D-3" in why
    assert em.grade_of({**r, "risk_block": ""})[0] == "S" and em.grade_of({**r, "risk_block": float("nan")})[0] == "S"


def test_inflection_action_and_combined_verdict_with_risk():
    b = {"ticker": "A", "name": "A", "market": "US", "price": 100.0, "verdict": ei.BUY, "score": 70, "t_verdict": em.NOW_BUY}
    assert ei.action_of(b) == ei.BUY_NOW_ACTION
    assert ei.action_of({**b, "risk_block": "주식 수 +18%(1년) — 희석"}) == ei.BUY_RISK_ACTION
    assert ei.action_of({**b, "t_verdict": em.WAIT, "risk_block": "x"}) == ei.BUY_WAIT_ACTION
    a = {"ticker": "A", "name": "A", "market": "US", "price": 100.0, "grade": "C", "aaii_pass": True, "score": 90,
         "verdict": em.NOW_BUY, "fetch_failed": False, "timing_stop": 95.0, "risk_block": "실적 발표 D-3", "risk_txt": "⛔ 실적 발표 D-3"}
    c = earnscan.combine(pd.DataFrame([a]), pd.DataFrame([{**b, "risk_block": "실적 발표 D-3"}]))
    assert c.loc[0, "combo"] == earnscan.BOTH_RISK and c.loc[0, "risk_txt"] == "⛔ 실적 발표 D-3"
    ok = earnscan.combine(pd.DataFrame([{**a, "grade": "S", "risk_block": "", "risk_txt": "✔ 특이사항 없음"}]), pd.DataFrame([b]))
    assert ok.loc[0, "combo"] == earnscan.BOTH_NOW
    only = earnscan.combine(pd.DataFrame(), pd.DataFrame([{**b, "risk_block": "거래대금 부족"}]))
    assert only.loc[0, "combo"] == earnscan.INF_RISK
    order = earnscan.combine(
        pd.DataFrame([{**a, "ticker": t, "name": t} for t in ("R",)] + [{**a, "ticker": "N", "name": "N", "grade": "S", "risk_block": ""}]),
        pd.DataFrame([{**b, "ticker": "R", "name": "R"}, {**b, "ticker": "N", "name": "N"}]))
    assert list(order["ticker"]) == ["N", "R"]                                        # 지금 매수 구간이 위험 신호보다 위
    assert set(earnscan.BOTH) == {earnscan.BOTH_NOW, earnscan.BOTH_RISK, earnscan.BOTH_WAIT}


def test_scan_runs_stage2_only_for_korean_candidates(monkeypatch):
    """국장 후보만 희석 공시·수급을 더 받고, 유상증자 공시가 있으면 등급이 '추가 검토'로 내려간다."""
    import screener
    uni = [{"ticker": f"00000{k}.KS", "code": f"00000{k}", "name": f"국장{k}", "market": "KOSPI"} for k in range(3)] + \
          [{"ticker": "USA", "code": "USA", "name": "USA", "market": "US"}]
    c = np.asarray(list(np.linspace(50, 100, 260)) + list(np.linspace(100, 98, 8)), float)
    idx = pd.bdate_range(end="2026-11-27", periods=len(c))
    px = pd.DataFrame({"Open": c * 0.998, "High": c * 1.005, "Low": c * 0.995, "Close": c, "Volume": 1e8}, index=idx)
    monkeypatch.setattr(screener, "download_prices", lambda tickers, **kw: {t: px for t in tickers})

    def fetch(items, progress=None):
        return {u["ticker"]: {"ticker": u["ticker"], "fy1_eps": 5.5, "fy1_eps_30d": 5.0, "fy2_eps": 6.6, "fy2_eps_30d": 6.0,
                              "fy1_up30": 5, "fy1_down30": 0, "fy2_up30": 5, "fy2_down30": 0, "fy1_analysts": 10,
                              "fy2_analysts": 10, "q_growth": 0.3, "surprise_last": 0.12, "surprise_beats": 4,
                              "fcf": 1e9, "de_ratio": 50.0} for u in items}
    called = []

    def stage2(r, today=None):
        called.append(r["ticker"])
        return {"rk_s2": True, "rk_dil_issue": "유상증자 결정(2026-10-12)" if r["ticker"] == "000001.KS" else ""}
    res, _ = em.run_scan(uni, fetch_fn=fetch, log=lambda m: None, stage2_fn=stage2, today=dt.date(2026, 11, 30))
    assert sorted(called) == ["000000.KS", "000001.KS", "000002.KS"]                  # 미장 종목은 2단계 없음
    r = res.set_index("ticker")
    assert "유상증자 결정" in r.loc["000001.KS", "risk_block"] and r.loc["000001.KS", "grade"] in ("C", "대기")
    assert r.loc["000000.KS", "risk_block"] == "" and "risk_txt" in res.columns and "avg_value" in res.columns
    if r.loc["000001.KS", "verdict"] == em.NOW_BUY:
        assert r.loc["000001.KS", "grade"] == "C" and "위험 신호" in r.loc["000001.KS", "grade_reason"]
