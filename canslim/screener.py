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

import math
from concurrent.futures import ThreadPoolExecutor, as_completed

import numpy as np
import pandas as pd

import buypoint

MIN_BARS = 260           # 약 1년 이상의 일봉 필요
MIN_VALUE = {"US": 5e6, "KOSPI": 1e9, "KOSDAQ": 1e9}  # 50일 평균 거래대금 하한 ($ / 원)


def _nan(x):
    return x is None or (isinstance(x, float) and math.isnan(x))


# ======================================================================
# 데이터 다운로드
# ======================================================================
def download_prices(tickers, period="2y", chunk=80, progress=None, log=print):
    import yfinance as yf
    out: dict[str, pd.DataFrame] = {}
    tickers = list(dict.fromkeys(tickers))
    for i in range(0, len(tickers), chunk):
        part = tickers[i:i + chunk]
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
        if progress:
            progress(min(i + chunk, len(tickers)), len(tickers))
    return out


# ======================================================================
# M : 시장 방향
# ======================================================================
FTD_GAIN = 0.0125   # 팔로스루 데이 최소 상승률


def rally_status(df: pd.DataFrame):
    """오닐식 바닥 반등 판정.
    최근 60일 최저점(고점 대비 7% 이상 하락) 이후 첫 상승일 = 반등 시도 1일째.
    4일째 이후 지수가 +1.25% 이상 오르고 거래량이 전날보다 늘면 = 팔로스루 데이(상승 전환 확인).
    반환: None | {"kind": "ftd"|"rally", "day": n, "ftd_ago": n}
    """
    c = df["Close"].astype(float).values
    v = df["Volume"].astype(float).fillna(0).values if "Volume" in df else np.zeros(len(c))
    t = len(c) - 1
    w0 = max(0, t - 59)
    lo = w0 + int(np.argmin(c[w0:]))
    peak = c[max(0, lo - 120):lo + 1].max()
    if c[lo] / peak - 1 > -0.07 or lo == t:
        return None
    day1 = next((j for j in range(lo + 1, t + 1) if c[j] > c[j - 1]), None)
    if day1 is None:
        return None
    has_vol = v[-30:].sum() > 0
    for k in range(day1 + 3, t + 1):
        if c[k] / c[k - 1] - 1 >= FTD_GAIN and (not has_vol or v[k] > v[k - 1]):
            if t - k <= 30:
                return {"kind": "ftd", "day": k - day1 + 1, "ftd_ago": t - k}
            return None
    return {"kind": "rally", "day": t - day1 + 1}


def market_direction(df: pd.DataFrame | None):
    if df is None or len(df) < 200:
        return {"state": "알수없음", "score": 0.5, "text": "데이터 없음", "buy_ok": False}
    c = df["Close"]
    ma50, ma200 = c.rolling(50).mean(), c.rolling(200).mean()
    last, m50, m200 = c.iloc[-1], ma50.iloc[-1], ma200.iloc[-1]
    m50_up = m50 > ma50.iloc[-11]
    # 최근 25거래일 '분배일' (거래량 증가 + 0.2% 이상 하락)
    dist = 0
    if "Volume" in df and df["Volume"].iloc[-30:].sum() > 0:
        chg = c.pct_change()
        vol_up = df["Volume"] > df["Volume"].shift(1)
        dist = int(((chg < -0.002) & vol_up).iloc[-25:].sum())
    if last > m50 > m200 and m50_up and dist < 6:
        state, score, ok = "상승 추세", 1.0, True
    else:
        rs = rally_status(df)
        if rs and rs["kind"] == "ftd":
            ago = "오늘" if rs["ftd_ago"] == 0 else f"{rs['ftd_ago']}일 전"
            state, score, ok = f"상승 전환 확인(팔로스루 {ago})", 0.8, True
        elif last > m200:
            state, score, ok = "조정/혼조", 0.5, False
        elif rs and rs["kind"] == "rally":
            state, score, ok = f"반등 시도 {rs['day']}일째", 0.2, False
        else:
            state, score, ok = "하락 추세", 0.0, False
    text = f"{state} | 지수 {last:,.2f}, 50일선 대비 {last / m50 - 1:+.1%}, 200일선 대비 {last / m200 - 1:+.1%}, 분배일 {dist}"
    return {"state": state, "score": score, "text": text, "buy_ok": ok}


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
    if _nan(new) or _nan(old):
        return None
    if old <= 0:
        return 1.0 if new > 0 else None  # 흑자전환 → +100% 로 간주
    return new / old - 1


def _eps_row(stmt: pd.DataFrame | None):
    if stmt is None or stmt.empty:
        return None
    for key in ("Diluted EPS", "Basic EPS", "Net Income", "Net Income Common Stockholders"):
        if key in stmt.index:
            s = pd.to_numeric(stmt.loc[key], errors="coerce").dropna()
            if len(s):
                return s.sort_index()  # 오래된 → 최신
    return None


def fundamentals(ticker: str):
    import yfinance as yf
    tk = yf.Ticker(ticker)
    res = {"q_growth": None, "q_growth_prev": None, "a_growth": None,
           "rev_growth": None, "inst": None, "name": None}
    try:
        q = _eps_row(tk.quarterly_income_stmt)
        if q is not None:
            if len(q) >= 5:
                res["q_growth"] = _growth(q.iloc[-1], q.iloc[-5])
            if len(q) >= 6:
                res["q_growth_prev"] = _growth(q.iloc[-2], q.iloc[-6])
    except Exception:  # noqa: BLE001
        pass
    try:
        a = _eps_row(tk.income_stmt)
        if a is not None and len(a) >= 2:
            n = min(3, len(a) - 1)
            new, old = a.iloc[-1], a.iloc[-1 - n]
            if old > 0 and new > 0:
                res["a_growth"] = (new / old) ** (1 / n) - 1
            else:
                res["a_growth"] = _growth(new, old)
    except Exception:  # noqa: BLE001
        pass
    try:
        info = tk.info or {}
        if res["q_growth"] is None and info.get("earningsQuarterlyGrowth") is not None:
            res["q_growth"] = float(info["earningsQuarterlyGrowth"])
        if res["a_growth"] is None and info.get("earningsGrowth") is not None:
            res["a_growth"] = float(info["earningsGrowth"])
        if info.get("revenueGrowth") is not None:
            res["rev_growth"] = float(info["revenueGrowth"])
        if info.get("heldPercentInstitutions") is not None:
            res["inst"] = float(info["heldPercentInstitutions"])
        res["name"] = info.get("shortName") or info.get("longName")
    except Exception:  # noqa: BLE001
        pass
    return res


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
    """현재 주도주 점수 (100점 만점)."""
    s, flags = 0.0, {}
    qg, ag = r.get("q_growth"), r.get("a_growth")
    # C (20)
    if qg is not None:
        s += 20 if qg >= 0.25 else 10 if qg >= 0.15 else 0
    flags["C"] = _flag(None if qg is None else qg >= 0.25)
    # A (15)
    if ag is not None:
        s += 15 if ag >= 0.25 else 8 if ag >= 0.10 else 0
    flags["A"] = _flag(None if ag is None else ag >= 0.25)
    # N (15)
    fh = r["from_high"]
    s += 15 if fh >= -0.05 else 10 if fh >= -0.10 else 5 if fh >= -0.15 else 0
    flags["N"] = _flag(fh >= -0.15)
    # S (10)
    s += 6 if r["ud_ratio"] >= 1.2 else 3 if r["ud_ratio"] >= 1.0 else 0
    s += 4 if r["vol_surge"] >= 1.5 else 0
    flags["S"] = _flag(r["ud_ratio"] >= 1.0)
    # L (25)
    rs = r.get("rs") or 0
    s += 25 if rs >= 90 else 18 if rs >= 80 else 10 if rs >= 70 else 0
    flags["L"] = _flag(rs >= 80)
    # I (5)
    inst = r.get("inst")
    if inst is not None:
        s += 5 if 0.2 <= inst <= 0.9 else 2
    flags["I"] = _flag(None if inst is None else inst >= 0.2)
    # M (10)
    s += 10 * m_score
    flags["M"] = _flag(m_score >= 0.8)
    return round(s, 1), flags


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
    if qg is not None and qg > 0 and (qp is None or qg > qp):
        s += 10; sig.append("EPS 가속" if qp is not None else "EPS 증가")
    if r["ud_ratio"] >= 1.1:
        s += 5; sig.append("매집 거래량")
    s += 5 * m_score
    return round(s, 1), ", ".join(sig)


# ======================================================================
# 전체 실행
# ======================================================================
def run_scan(universe: list[dict], bench: dict[str, pd.DataFrame], *, top_n=30,
             log=print, progress=None, fundamentals_fn=None, prices=None):
    """universe: [{ticker, code, name, market}], 반환: (leaders_df, turnaround_df)"""
    fundamentals_fn = fundamentals_fn or fetch_fundamentals
    meta = {u["ticker"]: u for u in universe}

    if prices is None:
        log(f"가격 데이터 다운로드 중... ({len(universe)}종목)")
        prices = download_prices(list(meta), log=log,
                                 progress=(lambda a, b: progress("가격", a, b)) if progress else None)
    log(f"  유효 가격 데이터: {len(prices)}종목")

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
    log(f"  유동성 필터 통과: {len(rows)}종목")

    markets = {mk: market_direction(bench.get(mk)) for mk in ("KOSPI", "KOSDAQ", "US")}
    m_scores = {mk: m["score"] for mk, m in markets.items()}

    # --- 1차(기술적) 후보 선별
    lead_c = [r for r in rows if r["price"] > r["ma50"] > r["ma200"] and r["from_high"] >= -0.25
              and (r.get("rs") or 0) >= 70]
    lead_c.sort(key=lambda r: (r.get("rs") or 0), reverse=True)
    lead_c = lead_c[: top_n * 3]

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
    log(f"재무 데이터(EPS·기관) 조회 중... ({len(need)}종목)")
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
        leaders.append({**r, "score": sc, **flags})
    turns = []
    for r in map(merge, turn_c):
        sc, sig = score_turnaround(r, m_scores.get(r["market"], 0.5))
        turns.append({**r, "score": sc, "signals": sig})

    buypoint.annotate(leaders, prices, markets)
    buypoint.annotate(turns, prices, markets)
    ldf = pd.DataFrame(leaders)
    tdf = pd.DataFrame(turns)
    if not ldf.empty:
        ldf = ldf.sort_values(["score", "rs"], ascending=False).head(top_n).reset_index(drop=True)
    if not tdf.empty:
        tdf = tdf.sort_values("score", ascending=False).head(top_n).reset_index(drop=True)
    log("완료")
    return ldf, tdf
