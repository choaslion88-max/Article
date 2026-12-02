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
