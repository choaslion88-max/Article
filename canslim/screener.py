"""CAN SLIM 스크리너 핵심 로직.

C  Current quarterly earnings : 최근 분기 EPS 전년동기 대비 +25% 이상
A  Annual earnings growth     : 연간 EPS 성장률(최근 3년 CAGR) +25% 이상
N  New highs / New products   : 52주 신고가 부근(고점 대비 -15% 이내)
S  Supply & Demand            : 상승일 거래량 > 하락일 거래량, 거래량 급증
L  Leader or Laggard          : 상대강도(RS) 등급 80 이상
I  Institutional sponsorship  : 기관 보유 비중
M  Market direction           : 지수가 50일/200일 이평선 위 (상승 추세)

두 가지 모드
- 주도주(leaders)   : 지금 CAN SLIM 조건을 충족하며 잘 나가는 종목
- 추세전환(turnaround): 하락/횡보 후 추세가 위로 꺾여 새로 주도주가 될 후보
"""
from __future__ import annotations

import time

import math
from concurrent.futures import ThreadPoolExecutor, as_completed

import numpy as np
import pandas as pd

import buypoint

RS_REF: dict[str, np.ndarray] = {}   # 지역별 최근 스캔의 RS 원점수 분포 (관심종목 RS 등급 계산용)

MIN_BARS = 260           # 약 1년 이상의 일봉 필요
MIN_VALUE = {"US": 5e6, "KOSPI": 1e9, "KOSDAQ": 1e9}  # 50일 평균 거래대금 하한 ($ / 원)


def _nan(x):
    return x is None or (isinstance(x, float) and math.isnan(x))


# ======================================================================
# 데이터 다운로드
# ======================================================================
_PERIOD_DAYS = {"5d": 7, "1mo": 31, "3mo": 92, "6mo": 183, "1y": 366, "2y": 731, "5y": 1827, "10y": 3653}


def _naive(idx):
    return idx.tz_localize(None) if getattr(idx, "tz", None) is not None else idx


def download_prices(tickers, period="2y", chunk=80, progress=None, log=print, fresh=False):
    """일봉 다운로드. 저장해 둔 가격이 아직 유효하면(장 마감 뒤에 받았거나 장중 10분 이내) 그대로 쓴다.
    fresh=True 면 저장분을 쓰지 않고 새로 받는다(실시간 감시용). 받은 결과는 항상 저장한다."""
    import yfinance as yf
    import datacache as dc
    out: dict[str, pd.DataFrame] = {}
    tickers = list(dict.fromkeys(tickers))
    days = _PERIOD_DAYS.get(period)
    start = (pd.Timestamp.today().normalize() - pd.Timedelta(days=days)) if days else None
    need = []
    for t in tickers:
        got = None if fresh else dc.load("price", t)
        if got is not None and time.time() < got[2]:
            df, covered = got[0]
            if start is None or (covered is not None and covered <= start + pd.Timedelta(days=10)):
                out[t] = df if start is None else df[_naive(df.index) >= start]
                dc._count("price", True)
                continue
        need.append(t)
    if out and need:
        log(f"  가격: 저장분 {len(out)}종목 재사용, {len(need)}종목 새로 받기")
    elif out:
        log(f"  가격: 저장분 {len(out)}종목 재사용 (장 마감 뒤 받은 데이터 · 장중이면 10분 이내)")
    n_cached = len(out)
    if progress and n_cached:
        progress(n_cached, len(tickers))
    for i in range(0, len(need), chunk):
        part = need[i:i + chunk]
        try:
            df = yf.download(part, period=period, interval="1d", group_by="ticker",
                             auto_adjust=True, threads=True, progress=False)
        except Exception as e:  # noqa: BLE001
            log(f"  가격 다운로드 오류: {e}")
            df = None
        if df is not None and not df.empty:
            for t in part:
                try:
                    sub = df[t] if isinstance(df.columns, pd.MultiIndex) else df
                except KeyError:
                    continue
                sub = sub.dropna(subset=["Close"])
                if len(sub) >= MIN_BARS:
                    out[t] = sub
                    dc._count("price", False)
                    dc.save("price", t, (sub, start), time.time() + dc.price_ttl(dc.region_of_ticker(t)))
        if progress:
            progress(n_cached + min(i + chunk, len(need)), len(tickers))
    return out


# ======================================================================
# M : 시장 방향
# ======================================================================
FTD_GAIN = 0.0125        # 팔로스루 데이 최소 상승률
DIST_DROP = 0.002        # 분배일: 0.2% 넘게 하락 + 거래량 전날보다 증가
DIST_MAX_TREND = 5       # 최근 25일 분배일이 이보다 많으면(6일↑) 상승 추세 무효
DIST_MAX_AFTER_FTD = 4   # 팔로스루 이후 분배일이 이보다 많으면(5일↑) 팔로스루 무효

# 반등 시도가 '실패(저점 이탈)'했는지 판단하는 기준 저점
#   close     : 최근 60일 최저 '종가' — 종가가 그 아래로 마감하면 이탈 (초기 버전 방식)
#   bottom_low: 반등 직전 최저 '장중 저가' — 장중이라도 그 아래로 내려가면 이탈
#   day1_low  : 반등 1일째의 '장중 저가' — 장중이라도 그 아래로 내려가면 이탈 (가장 엄격)
RALLY_MODES = {"close": "최저 종가 기준", "bottom_low": "반등 직전 최저 장중저가 기준",
               "day1_low": "반등 1일째 장중저가 기준"}
RALLY_MODE = "close"


def _vol_valid(v, k):
    """k일과 전날 거래량이 모두 있는가 (결측·0 이면 False)."""
    return k >= 1 and np.isfinite(v[k]) and np.isfinite(v[k - 1]) and v[k] > 0 and v[k - 1] > 0


def _is_dist(c, v, j):
    return c[j] / c[j - 1] - 1 < -DIST_DROP and _vol_valid(v, j) and v[j] > v[j - 1]


def _find_ftd(c, v, day1, last):
    """day1 이후 4일째부터 last(확정된 마지막 봉)까지 팔로스루 탐색.
    거래량이 없으면 가격 조건을 충족해도 확정하지 않는다. 반환 (팔로스루 날 또는 None, 거래량 누락으로 보류된 날 수)"""
    blocked = 0
    for k in range(day1 + 3, last + 1):
        if c[k] / c[k - 1] - 1 >= FTD_GAIN:
            if not _vol_valid(v, k):
                blocked += 1
                continue
            if v[k] > v[k - 1]:
                return k, blocked
    return None, blocked


def rally_status(df: pd.DataFrame, mode: str | None = None, partial_last: bool = False):
    """오닐식 바닥 반등 판정.
    고점 대비 7% 이상 하락한 뒤의 첫 상승 마감일 = 반등 시도 1일째.
    4일째 이후 지수가 +1.25% 이상 오르고 거래량이 전날보다 늘면 = 팔로스루 데이(상승 전환 확인).
    - 기준 저점을 이탈하면 반등 시도(또는 팔로스루)는 실패하고 다시 센다 (mode 참고)
    - 거래량 데이터가 없으면 팔로스루를 확정하지 않는다
    - partial_last=True(오늘 봉이 장중 미완성)면 오늘은 팔로스루로 확정하지 않는다(후보로만 표시)
    - 팔로스루 이후 분배일이 5일 이상 쌓이면 팔로스루 무효
    반환: None | {"kind": "ftd"|"rally"|"failed", "day", "ftd_ago", "vol_blocked", "pending", "dist_after"}
    """
    mode = mode or RALLY_MODE
    c = df["Close"].astype(float).values
    l = df["Low"].astype(float).values if "Low" in df else c
    v = df["Volume"].astype(float).values if "Volume" in df else np.full(len(c), np.nan)
    t = len(c) - 1
    last = t - 1 if partial_last else t
    w0 = max(1, t - 59)

    if mode == "day1_low":
        day1 = None
        for j in range(w0, t + 1):
            if day1 is not None and l[j] < l[day1]:
                day1 = None                    # 1일째 장중 저점 이탈 → 반등 시도 실패, 다시 셈
                # (이탈한 날이 상승 마감했다면 아래에서 그날이 새 1일째가 된다)
            if day1 is None:
                peak = c[max(0, j - 120):j].max()
                if c[j] > c[j - 1] and min(l[j - 1], l[j]) <= peak * 0.93:
                    day1 = j
    elif mode == "bottom_low":
        lo = w0 + int(np.argmin(l[w0:]))
        peak = c[max(0, lo - 120):lo + 1].max()
        if l[lo] / peak - 1 > -0.07:
            return None
        # 최저 장중저가를 찍은 날이 상승 마감했다면 그날이 1일째
        day1 = next((j for j in range(max(lo, 1), t + 1) if c[j] > c[j - 1]), None)
    else:  # close
        lo = w0 + int(np.argmin(c[w0:]))
        peak = c[max(0, lo - 120):lo + 1].max()
        if c[lo] / peak - 1 > -0.07 or lo == t:
            return None
        day1 = next((j for j in range(lo + 1, t + 1) if c[j] > c[j - 1]), None)
    if day1 is None:
        return None

    k, blocked = _find_ftd(c, v, day1, last)
    pending = bool(partial_last and t - day1 >= 3 and c[t] / c[t - 1] - 1 >= FTD_GAIN)
    if k is not None:
        if t - k > 30:
            return None
        dist_after = sum(_is_dist(c, v, j) for j in range(k + 1, last + 1))
        res = {"day": k - day1 + 1, "ftd_ago": t - k, "dist_after": dist_after, "vol_blocked": blocked}
        if dist_after > DIST_MAX_AFTER_FTD:
            return {"kind": "failed", **res}
        return {"kind": "ftd", **res}
    return {"kind": "rally", "day": t - day1 + 1, "vol_blocked": blocked, "pending": pending}


def region_of_index(key: str) -> str:
    return "US" if key in ("US", "NASDAQ") else "KR"


def market_direction(df: pd.DataFrame | None, mode: str | None = None, region: str | None = None):
    """region 을 주면 오늘 봉이 장중 미완성인지 확인해, 오늘은 팔로스루·분배일 판정에서 뺀다."""
    if df is None or len(df) < 200:
        return {"state": "알수없음", "score": 0.5, "text": "데이터 없음", "buy_ok": False}
    partial = False
    if region:
        import session
        partial = session.intraday_factor(region, df.index[-1]) is not None
    c = df["Close"]
    ma50, ma200 = c.rolling(50).mean(), c.rolling(200).mean()
    last, m50, m200 = c.iloc[-1], ma50.iloc[-1], ma200.iloc[-1]
    m50_up = m50 > ma50.iloc[-11]
    # 최근 25거래일(확정된 봉) '분배일' — 거래량 데이터가 없으면 계산 불가(None)
    cv = c.astype(float).values
    vv = df["Volume"].astype(float).values if "Volume" in df else np.full(len(cv), np.nan)
    end = len(cv) - 1 - (1 if partial else 0)
    days = range(max(1, end - 24), end + 1)
    if sum(_vol_valid(vv, j) for j in days) < 20:
        dist = None
    else:
        dist = int(sum(_is_dist(cv, vv, j) for j in days))
    rs = rally_status(df, mode, partial_last=partial)
    if last > m50 > m200 and m50_up and (dist is None or dist <= DIST_MAX_TREND):
        state, score, ok = "상승 추세", 1.0, True
    else:
        if rs and rs["kind"] == "ftd":
            ago = "오늘" if rs["ftd_ago"] == 0 else f"{rs['ftd_ago']}일 전"
            state, score, ok = f"상승 전환 확인(팔로스루 {ago})", 0.8, True
        elif rs and rs["kind"] == "failed":
            state, score, ok = f"팔로스루 무효(이후 분배일 {rs['dist_after']}일)", 0.2, False
        elif last > m200:
            state, score, ok = "조정/혼조", 0.5, False
        elif rs and rs["kind"] == "rally":
            state, score, ok = f"반등 시도 {rs['day']}일째", 0.2, False
            if rs.get("pending"):
                state += " · 오늘 팔로스루 후보(장 마감 후 확정)"
            elif rs.get("vol_blocked"):
                state += " · 거래량 데이터 없음(팔로스루 확정 불가)"
        else:
            state, score, ok = "하락 추세", 0.0, False
    dtxt = "미확인(거래량 없음)" if dist is None else str(dist)
    text = (f"{state} | 지수 {last:,.2f}, 50일선 대비 {last / m50 - 1:+.1%}, 200일선 대비 {last / m200 - 1:+.1%}, "
            f"분배일 {dtxt}" + (" · 오늘 장중(미완성 봉)" if partial else ""))
    return {"state": state, "score": score, "text": text, "buy_ok": ok, "last": last, "ma50": m50, "ma200": m200,
            "m50_up": bool(m50_up), "dist": dist, "rally": rs, "date": df.index[-1], "partial": partial,
            "mode": mode or RALLY_MODE}


def market_detail(md: dict, label: str) -> str:
    """시장(M) 판정 근거를 사람이 읽을 수 있게."""
    if "last" not in md:
        return f"[{label}] 데이터 없음"
    ck = lambda ok: "✔" if ok else "✘"  # noqa: E731
    L = [f"[{label}]  {md['state']}   ({pd.Timestamp(md['date']):%Y-%m-%d} 기준)",
         f"  지수 {md['last']:,.2f}  |  50일선 {md['ma50']:,.2f} ({md['last'] / md['ma50'] - 1:+.1%})  |  200일선 {md['ma200']:,.2f} ({md['last'] / md['ma200'] - 1:+.1%})",
         f"  {ck(md['last'] > md['ma50'])} 지수 > 50일선   {ck(md['ma50'] > md['ma200'])} 50일선 > 200일선   "
         f"{ck(md['m50_up'])} 50일선 상승 중   "
         + ("? 분배일 미확인(거래량 데이터 없음)" if md['dist'] is None
            else f"{ck(md['dist'] <= DIST_MAX_TREND)} 최근 25일 분배일 {md['dist']}일 (5일 이하)")]
    L.append(f"  반등 기준 저점: {RALLY_MODES.get(md.get('mode'), md.get('mode'))}"
             + ("   · 오늘 봉은 장중 미완성 → 오늘은 팔로스루 확정 안 함" if md.get("partial") else ""))
    r = md.get("rally")
    if r and r["kind"] == "ftd":
        L.append(f"  ✔ 바닥 반등 {r['day']}일째에 팔로스루 데이 발생 ({'오늘' if r['ftd_ago'] == 0 else str(r['ftd_ago']) + '일 전'})"
                 f" — 지수 +1.25%↑ & 거래량 전날보다 증가 · 이후 분배일 {r['dist_after']}일 (5일 이상이면 무효)")
    elif r and r["kind"] == "failed":
        L.append(f"  ✘ 팔로스루({r['ftd_ago']}일 전) 이후 분배일 {r['dist_after']}일 누적 → 팔로스루 무효")
    elif r and r["kind"] == "rally":
        L.append(f"  … 바닥 반등 시도 {r['day']}일째 — 4일째 이후 지수 +1.25%↑ & 거래량 증가(팔로스루)가 나와야 상승 전환 확인")
        if r.get("vol_blocked"):
            L.append(f"  ! 가격 조건은 충족했지만 거래량 데이터가 없어 확정하지 않은 날 {r['vol_blocked']}일")
        if r.get("pending"):
            L.append("  ! 오늘이 팔로스루 후보 — 장 마감 후 거래량 확인 필요")
    else:
        L.append("  ✘ 최근 60일 안에 의미 있는 바닥 반등 없음")
    L.append("  → 신규 매수 " + ("허용 (🟢)" if md["buy_ok"] else "보류 — '🟢 지금 매수!'가 뜨지 않음"))
    return "\n".join(L)


# ======================================================================
# 기술적 지표 (N, S, L + 추세전환 신호)
# ======================================================================
def _ret(c: pd.Series, n: int, off: int = 0):
    if len(c) <= n + off:
        return np.nan
    a, b = c.iloc[-1 - off], c.iloc[-1 - off - n]
    return a / b - 1 if b > 0 else np.nan


def rs_raw(c: pd.Series, off: int = 0):
    """IBD 방식 가중 수익률: 최근 3개월에 2배 가중."""
    r = [_ret(c, 63, off), _ret(c, 126, off), _ret(c, 189, off), _ret(c, 252, off)]
    if any(np.isnan(x) for x in r):
        return np.nan
    return 0.4 * r[0] + 0.2 * r[1] + 0.2 * r[2] + 0.2 * r[3]


def _days_since_cross_up(a: pd.Series, b: pd.Series, lookback: int):
    above = (a > b).astype(int)
    cross = above.diff() == 1
    recent = cross.iloc[-lookback:]
    if not recent.any() or not above.iloc[-1]:
        return None
    last_idx = np.where(recent.values)[0][-1]
    return lookback - 1 - last_idx


def technicals(df: pd.DataFrame):
    c, v = df["Close"].astype(float), df["Volume"].astype(float).fillna(0)
    ma50, ma150, ma200 = c.rolling(50).mean(), c.rolling(150).mean(), c.rolling(200).mean()
    last = c.iloc[-1]
    hi52, lo52 = c.iloc[-252:].max(), c.iloc[-252:].min()
    vol50 = v.iloc[-50:].mean()
    chg = c.diff()
    up_v = v.iloc[-50:][chg.iloc[-50:] > 0].sum()
    dn_v = v.iloc[-50:][chg.iloc[-50:] < 0].sum()
    ud_ratio = up_v / dn_v if dn_v > 0 else 2.0
    vol_surge = (v.iloc[-5:].max() / vol50) if vol50 > 0 else 0

    # 추세 전환 관련
    gc_days = _days_since_cross_up(ma50, ma200, 40)          # 50일선이 200일선 돌파(골든크로스)
    p200_days = _days_since_cross_up(c, ma200, 25)           # 주가 200일선 돌파
    was_down = bool((c.iloc[-130:-20] < ma200.iloc[-130:-20]).mean() > 0.4) or \
        bool(ma50.iloc[-60] < ma200.iloc[-60])
    ma50_turn = bool(ma50.iloc[-1] > ma50.iloc[-11] and ma50.iloc[-41] < ma50.iloc[-61])
    pivot = c.iloc[-65:-5].max()                               # 직전 베이스 고점
    breakout = bool(last > pivot and vol_surge >= 1.5)

    return {
        "price": last,
        "ma50": ma50.iloc[-1], "ma150": ma150.iloc[-1], "ma200": ma200.iloc[-1],
        "ma200_up": bool(ma200.iloc[-1] > ma200.iloc[-21]),
        "from_high": last / hi52 - 1,
        "from_low": last / lo52 - 1,
        "value50": vol50 * last,
        "ud_ratio": ud_ratio,
        "vol_surge": vol_surge,
        "rs_raw": rs_raw(c), "rs_raw_1m": rs_raw(c, 21),
        "ret_3m": _ret(c, 63),
        "gc_days": gc_days, "p200_days": p200_days,
        "was_down": was_down, "ma50_turn": ma50_turn, "breakout": breakout,
    }


def add_rs_rating(rows: list[dict]):
    """유니버스 내 백분위로 RS 등급(1~99) 부여. 현재 / 1개월 전 모두."""
    for key, out in (("rs_raw", "rs"), ("rs_raw_1m", "rs_1m")):
        s = pd.Series([r[key] for r in rows], dtype=float)
        pct = s.rank(pct=True)
        for r, p in zip(rows, pct):
            r[out] = None if np.isnan(p) else int(max(1, min(99, round(p * 99))))


# ======================================================================
# 재무 (C, A, I)
# ======================================================================
def _growth(new, old):
    import krfin
    if _nan(new) or _nan(old):
        return None
    return krfin.growth_note(float(new), float(old))[0]


def _stmt_row(stmt: pd.DataFrame | None, keys):
    if stmt is None or stmt.empty:
        return None
    for key in keys:
        if key in stmt.index:
            s = pd.to_numeric(stmt.loc[key], errors="coerce").dropna()
            if len(s):
                return s.sort_index()  # 오래된 → 최신
    return None


EPS_KEYS = ("Diluted EPS", "Basic EPS")                          # C·A 는 EPS 만
NI_KEYS = ("Net Income Common Stockholders", "Net Income")       # 순이익은 별도 칸

# ----------------------------------------------------------------------
# 환산 EPS — Yahoo 분기 표에 발표 EPS 행이 없을 때 (2026-12 실데이터: 분기 열 5개와 순이익·주식 수는 있는데
# 'Diluted EPS'·'Basic EPS' 행만 빠진 종목이 있다). EPS = 보통주 순이익 ÷ 주식 수 로 직접 계산한다.
# '순이익 증가율'을 EPS 증가율 대신 쓰는 것과는 다르다 — 주식 수로 나누므로 희석·자사주 소각이 반영된다.
# 발표값이 아니므로 쓰는 쪽은 반드시 환산값이라고 표시한다 (q_eps_derived).
# ----------------------------------------------------------------------
SHARE_KEYS = (("Diluted Average Shares", "희석 평균 주식 수"),      # 발표 희석 EPS 의 분모와 같은 값
              ("Basic Average Shares", "평균 주식 수"),
              ("Ordinary Shares Number", "기말 주식 수"))            # 기간 말 발행주식수 — 기본 EPS 에 가까운 근삿값
EPS_QUARTERS = 5              # 전년 동기 비교에 필요한 분기 수 (최신 분기와 4분기 전)
SHARE_JUMP_MAX = 0.25         # 비교하는 두 분기 사이 주식 수가 25% 넘게 달라지면 환산하지 않는다.
#                               Yahoo 주식 수는 분할은 소급 반영하지만(NFLX 10:1 · ORLY 15:1 확인), 합병·주식 종류 통합 때는
#                               값이 뛰고(WAT 59.5M → 196.4M, RKT 146M → 2,818M) 기말 주식 수로는 그 분기 EPS 를 맞출 수 없다.
YEAR_GAP_DAYS = (345, 385)    # '1년 전 분기'로 인정하는 날짜 간격 (52·53주 회계연도 포함)


def derived_eps(stmt: pd.DataFrame | None):
    """환산 EPS 표. 반환 (DataFrame[ni, shares, eps] — 오래된 → 최신, 주식 수 기준 이름) 또는 (None, None).
    순이익과 주식 수가 같은 기간에 모두 있는 기간만 계산한다. 주식 수는 '순이익이 있는 최신 분기'와 '그 1년 전 분기'를
    모두 채우는 첫 기준을 쓰고, 어느 것도 못 채우면 가장 많은 기간이 나오는 기준을 돌려준다."""
    ni = _stmt_row(stmt, NI_KEYS)
    if ni is None:
        return None, None
    best, best_label = None, None
    for key, label in SHARE_KEYS:
        sh = _stmt_row(stmt, (key,))
        if sh is None:
            continue
        both = pd.concat([ni, sh], axis=1, keys=["ni", "shares"]).dropna()
        both = both[both["shares"] > 0].sort_index()
        if both.empty:
            continue
        if both.index[-1] == ni.index[-1] and _year_ago_pos(both.index, -1) is not None:
            best, best_label = both, label
            break
        if best is None or len(both) > len(best):
            best, best_label = both, label
    if best is None:
        return None, None
    return best.assign(eps=best["ni"] / best["shares"]), best_label


def _year_ago_pos(idx, pos: int):
    """idx(오래된 → 최신)의 pos 번째 기간보다 1년 앞선 기간의 위치. 날짜가 맞는 기간이 없으면 None.
    기간 말 날짜를 모르는 표(날짜가 아닌 이름)는 4칸 앞을 그대로 쓴다."""
    if not isinstance(idx, pd.DatetimeIndex):
        j = pos - (EPS_QUARTERS - 1)
        return j if -len(idx) <= j < 0 else None
    for j, d in enumerate(idx):
        if YEAR_GAP_DAYS[0] <= (idx[pos] - d).days <= YEAR_GAP_DAYS[1]:
            return j
    return None


def _derived_growth(tab: pd.DataFrame, pos: int):
    """환산 EPS 표에서 pos 번째(-1 = 최신) 분기의 전년 동기 대비 (증가율, 라벨). 계산할 수 없으면 None."""
    import krfin
    if tab is None or len(tab) < -pos:
        return None
    j = _year_ago_pos(tab.index, pos)
    if j is None:
        return None
    new, old = tab.iloc[pos], tab.iloc[j]
    if abs(new["shares"] / old["shares"] - 1) > SHARE_JUMP_MAX:
        return None
    return krfin.growth_note(float(new["eps"]), float(old["eps"]))


def quarterly_eps_growth(stmt: pd.DataFrame | None) -> dict:
    """분기 EPS 전년 동기 대비 증가율 — CAN SLIM 의 C, 실적 모멘텀의 'EPS 성장', 주도주 스크리너가 함께 쓴다.
    반환 {q_growth, q_eps_note, q_growth_prev, q_eps_derived}
      1) 발표 EPS 행(Diluted EPS → Basic EPS)에 5개 분기가 있으면 그 값 (q_eps_derived = None)
      2) 없거나 모자라면 환산 EPS(순이익 ÷ 주식 수) — q_eps_derived 에 계산 기준('순이익÷기말 주식 수' 등)을 적는다.
         비교하는 두 분기 모두 환산값으로 맞춘다 (발표값과 섞지 않는다).
      3) 환산도 못 하면(순이익·주식 수 없음, 최신 분기 주식 수 없음, 1년 전 분기 없음, 주식 수 급변) 모두 None
         — 연간 EPS 로 대신하지 않는다."""
    import krfin
    out = {"q_growth": None, "q_eps_note": None, "q_growth_prev": None, "q_eps_derived": None}
    q = _stmt_row(stmt, EPS_KEYS)
    if q is not None and len(q) >= EPS_QUARTERS:
        out["q_growth"], out["q_eps_note"] = krfin.growth_note(float(q.iloc[-1]), float(q.iloc[-EPS_QUARTERS]))
        if len(q) > EPS_QUARTERS:
            out["q_growth_prev"] = krfin.growth_note(float(q.iloc[-2]), float(q.iloc[-EPS_QUARTERS - 1]))[0]
        return out
    tab, label = derived_eps(stmt)
    ni = _stmt_row(stmt, NI_KEYS)
    if tab is None or ni is None or tab.index[-1] != ni.index[-1]:
        return out        # 순이익이 있는 최신 분기에 주식 수가 없다 (실데이터 PHM) → 한 분기 전 값을 최신인 것처럼 내지 않는다
    cur = _derived_growth(tab, -1)
    if cur is None:
        return out
    out["q_growth"], out["q_eps_note"] = cur
    out["q_eps_derived"] = f"순이익÷{label}"
    prev = _derived_growth(tab, -2)
    if prev is not None:
        out["q_growth_prev"] = prev[0]
    return out


def derived_mark(row, short: bool = False) -> str:
    """환산 EPS 표시 문구 (환산이 아니면 빈 문자열). 화면·사유에 그대로 붙인다."""
    how = (row or {}).get("q_eps_derived")
    if not isinstance(how, str) or not how:
        return ""
    return "환산" if short else f"환산 EPS({how} · 발표값 아님)"


def _fundamentals_yahoo(ticker: str):
    import krfin
    import ydata
    lz = ydata.Lazy(ticker)            # 손익계산서·기업 정보는 저장해 둔 것이 유효하면 재사용
    res = {"q_growth": None, "q_eps_note": None, "q_growth_prev": None, "q_eps_derived": None,
           "a_growth": None, "a_eps_note": None,
           "ni_q_growth": None, "ni_q_note": None, "ni_a_growth": None, "rev_growth": None,
           "eps_est_growth": None, "inst": None, "name": None, "sector": None,
           "target_price": None, "fin_src": "Yahoo"}
    try:
        qs = ydata.q_income(ticker, lz)
        res.update(quarterly_eps_growth(qs))       # 발표 EPS 행이 없으면 환산 EPS(순이익 ÷ 주식 수) — q_eps_derived 로 표시
        n = _stmt_row(qs, NI_KEYS)
        if n is not None and len(n) >= 5:
            res["ni_q_growth"], res["ni_q_note"] = krfin.growth_note(float(n.iloc[-1]), float(n.iloc[-5]))
    except Exception:  # noqa: BLE001
        pass
    try:
        ys = ydata.a_income(ticker, lz)
        a = _stmt_row(ys, EPS_KEYS)
        if a is not None:
            vals = [float(x) for x in a.values]
            res["a_growth"], res["a_eps_note"] = krfin.annual_growth(vals), krfin.annual_note(vals)
        n = _stmt_row(ys, NI_KEYS)
        if n is not None:
            res["ni_a_growth"] = krfin.annual_growth([float(x) for x in n.values])
    except Exception:  # noqa: BLE001
        pass
    try:
        info = ydata.info(ticker, lz) or {}
        # earningsQuarterlyGrowth 는 '순이익' 증가율 → EPS(C) 대신 쓰지 않고 순이익 칸만 보충
        if res["ni_q_growth"] is None and info.get("earningsQuarterlyGrowth") is not None:
            res["ni_q_growth"] = float(info["earningsQuarterlyGrowth"])
        if info.get("revenueGrowth") is not None:
            res["rev_growth"] = float(info["revenueGrowth"])
        if info.get("heldPercentInstitutions") is not None:
            res["inst"] = float(info["heldPercentInstitutions"])
        fe, te = info.get("forwardEps"), info.get("trailingEps")
        if fe is not None and te is not None:
            res["eps_est_growth"] = _growth(float(fe), float(te))
        if info.get("targetMeanPrice"):
            res["target_price"] = float(info["targetMeanPrice"])
        res["sector"] = info.get("sector")
        res["name"] = info.get("shortName") or info.get("longName")
    except Exception:  # noqa: BLE001
        pass
    return res


def fundamentals(ticker: str):
    """국장(.KS/.KQ)은 네이버 우선 → 빈 값만 Yahoo 로 보충. 미장은 Yahoo."""
    if ticker.endswith((".KS", ".KQ")):
        import krfin
        res = krfin.fundamentals_kr(ticker[:6])
        # 네이버에 EPS 가 없을 때만 Yahoo 의 'EPS' 로 보충 (순이익 증가율로 대체하지 않음)
        no_q = res.get("q_growth") is None and res.get("q_eps_note") is None
        if no_q or (res.get("a_growth") is None and res.get("a_eps_note") is None):
            y = _fundamentals_yahoo(ticker)
            if y.get("q_eps_derived") and not no_q:
                # Yahoo 분기 값이 환산 EPS 인데 네이버에 발표 EPS 가 있다 → 분기 칸은 네이버 값만 쓴다
                # (환산한 증가율을 발표값·라벨 옆에 끼워 넣거나, 발표값에 '환산' 표시가 붙지 않게)
                y = {k: v for k, v in y.items() if k not in ("q_growth", "q_eps_note", "q_growth_prev", "q_eps_derived")}
            for k, v in y.items():
                if res.get(k) is None and v is not None and k not in ("fin_src", "name"):
                    res[k] = v
                    res["fin_src"] = "네이버+Yahoo"
        return res
    return _fundamentals_yahoo(ticker)


def fetch_fundamentals(tickers, workers=8, progress=None):
    out = {}
    with ThreadPoolExecutor(max_workers=workers) as ex:
        futs = {ex.submit(fundamentals, t): t for t in tickers}
        for i, f in enumerate(as_completed(futs), 1):
            t = futs[f]
            try:
                out[t] = f.result()
            except Exception:  # noqa: BLE001
                out[t] = {}
            if progress:
                progress(i, len(futs))
    return out


# ======================================================================
# 점수화
# ======================================================================
def _flag(ok):
    return "–" if ok is None else ("O" if ok else "X")


def score_leader(r: dict, m_score: float):
    """현재 주도주 점수 (100점 만점) + 항목별 O/X + 점수 내역."""
    pts, flags = {}, {}
    qg, ag = r.get("q_growth"), r.get("a_growth")
    # C (20)
    # C·A 는 EPS 증가율만 사용 (순이익 대체 금지). 흑자전환·적자지속은 증가율이 아니므로 충족으로 보지 않음(X)
    qn, an = r.get("q_eps_note"), r.get("a_eps_note")
    qg = None if _nan(qg) else qg
    ag = None if _nan(ag) else ag
    pts["C"] = 0 if qg is None else 20 if qg >= 0.25 else 10 if qg >= 0.15 else 0
    flags["C"] = _flag(qg >= 0.25) if qg is not None else ("X" if qn in ("흑자전환", "적자지속") else _flag(None))
    # A (15)
    pts["A"] = 0 if ag is None else 15 if ag >= 0.25 else 8 if ag >= 0.10 else 0
    flags["A"] = _flag(ag >= 0.25) if ag is not None else ("X" if an in ("흑자전환", "적자지속") else _flag(None))
    # N (15)
    fh = r["from_high"]
    pts["N"] = 15 if fh >= -0.05 else 10 if fh >= -0.10 else 5 if fh >= -0.15 else 0
    flags["N"] = _flag(fh >= -0.15)
    # S (10)
    pts["S"] = (6 if r["ud_ratio"] >= 1.2 else 3 if r["ud_ratio"] >= 1.0 else 0) + (4 if r["vol_surge"] >= 1.5 else 0)
    flags["S"] = _flag(r["ud_ratio"] >= 1.0)
    # L (25)
    rs = r.get("rs") or 0
    pts["L"] = 25 if rs >= 90 else 18 if rs >= 80 else 10 if rs >= 70 else 0
    flags["L"] = _flag(rs >= 80)
    # I (5) — 미장: 기관 보유비율 / 국장: 외국인 보유율 + 최근 외국인·기관 순매수
    inst, flow = r.get("inst"), r.get("flow_net")
    if r.get("market") == "US":
        pts["I"] = 0 if inst is None else 5 if 0.2 <= inst <= 0.9 else 2
        flags["I"] = _flag(None if inst is None else inst >= 0.2)
    else:
        ok = None
        pts["I"] = 0
        if inst is not None or flow is not None:
            pts["I"] = (3 if (inst or 0) >= 0.10 else 1) + (2 if (flow or 0) > 0 else 0)
            ok = pts["I"] >= 4 or (flow or 0) > 0
        flags["I"] = _flag(ok)
    # M (10)
    pts["M"] = round(10 * m_score)
    flags["M"] = _flag(m_score >= 0.8)
    total = sum(pts.values())
    mark = derived_mark(r)                         # C 를 환산 EPS(순이익 ÷ 주식 수)로 계산했으면 점수 내역에 밝힌다
    flags["score_detail"] = (" ".join(f"{k}{v}" + ("※" if mark and k == "C" else "") for k, v in pts.items())
                             + f" = {total}" + (f" · ※C: {mark}" if mark else ""))
    return float(total), flags


def score_turnaround(r: dict, m_score: float):
    """추세전환 점수 (100점 만점) + 발생한 신호 목록."""
    s, sig = 0.0, []
    if r["gc_days"] is not None:
        s += 20; sig.append(f"골든크로스 {r['gc_days']}일전")
    if r["p200_days"] is not None:
        s += 15; sig.append(f"200일선 돌파 {r['p200_days']}일전")
    if r["ma50_turn"]:
        s += 10; sig.append("50일선 상승전환")
    if r["breakout"]:
        s += 20; sig.append(f"베이스 돌파(거래량 {r['vol_surge']:.1f}배)")
    d_rs = (r.get("rs") or 0) - (r.get("rs_1m") or 0)
    if d_rs >= 15:
        s += 15; sig.append(f"RS 급등 +{d_rs}")
    elif d_rs >= 8:
        s += 8; sig.append(f"RS 상승 +{d_rs}")
    qg, qp = r.get("q_growth"), r.get("q_growth_prev")
    qg = None if _nan(qg) else qg
    qp = None if _nan(qp) else qp
    if qg is not None and qg > 0 and (qp is None or qg > qp):
        s += 10; sig.append("EPS 가속" if qp is not None else "EPS 증가")
    elif r.get("q_eps_note") == "흑자전환":
        s += 10; sig.append("EPS 흑자전환")
    if r["ud_ratio"] >= 1.1:
        s += 5; sig.append("매집 거래량")
    if (r.get("flow_net") or 0) > 0:
        sig.append(f"외국인·기관 순매수({r.get('flow_days')})")
    s += 5 * m_score
    return round(s, 1), ", ".join(sig)


# ======================================================================
# 전체 실행
# ======================================================================
def rs_from_ref(raw, region: str):
    ref = RS_REF.get(region)
    if ref is None or len(ref) < 20 or raw is None or np.isnan(raw):
        return None
    return int(max(1, min(99, round(np.searchsorted(ref, raw) / len(ref) * 99))))


def run_scan(universe: list[dict], bench: dict[str, pd.DataFrame], *, top_n=30,
             log=print, progress=None, fundamentals_fn=None, prices=None, store: dict | None = None,
             rs90: list | None = None):
    """universe: [{ticker, code, name, market}], 반환: (leaders_df, turnaround_df)
    rs90 에 리스트를 주면, 분석한 후보 전체(점수 상위로 자르기 전)를 거기에 담는다 → buypoint.rs90_table 로 'RS 90↑' 표를 만든다."""
    fundamentals_fn = fundamentals_fn or fetch_fundamentals
    meta = {u["ticker"]: u for u in universe}

    if prices is None:
        log(f"가격 데이터 다운로드 중... ({len(universe)}종목)")
        prices = download_prices(list(meta), log=log,
                                 progress=(lambda a, b: progress("가격", a, b)) if progress else None)
    log(f"  유효 가격 데이터: {len(prices)}종목")
    if store is not None:
        store.update(prices)

    rows = []
    for t, df in prices.items():
        try:
            tech = technicals(df)
        except Exception:  # noqa: BLE001
            continue
        mk = meta[t]["market"]
        if tech["value50"] < MIN_VALUE.get(mk, 0) or np.isnan(tech["rs_raw"]):
            continue
        rows.append({**meta[t], **tech})
    # RS 등급은 시장별(국장/미장) 유니버스 내에서 계산
    for grp in ("KR", "US"):
        sub = [r for r in rows if (r["market"] == "US") == (grp == "US")]
        if sub:
            add_rs_rating(sub)
            if len(sub) >= 50:
                RS_REF[grp] = np.sort(np.array([r["rs_raw"] for r in sub], dtype=float))
    log(f"  유동성 필터 통과: {len(rows)}종목")

    markets = {mk: market_direction(bench.get(mk), region=region_of_index(mk)) for mk in ("KOSPI", "KOSDAQ", "US")}
    m_scores = {mk: m["score"] for mk, m in markets.items()}

    # --- 1차(기술적) 후보 선별
    lead_c = [r for r in rows if r["price"] > r["ma50"] > r["ma200"] and r["from_high"] >= -0.25
              and (r.get("rs") or 0) >= 70]
    lead_c.sort(key=lambda r: (r.get("rs") or 0), reverse=True)
    # RS 높은 순으로 3배수까지 + 그 밖의 RS 90↑ 종목은 빠짐없이 (🏅 RS 90↑ 탭이 점수와 무관하게 전부 보여 주도록)
    lead_c = lead_c[: top_n * 3] + [r for r in lead_c[top_n * 3:] if (r.get("rs") or 0) >= buypoint.RS90]

    turn_c = []
    for r in rows:
        if not (r["was_down"] and r["price"] > r["ma50"]):
            continue
        if not (r["gc_days"] is not None or r["p200_days"] is not None
                or r["ma50_turn"] or r["breakout"]):
            continue
        turn_c.append(r)
    turn_c.sort(key=lambda r: ((r.get("rs") or 0) - (r.get("rs_1m") or 0)), reverse=True)
    turn_c = turn_c[: top_n * 3]
    log(f"  1차 후보: 주도주 {len(lead_c)} / 추세전환 {len(turn_c)}")

    # --- 재무 데이터
    need = list(dict.fromkeys([r["ticker"] for r in lead_c + turn_c]))
    log(f"재무·수급 데이터 조회 중... ({len(need)}종목, 국장=네이버 / 미장=Yahoo)")
    fund = fundamentals_fn(need, progress=(lambda a, b: progress("재무", a, b)) if progress else None)

    def merge(r):
        f = fund.get(r["ticker"], {})
        out = {**r, **{k: v for k, v in f.items() if k != "name"}}
        if r["market"] == "US" and f.get("name") and out["name"] == out["ticker"]:
            out["name"] = f["name"]
        return out

    leaders = []
    for r in map(merge, lead_c):
        sc, flags = score_leader(r, m_scores.get(r["market"], 0.5))
        leaders.append({**r, "score": sc, "cs_score": sc, **flags})
    turns = []
    for r in map(merge, turn_c):
        sc, sig = score_turnaround(r, m_scores.get(r["market"], 0.5))
        cs, flags = score_leader(r, m_scores.get(r["market"], 0.5))   # 매수 시점 탭은 CAN SLIM 점수로 통일
        turns.append({**r, **flags, "score": sc, "cs_score": cs, "signals": sig})

    buypoint.annotate(leaders, prices, markets, bench)
    buypoint.annotate(turns, prices, markets, bench)
    stamp_rows(leaders + turns, prices)
    if rs90 is not None:
        rs90.extend(leaders + turns)
    ldf = pd.DataFrame(leaders)
    tdf = pd.DataFrame(turns)
    if not ldf.empty:
        ldf = ldf.sort_values(["score", "rs"], ascending=False).head(top_n).reset_index(drop=True)
    if not tdf.empty:
        tdf = tdf.sort_values("score", ascending=False).head(top_n).reset_index(drop=True)
    log("완료")
    return ldf, tdf


def evaluate(items: list[dict], bench: dict, *, prices: dict | None = None, with_fund=True,
             log=print, fundamentals_fn=None):
    """관심종목처럼 몇 개 종목만 따로 평가 (기술·재무·CAN SLIM 점수·매수 시점).
    RS 등급은 최근 스캔의 같은 지역 분포 기준."""
    meta = {u["ticker"]: u for u in items}
    if prices is None:
        prices = download_prices(list(meta), log=log)
    markets = {mk: market_direction(bench.get(mk), region=region_of_index(mk)) for mk in ("KOSPI", "KOSDAQ", "US")}
    rows = []
    for t, u in meta.items():
        df = prices.get(t)
        if df is None:
            rows.append({**u, "bp_status": "데이터 부족", "action": "-", "bp_rank": 9})
            continue
        r = {**u, **technicals(df)}
        r["rs"] = rs_from_ref(r["rs_raw"], "US" if u["market"] == "US" else "KR")
        rows.append(r)
    ok = [r for r in rows if "price" in r]
    if with_fund and ok:
        fund = (fundamentals_fn or fetch_fundamentals)([r["ticker"] for r in ok])
        for r in ok:
            f = fund.get(r["ticker"], {})
            r.update({k: v for k, v in f.items() if k != "name"})
            if r["name"] == r["ticker"] and f.get("name"):
                r["name"] = f["name"]
    for r in ok:
        sc, flags = score_leader(r, markets.get(r["market"], {}).get("score", 0.5))
        r.update(score=sc, cs_score=sc, **flags)
    buypoint.annotate(ok, prices, markets, bench)
    stamp_rows(ok, prices)
    return pd.DataFrame(rows), prices


def stamp_rows(rows, prices, fetched_at=None):
    """각 행에 데이터 기준 시각(마지막 일봉 날짜·장중 여부·조회 시각) 기록."""
    import datetime as _dt
    import session
    fetched_at = fetched_at or _dt.datetime.now()
    for r in rows:
        df = prices.get(r["ticker"])
        if df is not None and len(df):
            r["data_time"] = session.data_stamp(session.region_of(r["market"]), df.index[-1], fetched_at)
