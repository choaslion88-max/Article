import os
import sys
import types

import pandas as pd

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import datacache as dc  # noqa: E402
import ydata  # noqa: E402


def rf(v):
    return {"raw": v, "fmt": str(v)}


def qs_result(eps=(5.5, 6.6), eps30=(5.0, 6.0), analysts=10, with_trend=True):
    """Yahoo quoteSummary result[0] 모양 (formatted=false: 전망치·이력은 raw/fmt, 나머지는 값 그대로)."""
    def item(period, end, cur, ago):
        return {"period": period, "endDate": end,
                "epsTrend": {"current": rf(cur), "7daysAgo": rf(cur), "30daysAgo": rf(ago), "60daysAgo": rf(ago),
                             "90daysAgo": rf(ago), "epsTrendCurrency": "USD"},
                "epsRevisions": {"upLast30days": rf(6), "downLast30days": rf(0), "epsRevisionsCurrency": "USD"},
                "earningsEstimate": {"avg": rf(cur), "numberOfAnalysts": rf(analysts), "growth": rf(0.2),
                                     "yearAgoEps": rf(4.4), "earningsCurrency": "USD"},
                "revenueEstimate": {"avg": rf(1e9), "yearAgoRevenue": rf(8e8), "revenueCurrency": "USD"}}
    r = {"financialData": {"targetMeanPrice": 130.0, "numberOfAnalystOpinions": analysts, "freeCashflow": 1e9,
                           "financialCurrency": "USD", "debtToEquity": 50.0, "totalCash": 5e9, "totalDebt": 1e9},
         "defaultKeyStatistics": {"lastFiscalYearEnd": 1767139200, "mostRecentQuarter": 1790726400, "trailingEps": 4.4,
                                  "forwardPE": 18.0},
         "summaryDetail": {"currency": "USD", "marketCap": 1e11, "forwardPE": 19.0},
         "assetProfile": {"sector": "Technology", "industry": "Software", "companyOfficers": [{"name": "x"}]},
         "quoteType": {"shortName": "Acme", "longName": "Acme Inc."},
         "earningsHistory": {"history": [
             {"quarter": {"raw": 1759190400, "fmt": "2025-09-30"}, "epsActual": rf(1.1), "epsEstimate": rf(1.0),
              "surprisePercent": rf(0.10)},
             {"quarter": {"raw": 1767139200, "fmt": "2025-12-31"}, "epsActual": rf(1.3), "epsEstimate": rf(1.2),
              "surprisePercent": rf(0.083)}]}}
    if with_trend:
        r["earningsTrend"] = {"trend": [item("0q", "2026-12-31", 1.4, 1.3), item("+1q", "2027-03-31", 1.5, 1.4),
                                        item("0y", "2026-12-31", eps[0], eps30[0]),
                                        item("+1y", "2027-12-31", eps[1], eps30[1])]}
    return r


class HTTPError(Exception):
    def __init__(self, status):
        super().__init__(f"HTTP Error {status}")
        self.response = types.SimpleNamespace(status_code=status, text="")


def fake_yf(monkeypatch, responder):
    """yfinance 흉내: tk._analysis._data.get_raw_json(url, params) → responder(ticker, n번째 호출)"""
    calls = []

    class Data:
        def get_raw_json(self, url, params=None, timeout=30):
            calls.append((params["symbol"], params["modules"]))
            out = responder(params["symbol"], len(calls))
            if isinstance(out, Exception):
                raise out
            return {"quoteSummary": {"result": [out] if out is not None else None, "error": None}}

    class Ticker:
        def __init__(self, t):
            self.ticker = t
            self._analysis = types.SimpleNamespace(_data=Data())
            e = pd.DataFrame()
            self.quarterly_income_stmt = self.income_stmt = e
    monkeypatch.setitem(sys.modules, "yfinance", types.SimpleNamespace(Ticker=Ticker))
    monkeypatch.setattr(ydata.time, "sleep", lambda s: None)
    return calls


def test_bundle_one_request_for_everything(monkeypatch):
    calls = fake_yf(monkeypatch, lambda t, n: qs_result())
    lz, tv, info, hist = ydata.estimates("ACME")
    assert len(calls) == 1 and "earningsTrend" in calls[0][1] and "financialData" in calls[0][1]
    assert tv["tr"].loc["0y", "current"] == 5.5 and tv["tr"].loc["+1y", "30daysAgo"] == 6.0
    assert tv["tr"]["currency"].iloc[0] == "USD" and tv["rv"].loc["0y", "downLast30days"] == 0
    assert tv["ee"].loc["0y", "numberOfAnalysts"] == 10 and tv["re"].loc["0y", "yearAgoRevenue"] == 8e8
    assert tv["ends"] == {"0q": "2026-12-31", "+1q": "2027-03-31", "0y": "2026-12-31", "+1y": "2027-12-31"}
    assert info["sector"] == "Technology" and info["shortName"] == "Acme" and info["targetMeanPrice"] == 130.0
    assert info["forwardPE"] == 18.0 and "companyOfficers" not in info            # 목록·중첩 값은 버림
    assert list(hist["surprisePercent"]) == [0.10, 0.083] and str(hist.index[-1])[:10] == "2025-12-31"
    ydata.estimates("ACME")
    assert ydata.info("ACME")["sector"] == "Technology"
    assert len(calls) == 1                                                        # 저장분 재사용 (기업 정보 포함)


def test_bundle_feeds_both_screeners_once_per_scan(monkeypatch):
    import earnmom as em
    import inflection as ei
    calls = fake_yf(monkeypatch, lambda t, n: qs_result())
    monkeypatch.setattr(dc, "ENABLED", False)                                     # 저장 재사용을 꺼도
    with dc.session():                                                            # 같은 스캔 안에서는 한 번만 받는다
        a = em.fetch_one("ACME", "US")
        b = ei.fetch_one("ACME", "US")
    assert len(calls) == 1
    assert a["fy1_eps"] == 5.5 and a["fy1_eps_30d"] == 5.0 and a["fy1_down30"] == 0 and a["fy1_analysts"] == 10
    assert a["fy1_end"] == "2026-12-31" and a["surprise_last"] == 0.083 and a["sector"] == "Technology"
    assert a["eps_ccy"] == "USD" and a["price_ccy"] == "USD" and a["last_fye"] == "2025-12-31"
    assert b["fy1_eps"] == 5.5 and b["fy2_eps"] == 6.6 and b["fy0_eps"] == 4.4 and b["rev1"] == 1e9
    assert abs(b["ttm_eps"] - 2.4) < 1e-9 or b["ttm_eps"] == 4.4                  # 이력 4분기 미만이면 trailingEps


def test_missing_symbol_and_no_estimates_are_not_rate_limits(monkeypatch):
    calls = fake_yf(monkeypatch, lambda t, n: HTTPError(404) if t == "GONE" else qs_result(with_trend=False, analysts=1))
    _, tv, info, hist = ydata.estimates("GONE")                                   # 404 = 없는 종목
    assert ydata._trend_empty(tv) and info == {} and hist is None
    _, tv2, info2, _ = ydata.estimates("FI")                                      # 전망치 모듈이 없는 종목 (티커 변경·ETF)
    assert ydata._trend_empty(tv2) and info2["shortName"] == "Acme"
    assert ydata._state["strikes"] == 0 and len(calls) == 2                       # 전체 휴식 없음, 재시도 없음
    ydata.estimates("GONE")
    assert len(calls) == 2                                                        # '없음'도 6시간 저장


def test_auth_hiccup_retry_and_rate_limit(monkeypatch):
    calls = fake_yf(monkeypatch, lambda t, n: HTTPError(401) if n == 1 else qs_result())
    _, tv, _, _ = ydata.estimates("ACME")                                         # 첫 요청 401(인증값 없음) → 바로 한 번 더
    assert len(calls) == 2 and not ydata._trend_empty(tv) and ydata._state["strikes"] == 0
    ydata.reset_limiter()
    calls = fake_yf(monkeypatch, lambda t, n: HTTPError(429))
    try:
        ydata.estimates("BUSY", retries=2)
        raise AssertionError("should fail")
    except RuntimeError as e:
        assert "요청 제한" in str(e)
    assert ydata._state["strikes"] >= 1 and dc.load("yahoo_bundle", f"BUSY@{ydata.BUNDLE_VER}") is None   # 실패는 저장하지 않음


def test_missing_trend_with_coverage_is_refetched_once(monkeypatch):
    calls = fake_yf(monkeypatch, lambda t, n: qs_result(with_trend=(n >= 2)))    # 첫 응답에 전망치 모듈만 빠짐
    _, tv, _, _ = ydata.estimates("ACME")
    assert len(calls) == 2 and not ydata._trend_empty(tv)


def test_falls_back_to_legacy_when_unsupported(monkeypatch):
    class Old:                                                                    # 묶음 요청을 쓸 수 없는 yfinance
        def __init__(self, t):
            self.eps_trend = pd.DataFrame({"current": [5.0, 6.0]}, index=["0y", "+1y"])
            self.eps_revisions = self.earnings_estimate = self.revenue_estimate = pd.DataFrame()
            self.info = {"sector": "Tech", "shortName": t, "a": 1}
            self.earnings_history = pd.DataFrame()
    monkeypatch.setitem(sys.modules, "yfinance", types.SimpleNamespace(Ticker=Old))
    _, tv, info, _ = ydata.estimates("OLD")
    assert tv["tr"].loc["0y", "current"] == 5.0 and info["sector"] == "Tech"


# ---------------- 손익계산서: 분기·연간을 요청 한 번으로 ----------------
def ts_result():
    def item(name, pairs):
        return {"meta": {"symbol": ["ACME"]}, "timestamp": [1],
                name: [{"asOfDate": d, "reportedValue": {"raw": v, "fmt": str(v)}} for d, v in pairs] + [None]}
    return [item("quarterlyDilutedEPS", [("2025-12-31", 1.0), ("2026-03-31", 1.1), ("2026-06-30", 1.2)]),
            item("quarterlyNetIncome", [("2026-06-30", 100.0), ("2026-09-30", 120.0)]),
            item("annualDilutedEPS", [("2024-12-31", 3.0), ("2025-12-31", 4.0)]),
            {"meta": {}, "timestamp": []}]                                         # 값이 없는 항목


def test_statements_single_request(monkeypatch):
    calls = []

    class Data:
        def get_raw_json(self, url, params=None, timeout=30):
            calls.append(url)
            return {"timeseries": {"result": ts_result(), "error": None}}

    class Ticker:
        def __init__(self, t):
            self._analysis = types.SimpleNamespace(_data=Data())
    monkeypatch.setitem(sys.modules, "yfinance", types.SimpleNamespace(Ticker=Ticker))
    q, a = ydata.q_income("ACME"), ydata.a_income("ACME")
    assert len(calls) == 1 and "quarterlyDilutedEPS" in calls[0] and "annualDilutedEPS" in calls[0]
    assert list(q.loc["Diluted EPS"].dropna().sort_index().round(2)) == [1.0, 1.1, 1.2]
    assert q.loc["Net Income"].dropna().sort_index().iloc[-1] == 120.0 and str(q.columns.max())[:10] == "2026-09-30"
    assert list(a.loc["Diluted EPS"].sort_index()) == [3.0, 4.0] and "Basic EPS" not in a.index
    import screener
    assert list(screener._stmt_row(q, screener.EPS_KEYS).round(2)) == [1.0, 1.1, 1.2]   # 기존 계산 코드와 그대로 맞물림
    assert screener._stmt_row(a, screener.NI_KEYS) is None


def test_statements_empty_is_remembered_for_a_day(monkeypatch):
    calls = []

    class Data:
        def get_raw_json(self, url, params=None, timeout=30):
            calls.append(url)
            return {"timeseries": {"result": [], "error": None}}

    class Ticker:
        def __init__(self, t):
            self._analysis = types.SimpleNamespace(_data=Data())
    monkeypatch.setitem(sys.modules, "yfinance", types.SimpleNamespace(Ticker=Ticker))
    assert ydata.q_income("FI").empty and ydata.a_income("FI").empty and ydata.q_income("FI").empty
    assert len(calls) == 1                                             # 없는 종목을 매번 다시 묻지 않음


def test_cache_key_carries_version(monkeypatch):
    """모듈·항목을 늘려 버전을 올리면 예전 저장분을 쓰지 않고 다시 받는다 (실데이터에서 예전 저장분이 재사용되던 문제)."""
    calls = []
    monkeypatch.setattr(ydata, "_fetch_bundle", lambda lz: calls.append(lz.ticker) or {"ver": ydata.BUNDLE_VER, "tv": {}, "info": {}, "hist": None})
    ydata.bundle("AAA")
    ydata.bundle("AAA")
    assert calls == ["AAA"]                                    # 같은 버전이면 저장분 재사용
    monkeypatch.setattr(ydata, "BUNDLE_VER", ydata.BUNDLE_VER + 1)
    ydata.bundle("AAA")
    assert calls == ["AAA", "AAA"]                             # 버전이 오르면 다시 받음
    n = []
    monkeypatch.setattr(ydata, "_stmt_request", lambda lz: n.append(1) or {"q": pd.DataFrame({"a": [1]}), "a": pd.DataFrame(), "ver": 0})
    ydata.statements("AAA")
    monkeypatch.setattr(ydata, "STMT_VER", ydata.STMT_VER + 1)
    ydata.statements("AAA")
    assert len(n) == 2

