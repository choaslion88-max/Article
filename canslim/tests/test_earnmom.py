import os, sys
import numpy as np, pandas as pd
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import earnmom as em


def base(**kw):
    r = {"ticker": "X", "market": "US", "price": 100.0,
         "fy1_eps": 5.5, "fy1_eps_30d": 5.0, "fy2_eps": 6.6, "fy2_eps_30d": 6.0,
         "fy1_up30": 6, "fy1_down30": 0, "fy2_up30": 5, "fy2_down30": 0, "fy1_analysts": 10, "fy2_analysts": 9,
         "q_growth": 0.30, "q_growth_prev": 0.20, "surprise_last": 0.12, "surprise_beats": 4,
         "rs": 92, "fcf": 1e9, "de_ratio": 50.0}
    r.update(kw)
    return em.add_metrics(r)


def test_aaii_pass_and_each_failure():
    ok, c, fails = em.aaii_check(base())
    assert ok and not fails and all(c.values())
    assert not em.aaii_check(base(fy1_eps=5.2))[0]                     # 올해 +4% → 탈락
    assert not em.aaii_check(base(fy2_eps=6.2))[0]                     # 내년 +3.3% → 탈락
    assert not em.aaii_check(base(fy2_down30=1))[0]                    # 내년 하향 1건 → 탈락 (기본: 올해·내년)
    assert em.aaii_check(base(fy2_down30=1), {"down_scope": "fy1"})[0]  # 올해만 보면 통과
    assert not em.aaii_check(base(fy1_analysts=4))[0]                  # 애널리스트 4명 → 탈락
    ok, c, fails = em.aaii_check(base(fy1_eps_30d=-1.0))                 # 30일 전 적자 전망 → 비율 산정 불가
    assert not ok and any("데이터 없음" in f for f in fails)
    ok, c, fails = em.aaii_check(base(fy1_down30=None, fy2_down30=None))
    assert not ok and any("하향" in f and "데이터 없음" in f for f in fails)


def test_score_full_and_components():
    total, pts, detail = em.score(base())
    # 전망상향: 10+10 + 하향0건 5 + 상향비율(11/19=0.58→만점) 5 = 30
    assert pts["전망상향"] == 30 and pts["EPS성장"] == 20 and pts["서프라이즈"] == 20 and pts["상대강도"] == 15
    # PEG: PE=100/5.5=18.2, 성장 20% → PEG 0.91 → 10
    assert pts["밸류"] == 10 and pts["재무"] == 5 and total == 100 and detail.endswith("= 100")
    t2, p2, _ = em.score(base(fy1_eps=5.1, fy2_down30=2, q_growth=0.10, q_growth_prev=0.2,
                              surprise_last=-0.03, surprise_beats=2, rs=65, fcf=-1, de_ratio=250, price=600))
    assert p2["전망상향"] < 20 and p2["EPS성장"] == 4 and p2["서프라이즈"] == 4 and p2["상대강도"] == 6
    assert p2["밸류"] == 0 and p2["재무"] == 0


def test_missing_data_not_rewarded():
    r = base(fy1_down30=None, fy2_down30=None, fy1_up30=None, fy2_up30=None)
    assert r["down30"] is None and r["up_ratio"] is None
    _, pts, _ = em.score(r)
    assert pts["전망상향"] == 20                                         # 하향 0건 점수 없음
    _, pts2, _ = em.score(base(fy1_analysts=2, fy2_analysts=2))
    assert pts2["전망상향"] == 0                                         # 커버리지 부족
    _, pts3, _ = em.score(base(q_growth=None, q_eps_note="흑자전환", surprise_last=None, surprise_beats=None))
    assert pts3["EPS성장"] == 0 and pts3["서프라이즈"] == 0


def test_validate_no_lookahead_groups():
    idx = pd.bdate_range(end="2026-11-30", periods=300)
    rows, prices = [], {}
    rng = np.random.default_rng(0)
    for i in range(40):
        up = i < 20
        t = f"T{i}"
        drift = 0.25 if up else 0.0
        c = 100 * np.r_[np.ones(240), np.linspace(1, 1 + drift, 60)] * (1 + rng.normal(0, 0.001, 300))
        prices[t] = pd.DataFrame({"Close": c}, index=idx)
        e90, e60 = 5.0, (5.5 if up else 4.9)                            # 90→60일 전 상향/하향
        rows.append({"ticker": t, "market": "US", "fy1_eps_90d": e90, "fy1_eps_60d": e60, "fy1_eps_30d": e60,
                     "fy2_eps_90d": 6.0, "fy2_eps_60d": 6.0 * e60 / e90, "fy2_eps_30d": 6.0 * e60 / e90})
    v = em.validate(pd.DataFrame(rows), prices)
    g = v[(v["시점"] == "60일 전") & (v["그룹"].str.contains("AAII"))].iloc[0]
    assert g["종목 수"] == 20 and g["초과수익"] > 0.05


def test_tracking():
    idx = pd.bdate_range(end="2026-11-30", periods=50)
    prices = {"A": pd.DataFrame({"Close": np.linspace(100, 120, 50)}, index=idx)}
    bench = {"US": pd.DataFrame({"Close": np.linspace(1000, 1050, 50)}, index=idx)}
    picks = pd.DataFrame([{"ticker": "A", "name": "A", "market": "US", "price": 100.0, "score": 80,
                           "list": "AAII 5% 상향", "date": str(idx[0].date())}])
    summ, det = em.tracking(picks, prices, bench)
    assert abs(det.iloc[0]["수익률"] - 0.2) < 1e-9 and abs(det.iloc[0]["초과수익"] - 0.15) < 1e-9
    assert summ.iloc[0]["종목수"] == 1


def test_trend_option():
    r = base(above_200=True, rs=75)
    assert em.trend_check(r, {"trend_on": False}) == (True, [])
    assert em.trend_check(r, {"trend_on": True, "above_200": True, "min_rs": 70})[0]
    ok, f = em.trend_check(base(above_200=False, rs=60), {"trend_on": True, "above_200": True, "min_rs": 70})
    assert not ok and "주가 < 200일선" in f and "RS 60 < 70" in f
    assert em.trend_check(base(above_200=False, rs=90), {"trend_on": True, "above_200": False, "min_rs": 70})[0]
    ok, f = em.trend_check(base(above_200=None, rs=None), {"trend_on": True})
    assert not ok and any("데이터 없음" in x for x in f)          # 데이터가 없으면 통과시키지 않음


def test_apply_rules_final_pass_and_ranking():
    good = {**base(ticker="G", above_200=True, rs=85), "score": 70}
    fall = {**base(ticker="F", above_200=False, rs=10), "score": 90}       # 전망치↑ 주가↓
    off = em.apply_rules([good, fall])
    assert list(off["ticker"]) == ["F", "G"] and off["final_pass"].all()
    on = em.apply_rules([good, fall], trend={"trend_on": True, "above_200": True, "min_rs": 70})
    f = on.set_index("ticker")
    assert f.loc["F", "aaii_pass"] and not f.loc["F", "final_pass"] and not f.loc["F", "rank_ok"]
    assert f.loc["G", "final_pass"] and list(on["ticker"])[0] == "G"        # 순위에서도 추세 통과 종목 우선


def test_validate_trend_groups():
    idx = pd.bdate_range(end="2026-11-30", periods=400)
    rows, prices = [], {}
    for i in range(40):
        t = f"T{i}"
        uptrend = i % 2 == 0
        pre = np.linspace(60, 100, 340) if uptrend else np.linspace(140, 100, 340)
        c = np.r_[pre, np.linspace(100, 110 if uptrend else 95, 60)]
        prices[t] = pd.DataFrame({"Close": c}, index=idx)
        rows.append({"ticker": t, "market": "US", "fy1_eps_90d": 5.0, "fy1_eps_60d": 5.5, "fy1_eps_30d": 5.5,
                     "fy2_eps_90d": 6.0, "fy2_eps_60d": 6.6, "fy2_eps_30d": 6.6})
    v = em.validate(pd.DataFrame(rows), prices)
    v60 = v[v["시점"] == "60일 전"].set_index("그룹")
    good = v60.loc["  └ AAII형 + 그때 추세 조건(200일선 위·RS 70↑)"]
    bad = v60.loc["  └ AAII형 중 그때 추세 조건 미달"]
    assert good["초과수익"] > 0 > bad["초과수익"]


def test_exit_plan():
    r = base(atr_pct=0.02, target_mean=130.0, target_n=10, ma50=105.0,
             fy1_eps_7d=5.6, fy2_eps_7d=6.6, fy1_down30=1)
    x = em.exit_plan(r)
    assert abs(x["stop"] - 95.0) < 1e-9 and x["stop_pct"] == -0.05          # 2×2%=4% → 최소 5%
    assert abs(x["target1"] - 120.0) < 1e-9 and x["target_analyst"] == 130.0 and abs(x["rr"] - 4.0) < 1e-9
    assert "올해 전망 7일 하향" in x["sell_watch"] and "30일 하향 1건" in x["sell_watch"] and "50일선 아래" in x["sell_watch"]
    assert abs(em.exit_plan(base(atr_pct=0.08))["stop_pct"] + 0.10) < 1e-9  # 2×8%=16% → 최대 10%
    assert abs(em.exit_plan(base(atr_pct=0.035))["stop_pct"] + 0.07) < 1e-9
    assert em.exit_plan(base(atr_pct=0.03, target_mean=200.0, target_n=2))["target_analyst"] is None  # 의견 부족
    ok = em.exit_plan(base(atr_pct=0.03, ma50=90.0, fy1_eps_7d=5.5, fy2_eps_7d=6.6))
    assert ok["sell_watch"] == "이상 없음"


def test_tracking_exit_outcome():
    idx = pd.bdate_range(end="2026-11-30", periods=30)
    c = np.r_[np.full(5, 100.0), np.linspace(100, 125, 25)]
    df = pd.DataFrame({"Close": c, "High": c * 1.01, "Low": c * 0.99}, index=idx)
    picks = pd.DataFrame([{"ticker": "A", "name": "A", "market": "US", "price": 100.0, "score": 80, "list": "x",
                           "date": str(idx[0].date()), "stop": 93.0, "target1": 120.0}])
    _, det = em.tracking(picks, {"A": df}, {})
    assert det.iloc[0]["손절·매도 결과"].startswith("1차 매도")
    c2 = np.r_[np.full(5, 100.0), np.linspace(100, 85, 25)]
    df2 = pd.DataFrame({"Close": c2, "High": c2 * 1.01, "Low": c2 * 0.99}, index=idx)
    _, det2 = em.tracking(picks, {"A": df2}, {})
    assert det2.iloc[0]["손절·매도 결과"].startswith("손절")


def test_fetch_failures_are_retried_and_flagged(monkeypatch):
    calls = {}

    def flaky(t, m):
        calls[t] = calls.get(t, 0) + 1
        if t == "BAD" or (t == "SLOW" and calls[t] == 1):
            raise RuntimeError("Yahoo 응답 없음 (요청 제한·일시 차단 가능성)")
        return {"ticker": t, "fy1_eps": 5.0}
    logs = []
    items = [{"ticker": t, "market": "US"} for t in ("OK", "SLOW", "BAD")]
    out = em.fetch_all(items, retry_wait=0, fetch=flaky, log=logs.append)
    assert "error" not in out["OK"] and "error" not in out["SLOW"] and out["BAD"]["error"]
    assert calls["SLOW"] == 2 and any("최종 실패 1종목: BAD" in m for m in logs)
    df = em.apply_rules([{**base(ticker="BAD"), "error": "x", "score": 0}, {**base(ticker="OK"), "score": 50}])
    assert df.set_index("ticker").loc["BAD", "fetch_failed"] and not df.set_index("ticker").loc["OK", "fetch_failed"]


def test_rate_limited_empty_response_raises(monkeypatch):
    import types, sys as _sys
    empty = pd.DataFrame()

    class T:
        def __init__(self, t):
            self.eps_trend = empty; self.eps_revisions = empty; self.earnings_estimate = empty
            self.earnings_history = empty; self.info = {}
    monkeypatch.setitem(_sys.modules, "yfinance", types.SimpleNamespace(Ticker=T))
    monkeypatch.setattr(em.time, "sleep", lambda s: None)
    r = em.fetch_one("DELL", "US")
    assert "요청 제한" in r["error"]                       # 조용히 '데이터 없음'으로 넘어가지 않음


# ---------------- 매수 타점 ----------------
def _frame(close, vol=None):
    close = np.asarray(close, float)
    idx = pd.bdate_range(end="2026-11-27", periods=len(close))
    v = np.full(len(close), 1e6) if vol is None else np.asarray(vol, float)
    return pd.DataFrame({"Close": close, "High": close * 1.005, "Low": close * 0.995, "Volume": v}, index=idx)


def test_timing_pullback_buy_now():
    c = list(np.linspace(50, 100, 260)) + list(np.linspace(100, 98, 8))    # 상승 추세 중 50일선 근처(0~5% 위)로 눌림
    df = _frame(c)
    t = em.timing(df, {"fy2_eps": 6.0, "fy2_eps_90d": 5.0})
    ma50 = df["Close"].iloc[-50:].mean()
    assert t["verdict"] == em.NOW_BUY and t["method"].startswith("눌림목형"), t
    assert abs(t["zone_lo"] - ma50) < 1e-9 and abs(t["timing_stop"] - ma50 * 0.97) < 1e-9
    x = em.exit_plan({**t, "price": float(df["Close"].iloc[-1])})
    assert abs(x["target1"] - df["Close"].iloc[-1] * 1.2) < 1e-6 and x["stop"] == t["timing_stop"]


def test_timing_overheated_and_spike_wait():
    c = list(np.linspace(50, 100, 260)) + list(np.linspace(100, 122, 10))  # 10일 +22% 급등
    t = em.timing(_frame(c), {})
    assert t["verdict"] == em.WAIT and "단기 과열" in t["verdict_reason"]
    c2 = list(np.linspace(50, 100, 265)) + [112, 113, 113.5]                 # 거래량 3배 갭상승 (실적 발표 추정)
    v2 = np.full(len(c2), 1e6); v2[-3] = 3e6
    t2 = em.timing(_frame(c2, v2), {})
    assert t2["verdict"] == em.WAIT and "실적 발표(추정) 급등" in t2["verdict_reason"] and "+12%" in t2["spike_txt"]
    c3 = list(np.linspace(50, 100, 265)) + [88, 89, 90]                       # 거래량 동반 급락
    v3 = np.full(len(c3), 1e6); v3[-3] = 3e6
    assert "급락" in em.timing(_frame(c3, v3), {})["verdict_reason"]


def test_timing_downtrend_and_priced_in():
    c = list(np.linspace(150, 90, 270))
    t = em.timing(_frame(c), {})
    assert t["verdict"] == em.WAIT and "추세 미달" in t["verdict_reason"]
    c2 = list(np.linspace(50, 60, 200)) + list(np.linspace(60, 100, 60)) + list(np.linspace(100, 97, 8))
    t2 = em.timing(_frame(c2), {"fy2_eps": 5.25, "fy2_eps_90d": 5.0})       # 주가 대폭 상승 vs 전망 +5%
    assert t2["priced_in_txt"] == "선반영 큼" and "선반영 큼" in t2["cautions"]


def test_timing_breakout_buy_now():
    import sys as _s
    _s.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__))))
    from test_buypoint import base_then
    df = base_then([102, 102.5])
    df = pd.concat([_frame(np.linspace(30, 50, 40)).iloc[:, :4], df])
    df.index = pd.bdate_range(end="2026-11-27", periods=len(df))
    t = em.timing(df, {})
    assert t["method"].startswith("돌파형(피벗"), t
    assert t["verdict"] == em.NOW_BUY and abs(t["timing_stop"] - t["zone_lo"] * 0.97) < 1e-9
