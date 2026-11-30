"""Yahoo 종목 데이터 — 부분별로 저장해 두고 재사용한다 (datacache).

yfinance 는 속성마다 따로 요청한다:
  전망치 묶음(eps_trend·eps_revisions·earnings_estimate·revenue_estimate) = 요청 1번 → 6시간 재사용
  기업 정보(info)                                                  = 요청 1번 → 최대 3일, 새 분기 실적이 나올 때가 되면 12시간
  실적 발표 이력(earnings_history)                                   = 요청 1번 → 새 분기 실적이 나올 때까지
  분기·연간 손익계산서                                                = 요청 각 1번 → 새 분기·연도 실적이 나올 때까지
yf.Ticker 는 실제로 받아야 할 때만 만든다. 비어 있는 응답(요청 제한 등)은 저장하지 않는다.
"""
from __future__ import annotations

import datetime as dt

import pandas as pd

import datacache as dc

INFO_MAX = 3 * dc.DAY          # 목표주가·시가총액 등은 매일 조금씩 바뀌므로 최대 3일


class Lazy:
    """처음 필요할 때 yf.Ticker 를 만든다 (저장분만 쓰면 Yahoo 에 연결하지 않음)."""

    def __init__(self, ticker: str):
        self.ticker = ticker
        self._tk = None

    @property
    def tk(self):
        if self._tk is None:
            import yfinance as yf
            self._tk = yf.Ticker(self.ticker)
        return self._tk


def _empty(df):
    return df is None or not isinstance(df, pd.DataFrame) or df.empty


def trend_end_dates(tk):
    """Yahoo earningsTrend 원자료의 기간별 회계연도(분기) 종료일 {'0y': '2026-12-31', ...}.
    yfinance 가 표로 바꾸면서 버리는 값이라 내부 캐시에서 읽는다 (추가 요청 없음). 못 구하면 {}."""
    try:
        an = getattr(tk, "_analysis", None)
        et = getattr(an, "_earnings_trend", None)
        if isinstance(et, dict):                       # yfinance 1.x: {methodology: module}
            mod = et.get(None) if None in et else next(iter(et.values()), {})
            trend = (mod or {}).get("trend", []) if isinstance(mod, dict) else []
        elif isinstance(et, list):                     # yfinance 0.2.x: trend 목록
            trend = et
        else:
            trend = []
        return {it.get("period"): str(it.get("endDate"))[:10] for it in trend
                if isinstance(it, dict) and it.get("endDate")}
    except Exception:  # noqa: BLE001
        return {}


def _fetch_trend(lz: Lazy):
    tk = lz.tk
    tr, rv, ee = tk.eps_trend, tk.eps_revisions, tk.earnings_estimate
    try:
        re_ = tk.revenue_estimate
    except Exception:  # noqa: BLE001
        re_ = None
    return {"tr": tr, "rv": rv, "ee": ee, "re": re_, "ends": trend_end_dates(tk)}


def trend(ticker: str, lz: Lazy | None = None):
    """전망치 묶음 {tr, rv, ee, re, ends}. 비어 있으면 저장하지 않는다 (remember_empty_trend 참고)."""
    lz = lz or Lazy(ticker)
    return dc.memo("yahoo_trend", ticker, lambda: _fetch_trend(lz), dc.ESTIMATE_TTL,
                   keep=lambda v: not _empty(v["tr"]) and "current" in v["tr"].columns)


def remember_empty_trend(ticker: str, value: dict):
    """기업 정보는 정상인데 전망치만 없는 종목(애널리스트 없음)은 '없음'도 6시간 저장 — 매번 다시 묻지 않게."""
    import time
    dc.save("yahoo_trend", ticker, value, time.time() + dc.ESTIMATE_TTL)


def _ts_date(x):
    try:
        v = float(x)
        return dt.datetime.fromtimestamp(v, dt.timezone.utc).date() if v > 0 else None
    except (TypeError, ValueError, OverflowError, OSError):
        return None


def info(ticker: str, lz: Lazy | None = None):
    lz = lz or Lazy(ticker)

    def ttl(v):
        return min(INFO_MAX, dc.due_ttl(_ts_date(v.get("mostRecentQuarter"))))
    return dc.memo("yahoo_info", ticker, lambda: lz.tk.info or {}, ttl, keep=lambda v: isinstance(v, dict) and len(v) > 2)


def _last_index_date(df):
    try:
        return pd.to_datetime(df.index).max().date()
    except Exception:  # noqa: BLE001
        return None


def _last_col_date(df):
    try:
        return pd.to_datetime(df.columns).max().date()
    except Exception:  # noqa: BLE001
        return None


def history(ticker: str, lz: Lazy | None = None):
    """실적 발표 이력(서프라이즈). 실패하면 None."""
    lz = lz or Lazy(ticker)

    def f():
        try:
            return lz.tk.earnings_history
        except Exception:  # noqa: BLE001
            return None
    return dc.memo("yahoo_hist", ticker, f, lambda v: dc.due_ttl(_last_index_date(v)), keep=lambda v: not _empty(v))


def q_income(ticker: str, lz: Lazy | None = None):
    lz = lz or Lazy(ticker)
    return dc.memo("yahoo_qstmt", ticker, lambda: lz.tk.quarterly_income_stmt,
                   lambda v: dc.due_ttl(_last_col_date(v)), keep=lambda v: not _empty(v))


def a_income(ticker: str, lz: Lazy | None = None):
    lz = lz or Lazy(ticker)
    return dc.memo("yahoo_astmt", ticker, lambda: lz.tk.income_stmt,
                   lambda v: dc.due_ttl(_last_col_date(v), period_days=365), keep=lambda v: not _empty(v))
