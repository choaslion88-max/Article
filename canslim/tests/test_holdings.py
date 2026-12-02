import datetime as dt
import os
import sys

import numpy as np
import pandas as pd
import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import holdings as hd  # noqa: E402

TODAY = dt.date(2026, 12, 2)


def _px(last=100.0, n=260, start=80.0):
    c = np.linspace(start, last, n)
    idx = pd.bdate_range(end="2026-12-01", periods=n)
    return pd.DataFrame({"Open": c, "High": c, "Low": c, "Close": c, "Volume": 1e6}, index=idx)


H = {"ticker": "AAA", "name": "에이", "market": "US", "buy_price": 100.0, "buy_date": "2026-11-02"}


def test_storage_and_validation(tmp_path, monkeypatch):
    monkeypatch.setenv("APPDATA", str(tmp_path))
    assert hd.load() == []
    items = hd.upsert([], {"ticker": "aaa", "buy_price": "1,234.5", "buy_date": "2026/11/02", "qty": "10", "stop": "1100"})
    assert items[0]["ticker"] == "AAA" and items[0]["buy_price"] == 1234.5 and items[0]["buy_date"] == "2026-11-02"
    assert items[0]["market"] == "US" and items[0]["stop"] == 1100.0 and items[0]["qty"] == 10.0
    items = hd.upsert(items, {"ticker": "005930.KS", "name": "삼성전자", "buy_price": 70000})
    assert items[1]["market"] == "KOSPI" and items[1]["code"] == "005930" and items[1]["stop"] is None
    items = hd.upsert(items, {"ticker": "AAA", "buy_price": 50})                       # 같은 종목은 바꿔 넣는다
    assert len(items) == 2 and [h for h in items if h["ticker"] == "AAA"][0]["buy_price"] == 50.0
    hd.save(items)
    assert hd.load() == items and [s["ticker"] for s in hd.stocks(items)] == ["005930.KS", "AAA"]
    assert [h["ticker"] for h in hd.remove(items, "AAA")] == ["005930.KS"]
    for bad in ({"ticker": "", "buy_price": 1}, {"ticker": "A", "buy_price": "x"}, {"ticker": "A", "buy_price": 0},
                {"ticker": "A", "buy_price": 10, "stop": 12}, {"ticker": "A", "buy_price": 10, "buy_date": "어제"}):
        with pytest.raises(ValueError):
            hd.clean(bad)


def test_sell_and_watch_signals():
    a = {"ticker": "AAA", "price": 110.0, "grade": "A", "fy1_rev30": 0.02, "risk_block": ""}
    b = {"ticker": "AAA", "price": 110.0, "verdict": "🚀 변곡점 후보", "fair_value": 150.0, "cat_neg": "-"}
    ok = hd.check(H, a, b, _px(110.0), TODAY)
    assert ok["status"] == hd.HOLD and ok["alerts"] == "이상 없음" and abs(ok["pnl"] - 0.10) < 1e-9 and ok["days"] == 30
    assert ok["stop_used"] == 90.0 and ok["stop_note"] == "(기본 −10%)"
    # 🔴 손절가 이탈 (기본 −10%, 직접 적은 손절가)
    r = hd.check(H, {**a, "price": 89.0}, None, _px(89.0, start=95.0), TODAY)
    assert r["status"] == hd.SELL and "손절가 90.00(기본 −10%) 이탈" in r["alerts"]
    r = hd.check({**H, "stop": 105.0, "buy_price": 120.0}, {**a, "price": 104.0}, None, _px(104.0), TODAY)
    assert r["status"] == hd.SELL and "손절가 105.00 이탈" in r["alerts"]
    # 🔴 전망치 하향 (변곡점 쪽 기준 → 없으면 모멘텀 30일 변화)
    r = hd.check(H, a, {**b, "ntm_chg30": -0.08}, _px(110.0), TODAY)
    assert r["status"] == hd.SELL and "전망치 하향" in r["alerts"]
    r = hd.check(H, {**a, "fy1_rev30": -0.05}, None, _px(110.0), TODAY)
    assert r["status"] == hd.SELL and "올해 EPS 전망 30일 -5.0%" in r["alerts"]
    # 🟡 촉매 부정 신호(키워드 — 원문 확인), 200일선 아래 (숫자로 확인되는 손절·전망 하향만 🔴)
    r = hd.check(H, a, {**b, "cat_neg": "출시 연기"}, _px(110.0), TODAY)
    assert r["status"] == hd.WATCH and "촉매 부정 신호(원문 확인) — 출시 연기" in r["alerts"]
    r = hd.check({**H, "buy_price": 60.0}, {**a, "price": 60.0}, None, _px(60.0, start=100.0), TODAY)
    assert r["status"] == hd.WATCH and "200일선" in r["alerts"]
    # 🟡 적정가치 도달 · 실적 발표 임박 · 위험 점검(실적 발표 문구는 중복 제외)
    r = hd.check(H, a, {**b, "fair_value": 105.0}, _px(110.0), TODAY)
    assert r["status"] == hd.WATCH and "적정가치 105.00 도달" in r["alerts"]
    r = hd.check(H, {**a, "days_to_earn": 3, "rk_earn_est": True,
                     "risk_block": "실적 발표 D-3(추정) — 발표 뒤 매수 검토; 주식 수 +18%(1년) — 희석"}, b, _px(110.0), TODAY)
    assert r["status"] == hd.WATCH and "실적 발표 D-3(추정)" in r["alerts"] and "위험 점검: 주식 수 +18%" in r["alerts"]
    assert r["alerts"].count("실적 발표") == 1
    # 스캔 결과에 없으면
    assert hd.check(H, None, None, None, TODAY)["status"] == hd.NODATA


def test_evaluate_orders_by_severity_and_summarizes():
    items = [{**H, "ticker": t, "name": t} for t in ("OK", "RED", "YEL", "NEW")]
    em_res = pd.DataFrame([{"ticker": "OK", "price": 110.0, "fy1_rev30": 0.0}, {"ticker": "RED", "price": 80.0},
                           {"ticker": "YEL", "price": 110.0, "days_to_earn": 2}])
    out = {"em": em_res, "ei": pd.DataFrame(), "prices": {t: _px(p) for t, p in (("OK", 110.0), ("RED", 80.0), ("YEL", 110.0))}}
    df = hd.evaluate(items, out, TODAY)
    assert list(df["ticker"]) == ["RED", "YEL", "OK", "NEW"]
    assert list(df["status"]) == [hd.SELL, hd.WATCH, hd.HOLD, hd.NODATA]
    assert hd.summary(df) == "💼 보유 4종목 — 🔴 매도 검토 1 · 🟡 주의 1 · 🟢 유지 1"
    assert hd.evaluate([], out, TODAY).empty and hd.summary(pd.DataFrame()) == ""
    assert list(hd.evaluate(items, None, TODAY)["status"]) == [hd.NODATA] * 4
