"""Yahoo 종목 데이터 — 요청을 묶고, 저장해 두고 재사용한다 (datacache).

묶음 요청(bundle): 전망치(earningsTrend) · 실적 발표 이력(earningsHistory) · 기업 정보(financialData 등)를
  quoteSummary 요청 **한 번**으로 받는다. 예전에는 yfinance 속성마다 따로 받아 종목당 HTTP 요청이 5번쯤 나갔다
  (전망치 1 + 실적 이력 1 + 기업 정보 3). 요청이 줄어 스캔이 빨라지고 Yahoo 요청 제한(429)에 덜 걸린다.
  - 묶음은 6시간 저장(전망치가 매일 바뀜). 기업 정보만 쓰는 CAN SLIM 용으로 기업 정보는 따로 최대 3일 저장.
  - HTTP 404(없는 종목)·전망치 모듈이 없는 응답(ETF, 티커 변경 등)은 '없음'으로 저장하고 요청 제한으로 보지 않는다.
  - yfinance 내부 구조가 달라 묶음 요청을 쓸 수 없으면 예전 방식(속성별 요청)으로 돌아간다.
손익계산서는 분기·연간 EPS·순이익만 요청 1번으로 받아(예전 2번) 새 분기·연도 실적이 나올 때까지 저장.
비어 있거나 실패한 응답(요청 제한 등)은 저장하지 않는다.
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


def _info_legacy(ticker: str, lz: Lazy | None = None):
    lz = lz or Lazy(ticker)
    return dc.memo("yahoo_info", ticker, lambda: _call(lambda: lz.tk.info or {}), _info_ttl,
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


class Unsupported(Exception):
    """yfinance 내부 구조가 달라 묶음 요청을 쓸 수 없음 → 예전 방식으로."""


def _status(e):
    return getattr(getattr(e, "response", None), "status_code", None)


# ----------------------------------------------------------------------
# 손익계산서 — 분기·연간 EPS·순이익만 요청 한 번으로 (예전: 손익계산서 전체를 분기·연간 따로 2번)
# ----------------------------------------------------------------------
TS_URL = "https://query2.finance.yahoo.com/ws/fundamentals-timeseries/v1/finance/timeseries"
STMT_KEYS = {"DilutedEPS": "Diluted EPS", "BasicEPS": "Basic EPS",
             "NetIncomeCommonStockholders": "Net Income Common Stockholders", "NetIncome": "Net Income",
             # 위험 점검용 (같은 요청에 항목만 추가): 매출·영업이익(마진 추이), 현금흐름(이익의 질), 주식 수(희석)
             "TotalRevenue": "Total Revenue", "OperatingIncome": "Operating Income",
             "OperatingCashFlow": "Operating Cash Flow", "FreeCashFlow": "Free Cash Flow",
             "OrdinarySharesNumber": "Ordinary Shares Number", "DilutedAverageShares": "Diluted Average Shares",
             # Yahoo 가 EPS·매출 항목을 비워 보내는 때의 대체 항목 (2026-12-10 무렵부터 새로 받는 응답에서 관찰)
             "OperatingRevenue": "Operating Revenue", "BasicAverageShares": "Basic Average Shares"}
STMT_VER = 2                   # 항목이 늘면 올린다 — 예전 저장분(항목 부족)은 다시 받는다
                               # (대체 항목을 더할 때는 올리지 않았다: EPS·매출이 온전한 예전 저장분을 버리지 않으려고)
STMT_EMPTY_TTL = dc.DAY        # 손익계산서가 없는 종목(ETF·티커 변경)은 하루 동안 다시 묻지 않음
STMT_PARTIAL_TTL = dc.DAY      # 매출 항목이 통째로 빠진 응답은 하루 뒤 다시 받는다

EPS_ROWS = ("Diluted EPS", "Basic EPS")
NI_ROWS = ("Net Income Common Stockholders", "Net Income")
SHARE_ROWS = ("Diluted Average Shares", "Basic Average Shares", "Ordinary Shares Number")
REV_ROWS = ("Total Revenue", "Operating Revenue")       # 대체 항목은 국장 34종목 전부·미장 40종목 중 34종목에서 같은 값
EPS_REPORTED, EPS_DERIVED = "보고", "계산"
YOY_TOL_DAYS = 25              # '1년 전 같은 분기'로 인정하는 날짜 오차 (52·53주 결산 회사)


_supported = None              # 묶음 요청을 쓸 수 있는 yfinance 인지 (None = 아직 모름). 안 되면 다시 시도하지 않는다


def _data_layer(lz):
    """yfinance 의 요청 계층(쿠키·인증 처리 포함). 구조가 달라 못 쓰면 Unsupported."""
    global _supported
    if _supported is False:
        raise Unsupported()
    tk = lz.tk
    data = getattr(getattr(tk, "_analysis", None), "_data", None) or getattr(tk, "_data", None)
    if data is None or not hasattr(data, "get_raw_json"):
        _supported = False
        raise Unsupported()
    _supported = True
    return data


def parse_statements(result):
    """fundamentals-timeseries result → {'q': 분기 표, 'a': 연간 표} (index = 항목 이름, columns = 기간 말 날짜).
    yfinance 의 quarterly_income_stmt / income_stmt 에서 같은 항목만 뽑은 것과 같은 모양."""
    rows = {"q": {}, "a": {}}
    for x in result or []:
        for name, vals in x.items():
            if name in ("meta", "timestamp") or not isinstance(vals, list):
                continue
            side, key = ("q", name[len("quarterly"):]) if name.startswith("quarterly") else \
                ("a", name[len("annual"):]) if name.startswith("annual") else (None, None)
            if side is None or key not in STMT_KEYS:
                continue
            ser = {}
            for v in vals:
                rv = (v or {}).get("reportedValue")
                raw = rv.get("raw") if isinstance(rv, dict) else None
                if v and v.get("asOfDate") and raw is not None:
                    ser[pd.Timestamp(v["asOfDate"])] = raw
            if ser:
                rows[side][STMT_KEYS[key]] = ser
    out = {}
    for side, d in rows.items():
        df = pd.DataFrame(d).T if d else pd.DataFrame()
        if not df.empty:
            df = df[sorted(df.columns, reverse=True)]             # yfinance 처럼 최신 기간이 왼쪽
        out[side] = df
    return out


def _stmt_request(lz: Lazy):
    data = _data_layer(lz)
    types = ",".join([f"quarterly{k}" for k in STMT_KEYS] + [f"annual{k}" for k in STMT_KEYS])
    end = int(time.time()) + dc.DAY
    url = f"{TS_URL}/{lz.ticker}?symbol={lz.ticker}&type={types}&period1=1483142400&period2={end}"
    try:
        js = data.get_raw_json(url)
    except Exception as e:  # noqa: BLE001
        if _status(e) == 404:
            return {"q": pd.DataFrame(), "a": pd.DataFrame(), "ver": STMT_VER, "alt": 1}
        raise
    res = (js or {}).get("timeseries", {}).get("result") if isinstance(js, dict) else None
    if res is None:
        raise RuntimeError("Yahoo 응답 없음 (요청 제한·일시 차단 가능성)")
    return {**parse_statements(res), "ver": STMT_VER, "alt": 1}     # alt = 대체 항목(매출·주식 수)까지 요청한 응답


def stmt_partial(v) -> bool:
    """Yahoo 가 항목을 비워 보낸 응답인가 — 분기 표는 있는데 매출 항목(대체 항목 포함)이 하나도 없으면 그렇게 본다."""
    q = v.get("q") if isinstance(v, dict) else None
    return not _empty(q) and not any(k in q.index for k in REV_ROWS)


def _stmt_stale(v, saved):
    """'부분 응답' 저장분은 유효기한이 남았어도 다시 받는다 — 대체 항목을 요청하기 전에 받은 것은 바로,
    대체 항목까지 요청했는데도 매출이 없던 것은 하루 뒤에."""
    return stmt_partial(v) and (not v.get("alt") or time.time() - saved > STMT_PARTIAL_TTL)


def _stmt_ttl(v):
    q, a = v.get("q"), v.get("a")
    if _empty(q) and _empty(a):
        return STMT_EMPTY_TTL
    if stmt_partial(v):
        return STMT_PARTIAL_TTL
    ts = []
    if not _empty(q):
        ts.append(dc.due_ttl(_last_col_date(q)))
    if not _empty(a):
        ts.append(dc.due_ttl(_last_col_date(a), period_days=365))
    return min(ts)


def statements(ticker: str, lz: Lazy | None = None):
    """{'q': 분기, 'a': 연간} EPS·순이익 표 — 요청 1번, 새 분기·연도 실적이 나올 때까지 저장."""
    lz = lz or Lazy(ticker)
    # 저장 이름에 버전을 넣는다 — keep 은 '저장할지'만 정하므로, 항목이 늘기 전 저장분을 버리려면 이름이 달라야 한다
    return dc.memo("yahoo_stmt", f"{ticker}@{STMT_VER}", lambda: _call(lambda: _stmt_request(lz)), _stmt_ttl,
                   keep=lambda v: isinstance(v, dict) and "q" in v, stale=_stmt_stale)


# ----------------------------------------------------------------------
# 표에서 값 꺼내기 — EPS 가 없으면 순이익 ÷ 주식 수, 매출이 없으면 대체 항목
# ----------------------------------------------------------------------
def stmt_row(stmt, keys):
    """표에서 keys 중 처음 있는 항목을 숫자 시계열(오래된 → 최신)로. 없으면 None."""
    if stmt is None or getattr(stmt, "empty", True):
        return None
    for key in keys:
        if key in stmt.index:
            s = pd.to_numeric(stmt.loc[key], errors="coerce").dropna()
            if len(s):
                return s.sort_index()
    return None


def revenue_row(stmt):
    return stmt_row(stmt, REV_ROWS)


def eps_series(stmt):
    """EPS 시계열(오래된 → 최신)과 출처 ('보고' | '계산'). 없으면 (None, None).
    Yahoo 가 EPS 항목을 비워 보내거나 최근 분기만 빠뜨릴 때가 있어, 그때는 순이익 ÷ 주식 수로 계산한다.
    한 시계열 안에서 두 기준을 섞지 않는다 — 계산이면 비교하는 두 분기 모두 계산한 값이다.
    (검증: 보고된 EPS 가 있는 미장 418종목에서 계산값의 전년비 증가율이 +25% 기준 판정을 바꾼 것은 1종목 —
     증가율 차이는 중앙 0.5%p, 90%가 6%p 이내. 주식 수는 희석 평균 → 기본 평균 → 기말 보통주 순으로 쓴다.)"""
    rep = stmt_row(stmt, EPS_ROWS)
    ni = stmt_row(stmt, NI_ROWS)
    der = None
    if ni is not None:
        for k in SHARE_ROWS:
            sh = stmt_row(stmt, (k,))
            if sh is None:
                continue
            d = (ni / sh.where(sh > 0)).dropna()
            if len(d) and (der is None or d.index[-1] > der.index[-1]):
                der = d                                   # 가장 최근 기간까지 있는 주식 수 항목 (같으면 앞 순서)
    if rep is None:
        return (der, EPS_DERIVED) if der is not None else (None, None)
    if der is not None and _later(der.index[-1], rep.index[-1]):
        return der, EPS_DERIVED                           # 순이익은 최근 분기까지 있는데 EPS 만 한 분기 늦을 때
    return rep, EPS_REPORTED


def _later(a, b) -> bool:
    try:
        return pd.Timestamp(a) > pd.Timestamp(b)
    except Exception:  # noqa: BLE001
        return False


def yoy_pair(s, k: int = 1):
    """시계열 끝에서 k 번째 값과 그 1년 전 값 (새 값, 옛 값). 짝이 없으면 None.
    날짜가 있으면 날짜로 맞춘다(중간 분기가 빠져도 엉뚱한 분기와 비교하지 않게). 날짜가 아니면 4칸 앞."""
    if s is None or len(s) < k + 1:
        return None
    idx = s.index
    if not isinstance(idx, pd.DatetimeIndex):
        return (float(s.iloc[-k]), float(s.iloc[-k - 4])) if len(s) >= k + 4 else None
    d1 = idx[-k]
    gap = [abs((d1 - d).days - 365) for d in idx[:len(idx) - k]]
    if not gap or min(gap) > YOY_TOL_DAYS:
        return None
    return float(s.iloc[-k]), float(s.iloc[gap.index(min(gap))])


def q_income(ticker: str, lz: Lazy | None = None):
    lz = lz or Lazy(ticker)
    try:
        return statements(ticker, lz)["q"]
    except Unsupported:
        return dc.memo("yahoo_qstmt", ticker, lambda: _call(lambda: lz.tk.quarterly_income_stmt),
                       lambda v: dc.due_ttl(_last_col_date(v)), keep=lambda v: not _empty(v))


def a_income(ticker: str, lz: Lazy | None = None):
    lz = lz or Lazy(ticker)
    try:
        return statements(ticker, lz)["a"]
    except Unsupported:
        return dc.memo("yahoo_astmt", ticker, lambda: _call(lambda: lz.tk.income_stmt),
                       lambda v: dc.due_ttl(_last_col_date(v), period_days=365), keep=lambda v: not _empty(v))


# ======================================================================
# 묶음 요청 — 전망치·실적 이력·기업 정보를 quoteSummary 한 번으로
# ======================================================================
QS_URL = "https://query2.finance.yahoo.com/v10/finance/quoteSummary"
BUNDLE_MODULES = ("earningsTrend", "earningsHistory", "financialData", "defaultKeyStatistics", "summaryDetail",
                  "assetProfile", "quoteType", "calendarEvents")
INFO_MODULES = ("summaryDetail", "defaultKeyStatistics", "financialData", "assetProfile", "quoteType")
BUNDLE_VER = 3                 # 모듈이 바뀌면 올린다 (3: 다음 실적 발표일 추가)


def _periodic_df(trend_items, key):
    """earningsTrend 의 기간별 항목 → 표 (index=period). yfinance 의 eps_trend 등과 같은 모양."""
    rows, currency = [], None
    for it in (trend_items or [])[:4]:
        row = {"period": it.get("period")}
        for k, v in (it.get(key) or {}).items():
            if isinstance(v, dict):
                if "raw" in v:
                    row[k] = v["raw"]
            elif k.endswith("Currency") and v and currency is None:
                currency = v
        rows.append(row)
    if not rows:
        return pd.DataFrame()
    df = pd.DataFrame(rows).set_index("period")
    if currency is not None and len(df.columns):
        df["currency"] = currency
    return df


def _history_df(items):
    rows = []
    for it in items or []:
        q = it.get("quarter")
        row = {"quarter": q.get("fmt") if isinstance(q, dict) else None}
        for k, v in it.items():
            if k != "quarter" and isinstance(v, dict) and "raw" in v:
                row[k] = v["raw"]
        if row["quarter"]:
            rows.append(row)
    if not rows:
        return pd.DataFrame()
    df = pd.DataFrame(rows)
    df["quarter"] = pd.to_datetime(df["quarter"], errors="coerce")
    return df.dropna(subset=["quarter"]).set_index("quarter")


def _flatten_info(result):
    out = {}
    for mod in INFO_MODULES:
        for k, v in (result.get(mod) or {}).items():
            if isinstance(v, dict):
                v = v.get("raw") if "raw" in v else None
            if v is None or isinstance(v, (list, dict)):
                continue
            out[k] = v
    out.update(_extras(result))
    return out


def _raw(v):
    return v.get("raw") if isinstance(v, dict) else v


def _extras(result):
    """위험 점검용 값 — 다음 실적 발표일(calendarEvents). yfinance 의 info 에는 없는 값이라 이름 앞에 '_' 를 붙인다."""
    out = {}
    ce = (result.get("calendarEvents") or {}).get("earnings") or {}
    ds = [d for d in (_raw(x) for x in (ce.get("earningsDate") or [])) if isinstance(d, (int, float))]
    if ds:
        out["_earn_ts"], out["_earn_ts_end"] = min(ds), max(ds)       # 날짜가 둘이면 '이 사이'라는 뜻
        out["_earn_est"] = bool(_raw(ce.get("isEarningsDateEstimate")))
    return out


def parse_bundle(result):
    """quoteSummary result[0] → {tv, info, hist}. result 가 {} 이면 Yahoo 에 없는 종목."""
    mod = result.get("earningsTrend")
    items = (mod or {}).get("trend") or []
    tv = {"tr": _periodic_df(items, "epsTrend"), "rv": _periodic_df(items, "epsRevisions"),
          "ee": _periodic_df(items, "earningsEstimate"), "re": _periodic_df(items, "revenueEstimate"),
          "ends": {it.get("period"): str(it.get("endDate"))[:10] for it in items if it.get("endDate")},
          "fetched": True}
    return {"ver": BUNDLE_VER, "tv": tv, "info": _flatten_info(result),
            "hist": _history_df((result.get("earningsHistory") or {}).get("history")),
            "missing": not result}


def _bundle_request(lz: Lazy, modules=BUNDLE_MODULES):
    """요청 1번. 반환 quoteSummary result[0] (없는 종목이면 {}). 요청 실패는 예외."""
    data = _data_layer(lz)
    params = {"modules": ",".join(modules), "corsDomain": "finance.yahoo.com", "formatted": "false",
              "symbol": lz.ticker}
    for attempt in (0, 1):
        try:
            js = data.get_raw_json(f"{QS_URL}/{lz.ticker}", params=params)
            break
        except Exception as e:  # noqa: BLE001
            st = _status(e)
            if st == 404:                              # Quote not found — 요청 제한이 아니라 없는 종목
                return {}
            if st == 401 and attempt == 0:             # 인증값(crumb)이 아직 없을 때 첫 요청이 한 번 실패할 수 있음
                time.sleep(1.0)
                continue
            raise
    res = (js or {}).get("quoteSummary", {}).get("result") if isinstance(js, dict) else None
    if not res or not isinstance(res[0], dict):
        raise RuntimeError("Yahoo 응답 없음 (요청 제한·일시 차단 가능성)")
    return res[0]


def _fetch_bundle(lz: Lazy):
    r = _call(lambda: _bundle_request(lz))
    # 애널리스트가 여럿인데 전망치 모듈만 빠져 온 응답은 한 번 더 받아 본다 (그래도 없으면 그대로 인정)
    try:
        n = float((r.get("financialData") or {}).get("numberOfAnalystOpinions") or 0)
    except (TypeError, ValueError):
        n = 0
    if r and "earningsTrend" not in r and n >= 3:
        try:
            r2 = _call(lambda: _bundle_request(lz))
            if "earningsTrend" in r2:
                r = r2
        except Exception:  # noqa: BLE001
            pass
    return parse_bundle(r)


def _info_ttl(v):
    return min(INFO_MAX, dc.due_ttl(_ts_date(v.get("mostRecentQuarter"))))


def bundle(ticker: str, lz: Lazy | None = None):
    """{tv, info, hist} — 요청 한 번, 6시간 저장. 기업 정보는 CAN SLIM 용으로 따로도 저장(최대 3일)."""
    lz = lz or Lazy(ticker)
    fetched = []

    def fetch():
        b = _fetch_bundle(lz)
        fetched.append(b)
        return b
    b = dc.memo("yahoo_bundle", f"{ticker}@{BUNDLE_VER}", fetch, dc.ESTIMATE_TTL,      # 버전이 바뀌면 예전 저장분을 안 쓴다
                keep=lambda v: isinstance(v, dict))
    if fetched and len(b["info"]) > 2:
        dc.save("yahoo_info", ticker, b["info"], time.time() + _info_ttl(b["info"]))
    return b


def info(ticker: str, lz: Lazy | None = None):
    """기업 정보 (최대 3일 저장). 새로 받아야 하면 묶음 요청 1번으로 받는다(전망치·실적 이력도 함께 저장됨)."""
    lz = lz or Lazy(ticker)

    def fetch():
        try:
            return bundle(ticker, lz)["info"]
        except Unsupported:
            return _call(lambda: lz.tk.info or {})
    return dc.memo("yahoo_info", ticker, fetch, _info_ttl, keep=lambda v: isinstance(v, dict) and len(v) > 2)


def estimates(ticker: str, retries: int = 4):
    """반환 (Lazy, 전망치 묶음, 기업 정보, 실적 발표 이력) — 묶음 요청 1번.
    요청 실패(요청 제한·인증 오류·빈 응답)는 쉬었다가 다시 받고, 끝까지 안 되면 RuntimeError('요청 제한' 포함).
    없는 종목(404)이나 전망치가 없는 종목은 실패가 아니라 '전망치 없음'으로 돌려준다."""
    last = None
    for k in range(retries):
        lz = Lazy(ticker)
        try:
            b = bundle(ticker, lz)
        except Unsupported:
            return _estimates_legacy(ticker, retries)
        except Exception as e:  # noqa: BLE001
            last = e
            time.sleep(1 + 2 * k)
            continue
        return lz, b["tv"], b["info"], (b["hist"] if not _empty(b["hist"]) else None)
    msg = str(last)[:120] if last else "데이터 없음"
    if last is not None and is_rate_limit(last) and "요청 제한" not in msg:
        msg = "Yahoo 요청 제한(Too Many Requests) — " + msg
    elif "요청 제한" not in msg:
        msg = "Yahoo 조회 실패 — " + msg
    raise RuntimeError(msg)


# ======================================================================
# 전망치 + 기업 정보 + 실적 이력 — '애널리스트 없음'과 '요청 제한'을 구분한다
# ======================================================================
def _trend_empty(tv):
    tr = (tv or {}).get("tr")
    return tr is None or not isinstance(tr, pd.DataFrame) or tr.empty or "current" not in tr.columns


def _estimates_legacy(ticker: str, retries: int = 4):
    """(예전 방식: 속성별 요청) 반환 (Lazy, 전망치 묶음, 기업 정보, 실적 발표 이력).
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
            inf = _info_legacy(ticker, lz) or {}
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
