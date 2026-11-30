import datetime as dt
import os
import sys
import time
import types

import numpy as np
import pandas as pd

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import datacache as dc  # noqa: E402

UTC = dt.timezone.utc


# ---------------- 기본 저장·재사용 ----------------
def test_memo_hit_expiry_keep_and_disabled(monkeypatch):
    calls = []

    def fetch():
        calls.append(1)
        return {"v": len(calls)}
    assert dc.memo("t", "a", fetch, 100) == {"v": 1}
    assert dc.memo("t", "a", fetch, 100) == {"v": 1} and len(calls) == 1          # 재사용
    now = time.time()
    monkeypatch.setattr(dc.time, "time", lambda: now + 101)
    assert dc.memo("t", "a", fetch, 100) == {"v": 2}                               # 유효기간 지남 → 새로 받음
    monkeypatch.setattr(dc.time, "time", lambda: now)
    dc.memo("t", "b", lambda: {}, 100, keep=lambda v: bool(v))                     # 빈 응답은 저장 안 함
    assert dc.load("t", "b") is None
    monkeypatch.setattr(dc, "ENABLED", False)
    n = len(calls)
    dc.memo("t", "a", fetch, 100)
    assert len(calls) == n + 1                                                     # 끄면 항상 새로 받음
    monkeypatch.setattr(dc, "ENABLED", True)
    assert "t 1/" in dc.stats_text() or "t " in dc.stats_text()
    dc.clear()
    assert dc.load("t", "a") is None


def test_due_ttl():
    now = dt.datetime(2026, 11, 30, 12).timestamp()
    # 9월 말 분기 실적 → 다음 분기(12월 말) 실적은 1월 4일 전에는 나올 수 없음 → 최대 30일
    assert dc.due_ttl("2026-09-30", now) == dc.SLOW_MAX
    ttl = dc.due_ttl("2026-09-30", dt.datetime(2026, 12, 20).timestamp())
    assert abs(ttl - (dt.datetime(2027, 1, 4) - dt.datetime(2026, 12, 20)).total_seconds()) < 1
    assert dc.due_ttl("2026-06-30", now) == dc.DUE_RECHECK                       # 발표 예정 구간 → 12시간마다 확인
    assert dc.due_ttl("202606", now) == dc.DUE_RECHECK and dc.due_ttl("202609", now) == dc.SLOW_MAX   # 네이버 형식
    assert dc.due_ttl(None, now) == dc.DUE_RECHECK
    assert dc.due_ttl("2025-12-31", now, period_days=365) == dc.SLOW_MAX           # 연간: 2027-01-05 전엔 새 연도 없음


def test_price_ttl_by_session():
    kst = lambda y, m, d, h, mi=0: dt.datetime(y, m, d, h - 9, mi, tzinfo=UTC)  # noqa: E731  KST → UTC
    assert dc.price_ttl("KR", kst(2026, 11, 30, 11)) == dc.PRICE_OPEN_TTL          # 월요일 장중
    assert dc.price_ttl("KR", kst(2026, 11, 30, 15, 40)) == dc.PRICE_OPEN_TTL      # 마감 10분 뒤(일봉 확정 전)
    t = kst(2026, 11, 30, 18)
    assert abs(dc.price_ttl("KR", t) - 15 * 3600) < 1                            # 다음 날 09:00까지
    fri = kst(2026, 12, 4, 20)
    assert abs(dc.price_ttl("KR", fri) - (61 * 3600)) < 1                        # 금요일 저녁 → 월요일 09:00
    # 미장(겨울, ET=UTC-5): 화요일 17:00 ET → 수요일 09:30 ET
    assert abs(dc.price_ttl("US", dt.datetime(2026, 12, 1, 22, tzinfo=UTC)) - 16.5 * 3600) < 1
    assert dc.region_of_ticker("005930.KS") == "KR" and dc.region_of_ticker("AAPL") == "US"
    assert dc.region_of_ticker("^KS11") == "KR" and dc.region_of_ticker("^GSPC") == "US"


# ---------------- 가격 ----------------
def _fake_yf(calls):
    def download(tickers, period=None, **kw):
        calls.append((tuple(tickers), period))
        n = {"2y": 500, "5y": 1250}.get(period, 300)
        idx = pd.bdate_range(end=pd.Timestamp.today().normalize(), periods=n)
        frames = {t: pd.DataFrame({"Open": 1.0, "High": 1.0, "Low": 1.0, "Close": np.linspace(1, 2, n),
                                   "Volume": 1e6}, index=idx) for t in tickers}
        return pd.concat(frames, axis=1)
    return types.SimpleNamespace(download=download)


def test_download_prices_cache(monkeypatch):
    import screener
    calls = []
    monkeypatch.setitem(sys.modules, "yfinance", _fake_yf(calls))
    monkeypatch.setattr(dc, "price_ttl", lambda region, now_utc=None: 3600)
    p1 = screener.download_prices(["AAA", "BBB"], period="2y", log=lambda m: None)
    assert set(p1) == {"AAA", "BBB"} and len(calls) == 1
    logs = []
    p2 = screener.download_prices(["AAA", "BBB"], period="2y", log=logs.append)
    assert len(calls) == 1 and p2["AAA"].equals(p1["AAA"]) and any("저장분 2종목" in m for m in logs)
    screener.download_prices(["AAA"], period="5y", log=lambda m: None)              # 2y 저장분으로 5y 를 대신하지 않음
    assert calls[-1] == (("AAA",), "5y")
    n = len(calls)
    p4 = screener.download_prices(["AAA"], period="2y", log=lambda m: None)         # 5y 저장분 → 2y 로 잘라서 사용
    assert len(calls) == n and len(p4["AAA"]) < 600
    screener.download_prices(["AAA"], period="2y", log=lambda m: None, fresh=True)  # 실시간 감시: 저장분 무시
    assert len(calls) == n + 1
    monkeypatch.setattr(dc, "ENABLED", False)
    screener.download_prices(["BBB"], period="2y", log=lambda m: None)
    assert len(calls) == n + 2


# ---------------- Yahoo 부분별 ----------------
class _T:
    n = 0

    def __init__(self, t, empty=False):
        _T.n += 1
        e = pd.DataFrame()
        tr = e if empty else pd.DataFrame({"current": [5.0, 6.0]}, index=["0y", "+1y"])
        self.eps_trend, self.eps_revisions, self.earnings_estimate, self.revenue_estimate = tr, e, e, e
        self.info = {"sector": "Tech", "shortName": t, "mostRecentQuarter": dt.datetime(2026, 9, 30).timestamp()}
        self.earnings_history = pd.DataFrame({"epsActual": [1.0]}, index=pd.to_datetime(["2026-09-30"]))
        self.quarterly_income_stmt = pd.DataFrame({pd.Timestamp("2026-09-30"): [1.0]}, index=["Diluted EPS"])
        self.income_stmt = pd.DataFrame({pd.Timestamp("2025-12-31"): [4.0]}, index=["Diluted EPS"])


def test_ydata_parts_cached(monkeypatch):
    import ydata
    _T.n = 0
    monkeypatch.setitem(sys.modules, "yfinance", types.SimpleNamespace(Ticker=lambda t: _T(t)))
    for _ in range(2):
        lz = ydata.Lazy("AAA")
        assert not ydata.trend("AAA", lz)["tr"].empty and ydata.info("AAA", lz)["sector"] == "Tech"
        assert len(ydata.history("AAA", lz)) == 1 and not ydata.q_income("AAA", lz).empty
        assert not ydata.a_income("AAA", lz).empty
    assert _T.n == 1                                                   # 두 번째는 Yahoo 에 연결하지 않음
    # 전망치가 비면 저장하지 않음 → 다음에 다시 물어봄
    monkeypatch.setitem(sys.modules, "yfinance", types.SimpleNamespace(Ticker=lambda t: _T(t, empty=True)))
    ydata.trend("EMP")
    ydata.trend("EMP")
    assert _T.n == 3
    v = ydata.trend("EMP")
    ydata.remember_empty_trend("EMP", v)                               # 애널리스트 없는 종목으로 확인되면 저장
    ydata.trend("EMP")
    assert _T.n == 4


def test_earnmom_rate_limit_not_cached(monkeypatch):
    import earnmom as em

    class Empty:
        def __init__(self, t):
            e = pd.DataFrame()
            self.eps_trend = self.eps_revisions = self.earnings_estimate = self.revenue_estimate = e
            self.earnings_history = e
            self.info = {}
    monkeypatch.setitem(sys.modules, "yfinance", types.SimpleNamespace(Ticker=Empty))
    monkeypatch.setattr(em.time, "sleep", lambda s: None)
    assert "요청 제한" in em.fetch_one("DELL", "US")["error"]
    assert dc.load("yahoo_trend", "DELL") is None and dc.load("yahoo_info", "DELL") is None


# ---------------- 네이버 ----------------
def test_krfin_cache_by_path(monkeypatch):
    import krfin
    calls = []

    def raw(code, path, timeout=8):
        calls.append(path)
        if path.startswith("finance/"):
            return {"financeInfo": {"trTitleList": [{"key": "202609", "isConsensus": "N"}], "rowList": []}}
        return {"totalInfos": []}
    monkeypatch.setattr(krfin, "_get_raw", raw)
    for _ in range(2):
        krfin._get("005930", "finance/quarter")
        krfin._get("005930", "finance/annual")
        krfin._get("005930", "integration")
    assert calls.count("finance/quarter") == 1 and calls.count("finance/annual") == 1
    assert calls.count("integration") == 1
    assert krfin._ttl("finance/annual", raw("x", "finance/annual")) <= krfin.ANNUAL_MAX
    calls.clear()
    krfin.fundamentals_kr("000660", flows=False)
    assert "integration" not in calls                                  # 수급을 안 쓰는 전략은 요청도 안 함


# ---------------- 종목 목록 ----------------
def test_universe_cached_but_not_fallback(monkeypatch):
    import universe
    monkeypatch.setitem(sys.modules, "FinanceDataReader", types.SimpleNamespace(
        StockListing=lambda m: (_ for _ in ()).throw(RuntimeError("down"))))
    monkeypatch.setattr(universe, "_load_kr_naver", lambda n: (_ for _ in ()).throw(RuntimeError("down")))
    fb = universe.load_kr(5, log=lambda m: None)                       # 내장 목록
    assert fb and dc.load("universe", "kr_5") is None
    rows = [{"ticker": "005930.KS", "code": "005930", "name": "삼성전자", "market": "KOSPI"}]
    monkeypatch.setattr(universe, "_load_kr_naver", lambda n: rows)
    assert universe.load_kr(5, log=lambda m: None) == rows
    monkeypatch.setattr(universe, "_load_kr_naver", lambda n: (_ for _ in ()).throw(RuntimeError("down")))
    logs = []
    assert universe.load_kr(5, log=logs.append) == rows and any("저장해 둔 목록" in m for m in logs)


# ---------------- 공시·AI ----------------
def test_sec_and_ai_cache(monkeypatch):
    import catalyst as cat
    assert cat._sec_ttl("https://www.sec.gov/Archives/edgar/data/1/2/x.htm") == 180 * dc.DAY
    assert cat._sec_ttl("https://data.sec.gov/submissions/CIK0000000001.json") == 12 * dc.HOUR
    calls = []
    monkeypatch.setattr(cat, "_sec_get_raw", lambda url, ua, timeout=25, as_json=False: calls.append(url) or "<p>doc</p>")
    for _ in range(2):
        cat._sec_get("https://www.sec.gov/Archives/edgar/data/1/2/x.htm", None)
    assert len(calls) == 1
    ai = []
    monkeypatch.setattr(cat, "_ai_call", lambda user, k, m, t: ai.append(user) or ([], [], "요약"))
    row = {"ticker": "TTWO", "name": "Take-Two", "market": "US"}
    docs = [("SEC 8-K", "GTA VI launch in fall")]
    today = dt.date(2026, 11, 30)
    assert cat.ai_analyze(row, docs, [], today=today)[2] == "요약"
    cat.ai_analyze(row, docs, [], today=today)
    assert len(ai) == 1                                                # 같은 날·같은 자료 → 재사용
    cat.ai_analyze(row, docs + [("뉴스", "delay")], [], today=today)
    cat.ai_analyze(row, docs, [], today=today, model="claude-haiku-5-5")
    assert len(ai) == 3                                                # 자료나 모델이 다르면 새로 분석
