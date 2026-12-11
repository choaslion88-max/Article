import os
import sys

import numpy as np
import pandas as pd

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import health  # noqa: E402

TODAY = pd.Timestamp("2026-12-02")


def _px(end="2026-12-01", n=300):
    idx = pd.bdate_range(end=end, periods=n)
    return pd.DataFrame({"Close": np.linspace(1, 2, n)}, index=idx)


def _kr(n=60, samsung_at=0):
    names = [(f"{i:05d}0", f"종목{i}") for i in range(1, n)]
    if samsung_at is not None:
        names.insert(samsung_at, ("005930", "삼성전자"))
    return [{"ticker": f"{c}.KS", "code": c, "name": nm, "market": "KOSPI"} for c, nm in names]


def _us(n=450):
    return [{"ticker": f"U{i}", "code": f"U{i}", "name": f"U{i}", "market": "US"} for i in range(n)]


def _bench():
    return {"KOSPI": _px(), "KOSDAQ": _px(), "US": _px()}


def test_clean_scan_has_no_warnings():
    uni = _kr() + _us()
    prices = {u["ticker"]: _px() for u in uni}
    res = pd.DataFrame([{"ticker": u["ticker"], "market": u["market"], "fy1_eps": 1.0, "fy2_eps": 1.1, "error": None}
                        for u in uni])
    assert health.check("t", uni, prices, res, _bench(), today=TODAY) == []


def test_universe_warnings():
    w = health.check("t", _kr(samsung_at=None), {}, today=TODAY, save=False)            # 가나다순 목록(삼성전자 없음)
    assert any("삼성전자가 없음" in x for x in w)
    w = health.check("t", _kr(samsung_at=30), {}, today=TODAY, save=False)
    assert any("31위" in x for x in w)
    w = health.check("t", _us(126), {}, today=TODAY, save=False)                          # 내장 목록(126종목)
    assert any("126종목뿐" in x for x in w)


def test_price_warnings():
    uni = _kr()
    prices = {u["ticker"]: _px() for u in uni[:45]}                                        # 25% 누락
    w = health.check("t", uni, prices, None, {"KOSPI": _px(), "KOSDAQ": None}, today=TODAY, save=False)
    assert any("가격을 받지 못한 종목 15/60" in x for x in w) and any("KOSDAQ" in x for x in w)
    stale = {u["ticker"]: _px(end="2026-11-20") for u in uni}
    w = health.check("t", uni, stale, today=TODAY, save=False)
    assert any("2026-11-20에서 멈춤" in x for x in w)


def test_estimate_warnings_and_jump():
    uni = _kr()
    prices = {u["ticker"]: _px() for u in uni}

    def res(no_est, failed):
        rows = []
        for i, u in enumerate(uni):
            err = "Yahoo 요청 제한" if i < failed else None
            eps = None if failed <= i < failed + no_est else 1.0
            rows.append({"ticker": u["ticker"], "market": "KOSPI", "fy1_eps": eps, "fy2_eps": eps, "error": err})
        return pd.DataFrame(rows)
    w = health.check("j", uni, prices, res(0, 12), _bench(), today=TODAY)
    assert any("조회 실패 12/60" in x for x in w)
    for _ in range(3):                                                                    # 평소: 전망치 없음 10%
        assert health.check("j2", uni, prices, res(6, 0), _bench(), today=TODAY) == []
    w = health.check("j2", uni, prices, res(18, 0), _bench(), today=TODAY)                # 30% (기준 35% 미만)이지만 급증
    assert any("10% → 이번 30%로 급증" in x for x in w)
    w = health.check("j3", uni, prices, res(30, 0), _bench(), today=TODAY)                # 50% → 기준 초과
    assert any("'전망치 없음' 30/60" in x for x in w)
    assert health.load_history("j2")[-1]["KR_no_est"] == 0.3


def test_derived_eps_share_is_reported():
    uni = _us()
    px = {u["ticker"]: _px() for u in uni}
    res = pd.DataFrame({"ticker": [u["ticker"] for u in uni], "market": "US", "fy1_eps": 1.0, "fy2_eps": 1.1})
    res["q_eps_src"] = ["계산" if i < 150 else "보고" for i in range(len(res))]          # 3분의 1 이 계산값
    w = health.check("leaders", uni, px, res, _bench(), today=TODAY, save=False)
    assert len(w) == 1 and "150/450" in w[0] and "순이익 ÷ 주식 수" in w[0]
    res["q_eps_src"] = ["계산" if i < 40 else "보고" for i in range(len(res))]           # 9% 는 알리지 않는다
    assert health.check("leaders", uni, px, res, _bench(), today=TODAY, save=False) == []
