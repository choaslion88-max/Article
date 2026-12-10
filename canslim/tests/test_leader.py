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
    base = {"ticker": "A", "name": "A", "market": "US", "price": 100.0, "rs": 95, "q_growth": 0.4, "risk_block": ""}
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
