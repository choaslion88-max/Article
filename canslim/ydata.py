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
import threading
import time

import pandas as pd

import datacache as dc

INFO_MAX = 3 * dc.DAY          # 목표주가·시가총액 등은 매일 조금씩 바뀌므로 최대 3일

# ======================================================================
# Yahoo 요청 속도 조절 — 세 스크리너 공통.
# 여러 스레드가 한꺼번에 요청하면 Yahoo 가 'Too Many Requests'(429)로 막는다.
#   - 모든 요청 사이에 최소 간격을 두고 (요청 제한에 걸릴수록 간격을 늘림)
#   - 요청 제한에 걸리면 모든 스레드가 20초 → 45초 → 90초 → 180초 쉬었다가 다시 시작
#   - 정상 응답이 이어지면 간격을 다시 줄인다
# ======================================================================
BASE_INTERVAL = 0.15           # 초 (초당 약 6~7회)
MAX_INTERVAL = 1.5
COOLDOWNS = (20, 45, 90, 180)
_rl = threading.Lock()
_state = {"next": 0.0, "pause": 0.0, "strikes": 0, "ok": 0}


def reset_limiter():
    with _rl:
        _state.update(next=0.0, pause=0.0, strikes=0, ok=0)


def _interval():
    return min(BASE_INTERVAL * (1.6 ** _state["strikes"]), MAX_INTERVAL)


def throttle():
    """다음 Yahoo 요청을 보내도 될 때까지 기다린다."""
    while True:
        with _rl:
            now = time.time()
            wait = max(_state["pause"], _state["next"]) - now
            if wait <= 0:
                _state["next"] = now + _interval()
                return
        time.sleep(min(wait, 2.0))


def is_rate_limit(e) -> bool:
    s = f"{type(e).__name__} {e}".lower()
    return any(k in s for k in ("ratelimit", "rate limit", "too many requests", "429", "invalid crumb",
                                "unauthorized", "401"))


def note_rate_limit():
    """요청 제한에 걸렸다 — 모두 잠시 쉰다. 반환: 쉬는 초."""
    with _rl:
        _state["strikes"] = min(_state["strikes"] + 1, 8)
        _state["ok"] = 0
        cd = COOLDOWNS[min(_state["strikes"] - 1, len(COOLDOWNS) - 1)]
        _state["pause"] = max(_state["pause"], time.time() + cd)
        return cd


def _note_ok():
    with _rl:
        _state["ok"] += 1
        if _state["ok"] >= 25 and _state["strikes"] > 0:
            _state["strikes"] -= 1
            _state["ok"] = 0


def _call(fn):
    """Yahoo 에 실제로 요청할 때만 거친다 (저장분 사용 시에는 호출되지 않음)."""
    throttle()
    try:
        v = fn()
    except Exception as e:  # noqa: BLE001
        if is_rate_limit(e):
            note_rate_limit()
        raise
    _note_ok()
    return v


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


def trend_fetched(tk):
    """전망치 요청 자체가 성공했는지 (yfinance 내부 원자료로 판단).
    True: 응답을 받음(전망치 값이 비어 있으면 '정말 없는 종목') / False: 요청 실패(요청 제한·인증 오류 → 빈 {})
    None: 판단 불가(yfinance 구조가 다름)."""
    try:
        an = getattr(tk, "_analysis", None)
        et = getattr(an, "_earnings_trend", None)
        if isinstance(et, dict):                       # yfinance 1.x: {methodology: module}
            if not et:
                return None
            mod = et.get(None) if None in et else next(iter(et.values()), None)
            if isinstance(mod, dict):
                return "trend" in mod
            return False if mod is None else None
        if isinstance(et, list):                       # yfinance 0.2.x: trend 목록(실패 시 빈 목록일 수 있음)
            return True if et else None
        return None
    except Exception:  # noqa: BLE001
        return None


def _fetch_trend(lz: Lazy):
    tk = lz.tk
    tr, rv, ee = tk.eps_trend, tk.eps_revisions, tk.earnings_estimate
    try:
        re_ = tk.revenue_estimate
    except Exception:  # noqa: BLE001
        re_ = None
    return {"tr": tr, "rv": rv, "ee": ee, "re": re_, "ends": trend_end_dates(tk), "fetched": trend_fetched(tk)}


def trend(ticker: str, lz: Lazy | None = None):
    """전망치 묶음 {tr, rv, ee, re, ends}. 비어 있으면 저장하지 않는다 (remember_empty_trend 참고)."""
    lz = lz or Lazy(ticker)
    return dc.memo("yahoo_trend", ticker, lambda: _call(lambda: _fetch_trend(lz)), dc.ESTIMATE_TTL,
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
    return dc.memo("yahoo_info", ticker, lambda: _call(lambda: lz.tk.info or {}), ttl,
                   keep=lambda v: isinstance(v, dict) and len(v) > 2)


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
            return _call(lambda: lz.tk.earnings_history)
        except Exception:  # noqa: BLE001
            return None
    return dc.memo("yahoo_hist", ticker, f, lambda v: dc.due_ttl(_last_index_date(v)), keep=lambda v: not _empty(v))


def q_income(ticker: str, lz: Lazy | None = None):
    lz = lz or Lazy(ticker)
    return dc.memo("yahoo_qstmt", ticker, lambda: _call(lambda: lz.tk.quarterly_income_stmt),
                   lambda v: dc.due_ttl(_last_col_date(v)), keep=lambda v: not _empty(v))


def a_income(ticker: str, lz: Lazy | None = None):
    lz = lz or Lazy(ticker)
    return dc.memo("yahoo_astmt", ticker, lambda: _call(lambda: lz.tk.income_stmt),
                   lambda v: dc.due_ttl(_last_col_date(v), period_days=365), keep=lambda v: not _empty(v))


# ======================================================================
# 전망치 + 기업 정보 + 실적 이력 — '애널리스트 없음'과 '요청 제한'을 구분한다
# ======================================================================
def _trend_empty(tv):
    tr = (tv or {}).get("tr")
    return tr is None or not isinstance(tr, pd.DataFrame) or tr.empty or "current" not in tr.columns


def estimates(ticker: str, retries: int = 4):
    """반환 (Lazy, 전망치 묶음, 기업 정보, 실적 발표 이력).
    전망치가 비었을 때 '정말 없는 종목'과 '요청 실패'를 Yahoo 응답 원자료로 구분한다:
      - 응답은 왔는데 값이 비어 있음 → 정말 전망치가 없는 종목 ('없음'을 6시간 저장)
      - 응답 자체가 비어 있음({}), 또는 전망치·기업 정보가 모두 빔 → 요청 제한 → 쉬었다가 다시 받음
      - 판단 불가(예전 버전이 저장한 값 등) → 저장분을 버리고 한 번 새로 받아 본다
    끝까지 못 받으면 RuntimeError (메시지에 '요청 제한'). '전망치 없음'으로 처리되지 않는다."""
    last = None
    refetched = False
    for k in range(retries):
        lz = Lazy(ticker)
        try:
            tv = trend(ticker, lz)
            inf = info(ticker, lz) or {}
        except Exception as e:  # noqa: BLE001
            last = e
            time.sleep(1 + 2 * k)
            continue
        if _trend_empty(tv):
            fetched = tv.get("fetched")
            if len(inf) <= 2 or fetched is False:
                last = RuntimeError("Yahoo 응답 없음 (요청 제한·일시 차단 가능성)")
                dc.forget("yahoo_trend", ticker)
                note_rate_limit()
                continue
            if fetched is None and not refetched:
                refetched = True                     # 예전 버전이 저장한 '없음' 등 — 한 번 새로 받아 확인
                dc.forget("yahoo_trend", ticker)
                continue
            remember_empty_trend(ticker, tv)
        return lz, tv, inf, history(ticker, lz)
    msg = str(last)[:120] if last else "데이터 없음"
    if last is not None and is_rate_limit(last) and "요청 제한" not in msg:
        msg = "Yahoo 요청 제한(Too Many Requests) — " + msg
    raise RuntimeError(msg)
