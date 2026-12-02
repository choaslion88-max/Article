import datetime as dt, os, sys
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
    assert not ok and any("흑자 전환 전망" in f for f in fails)          # '데이터 없음'과 구분된 사유
    ok, c, fails = em.aaii_check(base(fy1_down30=None, fy2_down30=None))
    assert not ok and any("하향" in f and "자료 없음" in f for f in fails)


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
    # 대기 종목: 손절가가 '앞으로 살 자리' 기준이라 선정가보다 높음 → 손절로 치지 않는다
    wait = picks.assign(stop=110.0, target1=140.0)
    _, det3 = em.tracking(wait, {"A": df2}, {})
    assert det3.iloc[0]["손절·매도 결과"].startswith("- (대기 종목")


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



# ---------------- ③ 전망치 데이터 검증 ----------------
def test_fy_rollover_is_shown_but_not_invalidated():
    # Yahoo 는 같은 회계연도 기준으로 과거 값을 준다(실데이터로 확인) → 전환 직후라도 30일 비교를 그대로 쓴다.
    # 10월 결산 KEYS 형: 올해(0y)가 2027-10 결산으로 넘어간 지 32일, 30일 전 13.93 → 지금 15.23 (작년 실적 11.72)
    r = base(fy1_end="2027-10-31", data_date="2026-12-02", fy1_eps=15.23, fy1_eps_30d=13.93, fy1_year_ago=11.72,
             fy2_eps=17.28, fy2_eps_30d=15.80, price=300.0)
    assert r["fy_roll"] == "가능" and abs(r["fy1_rev30"] - (15.23 / 13.93 - 1)) < 1e-12 and r["data_ok"]
    assert "전환" in r["fy_check"] and em.aaii_check(r)[0]
    # 전망이 내려가 작년 실적에 가까워진 경우(QCOM 형)도 데이터 오류로 보지 않는다 — 그냥 하향
    q = base(fy1_end="2027-09-30", data_date="2026-12-02", fy1_eps=9.62, fy1_eps_30d=10.18, fy1_year_ago=10.54)
    assert q["data_ok"] and q["fy1_rev30"] < 0 and "회계연도" not in q["data_hard"]
    # 결산 직후 20일(확실 구간)이고 작년 실적이 없어도 무효 처리하지 않음
    s = base(fy1_end="2027-09-30", data_date="2026-10-20", fy1_year_ago=None)
    assert s["fy_roll"] == "확실" and s["fy1_rev30"] is not None and s["data_ok"] and s["data_soft"] == ""


def test_fy_rollover_classification():
    assert base(fy1_end="2027-09-30", data_date="2026-12-09")["fy_roll"] == "가능"
    # 6월 결산 기업이 9월 분기 실적까지 발표 → 연간 발표(전환)는 오래전 → '아님'
    r5 = base(fy1_end="2027-06-30", mrq="2026-09-30", data_date="2026-11-15")
    assert r5["fy_roll"] == "아님" and r5["fy_check"] == "일치"
    # 12월 결산 기업의 11월 → 전환과 무관
    assert base(fy1_end="2026-12-31", data_date="2026-11-30")["fy_roll"] == "아님"
    # 날짜 정보가 없으면 last_fye·mrq 로 판단: 방금 연간 실적을 발표(mrq == last_fye)했고 20일 지남
    r4 = base(last_fye="2026-09-30", mrq="2026-09-30", data_date="2026-10-20")
    assert r4["fy_roll"] == "확실" and r4["fy1_rev30"] is not None
    assert base()["fy_roll"] == "모름" and "확인 불가" in base()["fy_check"]


def test_loss_and_small_base():
    r = base(fy1_eps=0.5, fy1_eps_30d=-0.2)
    assert r["fy1_rev30"] is None and r["fy1_rev_note"].startswith("흑자 전환 전망")
    r = base(fy1_eps=-0.5, fy1_eps_30d=-0.2)
    assert r["fy1_rev30"] is None and r["fy1_rev_note"].startswith("적자 전망")
    r = base(fy1_eps=0.40, fy1_eps_30d=0.30)                               # 주가 100 대비 0.3% → 기저 작음 (+33% 왜곡)
    assert r["fy1_rev30"] is None and "기저 작음" in r["fy1_rev_note"] and not r["data_ok"]
    r = base(fy1_eps=-0.1, fy1_eps_30d=2.0)                                # 흑자 → 적자 전환은 하향으로 계산(탈락)
    assert r["fy1_rev30"] < 0 and r["fy1_rev_note"] == "적자 전환 전망"


def test_zero_counts_vs_missing():
    # 전망치가 +10% 움직였는데 상향·하향 0건 → 건수 자료 누락으로 보고 '하향 0건'을 인정하지 않음
    r = base(fy1_up30=0, fy1_down30=0)
    assert r["fy1_down30v"] is None and r["down30"] is None and "건수 자료 누락" in r["data_hard"]
    ok, _, fails = em.aaii_check(r)
    assert not ok and any("하향 건수 자료 없음" in f for f in fails)
    assert em.score(r)[1]["전망상향"] == 20                                # 하향 0건(5)·상향 비율(5) 점수 없음
    # 한쪽만 있으면 합계를 내지 않음 (예전: 있는 쪽만 더해 '0건' 점수)
    r2 = base(fy2_down30=None)
    assert r2["down30"] is None and em.score(r2)[1]["전망상향"] == 25
    # 전망치가 거의 안 움직였으면 0/0 은 정상
    r3 = base(fy1_eps=5.02, fy1_up30=0, fy1_down30=0)
    assert r3["fy1_down30v"] == 0


def test_up_revisers_must_exist():
    # 올해만 하향 0건을 보는 설정에서, 내년 전망은 +10% 올랐는데 상향 0명·하향 2명 → 구성 변화로 오른 것
    r = base(fy2_up30=0, fy2_down30=2)
    ok, c, fails = em.aaii_check(r, {"down_scope": "fy1"})
    assert not ok and c["상향 애널리스트 있음"] is False and any("상향 0명" in f for f in fails)


def test_currency_mismatch_and_table_mismatch():
    r = base(eps_ccy="TWD", price_ccy="USD")
    assert r["fwd_pe_calc"] is None and r["pe_fwd"] is None and r["peg"] is None and "통화 다름" in r["data_soft"]
    r2 = base(fy1_avg=5.9)                                                 # 추세 표 5.5 vs 컨센서스 표 5.9
    assert "표 불일치" in r2["data_soft"] and r2["data_ok"]


# ---------------- ④ 밸류에이션 ----------------
def test_valuation_ntm_hist_and_sector():
    r = base(fy1_end="2027-05-31", data_date="2026-11-30", per_hist=[20, 25, 30, 500, -3], eps_last_fy=4.0)
    w = (pd.Timestamp("2027-05-31") - pd.Timestamp("2026-11-30")).days / 365
    assert r["pe_fwd_basis"] == "12개월" and abs(r["pe_fwd"] - 100 / (w * 5.5 + (1 - w) * 6.6)) < 1e-9
    assert r["pe_hist_med"] == 25 and r["pe_hist_n"] == 3 and abs(r["pe_trailing"] - 25) < 1e-9
    assert abs(r["pe_vs_hist"] - r["pe_fwd"] / 25) < 1e-9
    idx = pd.bdate_range("2021-01-01", "2026-11-30")
    close = pd.Series(np.linspace(50, 150, len(idx)), index=idx)
    pes = em.hist_pe_from_prices([("2022-12-31", 2.0), ("2023-12-31", -1.0), ("2024-12-31", 4.0)], close)
    assert len(pes) == 2 and abs(pes[0] - close.asof(pd.Timestamp("2022-12-31")) / 2.0) < 1e-9
    peers = [{"market": "US", "sector": "Energy", "pe_fwd": x} for x in (8, 10, 12, 14, 16)]
    hot = {"market": "US", "sector": "Energy", "pe_fwd": 30.0, "pe_vs_hist": 1.0}
    em.sector_pe(peers + [hot])
    # 업종 중앙값은 자기 자신(30)을 뺀 나머지 5종목으로 낸다 → 12 (자신을 넣으면 13)
    assert hot["pe_sector"] == 12 and abs(hot["pe_vs_sector"] - 30 / 12) < 1e-9 and "업종의 2.5배" in hot["val_flag"]
    lone = {"market": "KR", "sector": "Energy", "pe_fwd": 30.0}
    em.sector_pe([lone])
    assert lone["pe_sector"] is None and lone["val_flag"] == ""            # 비교 종목 5개 미만


def test_sector_pe_excludes_self_and_counts_only_other_stocks():
    """업종 선행 PER 중앙값은 그 종목 자신을 뺀 나머지로 내고, 비교 종목 수(MIN_PEERS)도 자신을 빼고 센다."""
    assert em.MIN_PEERS == 5

    def rows(pes, market="US", sector="Tech"):
        return [{"ticker": f"S{i}", "market": market, "sector": sector, "pe_fwd": float(x)} for i, x in enumerate(pes)]
    # 홀수 개(7종목)의 한가운데 종목: 자신을 넣으면 중앙값 = 자기 PER → '업종 대비 1.00배'로 나온다
    odd = rows([10, 12, 14, 20, 24, 30, 40])
    em.sector_pe(odd)
    mid = odd[3]
    assert mid["pe_sector"] == 19 and abs(mid["pe_vs_sector"] - 20 / 19) < 1e-9 and mid["pe_vs_sector"] != 1.0
    for r in odd:                                                          # 모든 종목: 나머지 6종목의 중앙값
        assert r["pe_sector"] == float(np.median([o["pe_fwd"] for o in odd if o is not r]))
    assert odd[6]["pe_sector"] == 17 and "업종의 2.4배" in odd[6]["val_flag"]  # 40 ÷ 17 (자신을 넣으면 40 ÷ 20 = 2.0배)
    # 업종에 5종목뿐이면 서로에게 비교 종목이 4개 → 중앙값을 내지 않는다. 6종목이면 낸다
    five = rows([10, 12, 14, 16, 60])
    em.sector_pe(five)
    assert all(r["pe_sector"] is None and r["pe_vs_sector"] is None and r["val_flag"] == "" for r in five)
    six = rows([10, 12, 14, 16, 18, 60])
    em.sector_pe(six)
    assert six[5]["pe_sector"] == 14 and "업종의 4.3배" in six[5]["val_flag"] and six[0]["pe_sector"] == 16
    # 선행 PER 이 없거나 이상치(200배↑)라 표본에 안 들어간 종목은 뺄 자기 값이 없다 → 같은 5종목이 비교 종목 5개
    nope = {"ticker": "N", "market": "US", "sector": "Tech", "pe_fwd": None}
    wild = {"ticker": "W", "market": "US", "sector": "Tech", "pe_fwd": 500.0}
    em.sector_pe(five + [nope, wild])
    assert nope["pe_sector"] == 14 and wild["pe_sector"] == 14 and nope["pe_vs_sector"] is None
    assert wild["pe_vs_sector"] is None and all(r["pe_sector"] is None for r in five)
    # 시장(국장/미장)·업종이 다르면 섞지 않는다
    mixed = rows([10, 12, 14, 16, 18, 20]) + rows([30, 32, 34], market="KOSPI") + rows([50, 52], sector="Energy")
    em.sector_pe(mixed)
    assert [r["pe_sector"] for r in mixed[:6]] == [16, 16, 16, 14, 14, 14]
    assert all(r["pe_sector"] is None for r in mixed[6:])


def test_median_excluding_matches_plain_median_of_the_others():
    rng = np.random.default_rng(7)
    assert em.median_excluding([], 1.0) == (0, None) and em.median_excluding([3.0], 3.0) == (0, None)
    assert em.median_excluding([3.0], None) == (1, 3.0) and em.median_excluding([1.0, 3.0], 1.0) == (1, 3.0)
    assert em.median_excluding([1.0, 2.0, 4.0], 9.0) == (3, 2.0)           # 목록에 없는 값은 뺄 것이 없다
    for _ in range(300):
        n = int(rng.integers(1, 40))
        vals = sorted(float(v) for v in rng.integers(5, 30, n))            # 같은 값이 여럿 섞이게
        assert em.median_excluding(vals, None) == (n, float(np.median(vals)))
        for i in range(n):
            rest = vals[:i] + vals[i + 1:]
            assert em.median_excluding(vals, vals[i]) == ((n - 1, float(np.median(rest))) if rest else (0, None))


# ---------------- ① 등급 ----------------
def _g(**kw):
    r = {"covered": True, "fetch_failed": False, "aaii_pass": True, "score": 90, "verdict": em.NOW_BUY,
         "data_hard": "", "data_soft": "", "val_flag": ""}
    r.update(kw)
    return em.grade_of(r)[0]


def test_grades():
    assert _g() == "S" and _g(score=80) == "A" and _g(score=74) == "C"
    assert _g(aaii_pass=False, score=82) == "B" and _g(aaii_pass=False, score=78) == "C"
    assert _g(aaii_pass=False, score=60) == "-"                             # 후보 아님
    assert em.grade_of({"covered": True, "aaii_pass": False, "score": 60, "verdict": em.NOW_BUY}, in_top=True)[0] == "C"
    assert _g(verdict=em.WAIT) == "대기" and _g(aaii_pass=False, score=85, verdict=em.WAIT) == "대기"
    assert _g(val_flag="선행 PER 업종의 2.5배") == "C" and _g(data_soft="회계연도 전환 가능(검증 불가)") == "C"
    assert _g(aaii_pass=False, score=88, data_hard="올해: 기저 작음") == "C"
    assert _g(covered=False) == "-" and _g(fetch_failed=True) == "-"
    g, why = em.grade_of({"covered": True, "aaii_pass": True, "score": 90, "verdict": em.NOW_BUY, "val_flag": "x"})
    assert g == "C" and "밸류 부담" in why


def test_apply_rules_grades_and_top_n():
    rows = []
    for i, sc in enumerate((92, 81, 66, 55)):
        r = {**base(ticker=f"T{i}", **({"fy1_eps": 5.1} if i else {})), "score": sc, "verdict": em.NOW_BUY}
        rows.append(r)                                                      # T1~T3: 올해 +2% → AAII 미충족
    df = em.apply_rules(rows, top_n=3).set_index("ticker")
    assert df.loc["T0", "grade"] == "S" and df.loc["T1", "grade"] == "B"
    assert df.loc["T2", "grade"] == "C" and df.loc["T3", "grade"] == "-"   # 점수 상위 3 안 → C, 밖 → 후보 아님


# ---------------- ⑤ 업종 중복 ----------------
def test_portfolio_overlap_industry_and_corr():
    idx = pd.bdate_range(end="2026-11-30", periods=200)
    rng = np.random.default_rng(1)
    oil = rng.normal(0, 0.02, 200)
    prices = {}
    rows = []
    for k, (t, ind, noise) in enumerate((("APA", "Oil & Gas E&P", 0.003), ("EOG", "Oil & Gas E&P", 0.003),
                                          ("COP", "Oil & Gas E&P", 0.003), ("XOMX", "Oil & Gas Integrated", 0.003),
                                          ("MSFT", "Software", None))):
        r = (oil if noise else rng.normal(0, 0.02, 200)) + rng.normal(0, noise or 0.0001, 200)
        prices[t] = pd.DataFrame({"Close": 100 * np.cumprod(1 + r)}, index=idx)
        rows.append({"ticker": t, "name": t, "industry": ind, "sector": "Energy", "grade": "A", "score": 90 - k})
    df, warns = em.portfolio_overlap(pd.DataFrame(rows), prices)
    d = df.set_index("ticker")
    assert "3종목 중 1위" in d.loc["APA", "overlap_txt"] and not d.loc["EOG", "overlap_cut"]
    assert d.loc["COP", "overlap_cut"] and "분산 한도 초과" in d.loc["COP", "overlap_txt"]
    assert "상관 높음" in d.loc["XOMX", "overlap_txt"]                       # 업종은 달라도 같이 움직임
    assert d.loc["MSFT", "overlap_txt"] == "-"
    assert any("Oil & Gas E&P 3종목" in w for w in warns) and any("XOMX" in w for w in warns)


# ---------------- ② 50일선 지지·반등 ----------------
def _pullback(tail_close, tail_open=None, tail_vol=None):
    c = list(np.linspace(50, 100, 260)) + list(tail_close)
    o = list(np.array(c[:260]) * 0.998) + list(tail_open if tail_open is not None else np.array(tail_close) * 1.002)
    v = [1e6] * 260 + list(tail_vol if tail_vol is not None else [1e6] * len(tail_close))
    idx = pd.bdate_range(end="2026-11-27", periods=len(c))
    c = np.asarray(c, float)
    return pd.DataFrame({"Open": o, "High": np.maximum(c, o) * 1.003, "Low": np.minimum(c, o) * 0.997,
                         "Close": c, "Volume": v}, index=idx)


def test_bounce_support_failure_waits():
    # 50일선(약 95.6) 아래 -2% 넘게 마감했다가 다시 50일선 위로 → 지지 실패 → 대기
    df = _pullback([99, 97, 95, 92.5, 95.8, 96.5])
    t = em.timing(df, {})
    assert t["verdict"] == em.WAIT and "지지" in t["verdict_reason"] and t["method"].startswith("눌림목형(지지 확인 대기")
    assert em.timing(df, {}, bounce_mode="off")["verdict"] == em.NOW_BUY      # 예전 규칙이면 매수


def test_bounce_modes():
    tail, opens = [99, 98, 97, 96.6, 96.5, 97.3], [99.2, 98.2, 97.2, 96.8, 96.7, 96.6]          # 마지막 날만 양봉
    a = _pullback(tail, opens, [1e6, 8e5, 7e5, 7e5, 7e5, 1.5e6])                               # 터치 후 양봉+거래량
    assert em.ma50_bounce(a, "and")[0] and em.ma50_bounce(a, "or")[0] and em.ma50_bounce(a, "support")[0]
    b = _pullback(tail, opens, [1e6, 8e5, 7e5, 7e5, 7e5, 5e5])                                 # 양봉이지만 거래량 감소
    assert not em.ma50_bounce(b, "and")[0] and em.ma50_bounce(b, "or")[0]
    assert "반등 거래량 부족" in em.ma50_bounce(b, "and")[1]
    t = em.timing(b, {}, bounce_mode="and")
    assert t["verdict"] == em.WAIT and "반등 확인 안 됨" in t["verdict_reason"]
    c_ = _pullback([100.5, 100.3, 100.2, 100.0, 99.9, 99.8])                                        # 아직 +2% 위에서 쉬는 중
    assert em.ma50_bounce(c_, "support")[0] and not em.ma50_bounce(c_, "or")[0]
    assert "눌리지 않음" in em.ma50_bounce(c_, "or")[1]


# ---------------- ⑥ 전략별 추적 ----------------
def test_strategy_masks_and_summary(monkeypatch, tmp_path):
    monkeypatch.setenv("APPDATA", str(tmp_path))
    rows = []
    specs = [("A", True, True, 85, em.NOW_BUY, "S"), ("B", True, False, 70, em.WAIT, "대기"),
             ("C", False, True, 95, em.NOW_BUY, "B"), ("D", True, True, 60, em.WAIT, "대기")]
    for t, aaii, up, sc, v, g in specs:
        rows.append({"ticker": t, "name": t, "market": "US", "price": 100.0, "score": sc, "aaii_pass": aaii,
                     "above_200": up, "rs": 80 if up else 40, "verdict": v, "grade": g, "covered": True,
                     "fetch_failed": False, "stop": 93.0, "target1": 120.0})
    res = pd.DataFrame(rows)
    m = em.strategy_masks(res, top_n=2)
    sel = {k: sorted(res.loc[v, "ticker"]) for k, v in m.items()}
    assert sel["① AAII 원형"] == ["A", "B", "D"] and sel["② AAII+추세(200일선·RS70)"] == ["A", "D"]
    assert sel["③ AAII+추세+매수 타점"] == ["A"] and sel["④ 복합 점수 상위 2"] == ["A", "C"]
    assert sel["⑤ 최종 등급 S·A·B"] == ["A", "C"]
    # 추세 옵션을 켜든 끄든 기록은 같다 (trend_on 칸과 무관)
    assert em.strategy_masks(res.assign(trend_on=True), 2)["① AAII 원형"].sum() == 3
    n = em.record_picks(res, top_n=2, when=dt.datetime(2026, 10, 1))
    assert n == 3 + 2 + 1 + 2 + 2
    picks = em.load_picks()
    idx = pd.bdate_range("2026-09-01", periods=60)
    up = pd.DataFrame({"Close": np.linspace(100, 130, 60)}, index=idx)
    flat = pd.DataFrame({"Close": np.full(60, 100.0)}, index=idx)
    prices = {"A": up, "B": flat, "C": up, "D": flat}
    bench = {"US": pd.DataFrame({"Close": np.full(60, 1000.0)}, index=idx)}
    _, det = em.tracking(picks, prices, bench)
    st = em.strategy_summary(det).set_index("구분")
    assert st.loc["① AAII 원형", "선정 건수"] == 3 and st.loc["③ AAII+추세+매수 타점", "평균 초과수익"] > 0.2
    assert st.loc["① AAII 원형", "20일 경과 건수"] == 3 and st.loc["② AAII+추세(200일선·RS70)", "20일 평균 초과"] > 0
    assert "  등급 S" in st.index and "  등급 대기" in st.index
    assert st.loc["  등급 대기", "평균 초과수익"] == 0
