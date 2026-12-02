import datetime as dt
import os
import sys

import numpy as np
import pandas as pd

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import earnmom as em  # noqa: E402
import earnscan  # noqa: E402
import inflection as ei  # noqa: E402


def _px(tail):
    c = np.asarray(list(np.linspace(50, 100, 260)) + list(tail), float)
    idx = pd.bdate_range(end="2026-11-27", periods=len(c))
    return pd.DataFrame({"Open": c * 0.998, "High": c * 1.005, "Low": c * 0.995, "Close": c, "Volume": 1e6}, index=idx)


def test_combine_categories_and_order():
    def e(t, **kw):
        return {"ticker": t, "name": t, "market": "US", "price": 100.0, "grade": "-", "aaii_pass": False, "score": 50,
                "verdict": em.WAIT, "fetch_failed": False, **kw}

    def i(t, **kw):
        return {"ticker": t, "name": t, "market": "US", "price": 100.0, "verdict": ei.WATCH, "score": 40, **kw}
    em_res = pd.DataFrame([
        e("BOTH", grade="S", aaii_pass=True, score=90, verdict=em.NOW_BUY, timing_stop=95.0, zone_lo=97.0, zone_hi=102.0),
        e("BOTHW", grade="대기", aaii_pass=True, score=78),
        e("MOM", grade="B", score=84, verdict=em.NOW_BUY),
        e("INFNOW", score=60, verdict=em.NOW_BUY),
        e("INFW", score=55), e("MOMC", grade="C", score=72, verdict=em.NOW_BUY), e("NONE"), e("IDEA")])
    ei_res = pd.DataFrame([
        i("BOTH", verdict=ei.BUY, score=80, fair_value=130.0, review_line=75.0, cat_summary="신제품"),
        i("BOTHW", verdict=ei.BUY, score=70), i("INFNOW", verdict=ei.BUY, score=65), i("INFW", verdict=ei.BUY, score=62),
        i("IDEA", verdict=ei.IDEA), i("NONE"), i("MOM"), i("MOMC"),
        i("OUT", verdict=ei.BUY, score=66, t_verdict=em.NOW_BUY, t_stop=90.0)])       # 유니버스 밖(이벤트 탐색) 종목
    c = earnscan.combine(em_res, ei_res).set_index("ticker")
    assert c.loc["BOTH", "combo"] == earnscan.BOTH_NOW and c.loc["BOTHW", "combo"] == earnscan.BOTH_WAIT
    assert c.loc["INFNOW", "combo"] == earnscan.INF_NOW and c.loc["OUT", "combo"] == earnscan.INF_NOW
    assert c.loc["OUT", "stop"] == 90.0                                              # 타이밍은 변곡점 쪽 값으로
    assert c.loc["MOM", "combo"] == earnscan.MOM_NOW.format(g="B")
    assert c.loc["INFW", "combo"] == earnscan.INF_WAIT and c.loc["MOMC", "combo"] == earnscan.MOM_WAIT.format(g="C")
    assert c.loc["IDEA", "combo"] == earnscan.IDEA and "NONE" not in c.index
    assert list(c.index[:2]) == ["BOTH", "BOTHW"] and c.loc["BOTH", "stop"] == 95.0
    # 대기 종목의 손절가(앞으로 살 자리 기준, 현재가보다 높을 수 있음)는 종합 표·추적에 쓰지 않는다
    w = earnscan.combine(pd.DataFrame([e("W", aaii_pass=True, score=90, timing_stop=288.9)]),
                         pd.DataFrame([i("W", verdict=ei.BUY, score=70, review_line=75.0)]))
    assert w.loc[0, "combo"] == earnscan.BOTH_WAIT and pd.isna(w.loc[0, "stop"])
    hi = earnscan.combine(pd.DataFrame([e("H", aaii_pass=True, score=90, verdict=em.NOW_BUY, timing_stop=120.0)]),
                          pd.DataFrame([i("H", verdict=ei.BUY, score=70)]))
    assert pd.isna(hi.loc[0, "stop"])                                                # 현재가(100)보다 높은 손절가는 버림
    assert earnscan.combine(pd.DataFrame(), pd.DataFrame()).empty


def test_record_combo_picks(monkeypatch, tmp_path):
    monkeypatch.setenv("APPDATA", str(tmp_path))
    combo = pd.DataFrame([
        {"ticker": "A", "name": "A", "market": "US", "price": 100.0, "combo": earnscan.BOTH_NOW, "ei_score": 80,
         "stop": 95.0, "review_line": 75.0, "fair_value": 130.0},
        {"ticker": "B", "name": "B", "market": "US", "price": 100.0, "combo": earnscan.BOTH_WAIT, "ei_score": 70,
         "stop": None, "review_line": 75.0, "fair_value": 90.0},
        {"ticker": "C", "name": "C", "market": "US", "price": 100.0, "combo": earnscan.INF_WAIT, "ei_score": 60,
         "stop": None, "review_line": 75.0, "fair_value": 120.0}])
    assert earnscan.record_combo_picks(combo, when=dt.datetime(2026, 12, 2)) == 2
    p = ei.load_picks().set_index("ticker")
    assert set(p.index) == {"A", "B"} and (p["list"] == earnscan.COMBO_LIST).all()
    assert p.loc["A", "stop"] == 95.0 and p.loc["B", "stop"] == 75.0                # 차트 손절가가 없으면 재검토선
    assert p.loc["A", "target1"] == 130.0 and pd.isna(p.loc["B", "target1"])        # 적정가치가 현재가 아래면 목표 없음


def test_run_shares_prices_and_downloads_only_extras(monkeypatch):
    """모멘텀이 받은 가격을 변곡점이 재사용하고, 내 촉매로 추가된 종목만 더 받는다."""
    import screener
    uni = [{"ticker": f"T{k}", "code": f"T{k}", "name": f"T{k}", "market": "US"} for k in range(4)]
    base = {u["ticker"]: _px(np.linspace(100, 98, 8)) for u in uni}
    downloads = []

    def dl(tickers, period="2y", **kw):
        downloads.append((tuple(tickers), period))
        return {t: (base[t] if t in base else _px(np.linspace(100, 99, 8))) for t in tickers}
    monkeypatch.setattr(screener, "download_prices", dl)

    def fetch_em(items, progress=None):
        return {u["ticker"]: {"ticker": u["ticker"], "fy1_eps": 5.5, "fy1_eps_30d": 5.0, "fy2_eps": 6.6, "fy2_eps_30d": 6.0,
                              "fy1_up30": 5, "fy1_down30": 0, "fy2_up30": 5, "fy2_down30": 0, "fy1_analysts": 10,
                              "fy2_analysts": 10, "q_growth": 0.3, "surprise_last": 0.12, "surprise_beats": 4,
                              "fcf": 1e9, "de_ratio": 50.0} for u in items}

    def fetch_ei(items, progress=None):
        boost = {"T3": 2.0, "T2": 1.5}                                              # 이익이 큰 종목 = 업종 대비 싸다
        return {u["ticker"]: {"ticker": u["ticker"], "fy0_eps": 1.0, "fy1_eps": 2.0,
                              "fy2_eps": 3.5 * boost.get(u["ticker"], 1.0), "ttm_eps": 1.2,
                              "fy2_eps_90d": 3.0, "fy1_eps_90d": 1.8, "fy1_eps_30d": 1.9, "fy2_eps_30d": 3.3,
                              "fy1_analysts": 10, "fy2_analysts": 10, "industry": "X", "sector": "Y",
                              "fy_end_ts": dt.datetime(2025, 12, 31).timestamp()} for u in items}
    manual = [{"ticker": "EXTRA", "name": "Extra", "market": "US", "event": "launch", "when": "2027-06"}]
    em_res, ei_res, prices, combo = earnscan.run(
        uni, top=3, top_n=2, manual=manual, fetch_em=fetch_em, fetch_ei=fetch_ei, markets={"US"}, log=lambda m: None,
        collect_fn=lambda r, **k: {"cat_points": 25.0, "cat_summary": "[신제품] test", "evidence": [], "negatives": [],
                                   "cat_neg": "-"}, today=dt.date(2026, 11, 30))
    assert downloads[0] == (tuple(u["ticker"] for u in uni), em.PRICE_PERIOD)      # 모멘텀: 기본 종목 5년치
    assert downloads[1] == (("EXTRA",), em.PRICE_PERIOD) and len(downloads) == 2   # 변곡점: 추가 종목만
    assert set(em_res["ticker"]) == {"T0", "T1", "T2", "T3"} and "EXTRA" in set(ei_res["ticker"])
    assert "EXTRA" in prices and not combo.empty
    c = combo.set_index("ticker")
    assert ei_res.set_index("ticker").loc["T3", "verdict"] == ei.BUY
    assert c.loc["T3", "combo"] in (earnscan.BOTH_NOW, earnscan.BOTH_WAIT)         # AAII 충족 + 변곡점 후보
    assert combo["combo"].iloc[0].startswith("⭐")                                  # 둘 다 충족이 맨 위


# ---------------------------------------------------------------- 종목 검색
def _scan_fixture(monkeypatch, n=40):
    """미장 n종목을 스캔한 결과(out)와, 그때 쓴 가짜 조회 함수들."""
    import screener
    uni = [{"ticker": f"T{k:02d}", "code": f"T{k:02d}", "name": f"테스트{k:02d}", "market": "US"} for k in range(n)]
    px = {u["ticker"]: _px(np.linspace(100, 98 + k * 0.2, 8)) for k, u in enumerate(uni)}
    px["NEW"] = _px(np.linspace(100, 120, 8))                 # 최근 가장 강한 종목
    px["WEAK"] = _px(np.linspace(100, 60, 8))                 # 최근 가장 약한 종목
    calls = []

    def dl(tickers, period="2y", **kw):
        calls.append(tuple(tickers))
        return {t: px[t] for t in tickers if t in px}
    monkeypatch.setattr(screener, "download_prices", dl)

    def fetch_em(items, progress=None):
        return {u["ticker"]: {"ticker": u["ticker"], "fy1_eps": 5.5, "fy1_eps_30d": 5.0, "fy2_eps": 6.6, "fy2_eps_30d": 6.0,
                              "fy1_up30": 5, "fy1_down30": 0, "fy2_up30": 5, "fy2_down30": 0, "fy1_analysts": 10,
                              "fy2_analysts": 10, "q_growth": 0.3, "surprise_last": 0.12, "surprise_beats": 4,
                              "fcf": 1e9, "de_ratio": 50.0, "sector": "Tech", "pe_fwd": 20.0,
                              "yname": "New Corp" if u["ticker"] == "NEW" else None} for u in items}

    def fetch_ei(items, progress=None):
        return {u["ticker"]: {"ticker": u["ticker"], "fy0_eps": 1.0, "fy1_eps": 2.0, "fy2_eps": 3.5, "ttm_eps": 1.2,
                              "fy2_eps_90d": 3.0, "fy1_eps_90d": 1.8, "fy1_eps_30d": 1.9, "fy2_eps_30d": 3.3,
                              "fy1_analysts": 10, "fy2_analysts": 10, "industry": "X", "sector": "Tech",
                              "fy_end_ts": dt.datetime(2025, 12, 31).timestamp()} for u in items}
    collect = lambda r, **k: {"cat_points": 25.0, "cat_summary": "[신제품] test", "evidence": [], "negatives": [],  # noqa: E731
                              "cat_neg": "-"}
    kw = dict(fetch_em=fetch_em, fetch_ei=fetch_ei, collect_fn=collect, today=dt.date(2026, 11, 30))
    em_res, ei_res, prices, combo = earnscan.run(uni, top=5, top_n=3, manual=[], markets={"US"}, log=lambda m: None, **kw)
    out = {"em": em_res, "ei": ei_res, "prices": prices, "bench": {}, "combo": combo, "universe": uni, "top": 5}
    return out, kw, calls


def test_index_lists_every_scanned_stock(monkeypatch):
    out, _, _ = _scan_fixture(monkeypatch, n=12)
    idx = earnscan.index(out)
    assert {r["ticker"] for r in idx} == {u["ticker"] for u in out["universe"]} and len(idx) == 12
    in_combo = set(out["combo"]["ticker"])
    for r in idx:
        assert r["scanned"] and r["in_em"] and r["in_ei"] and r["in_combo"] == (r["ticker"] in in_combo)
        assert (r["combo"] == earnscan.NO_COMBO) == (r["ticker"] not in in_combo)
    assert earnscan.index(None) == [] and earnscan.index({"em": pd.DataFrame(), "ei": pd.DataFrame(), "combo": None}) == []


def test_card_explains_both_strategies(monkeypatch):
    out, _, _ = _scan_fixture(monkeypatch, n=12)
    t = out["universe"][0]["ticker"]
    text = "\n".join(s for s, _ in earnscan.card(t, out))
    for part in ("⭐ 종합 판단", "🚀 실적 변곡점", "📊 실적 모멘텀", "⏱ 매수 타이밍", "AAII 5% 상향", "판정 사유", "테스트00"):
        assert part in text, part
    assert earnscan.card("없는종목", out)[0][1] == "warn"


def test_outside_finds_unscanned_and_raw_ticker():
    stocks = [{"ticker": "005930.KS", "code": "005930", "name": "삼성전자", "market": "KOSPI"},
              {"ticker": "006400.KS", "code": "006400", "name": "삼성SDI", "market": "KOSPI"},
              {"ticker": "NVDA", "code": "NVDA", "name": "Nvidia", "market": "US"}]
    got = earnscan.outside("삼성", {"005930.KS"}, stocks=stocks)
    assert [s["name"] for s in got] == ["삼성SDI"] and got[0]["scanned"] is False      # 이미 스캔한 종목은 빼고
    raw = earnscan.outside("tsm", set(), stocks=stocks)
    assert raw[0]["ticker"] == "TSM" and raw[0]["raw"] and raw[0]["market"] == "US"   # 목록에 없는 미장 티커
    more = stocks + [{"ticker": "003550.KS", "code": "003550", "name": "LG", "market": "KOSPI"}]
    lg = earnscan.outside("lg", set(), stocks=more)
    assert [s["ticker"] for s in lg] == ["003550.KS", "LG"] and lg[-1]["raw"]         # 이름으로 찾은 종목이 먼저
    assert all(not s.get("raw") for s in earnscan.outside("nvda", set(), stocks=stocks))   # 목록에 있으면 그대로
    assert earnscan.outside("nvda", {"NVDA"}, stocks=stocks) == []                    # 스캔했으면 후보 없음


def test_lookup_adds_one_stock_using_scanned_peers(monkeypatch):
    out, kw, calls = _scan_fixture(monkeypatch)
    before_em, before_ei = out["em"].copy(), out["ei"].copy()
    calls.clear()
    patch, msg = earnscan.lookup({"ticker": "NEW", "market": "US"}, out, {"top": 5}, {}, log=lambda m: None,
                                 manual=[], **kw)
    assert calls == [("NEW",)]                                             # 가격은 그 종목만 받는다
    assert patch is not None and "NEW" in msg and "New Corp" in msg        # 이름은 Yahoo 이름으로 채움
    assert out["em"].equals(before_em) and out["ei"].equals(before_ei)     # 원래 결과는 그대로 (화면에서 바꿔 끼움)
    em2, ei2 = patch["em"].set_index("ticker"), patch["ei"].set_index("ticker")
    assert len(em2) == len(before_em) + 1 and len(ei2) == len(before_ei) + 1 and "NEW" in patch["prices"]
    assert patch["looked_up"] == ["NEW"]
    # RS = 이미 스캔한 40종목 사이에서의 백분위 — 가장 강한 종목이므로 최상위 (혼자 계산했다면 의미 없는 값)
    assert em2.loc["NEW", "rs"] >= 95
    # 업종 PER 중앙값·적정가치도 스캔한 종목들과 함께 계산
    assert abs(em2.loc["NEW", "pe_sector"] - before_em["pe_sector"].iloc[0]) < 1.0      # 혼자였다면 비교 종목 부족으로 빈 값
    assert not pd.isna(ei2.loc["NEW", "fair_value"])
    assert bool(ei2.loc["NEW", "investigated"])                            # 찾은 종목은 촉매까지 조사
    # 기존 종목의 값은 바뀌지 않는다
    for t in ("T00", "T20", "T39"):
        assert em2.loc[t, "rs"] == before_em.set_index("ticker").loc[t, "rs"]
        assert em2.loc[t, "score"] == before_em.set_index("ticker").loc[t, "score"]
    out.update(patch)
    assert any(r["ticker"] == "NEW" and r["looked_up"] for r in earnscan.index(out))
    assert "검색으로 따로 조회한 종목" in "\n".join(s for s, _ in earnscan.card("NEW", out))
    # 약한 종목은 RS 가 최하위로 나온다
    patch2, _ = earnscan.lookup({"ticker": "WEAK", "market": "US"}, out, {"top": 5}, {}, log=lambda m: None,
                                manual=[], **kw)
    assert patch2["em"].set_index("ticker").loc["WEAK", "rs"] <= 5 and patch2["looked_up"] == ["NEW", "WEAK"]
    # 다시 조회해도 중복되지 않는다
    patch3, _ = earnscan.lookup({"ticker": "NEW", "market": "US"}, {**out, **patch2}, {"top": 5}, {},
                                log=lambda m: None, manual=[], **kw)
    assert (patch3["em"]["ticker"] == "NEW").sum() == 1 and (patch3["ei"]["ticker"] == "NEW").sum() == 1


def test_lookup_unknown_ticker_and_few_peers(monkeypatch):
    out, kw, _ = _scan_fixture(monkeypatch, n=6)
    patch, msg = earnscan.lookup({"ticker": "NOPE", "market": "US"}, out, {"top": 5}, {}, log=lambda m: None,
                                 manual=[], **kw)
    assert patch is None and "가격 데이터를 찾지 못했습니다" in msg
    # 비교할 같은 시장 종목이 너무 적으면(6개) RS 를 매기지 않고 그 이유를 남긴다 (혼자 99 가 되지 않게)
    patch, _ = earnscan.lookup({"ticker": "NEW", "market": "US"}, out, {"top": 5}, {}, log=lambda m: None,
                               manual=[], **kw)
    row = patch["em"].set_index("ticker").loc["NEW"]
    assert pd.isna(row["rs"]) and "RS 비교 불가" in row["rs_note"]
    assert "RS 비교 불가" in "\n".join(s for s, _ in earnscan.card("NEW", {**out, **patch}))


# ---------------------------------------------------------------- 보유 종목 점검
def test_check_holdings_looks_up_out_of_scan_holdings(monkeypatch):
    out, kw, calls = _scan_fixture(monkeypatch)
    items = [{"ticker": "T05", "name": "테스트05", "market": "US", "buy_price": 200.0, "buy_date": "2026-11-02"},
             {"ticker": "NEW", "name": "새종목", "market": "US", "buy_price": 100.0, "buy_date": "2026-11-02"},
             {"ticker": "NOPE", "name": "없는종목", "market": "US", "buy_price": 5.0, "buy_date": "2026-11-02"}]
    logs = []
    looked = []

    def lk(stock, o, ce, ci, log=print):
        looked.append(stock["ticker"])
        return earnscan.lookup(stock, o, {"top": 5}, {}, log=lambda m: None, manual=[], **kw)
    df = earnscan.check_holdings(out, {"top": 5}, {}, log=logs.append, items=items, lookup_fn=lk)
    assert looked == ["NEW", "NOPE"]                                    # 스캔 범위 밖의 보유 종목만 따로 조회
    assert "NEW" in set(out["em"]["ticker"]) and out["looked_up"] == ["NEW"]
    d = df.set_index("ticker")
    import holdings
    assert d.loc["T05", "status"] == holdings.SELL and "손절가" in d.loc["T05", "alerts"]      # 200에 사서 98 → 손절 이탈
    assert d.loc["NOPE", "status"] == holdings.NODATA and d.loc["NEW", "status"] in (holdings.HOLD, holdings.WATCH, holdings.SELL)
    assert any("💼 보유 3종목" in m for m in logs) and any("매도 검토" in m and "테스트05" in m for m in logs)
    s = earnscan.summary(out)
    assert s["보유 종목"].startswith("3종목") and "테스트05" in s["🔴 매도 검토"]
    # 보유 종목이 없으면 아무것도 하지 않는다
    out2, _, _ = _scan_fixture(monkeypatch, n=6)
    assert earnscan.check_holdings(out2, {}, {}, log=logs.append, items=[]).empty and "보유 종목" not in earnscan.summary(out2)

