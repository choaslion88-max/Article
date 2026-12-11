import datetime as dt
import os
import sys

import numpy as np
import pandas as pd

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import holdings as hd  # noqa: E402
import leader as ld  # noqa: E402

TODAY = dt.date(2026, 12, 10)


def _r(**kw):
    base = {"ticker": "A", "name": "A", "market": "US", "price": 100.0, "rs": 95, "q_growth": 0.4, "risk_block": "",
            "fy1_eps": 5.0, "fy2_eps": 6.0}
    base.update(kw)
    return base


# ---------------------------------------------------------------- 조건
def test_rs_zone_differs_by_market():
    z = lambda **kw: ld.rs_zone(_r(**kw))[0]  # noqa: E731
    assert z(rs=90) == "in" and z(rs=99) == "in" and z(rs=89) == "near" and z(rs=85) == "near" and z(rs=84) == "out"
    kr = lambda rs: ld.rs_zone(_r(market="KOSPI", rs=rs))[0]  # noqa: E731
    assert kr(80) == "in" and kr(94) == "in" and kr(79) == "near" and kr(75) == "near" and kr(74) == "out"
    assert kr(95) == "hot" and kr(99) == "hot"                       # 국장은 최상위 RS 가 부진했음
    assert "과열" in ld.rs_zone(_r(market="KOSDAQ", rs=97))[1]
    assert z(rs=None) == "na" and z(rs=float("nan")) == "na"


def test_annual_growth():
    assert ld.annual_growth([1.0, 2.0, 3.0]) == (0.5, None)          # 직전 연도 대비
    assert ld.annual_growth([-1.0, 2.0]) == (None, "흑자전환") and ld.annual_growth([-1.0, -2.0]) == (None, "적자지속")
    g, note = ld.annual_growth([2.0, -1.0])
    assert g == -1.5 and note == "적자전환"
    assert ld.annual_growth(None) == (None, None) and ld.annual_growth([1.0]) == (None, None)
    assert ld.annual_growth([1.0, float("nan"), 2.0]) == (1.0, None)


def test_growth_rules():
    g = lambda **kw: ld.growth(_r(**kw))  # noqa: E731
    assert g(q_growth=0.25)["g_ok"] is True and g(q_growth=0.24)["g_ok"] is False
    assert g(q_growth=None, q_eps_note="흑자전환")["g_ok"] is True
    assert g(q_growth=None, q_eps_note="적자지속")["g_ok"] is False
    assert g(q_growth=-2.0, q_eps_note="적자전환")["g_ok"] is False
    # 미장: 분기 자료가 있으면 분기로만 판단 (연간이 좋아도 최근 분기가 나쁘면 미충족) — 검증한 기준
    assert g(q_growth=0.05, a_yoy=0.8)["g_ok"] is False
    assert g(q_growth=None, a_yoy=0.8)["g_ok"] is True and g(q_growth=None, a_yoy=0.8)["g_basis"] == "연간"
    assert g(q_growth=None)["g_ok"] is None and g(q_growth=None)["g_txt"] == "실적 자료 없음"
    # 국장: 연간 기준으로 과거 검증 → 연간만 충족해도 인정, 분기만 충족해도 인정
    kr = lambda **kw: ld.growth(_r(market="KOSPI", **kw))  # noqa: E731
    a = kr(q_growth=0.05, a_yoy=0.8)
    assert a["g_ok"] is True and a["g_basis"] == "연간" and not a["q_drop"] and not a["g_mixed"]
    # 단, 직전 연도는 성장했어도 최근 분기가 감익·적자이면 인정하지 않는다 (실데이터: 셀트리온 분기 -76% · 연간 +144%)
    m = kr(q_growth=-0.3, a_yoy=0.8)
    assert m["g_ok"] is False and m["g_mixed"] is True and "꺾이는" in m["g_txt"]
    assert kr(q_growth=None, q_eps_note="적자지속", a_yoy=0.8)["g_mixed"] is True
    assert g(q_growth=None, a_yoy=0.8)["g_short"].startswith("직전 연도 EPS") and g()["g_short"] == "분기 EPS +40%"
    assert kr(q_growth=0.5, a_yoy=0.0)["g_basis"] == "분기" and kr(q_growth=0.5, a_yoy=0.5)["g_basis"] == "분기·연간"
    assert kr(q_growth=0.1, a_yoy=0.1)["g_ok"] is False and kr(q_growth=None)["g_ok"] is None
    assert kr(q_growth=None, a_yoy=None, a_yoy_note="흑자전환")["g_ok"] is True
    assert "분기 EPS +40%" in g()["g_txt"]


def test_judge_tiers():
    j = lambda **kw: ld.judge(_r(**kw))  # noqa: E731
    core = j()
    assert core["tier"] == ld.CORE and core["tier_ord"] == 0 and "RS 95" in core["why"] and "실적 성장" in core["why"]
    risk = j(risk_block="실적 발표 D-3 — 발표 뒤 매수 검토")
    assert risk["tier"] == ld.RISK and "실적 발표 D-3" in risk["why"]
    # 시장 국면은 판정에 쓰지 않는다 (검증에서 약세 때 쉬면 수익이 낮아졌음)
    assert j(risk_block="시장 하락 추세 — 신규 매수 보류")["tier"] == ld.CORE
    assert j(risk_block="시장 하락 추세 — 신규 매수 보류; 주식 수 +25%(1년) — 희석 확인(증자·전환·인수 대가)")["lk_block"].startswith("주식 수")
    assert j(rs=95, q_growth=0.1)["tier"] == ld.NONE                       # RS 만 높고 실적 없음 → 후보 아님
    assert j(rs=60)["tier"] == ld.NONE and "RS 60" in j(rs=60)["why"]       # 실적만 좋고 RS 낮음 → 후보 아님
    assert j(rs=87)["tier"] == ld.WATCH                                     # RS 조금 부족
    assert j(q_growth=None)["tier"] == ld.WATCH                             # 실적 자료 없음
    assert j(fetch_failed=True)["tier"] == ld.NONE
    kr = lambda **kw: ld.judge(_r(market="KOSPI", **kw))  # noqa: E731
    assert kr(rs=88)["tier"] == ld.CORE and kr(rs=97)["tier"] == ld.WATCH and "과열" in kr(rs=97)["why"]
    assert kr(rs=78)["tier"] == ld.WATCH and kr(rs=60)["tier"] == ld.NONE
    # 참고 표시
    assert "급등" in j(ret_10d=0.3)["notes"] and j(ret_10d=0.05)["notes"] == ""
    assert "전망치 하향" in j(fy1_rev30=-0.05, fy2_rev30=-0.04)["notes"]
    assert ld.est_text(_r(fy1_rev30=0.03, fy2_rev30=0.01)).startswith("▲") and ld.est_text(_r()) == "-"
    mixed = kr(rs=88, q_growth=-0.2, a_yoy=0.6)
    assert mixed["tier"] == ld.WATCH and "최근 분기 EPS -20%" in mixed["why"]


# ---------------------------------------------------------------- 스캔
def _px(last, n=300):
    c = np.linspace(50, last, n)
    idx = pd.bdate_range(end="2026-12-09", periods=n)
    return pd.DataFrame({"Open": c, "High": c * 1.01, "Low": c * 0.99, "Close": c, "Volume": 1e7}, index=idx)


def _scan(monkeypatch, n=40):
    import screener
    uni = [{"ticker": f"U{k:02d}", "code": f"U{k:02d}", "name": f"미장{k:02d}", "market": "US"} for k in range(n)] + \
          [{"ticker": f"{k:06d}.KS", "code": f"{k:06d}", "name": f"국장{k:02d}", "market": "KOSPI"} for k in range(n)]
    px = {u["ticker"]: _px(60 + 3 * (i % n)) for i, u in enumerate(uni)}          # 뒤 번호일수록 강한 종목
    px["NEW"] = _px(400)
    monkeypatch.setattr(screener, "download_prices", lambda tickers, **kw: {t: px[t] for t in tickers if t in px})

    def fetch(items, progress=None):
        out = {}
        for u in items:
            k = int("".join(ch for ch in u["ticker"] if ch.isdigit()) or 0)
            out[u["ticker"]] = {"ticker": u["ticker"], "fy1_eps": 5.5, "fy1_eps_30d": 5.0, "fy2_eps": 6.6, "fy2_eps_30d": 6.0,
                                "fy1_analysts": 10, "fy2_analysts": 10, "q_growth": 0.5 if k % 2 == 0 else 0.05, "sector": "Tech"}
        return out
    stage2 = []

    def s2(r, today=None):
        stage2.append(r["ticker"])
        return {"rk_s2": True, "rk_dil_issue": "유상증자 결정(2026-10-12)" if r["ticker"] == "000034.KS" else ""}
    kw = dict(fetch_fn=fetch, stage2_fn=s2, annual_fn=lambda t: [1.0, 1.1], today=TODAY, log=lambda m: None)
    res, prices = ld.run(uni, bench={}, **kw)
    return res, prices, uni, kw, stage2


def test_run_selects_strong_price_with_earnings_growth(monkeypatch):
    res, prices, uni, kw, stage2 = _scan(monkeypatch)
    r = res.set_index("ticker")
    assert len(res) == 80 and list(res["tier_ord"]) == sorted(res["tier_ord"])           # 판정 순으로 정렬
    core = res[res["tier"] == ld.CORE]
    assert len(core) and ((core["market"] == "US") & (core["rs"] < ld.US_RS_MIN)).sum() == 0
    kr_core = core[core["market"] != "US"]
    assert len(kr_core) and ((kr_core["rs"] < ld.KR_RS_MIN) | (kr_core["rs"] >= ld.KR_RS_MAX)).sum() == 0
    assert (core["q_growth"] >= ld.GROWTH_MIN).all()                                     # 실적 성장 없는 종목은 후보가 아님
    hi_no_growth = res[(res["market"] == "US") & (res["rs"] >= 90) & (res["q_growth"] < 0.25)]
    assert len(hi_no_growth) and (hi_no_growth["tier"] == ld.NONE).all()
    hot = res[(res["market"] != "US") & (res["rs"] >= 95) & (res["q_growth"] >= 0.25)]
    assert len(hot) and (hot["tier"] == ld.WATCH).all()                                  # 국장 RS 95↑ 는 관찰
    # 국장 후보만 희석 공시·수급을 더 받고(미장은 없음), 유상증자 공시가 있으면 '위험 확인'
    assert stage2 and all(t.endswith(".KS") for t in stage2)
    assert r.loc["000034.KS", "tier"] == ld.RISK and "유상증자" in r.loc["000034.KS", "why"]
    for col in ("why", "g_txt", "est_txt", "lk_block", "risk_txt", "a_yoy", "ret_10d", "notes"):
        assert col in res.columns, col


def test_lookup_and_holdings(monkeypatch, tmp_path):
    monkeypatch.setenv("APPDATA", str(tmp_path))
    res, prices, uni, kw, _ = _scan(monkeypatch)
    out = {"res": res, "prices": prices, "bench": {}}
    patch, msg = ld.lookup({"ticker": "NEW", "market": "US"}, out, **kw)
    assert patch is not None and len(patch["res"]) == 81 and patch["looked_up"] == ["NEW"] and len(out["res"]) == 80
    new = patch["res"].set_index("ticker").loc["NEW"]
    assert new["rs"] >= 95                                                               # 스캔한 종목들 사이에서의 RS
    assert ld.lookup({"ticker": "NOPE", "market": "US"}, out, **kw)[0] is None
    # 보유 종목: RS 70 미만이면 매도 검토, 실적 성장 이탈·큰 손실은 주의
    h = {"ticker": "A", "name": "A", "market": "US", "buy_price": 100.0, "buy_date": "2026-11-10"}
    ok = ld.check_holding(h, _r(price=120.0, rs=92, tier=ld.CORE), None, TODAY)
    assert ok["status"] == hd.HOLD and ok["alerts"].startswith("이상 없음") and abs(ok["pnl"] - 0.2) < 1e-9 and ok["days"] == 30
    sell = ld.check_holding(h, _r(price=120.0, rs=65), None, TODAY)
    assert sell["status"] == hd.SELL and "RS 65" in sell["alerts"] and "70 아래" in sell["alerts"]
    assert ld.check_holding({**h, "stop": 110.0, "buy_price": 130.0}, _r(price=105.0, rs=95), None, TODAY)["status"] == hd.SELL
    w = ld.check_holding(h, _r(price=120.0, rs=92, q_growth=0.0), None, TODAY)
    assert w["status"] == hd.WATCH and "실적 성장 조건 이탈" in w["alerts"]
    w = ld.check_holding(h, _r(price=78.0, rs=92), None, TODAY)
    assert w["status"] == hd.WATCH and "손실이 큼" in w["alerts"]                           # 손절은 검증에서 수익을 깎아 '주의'로만
    # 수익이 +20% 를 넘어도 팔라고 하지 않는다 (고정 익절 없음)
    assert ld.check_holding(h, _r(price=200.0, rs=97), None, TODAY)["status"] == hd.HOLD
    assert ld.check_holding(h, None, None, TODAY)["status"] == hd.NODATA
    items = [{**h, "ticker": "U39", "name": "미장39"}, {**h, "ticker": "U00", "name": "미장00"}, {**h, "ticker": "NEW", "name": "새종목"}]
    looked = []

    def lk(st, o, log=print):
        looked.append(st["ticker"])
        return ld.lookup(st, o, **kw)
    logs = []
    df = ld.check_holdings(out, log=logs.append, items=items, lookup_fn=lk)
    assert looked == ["NEW"] and "NEW" in set(out["res"]["ticker"])                       # 스캔 범위 밖 보유 종목만 따로 조회
    d = df.set_index("ticker")
    assert d.loc["U00", "status"] == hd.SELL and d.loc["U39", "status"] in (hd.HOLD, hd.WATCH)
    assert any("💼 보유 3종목" in m for m in logs)
    s = ld.summary(out)
    assert ld.CORE in s and s["보유 종목"].startswith("3종목") and "미장00" in s["🔴 매도 검토"]
    # 기록
    assert ld.record_picks(out["res"], when=dt.datetime(2026, 12, 10)) == int(out["res"]["tier"].isin([ld.CORE, ld.RISK]).sum())
    assert set(ld.load_picks()["list"]) <= {ld.CORE, ld.RISK} and os.path.exists(ld.save_snapshot(out["res"]))
    hd.save(items, ld.holdings_path())
    assert [x["ticker"] for x in hd.load(ld.holdings_path())] == ["U39", "U00", "NEW"] and hd.load() == []   # 실적 스크리너 목록과 따로


# ---------------------------------------------------------------- 매수 판단 · 할 일 · 적정가 · 거품
def test_verdict_labels_and_todo():
    j = lambda **kw: ld.judge(_r(**kw))  # noqa: E731
    assert (ld.CORE, ld.RISK, ld.WATCH, ld.NONE) == ("🟢 매수", "⏸ 매수 보류", "👀 관찰", "✖ 매수 아님")
    buy = j()
    assert buy["tier"] == ld.CORE and buy["todo"] == "매수 대상 — 여러 종목에 나눠서"
    hold = j(risk_block="실적 발표 D-3(12/13) — 발표 뒤 매수 검토", days_to_earn=3)
    assert hold["tier"] == ld.RISK and hold["todo"] == "보류 — 실적 발표(D-3) 뒤 조건 유지되면 매수"
    both = j(risk_block="주식 수 +15%(1년) — 희석 확인(증자·전환·인수 대가); 거래대금 부족(50일 평균 $1M < $5M)")
    assert both["todo"] == "보류 — 증자·주식 수 증가 내용 확인 뒤 판단 · 거래대금 적음 — 사더라도 소액만"
    # 공시가 여러 건이면 사유 문구 안에 '; ' 가 들어 있다 (실데이터: 티엘비) → 한 가지 할 일로 묶는다
    two = j(market="KOSPI", rs=88, risk_block="유상증자 결정(2026-07-02); 유상증자 결정(2026-05-28) — 주식 수 증가(희석)")
    assert two["tier"] == ld.RISK and two["todo"] == "보류 — 증자·주식 수 증가 내용 확인 뒤 판단"
    assert "영업현금흐름 적자 원인" in j(risk_block="순이익 흑자인데 영업현금흐름 적자 — 렌탈·리스형이 아니면 주의")["todo"]
    assert j(rs=87)["todo"] == "아직 아님 — RS 90 이상 되면 매수 대상"
    assert j(market="KOSPI", rs=78)["todo"] == "아직 아님 — RS 80 이상 되면 매수 대상"
    assert "과열" in j(market="KOSPI", rs=97)["todo"] and "80~94" in j(market="KOSPI", rs=97)["todo"]
    assert j(q_growth=None)["todo"].startswith("실적 자료 없음")
    assert "다음 분기 실적" in j(market="KOSPI", rs=88, q_growth=-0.2, a_yoy=0.8)["todo"]
    assert j(q_growth=0.1)["todo"] == "매수 아님 — 주가는 강하지만 실적 성장 없음"
    assert j(rs=60)["todo"] == "매수 아님 — 주가 강도(RS) 부족" and "실적 성장도 없음" in j(rs=60, q_growth=0.0)["todo"]
    assert j(fetch_failed=True)["todo"].startswith("판정 불가")


def _vrow(t, price, fy2, last=None, market="US", industry="반도체", **kw):
    return {"ticker": t, "name": t, "market": market, "price": price, "fy2_eps": fy2, "industry": industry, "sector": "Tech",
            "pe_trailing": None if last is None else price / last, "eps_ccy": "USD", "price_ccy": "USD", **kw}


def test_fair_value_excludes_self_and_labels():
    # 같은 업종 6종목: 내년 이익 기준 PER 10·10·10·10·10 과 30 → 30배짜리의 적정 PER 은 '다른 종목' 중앙값 10
    rows = [_vrow(f"P{k}", 100.0, 10.0, 8.0) for k in range(5)] + [_vrow("RICH", 300.0, 10.0, 8.0)]
    rows += [_vrow("CHEAP", 60.0, 10.0, 8.0), _vrow("PEAK", 30.0, 10.0, 8.0), _vrow("LOSS", 50.0, -1.0), _vrow("NOEST", 50.0, None),
             _vrow("FX", 50.0, 5.0, eps_ccy="TWD")]
    ld.valuation(rows)
    r = {x["ticker"]: x for x in rows}
    assert r["RICH"]["fair_pe"] == 10 and r["RICH"]["fair_show"] == 100.0 and abs(r["RICH"]["fv_gap"] - 2.0) < 1e-9
    assert r["RICH"]["val_state"] == "rich" and r["RICH"]["val_txt"] == "🟠 많이 비쌈 · 적정가의 3.0배"
    assert r["P0"]["val_state"] == "fair" and r["P0"]["val_txt"] == "⚪ 적정가 근처" and abs(r["P0"]["fv_gap"]) < 1e-9
    assert r["CHEAP"]["val_state"] == "cheap" and "40% 낮음" in r["CHEAP"]["val_txt"] and abs(r["CHEAP"]["fv_gap"] + 0.4) < 1e-9
    # 자기 PER 이 업종의 40% 미만 → 이익 정점·일회성 의심: 적정가를 보여 주지 않고 판단 보류
    assert r["PEAK"]["val_state"] == "peak" and r["PEAK"]["fair_show"] is None and r["PEAK"]["fv_gap"] is None
    assert "이익 정점" in r["PEAK"]["val_txt"]
    assert r["LOSS"]["val_txt"] == "계산 불가 · 내년 적자 전망" and r["NOEST"]["val_txt"] == "계산 불가 · 내년 EPS 전망 없음"
    assert r["FX"]["val_txt"] == "계산 불가 · 주가·전망치 통화 다름" and r["FX"]["fair_show"] is None
    assert not any(x["val_hot"] for x in rows)                      # 비교할 종목이 30개가 안 되면 거품 판단을 하지 않는다
    # 자기 자신을 넣으면(변곡점 스크리너의 기본값) 중앙값이 달라질 수 있다 — 기본 동작은 그대로
    import inflection as ei
    six = [dict(_vrow(f"S{k}", 100.0 + 20 * k, 10.0), fx_mismatch=False) for k in range(6)]
    ei.apply_valuation(six)
    with_self = six[5]["fair_pe"]
    ei.apply_valuation(six, exclude_self=True)
    assert with_self == 15 and six[5]["fair_pe"] == 14 and six[0]["fair_pe"] == 16


def _hot_rows(market):
    # 같은 시장 40종목의 최근 연도 이익 기준 PER 이 20 → 중앙값 20. HOT 은 60배(3배), WARM 은 40배(2배)
    rows = [_vrow(f"{market}{k}", 100.0, 10.0, 5.0, market=market) for k in range(40)]
    rows += [_vrow("HOT", 100.0, 10.0, 100.0 / 60, market=market, rs=92 if market == "US" else 88, q_growth=0.5, risk_block=""),
             _vrow("WARM", 100.0, 10.0, 2.5, market=market, rs=92 if market == "US" else 88, q_growth=0.5, risk_block="")]
    ld.valuation(rows)
    return {x["ticker"]: x for x in rows}


def test_bubble_flag_holds_korean_buys_but_only_marks_us():
    kr = _hot_rows("KOSPI")
    assert kr["HOT"]["val_hot"] and abs(kr["HOT"]["pe_rel"] - 3.0) < 1e-9 and not kr["WARM"]["val_hot"]
    # 내년 이익 전망 기준으로는 비싸지 않다(업종과 같은 PER) → 그 사실도 같이 적는다
    assert kr["HOT"]["val_txt"] == "🔴 거품 주의 · PER 60배 (국장 중앙값의 3.0배) · 내년 전망대로면 비싸지 않음"
    j = ld.judge(kr["HOT"])
    assert j["tier"] == ld.RISK and "거품 주의" in j["why"] and "최근 연도 이익 기준 PER 60배" in j["lk_block"]
    assert j["todo"] == "보류 — 거품 주의 (다음 실적에서 이익이 따라오는지 확인)"
    assert ld.judge(kr["WARM"])["tier"] == ld.CORE                  # 2배는 기준(2.5배) 미만
    us = _hot_rows("US")
    assert us["HOT"]["val_hot"] and "미장 중앙값의 3.0배" in us["HOT"]["val_txt"]
    j = ld.judge(us["HOT"])                                          # 미장: 검증에서 차이가 없었다 → 매수는 그대로, 표시만
    assert j["tier"] == ld.CORE and j["todo"] == "매수 대상 · 🔴 거품 주의 → 비중 작게" and "거품 주의" in j["notes"] and j["lk_block"] == ""
    # 거품 주의는 종목의 다른 조건을 바꾸지 않는다 (RS 가 낮으면 그대로 매수 아님)
    assert ld.judge({**kr["HOT"], "rs": 60})["tier"] == ld.NONE
    # 국장·미장은 서로 다른 중앙값으로 본다
    mixed = [_vrow(f"K{k}", 100.0, 10.0, 10.0, market="KOSPI") for k in range(40)] + \
            [_vrow(f"U{k}", 100.0, 10.0, 2.0, market="US") for k in range(40)] + [_vrow("X", 100.0, 10.0, 100.0 / 30, market="KOSPI")]
    ld.valuation(mixed)
    assert mixed[-1]["val_hot"] and abs(mixed[-1]["pe_rel"] - 3.0) < 1e-9          # 국장 중앙값 10 의 3배 (미장 50 과 섞지 않음)


def test_run_attaches_fair_value_and_lookup_uses_scanned_peers(monkeypatch, tmp_path):
    monkeypatch.setenv("APPDATA", str(tmp_path))
    res, prices, uni, kw, _ = _scan(monkeypatch)
    for col in ("todo", "fair_show", "fv_gap", "val_txt", "val_state", "val_hot", "pe_rel", "fair_pe_basis"):
        assert col in res.columns, col
    assert res["fair_show"].notna().sum() > 40 and (res["todo"].str.len() > 0).all()
    us = res[res["market"] == "US"].set_index("ticker")
    assert us.loc["U39", "fv_gap"] > us.loc["U00", "fv_gap"]                             # 같은 이익 전망이면 주가가 높을수록 비쌈
    out = {"res": res, "prices": prices, "bench": {}}
    patch, _ = ld.lookup({"ticker": "NEW", "market": "US"}, out, **kw)
    new = patch["res"].set_index("ticker").loc["NEW"]
    assert new["fair_show"] > 0 and new["val_state"] in ("rich", "bubble") and new["fv_gap"] > 1   # 스캔한 종목들과 견준 적정가
    snap = pd.read_csv(ld.save_snapshot(res))
    assert {"fair_value", "fv_gap", "pe_rel", "val_hot", "val_state"} <= set(snap.columns)


def test_old_pick_labels_are_read_with_new_names(monkeypatch, tmp_path):
    monkeypatch.setenv("APPDATA", str(tmp_path))
    pd.DataFrame({"ticker": ["A", "B"], "name": ["A", "B"], "market": ["US", "US"], "price": [1.0, 2.0], "score": [95, 92],
                  "list": ["⭐ 주도주 후보", "⚠ 후보 · 위험 확인"], "date": ["2026-12-09"] * 2}).to_csv(
        os.path.join(ld.data_dir(), "picks.csv"), index=False, encoding="utf-8-sig")
    assert list(ld.load_picks()["list"]) == [ld.CORE, ld.RISK]


def _peak_rows(**kw):
    # 같은 업종 6종목의 내년 이익 기준 PER 10 → 적정 PER 10. 대상 종목은 올해 EPS 20 → 내년 16 (-20%), 과거 4년 EPS 4·6·5·5
    peers = [_vrow(f"P{k}", 100.0, 10.0, 8.0) for k in range(6)]
    row = _vrow("REF", 100.0, 16.0, 5.0, fy1_eps=20.0, fy1_year_ago=5.0, eps_years=[4.0, 6.0, 5.0, 5.0], rs=93, q_growth=4.0,
                risk_block="", fy1_analysts=18, fy2_analysts=18, **kw)
    ld.valuation(peers + [row])
    return row


def test_expected_earnings_drop_is_a_hold_and_fair_value_uses_normal_earnings():
    r = _peak_rows()
    # 내년 전망대로면 적정가 160(= 16 × 10) → '쌈'. 그러나 평년 이익 = 중앙값(4,6,5,5,20,16) = 5.5 → 적정가 55 → 비쌈
    assert r["fair_value"] == 160 and abs(r["fy2_chg"] + 0.2) < 1e-9 and r["peak_drop"] is True
    assert r["eps_norm"] == 5.5 and r["fair_show"] == 55 and r["fair_basis"] == "평년 이익" and abs(r["fv_gap"] - (100 / 55 - 1)) < 1e-9
    assert r["val_state"] == "peak" and r["val_txt"] == "❔ 이익 정점 의심 · 내년 EPS -20% 전망 · 평년 이익 기준 비쌈(적정가의 1.8배)"
    j = ld.judge(r)
    assert j["tier"] == ld.RISK and "내년 이익 감소 전망 — EPS 20.00 → 16.00 (-20%)" in j["lk_block"]
    assert j["todo"] == "보류 — 이익 정점 가능 — 내년 EPS -20% 전망 (다음 실적·전망 확인)"
    # 평년 이익은 내년 전망보다 높게 잡지 않는다 (과거가 더 좋았던 종목)
    assert ld.normal_eps({"fy1_eps": 20.0, "fy2_eps": 16.0, "eps_years": [30.0, 40.0, 35.0, 25.0]}) == 16.0
    # 과거 EPS 가 2년 미만이거나, 전망치와 기준(통화 등)이 달라 보이면 평년 이익을 내지 않는다 → 적정가 판단 보류 (매수 보류는 그대로)
    assert ld.normal_eps({"fy1_eps": 20.0, "fy2_eps": 16.0, "eps_years": [5.0]}) is None
    assert ld.normal_eps({"fy1_eps": 20.0, "fy2_eps": 16.0, "eps_years": [150.0, 160.0], "fy1_year_ago": 5.0}) is None
    r = _peak_rows(eps_hist=[("2024-12-31", 150.0), ("2025-12-31", 160.0)])
    r2 = dict(r, eps_years=None)
    ld.valuation([_vrow(f"P{k}", 100.0, 10.0, 8.0) for k in range(6)] + [r2])
    assert r2["fair_show"] is None and r2["val_txt"] == "❔ 이익 정점 의심 · 내년 EPS -20% 전망 · 적정가 판단 보류"
    assert ld.judge(r2)["tier"] == ld.RISK
    # 5% 안쪽의 감소는 그대로 (매수 · 내년 전망 기준 적정가)
    ok = _vrow("OK", 100.0, 19.5, 5.0, fy1_eps=20.0, rs=93, q_growth=4.0, risk_block="")
    ld.valuation([_vrow(f"P{k}", 100.0, 10.0, 8.0) for k in range(6)] + [ok])
    assert ok["peak_drop"] is False and ok["fair_show"] == 195 and ok["fair_basis"] == "내년 전망" and ld.judge(ok)["tier"] == ld.CORE
    # 내년 적자 전망
    loss = _vrow("LOSS", 100.0, -2.0, 5.0, fy1_eps=20.0, rs=93, q_growth=4.0, risk_block="")
    ld.valuation([_vrow(f"P{k}", 100.0, 10.0, 8.0) for k in range(6)] + [loss])
    j = ld.judge(loss)
    assert loss["val_txt"] == "❔ 이익 정점 의심 · 내년 적자 전망 · 적정가 판단 보류" and j["tier"] == ld.RISK
    assert "적자 전환 전망 EPS 20.00 → -2.00" in j["lk_block"] and "내년 적자 전망" in j["todo"]
    # 보유 종목: 🟡 주의로 알려 준다 (매도 기준은 RS 70 미만 그대로)
    h = ld.check_holding({"ticker": "REF", "name": "REF", "market": "US", "buy_price": 90.0, "buy_date": "2026-11-02"},
                         {**_peak_rows(), **ld.judge(_peak_rows())}, today=dt.date(2026, 12, 10))
    assert h["status"] == hd.WATCH and "내년 이익 감소 전망" in h["alerts"] and "🔴" not in h["alerts"]


def test_thin_next_year_coverage_or_cyclical_peak_only_withholds_the_label():
    # 내년 전망을 낸 애널리스트가 올해의 절반 미만 → 두 전망의 기준이 다를 수 있다: 매수 보류로 내리지 않고 적정가만 판단 보류
    r = _peak_rows()
    thin = dict(r, fy1_analysts=54, fy2_analysts=20)
    ld.valuation([_vrow(f"P{k}", 100.0, 10.0, 8.0) for k in range(6)] + [thin])
    assert thin["peak_drop"] is False and thin["fair_show"] is None and thin["val_state"] == "peak"
    assert thin["val_txt"] == "❔ 판단 보류 · 내년 EPS -20% 전망이나 근거 약함(애널리스트 올해 54명 · 내년 20명)"
    assert ld.judge(thin)["tier"] == ld.CORE
    few = dict(r, fy1_analysts=2, fy2_analysts=2)
    ld.valuation([_vrow(f"P{k}", 100.0, 10.0, 8.0) for k in range(6)] + [few])
    assert few["peak_drop"] is False and "내년 전망 애널리스트 2명" in few["val_txt"]
    # 경기순환 업종의 이익률이 최고(위험 점검의 cyclical_peak)인데 싸 보임 → '쌈'이라고 하지 않는다. 판단은 그대로
    cyc = _vrow("CYC", 60.0, 10.0, 8.0, fy1_eps=9.0, risk_keys="est_wide,cyclical_peak", rs=93, q_growth=1.0, risk_block="")
    plain = _vrow("PLAIN", 60.0, 10.0, 8.0, fy1_eps=9.0, risk_keys="est_wide", rs=93, q_growth=1.0, risk_block="")
    ld.valuation([_vrow(f"P{k}", 100.0, 10.0, 8.0) for k in range(6)] + [cyc, plain])
    assert plain["val_state"] == "cheap" and cyc["val_state"] == "peak" and cyc["fair_show"] is None
    assert "경기순환 업종" in cyc["val_txt"] and ld.judge(cyc)["tier"] == ld.CORE
    # 경기순환 업종이어도 싸 보이지 않으면 평소대로
    cyc2 = _vrow("CYC2", 100.0, 10.0, 8.0, fy1_eps=9.0, risk_keys="cyclical_peak")
    ld.valuation([_vrow(f"P{k}", 100.0, 10.0, 8.0) for k in range(6)] + [cyc2])
    assert cyc2["val_state"] == "fair"


# ---------------------------------------------------------------- 국장: 매출 감소·영업적자 → 보류, 매출 +15%↑ → 우선
def _kr(**kw):
    return _r(**{"market": "KOSPI", "rs": 88, "sector": "Technology", **kw})


def test_korean_revenue_decline_or_operating_loss_is_a_hold():
    j = lambda **kw: ld.judge(_kr(**kw))  # noqa: E731
    down = j(rk_rev_yoy=-0.02)                                       # 실데이터: 한올바이오파마 매출 -2% · 분기 EPS +883%
    assert down["tier"] == ld.RISK and "매출 감소(분기 -2%)" in down["why"] and down["prio"] is False
    assert down["todo"] == "보류 — 매출이 줄었는데 이익만 증가 — 다음 분기 매출이 다시 늘면 매수 대상"
    loss = j(rk_rev_yoy=0.08, rk_op_q=-1824.0, q_growth=None, q_eps_note="흑자전환")   # 실데이터: 아시아나항공
    assert loss["tier"] == ld.RISK and "영업적자(최근 분기)" in loss["why"] and "영업이익이 흑자로" in loss["todo"]
    both = j(rk_rev_yoy=-0.07, rk_op_q=-5.0)
    assert both["lk_block"].count(";") == 1 and both["todo"].count(" · ") == 1
    # 분기 매출이 없으면 직전 회계연도 매출로 본다
    fy = j(rk_rev_a_yoy=-0.2)
    assert fy["tier"] == ld.RISK and "매출 감소(직전 연도 -20%)" in fy["why"] and fy["rev_txt"] == "-20% (직전 연도)"
    assert j(rk_rev_yoy=0.05, rk_rev_a_yoy=-0.2)["tier"] == ld.CORE                    # 분기가 있으면 분기 기준
    # 최근 4개 분기 합은 적자여도 최근 분기가 흑자면 영업적자로 보지 않는다 (흑자 전환 종목을 막지 않으려고)
    assert j(rk_rev_yoy=0.05, rk_op_q=10.0, rk_opm_ttm=-0.05)["tier"] == ld.CORE
    # 매출 자료가 없으면 보류하지 않고 직접 확인하라고만 적는다
    none = j()
    assert none["tier"] == ld.CORE and none["prio"] is False and "매출 자료 없음" in none["todo"] and none["rev_txt"] == "-"
    # 다른 판단에는 영향이 없다 — 실적 성장이 없으면 그대로 '매수 아님'
    assert j(q_growth=0.1, rk_rev_yoy=-0.3)["tier"] == ld.NONE


def test_korean_buys_with_revenue_growth_are_marked_priority():
    j = lambda **kw: ld.judge(_kr(**kw))  # noqa: E731
    top = j(rk_rev_yoy=0.97)
    assert top["tier"] == ld.CORE and top["prio"] is True and top["pick_list"] == ld.PRIO_LIST == "🟢 매수 · 우선"
    assert top["todo"] == "우선 매수 대상 — 매출 +97% 동반 · 여러 종목에 나눠서" and "★ 우선: 매출 +97%(분기)" in top["why"]
    assert ld.tier_label({**_kr(), **top}) == "🟢 매수 · 우선"
    edge, low = j(rk_rev_yoy=0.15), j(rk_rev_yoy=0.149)
    assert edge["prio"] is True and low["prio"] is False and low["tier"] == ld.CORE and low["pick_list"] == ld.CORE
    assert low["todo"] == "매수 대상 — 매출 +14.9%(우선 기준 +15% 미만) · 여러 종목에 나눠서" and low["rev_txt"] == "+14.9%"
    assert j(rk_rev_yoy=0.03)["todo"] == "매수 대상 — 매출 +3%(우선 기준 +15% 미만) · 여러 종목에 나눠서"
    assert ld.tier_label({**_kr(), **low}) == ld.CORE
    # 보류 사유가 있으면 우선이 아니다 (판단이 🟢 일 때만)
    held = j(rk_rev_yoy=0.5, risk_block="유상증자 결정(2026-11-26) — 주식 수 증가(희석)")
    assert held["tier"] == ld.RISK and held["prio"] is False and held["pick_list"] == ld.RISK
    # 매출은 크게 늘었어도 최근 분기 영업적자면 보류 (실데이터: 롯데에너지머티리얼즈 매출 +102% · 영업적자)
    assert j(rk_rev_yoy=1.02, rk_op_q=-213.0)["tier"] == ld.RISK
    assert j(rs=78, rk_rev_yoy=0.5)["prio"] is False                                   # 관찰 종목은 우선 표시 없음


def test_revenue_rule_skips_us_and_financials():
    # 미장: 검증에서 타율이 오르지 않았다 → 매출 감소·영업적자여도 그대로 🟢, 우선 표시도 없음 (매출은 표시만)
    us = ld.judge(_r(rk_rev_yoy=-0.1, rk_op_q=-5.0, sector="Technology"))
    assert us["tier"] == ld.CORE and us["prio"] is False and us["todo"] == "매수 대상 — 여러 종목에 나눠서" and us["rev_txt"] == "-10%"
    assert ld.judge(_r(rk_rev_yoy=0.6))["prio"] is False
    assert ld.judge(_r(rk_rev_yoy=0.1496))["rev_txt"] == "+15%"                        # 미장은 우선 기준이 없으니 그냥 반올림
    assert ld.judge(_r(rk_rev_yoy=0.19, sector="Financial Services"))["rev_txt"] == "+19%"
    assert ld.judge(_kr(rk_rev_yoy=0.1496))["rev_txt"] == "+14.9%"                     # 국장: +15% 로 보이지 않게
    # 금융업(증권·보험·투자지주): '매출'에 평가이익이 섞인다 → 보류도 우선도 적용하지 않는다 (실데이터: SK스퀘어 매출 +170%)
    fin = ld.judge(_r(market="KOSPI", rs=88, sector="Financial Services", rk_rev_yoy=1.7))
    assert fin["tier"] == ld.CORE and fin["prio"] is False and fin["rev_txt"] == "+170% · 금융업(기준 제외)"
    assert fin["todo"] == "매수 대상 — 여러 종목에 나눠서"
    assert ld.judge(_r(market="KOSPI", rs=88, sector="Financial Services", rk_rev_yoy=-0.3))["tier"] == ld.CORE


def test_priority_sorts_first_and_is_tracked_separately(monkeypatch, tmp_path):
    monkeypatch.setenv("APPDATA", str(tmp_path))
    rows = [{**_kr(ticker=t, name=t, rs=rs, **kw)} for t, rs, kw in (
        ("LOW", 93, {"rk_rev_yoy": 0.03}), ("TOP", 81, {"rk_rev_yoy": 0.4}), ("HELD", 90, {"rk_rev_yoy": -0.1}),
        ("TOP2", 85, {"rk_rev_yoy": 0.2}))] + [_r(ticker="US1", name="US1", rs=99, rk_rev_yoy=0.5)]
    for r in rows:
        r.update(ld.judge(r))
    res = ld.sort_result(pd.DataFrame(rows))
    assert list(res["ticker"]) == ["TOP2", "TOP", "LOW", "US1", "HELD"]              # 🟢: 국장 우선(RS 순) → 국장 그 밖 → 미장 → ⏸
    assert ld.record_picks(res, dt.datetime(2026, 12, 11, 8, 0)) == 5
    picks = ld.load_picks().set_index("ticker")["list"]
    assert picks["TOP"] == picks["TOP2"] == ld.PRIO_LIST and picks["LOW"] == picks["US1"] == ld.CORE and picks["HELD"] == ld.RISK
    snap = pd.read_csv(ld.save_snapshot(res, dt.datetime(2026, 12, 11, 8, 0)))
    assert {"prio", "rev_g", "rk_rev_yoy"} <= set(snap.columns) and int(snap["prio"].sum()) == 2
    s = ld.summary({"res": res})
    key = [k for k in s if k.startswith(ld.PRIO_LIST)]
    assert key and s[key[0]].startswith("2종목 — TOP2, TOP")


def test_holding_with_falling_revenue_gets_a_caution():
    h = {"ticker": "A", "name": "A", "market": "KOSPI", "buy_price": 100.0, "buy_date": "2026-11-02"}
    r = _kr(rk_rev_yoy=-0.07, rk_op_q=-3.0)
    out = ld.check_holding(h, {**r, **ld.judge(r)}, today=TODAY)
    assert out["status"] == hd.WATCH and "매출 감소(분기 -7%) · 영업적자(최근 분기)" in out["alerts"]
    ok = _kr(rk_rev_yoy=0.3)
    assert ld.check_holding(h, {**ok, **ld.judge(ok)}, today=TODAY)["status"] == hd.HOLD
    us = _r(rk_rev_yoy=-0.07)                                                         # 미장 보유 종목에는 붙지 않는다
    assert ld.check_holding({**h, "market": "US"}, {**us, **ld.judge(us)}, today=TODAY)["status"] == hd.HOLD


# ---------------------------------------------------------------- 계산 EPS 표시 · 사기 전 확인 · 추적
def test_derived_quarterly_eps_is_marked():
    g = ld.growth(_r(q_growth=0.76, q_eps_src="계산"))
    assert g["g_ok"] is True and g["eps_derived"] is True and g["q_txt"] == "+76% ·계산" and "순이익 ÷ 주식 수" in g["g_txt"]
    rep = ld.growth(_r(q_growth=0.76, q_eps_src="보고"))
    assert rep["eps_derived"] is False and rep["q_txt"] == "+76%" and "순이익 ÷ 주식 수" not in rep["g_txt"]
    assert ld.growth(_r(q_growth=None, a_yoy=0.5, q_eps_src="계산"))["eps_derived"] is False      # 분기 값이 없으면 표시하지 않는다


def test_buy_todo_lists_what_to_check_without_changing_the_verdict():
    warn = "신주인수권부사채·전환사채 발행 결정(2026-11-26) — 잠재 희석; 주식 수 +9%(1년) — 유상증자 여부 공시로 확인; 업종 약세(업종 RS 30 · 8종목)"
    r = _kr(rk_rev_yoy=0.41, risk_warn=warn)
    j = ld.judge(r)
    assert j["tier"] == ld.CORE and j["prio"] is True                                     # 판단은 그대로
    assert j["todo"] == ("우선 매수 대상 — 매출 +41% 동반 · 여러 종목에 나눠서 · ⚠ 사기 전 확인: "
                         "신주인수권부사채·전환사채 발행 결정(2026-11-26), 주식 수 +9%(1년)")
    assert j["caution"] == "신주인수권부사채·전환사채 발행 결정(2026-11-26); 주식 수 +9%(1년)" and j["hold_cats"] == ""
    none = ld.judge(_kr(rk_rev_yoy=0.41, fy1_eps=None, fy2_eps=None))                     # 애널리스트 전망이 아예 없는 종목
    assert none["tier"] == ld.CORE and none["todo"].endswith("⚠ 사기 전 확인: 애널리스트 전망 없음(이익 정점·적정가 점검 못 함)")
    clean = ld.judge(_kr(rk_rev_yoy=0.41, risk_warn="업종 약세(업종 RS 30 · 8종목)"))
    assert "⚠" not in clean["todo"] and clean["caution"] == ""
    us = ld.judge(_r(risk_warn="주식 수 +7%(1년)", val_hot=True))
    assert us["todo"] == "매수 대상 · 🔴 거품 주의 → 비중 작게 · ⚠ 사기 전 확인: 주식 수 +7%(1년)"
    held = ld.judge(_kr(rk_rev_yoy=-0.1, risk_block="실적 발표 D-3 — 발표 뒤 매수 검토", risk_warn=warn))
    assert held["tier"] == ld.RISK and "⚠ 사기 전 확인" not in held["todo"]               # 보류는 보류 사유를 적는다
    assert held["hold_cats"] == "실적 발표 임박|매출 감소(국장)" and held["caution"].startswith("신주인수권부사채")
    assert ld.judge(_r(rs=50))["caution"] == ""                                           # 매수 대상이 아니면 적지 않는다


def test_fair_value_withheld_label_does_not_read_as_a_warning():
    r = _kr(fair_value=300.0, fair_pe=8.0, pe_fy2=2.2, pe_anomaly=True, pe_trailing=3.0)
    v = ld._val_fields(r, 12.0)
    assert v["val_state"] == "peak" and v["fair_show"] is None
    assert v["val_txt"].startswith("❔ 적정가 보류") and "위험 신호는 아님" in v["val_txt"] and "의심" not in v["val_txt"]


def _trk_prices():
    idx = pd.bdate_range("2026-09-01", periods=80)
    up = pd.DataFrame({"Close": np.linspace(100, 179, 80)}, index=idx)                    # 하루 +1 씩
    dip = pd.DataFrame({"Close": [100.0] * 10 + [80.0] * 5 + [120.0] * 65}, index=idx)    # 뽑힌 뒤 -20% 까지 빠졌다가 회복
    flat = pd.DataFrame({"Close": [50.0] * 80}, index=idx)
    return idx, {"UP": up, "DIP": dip, "KR": flat, "NEW": up}, {"US": flat, "KOSPI": flat}


def test_track_counts_first_entry_once_and_measures_horizons_and_drawdown():
    idx, px, bench = _trk_prices()
    d = lambda i: str(idx[i].date())  # noqa: E731
    rows = []
    for i in (9, 10, 11):                                                                  # 사흘 연속 스캔
        rows += [{"date": d(i), "ticker": "UP", "name": "UP", "market": "US", "price": float(px["UP"]["Close"].iloc[i]),
                  "list": ld.CORE, "reason": "", "val": "bubble", "caution": ""},
                 {"date": d(i), "ticker": "KR", "name": "KR", "market": "KOSPI", "price": 50.0, "list": ld.PRIO_LIST,
                  "reason": "", "val": "fair", "caution": "주식 수 +7%(1년)"}]
    rows.append({"date": d(9), "ticker": "DIP", "name": "DIP", "market": "US", "price": 100.0, "list": ld.RISK,
                 "reason": "실적 발표 임박|거품 주의(국장)", "val": "", "caution": ""})
    rows.append({"date": d(11), "ticker": "DIP", "name": "DIP", "market": "US", "price": 80.0, "list": ld.RISK,   # 하루 빠졌다가 다시 → 새 진입
                 "reason": "실적 발표 임박", "val": "", "caution": ""})
    rows.append({"date": d(11), "ticker": "NEW", "name": "NEW", "market": "US", "price": float("nan"), "list": ld.CORE})   # 예전 형식(칸 없음)
    summ, det = ld.track(pd.DataFrame(rows), px, bench)
    assert len(det) == 5 and sorted(det["ticker"]) == ["DIP", "DIP", "KR", "NEW", "UP"]   # UP·KR 은 사흘 뽑혔어도 한 번
    up = det[det["ticker"] == "UP"].iloc[0]
    assert up["선정일"] == d(9) and up["경과"] == 70 and up["지금 판단"] == "유지" and up["거품 판단"] == "🔴 거품 주의"
    assert abs(up["5일"] - 5 / 109) < 1e-9 and abs(up["20일"] - 20 / 109) < 1e-9 and abs(up["60일"] - 60 / 109) < 1e-9
    assert abs(up["20일 초과"] - 20 / 109) < 1e-9 and up["최대 낙폭"] == 0.0                  # 지수는 제자리 · 한 번도 선정가 아래로 안 감
    first, again = det[det["ticker"] == "DIP"].sort_values("선정일").to_dict("records")
    assert first["지금 판단"].startswith("빠짐") and abs(first["최대 낙폭"] + 0.2) < 1e-9 and abs(first["수익률"] - 0.2) < 1e-9
    assert first["보류 사유"] == "실적 발표 임박 · 거품 주의(국장)" and again["선정일"] == d(11) and abs(again["수익률"] - 0.5) < 1e-9
    new = det[det["ticker"] == "NEW"].iloc[0]
    assert new["거품 판단"] == "기록 없음" and abs(new["수익률"] - (179 / 111 - 1)) < 1e-9     # 선정가가 없으면 그날 종가 기준
    s = summ.set_index(["구분", "묶음"])
    assert s.loc[("목록", "🟢 매수 전체"), "진입"] == 3 and s.loc[("목록", ld.RISK), "진입"] == 2
    assert s.loc[("국장 우선 여부", ld.PRIO_LIST + " (매출 +15%↑)"), "진입"] == 1          # 우선 여부는 국장끼리만 견준다
    assert ("국장 우선 여부", ld.CORE + " (우선 아님)") not in s.index
    assert s.loc[("시장", "🟢 매수 · 미장"), "진입"] == 2 and s.loc[("시장", "🟢 매수 · 국장"), "진입"] == 1
    assert s.loc[("보류 사유", "실적 발표 임박"), "진입"] == 2 and s.loc[("보류 사유", "거품 주의(국장)"), "진입"] == 1
    assert s.loc[("거품 경고 (🟢 매수)", "🔴 거품 주의"), "진입"] == 1 and s.loc[("거품 경고 (🟢 매수)", "경고 없음"), "진입"] == 1
    assert s.loc[("사기 전 확인 (🟢 매수)", "⚠ CB·BW·주식 수 증가 등 있음"), "진입"] == 1
    assert s.loc[("사기 전 확인 (🟢 매수)", "없음"), "진입"] == 1                              # 기록이 없는 예전 형식(NEW)은 어느 쪽에도 안 센다
    hold = s.loc[("목록", ld.RISK)]
    assert hold["60일 건수"] == 2 and abs(hold["60일 수익률"] - (0.2 + 0.5) / 2) < 1e-9 and hold["60일 플러스"] == 1.0
    assert abs(hold["평균 최대 낙폭"] + 0.1) < 1e-9 and abs(hold["최악 낙폭"] + 0.2) < 1e-9
    assert ld.track(pd.DataFrame(), px, bench)[0].empty


def test_track_leaves_unfinished_horizons_empty_and_handles_split_prices():
    idx, px, bench = _trk_prices()
    late = str(idx[-8].date())                                                             # 7거래일 전 진입
    picks = pd.DataFrame([{"date": late, "ticker": "UP", "name": "UP", "market": "US", "price": float(px["UP"]["Close"].iloc[-8]),
                           "list": ld.CORE, "reason": "", "val": "fair", "caution": ""},
                          {"date": late, "ticker": "KR", "name": "KR", "market": "KOSPI", "price": 500.0,      # 기록 뒤 10:1 분할
                           "list": ld.RISK, "reason": "희석(증자·주식 수)", "val": "fair", "caution": ""},
                          {"date": late, "ticker": "GONE", "name": "GONE", "market": "US", "price": 10.0, "list": ld.CORE}])
    summ, det = ld.track(picks, px, bench)
    assert list(det["ticker"]) == ["UP", "KR"]                                             # 가격을 못 받은 종목은 뺀다
    up, kr = det.iloc[0], det.iloc[1]
    assert up["경과"] == 7 and up["5일"] > 0 and pd.isna(up["20일"]) and pd.isna(up["60일 초과"])
    assert abs(kr["수익률"]) < 1e-9 and kr["최대 낙폭"] == 0.0                              # 선정가 500 이 아니라 그날 종가 50 기준
    s = summ.set_index(["구분", "묶음"]).loc[("목록", "🟢 매수 전체")]
    assert s["5일 건수"] == 1 and s["20일 건수"] == 0 and pd.isna(s["20일 수익률"])


def test_record_picks_keeps_hold_reason_valuation_and_caution(monkeypatch, tmp_path):
    monkeypatch.setenv("APPDATA", str(tmp_path))
    rows = [_kr(ticker="BUY", name="BUY", rk_rev_yoy=0.4, risk_warn="주식 수 +7%(1년)", val_state="cheap", q_eps_src="계산"),
            _kr(ticker="HELD", name="HELD", rk_rev_yoy=-0.1, val_state="bubble")]
    for r in rows:
        r.update(ld.judge(r))
    ld.record_picks(pd.DataFrame(rows), dt.datetime(2026, 12, 11, 8, 0))
    p = ld.load_picks().set_index("ticker")
    assert p.loc["HELD", "reason"] == "매출 감소(국장)" and p.loc["HELD", "val"] == "bubble"
    assert p.loc["BUY", "caution"] == "주식 수 +7%(1년)" and p.loc["BUY", "val"] == "cheap" and pd.isna(p.loc["BUY", "reason"])
    snap = pd.read_csv(ld.save_snapshot(pd.DataFrame(rows), dt.datetime(2026, 12, 11, 8, 0)))
    assert {"hold_cats", "caution", "pick_list", "q_eps_src"} <= set(snap.columns)


def test_track_label_change_starts_a_new_entry_but_is_counted_once_overall():
    idx, px, bench = _trk_prices()
    d = lambda i: str(idx[i].date())  # noqa: E731
    row = lambda i, lst, **kw: {"date": d(i), "ticker": "KR", "name": "KR", "market": "KOSPI", "price": 50.0, "list": lst, **kw}  # noqa: E731
    # 첫날은 예전 버전 기록(보류 사유·거품 판단 칸 없음) → 둘째 날 값으로 채운다. 셋째 날부터 '우선'으로 바뀜
    picks = pd.DataFrame([row(9, ld.CORE), row(10, ld.CORE, val="bubble", caution="주식 수 +7%(1년)"), row(11, ld.PRIO_LIST, val="fair", caution=""),
                          row(12, ld.PRIO_LIST, val="fair", caution=""),
                          {**row(9, ld.PRIO_LIST), "ticker": "ZZ"}])            # 첫날부터 '우선' 표시가 있던 기록 (가격 없는 종목 → 표에는 안 나옴)
    summ, det = ld.track(picks, px, bench)
    assert list(det.sort_values("선정일")["목록"]) == [ld.CORE, ld.PRIO_LIST] and list(det.sort_values("선정일")["선정일"]) == [d(9), d(11)]
    first = det[det["목록"] == ld.CORE].iloc[0]
    assert first["거품 판단"] == "🔴 거품 주의" and first["주의"] == "주식 수 +7%(1년)" and first["지금 판단"].startswith("빠짐")
    s = summ.set_index(["구분", "묶음"])
    assert s.loc[("목록", "🟢 매수 전체"), "진입"] == 1                                       # 같은 매수 구간은 전체에서 한 번
    assert s.loc[("국장 우선 여부", ld.PRIO_LIST + " (매출 +15%↑)"), "진입"] == 1
    assert s.loc[("국장 우선 여부", ld.CORE + " (우선 아님)"), "진입"] == 1
    assert s.loc[("거품 경고 (🟢 매수)", "🔴 거품 주의"), "진입"] == 1 and ("거품 경고 (🟢 매수)", "경고 없음") not in s.index


def test_track_fills_priority_for_records_made_before_the_label_existed():
    """'우선' 표시가 생기기 전날의 기록: 다음 날로 이어지면 그 값으로 채우고(쪼개지 않음), 이어지지 않으면 우선 여부 비교에서 뺀다."""
    idx, px, bench = _trk_prices()
    px = {**px, "K1": px["KR"], "K2": px["KR"], "K3": px["KR"]}
    d = lambda i: str(idx[i].date())  # noqa: E731
    row = lambda i, t, lst: {"date": d(i), "ticker": t, "name": t, "market": "KOSPI", "price": 50.0, "list": lst}  # noqa: E731
    picks = pd.DataFrame([row(9, "K1", ld.CORE), row(10, "K1", ld.PRIO_LIST),      # 표시가 생긴 날 '우선'으로 드러남
                          row(9, "K2", ld.CORE), row(10, "K2", ld.CORE),           # 우선 아님으로 확인됨
                          row(9, "K3", ld.CORE), row(10, "K3", ld.RISK)])          # 표시가 생긴 날에는 보류 → 우선이었는지 알 수 없음
    summ, det = ld.track(picks, px, bench)
    buys = det[det["목록"] != ld.RISK].set_index("ticker")
    assert list(buys.loc[["K1", "K2", "K3"], "선정일"]) == [d(9)] * 3              # 셋 다 처음 뽑힌 날 그대로, 진입은 하나씩
    assert buys.loc["K1", "목록"] == ld.PRIO_LIST and buys.loc["K2", "목록"] == ld.CORE
    s = summ.set_index(["구분", "묶음"])
    assert s.loc[("목록", "🟢 매수 전체"), "진입"] == 3
    assert s.loc[("국장 우선 여부", ld.PRIO_LIST + " (매출 +15%↑)"), "진입"] == 1
    assert s.loc[("국장 우선 여부", ld.CORE + " (우선 아님)"), "진입"] == 1          # K3 는 빠진다
    assert s.loc[("목록", "🟢 매수 전체"), "집계"] == 3 and s.loc[("목록", ld.RISK), "진입"] == 1


def test_track_reports_how_many_entries_are_behind_the_average():
    idx, px, bench = _trk_prices()
    last = str(idx[-1].date())
    picks = pd.DataFrame([{"date": str(idx[9].date()), "ticker": "UP", "name": "UP", "market": "US", "price": 109.0, "list": ld.CORE},
                          {"date": last, "ticker": "NEW", "name": "NEW", "market": "US", "price": 179.0, "list": ld.CORE}])   # 오늘 뽑혀 아직 종가 없음
    summ, _ = ld.track(picks, px, bench)
    r = summ.set_index(["구분", "묶음"]).loc[("목록", "🟢 매수 전체")]
    assert r["진입"] == 2 and r["집계"] == 1 and r["평균 수익률"] > 0


def test_track_tells_no_caution_from_not_recorded_after_csv_round_trip(monkeypatch, tmp_path):
    """'주의 없음'은 CSV 에 빈 칸으로 저장된다 — 예전 판의 '기록 없음'과 섞이지 않아야 '없음' 묶음이 생긴다."""
    monkeypatch.setenv("APPDATA", str(tmp_path))
    idx, px, bench = _trk_prices()
    px = {**px, "WARN": px["KR"], "CLEAN": px["KR"], "OLD": px["KR"]}
    day = idx[9]
    rows = [_kr(ticker="WARN", name="WARN", rk_rev_yoy=0.4, risk_warn="주식 수 +7%(1년)"), _kr(ticker="CLEAN", name="CLEAN", rk_rev_yoy=0.4)]
    for r in rows:
        r.update(ld.judge(r))
    assert rows[1]["caution"] == ""
    ld.record_picks(pd.DataFrame(rows), dt.datetime(day.year, day.month, day.day, 8, 0))
    picks = ld.load_picks()
    assert pd.isna(picks.set_index("ticker").loc["CLEAN", "caution"])                      # 저장하면 빈 칸이 된다
    old = {"date": str(day.date()), "ticker": "OLD", "name": "OLD", "market": "KOSPI", "price": 50.0, "list": ld.CORE}   # 예전 판 기록
    summ, det = ld.track(pd.concat([picks, pd.DataFrame([old])], ignore_index=True), px, bench)
    s = summ.set_index(["구분", "묶음"])
    assert s.loc[("사기 전 확인 (🟢 매수)", "⚠ CB·BW·주식 수 증가 등 있음"), "진입"] == 1
    assert s.loc[("사기 전 확인 (🟢 매수)", "없음"), "진입"] == 1                              # OLD 는 어느 쪽에도 안 들어간다
    assert s.loc[("목록", "🟢 매수 전체"), "진입"] == 3
