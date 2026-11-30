"""실적 모멘텀 스크리너 — 엔진.

1) AAII '실적 전망치 5% 상향' 조건 (통과/탈락)
   - 올해(FY1)와 내년(FY2) 컨센서스 EPS 가 30일 전보다 각각 +5% 이상
   - 최근 30일간 EPS 전망치를 하향한 애널리스트 0명 (기본: 올해·내년 모두)
   - 전망 애널리스트 5명 이상
2) 실적 모멘텀 점수 (100점)
   전망치 상향 30 · 분기 EPS 성장·가속 20 · 어닝서프라이즈 20 · 상대강도 15 · 밸류에이션 10 · 현금흐름·재무 5
   배점은 학술 연구(전망치 수정 모멘텀, PEAD, 가격 모멘텀)를 근거로 한 '초기 설계값'이며,
   과거 시점별 전망치 데이터가 없어 백테스트로 최적화한 값이 아니다. (간이 검증·스냅샷 누적 기능 제공)

데이터: Yahoo Finance (전망치 추세·수정 건수·애널리스트 수·서프라이즈·밸류·재무), 국장 실적은 네이버 증권.
"""
from __future__ import annotations

import datetime as dt
import json
import os
import time
from concurrent.futures import ThreadPoolExecutor, as_completed

import numpy as np
import pandas as pd

AAII_DEFAULT = {"min_rev": 0.05, "min_analysts": 5, "down_scope": "both"}   # down_scope: "both" | "fy1"
TREND_DEFAULT = {"trend_on": False, "above_200": True, "min_rs": 70}       # 주가 추세 조건 (선택)


def _num(x):
    try:
        v = float(x)
        return None if np.isnan(v) else v
    except (TypeError, ValueError):
        return None


def _get(df, row, col):
    try:
        return _num(df.loc[row, col])
    except Exception:  # noqa: BLE001
        return None


def _missing(x):
    return x is None or (isinstance(x, float) and np.isnan(x))


# ======================================================================
# 데이터 수집
# ======================================================================
def _yahoo_frames(ticker, retries=3):
    import yfinance as yf
    last_err = None
    for k in range(retries):
        try:
            tk = yf.Ticker(ticker)
            tr, rv, ee = tk.eps_trend, tk.eps_revisions, tk.earnings_estimate
            eh = tk.earnings_history
            info = tk.info or {}
            # 전망치도 기본 정보도 비어 있으면 '데이터 없음'이 아니라 요청 제한·차단으로 본다
            empty = (tr is None or tr.empty or "current" not in tr.columns) and len(info) <= 2
            if empty:
                if k < retries - 1:
                    time.sleep(2 + 3 * k)
                    continue
                raise RuntimeError("Yahoo 응답 없음 (요청 제한·일시 차단 가능성)")
            return tk, tr, rv, ee, eh, info
        except Exception as e:  # noqa: BLE001
            last_err = e
            time.sleep(2 + 3 * k)
    raise RuntimeError(str(last_err)[:120] if last_err else "데이터 없음")


def fetch_one(ticker: str, market: str):
    """한 종목의 전망치·서프라이즈·밸류·재무·실적성장. 실패하면 {'error': ...}."""
    import krfin
    import screener
    rec = {"ticker": ticker}
    try:
        tk, tr, rv, ee, eh, info = _yahoo_frames(ticker)
    except Exception as e:  # noqa: BLE001
        return {**rec, "error": str(e)}
    for per, tag in (("0y", "fy1"), ("+1y", "fy2")):
        rec[f"{tag}_eps"] = _get(tr, per, "current")
        for lag, key in (("7daysAgo", "7d"), ("30daysAgo", "30d"), ("60daysAgo", "60d"), ("90daysAgo", "90d")):
            rec[f"{tag}_eps_{key}"] = _get(tr, per, lag)
        rec[f"{tag}_up30"] = _get(rv, per, "upLast30days")
        rec[f"{tag}_down30"] = _get(rv, per, "downLast30days")
        rec[f"{tag}_analysts"] = _get(ee, per, "numberOfAnalysts")
        rec[f"{tag}_growth"] = _get(ee, per, "growth")
    # 어닝서프라이즈 (최근 4개 분기)
    if eh is not None and not eh.empty and "surprisePercent" in eh.columns:
        s = pd.to_numeric(eh["surprisePercent"], errors="coerce").dropna()
        try:
            s = s.sort_index()
        except Exception:  # noqa: BLE001
            pass
        if len(s):
            rec["surprise_last"] = float(s.iloc[-1])
            rec["surprise_quarter"] = str(s.index[-1])[:10]
            rec["surprise_beats"] = int((s.iloc[-4:] > 0).sum())
            rec["surprise_n"] = int(len(s.iloc[-4:]))
    # 밸류·재무
    for k_in, k_out in (("forwardPE", "fwd_pe"), ("freeCashflow", "fcf"), ("operatingCashflow", "ocf"),
                        ("debtToEquity", "de_ratio"), ("marketCap", "mcap"), ("totalCash", "cash"),
                        ("totalDebt", "debt")):
        rec[k_out] = _num(info.get(k_in))
    rec["sector"] = info.get("sector")
    rec["target_mean"] = _num(info.get("targetMeanPrice"))
    rec["target_n"] = _num(info.get("numberOfAnalystOpinions"))
    rec["yname"] = info.get("shortName") or info.get("longName")
    # 실제 분기 EPS 성장 (C 와 같은 기준: EPS 만, 흑자전환은 증가율로 보지 않음)
    if market != "US":
        k = krfin.fundamentals_kr(ticker[:6])
        for f in ("q_growth", "q_eps_note", "q_growth_prev", "a_growth", "a_eps_note"):
            rec[f] = k.get(f)
        rec["eps_src"] = "네이버"
    else:
        try:
            q = screener._stmt_row(tk.quarterly_income_stmt, screener.EPS_KEYS)
            if q is not None and len(q) >= 5:
                rec["q_growth"], rec["q_eps_note"] = krfin.growth_note(float(q.iloc[-1]), float(q.iloc[-5]))
            if q is not None and len(q) >= 6:
                rec["q_growth_prev"] = krfin.growth_note(float(q.iloc[-2]), float(q.iloc[-6]))[0]
            a = screener._stmt_row(tk.income_stmt, screener.EPS_KEYS)
            if a is not None:
                vals = [float(x) for x in a.values]
                rec["a_growth"], rec["a_eps_note"] = krfin.annual_growth(vals), krfin.annual_note(vals)
        except Exception:  # noqa: BLE001
            pass
        rec["eps_src"] = "Yahoo"
    return rec


def _fetch_pass(items, workers, progress, out, fetch=None):
    fetch = fetch or fetch_one
    with ThreadPoolExecutor(max_workers=workers) as ex:
        futs = {ex.submit(fetch, u["ticker"], u["market"]): u["ticker"] for u in items}
        for i, f in enumerate(as_completed(futs), 1):
            t = futs[f]
            try:
                out[t] = f.result()
            except Exception as e:  # noqa: BLE001
                out[t] = {"ticker": t, "error": str(e)[:80]}
            if progress:
                progress(i, len(futs))


def fetch_all(items: list[dict], workers=6, progress=None, log=print, retry_wait=15, fetch=None):
    """전체 조회 → 실패 종목만 잠시 쉬었다가 천천히(동시 2개) 한 번 더 조회.
    그래도 실패한 종목은 결과에서 '조회 실패'로 표시된다 (조용히 빠지지 않게)."""
    out = {}
    _fetch_pass(items, workers, progress, out, fetch)
    failed = [u for u in items if out.get(u["ticker"], {}).get("error")]
    if failed:
        log(f"  전망치 조회 실패 {len(failed)}종목 → {retry_wait}초 뒤 천천히 다시 조회")
        time.sleep(retry_wait)
        _fetch_pass(failed, 2, None, out, fetch)
        still = [u["ticker"] for u in failed if out.get(u["ticker"], {}).get("error")]
        log(f"  재조회 성공 {len(failed) - len(still)}종목, 최종 실패 {len(still)}종목"
            + (f": {', '.join(still[:15])}{' …' if len(still) > 15 else ''}" if still else ""))
    return out


# ======================================================================
# 지표 계산
# ======================================================================
def revision(cur, ago):
    """컨센서스 변화율. 과거 값이 0 이하(적자 전망)면 비율로 계산하지 않는다(None)."""
    if _missing(cur) or _missing(ago) or ago <= 0:
        return None
    return cur / ago - 1


def add_metrics(r: dict):
    r["fy1_rev30"] = revision(r.get("fy1_eps"), r.get("fy1_eps_30d"))
    r["fy2_rev30"] = revision(r.get("fy2_eps"), r.get("fy2_eps_30d"))
    an = [x for x in (r.get("fy1_analysts"), r.get("fy2_analysts")) if not _missing(x)]
    r["analysts"] = max(an) if an else None
    ups = [x for x in (r.get("fy1_up30"), r.get("fy2_up30")) if not _missing(x)]
    dns = [x for x in (r.get("fy1_down30"), r.get("fy2_down30")) if not _missing(x)]
    r["up30"] = sum(ups) if ups else None
    r["down30"] = sum(dns) if dns else None          # 데이터가 없으면 0(하향 없음)으로 보지 않는다
    denom = sum(x for x in (r.get("fy1_analysts"), r.get("fy2_analysts")) if not _missing(x))
    r["up_ratio"] = r["up30"] / denom if denom and r["up30"] is not None else None
    # forward PEG = (주가 / 올해 예상 EPS) ÷ 내년 예상 EPS 성장률(%)
    price, e1, e2 = r.get("price"), r.get("fy1_eps"), r.get("fy2_eps")
    if not _missing(price) and not _missing(e1) and not _missing(e2) and e1 > 0 and e2 > e1:
        pe = price / e1
        g = (e2 / e1 - 1) * 100
        r["fwd_pe_calc"], r["fwd_growth"], r["peg"] = pe, g / 100, pe / g
    else:
        r["fwd_pe_calc"] = price / e1 if not _missing(price) and not _missing(e1) and e1 > 0 else None
        r["fwd_growth"] = (e2 / e1 - 1) if not _missing(e1) and not _missing(e2) and e1 > 0 else None
        r["peg"] = None
    return r


# ======================================================================
# AAII 5% 상향 조건
# ======================================================================
def aaii_check(r: dict, p: dict | None = None):
    """반환 (통과 여부, {조건: True/False/None}, 탈락 사유 목록)."""
    p = {**AAII_DEFAULT, **(p or {})}
    th = p["min_rev"]
    c = {}
    r1, r2 = r.get("fy1_rev30"), r.get("fy2_rev30")
    c[f"올해 EPS 전망 +{th:.0%}↑"] = None if r1 is None else r1 >= th
    c[f"내년 EPS 전망 +{th:.0%}↑"] = None if r2 is None else r2 >= th
    d1, d2 = r.get("fy1_down30"), r.get("fy2_down30")
    if p["down_scope"] == "fy1":
        c["최근 30일 하향 0건"] = None if _missing(d1) else d1 == 0
    else:
        c["최근 30일 하향 0건"] = None if _missing(d1) or _missing(d2) else (d1 == 0 and d2 == 0)
    n = r.get("fy1_analysts")
    c[f"애널리스트 {p['min_analysts']}명↑"] = None if _missing(n) else n >= p["min_analysts"]
    fails = []
    for k, v in c.items():
        if v is None:
            fails.append(f"{k}: 데이터 없음")
        elif not v:
            fails.append(k)
    return (not fails), c, fails


# ======================================================================
# 주가 추세 조건 (선택) — 전망치가 올라도 주가가 무너지는 종목을 거르기 위한 옵션
# ======================================================================
def trend_check(r: dict, p: dict | None = None):
    """반환 (통과 여부, 탈락 사유 목록). 옵션이 꺼져 있으면 항상 통과."""
    p = {**TREND_DEFAULT, **(p or {})}
    if not p.get("trend_on"):
        return True, []
    fails = []
    if p.get("above_200"):
        a = r.get("above_200")
        if a is None or (isinstance(a, float) and np.isnan(a)):
            fails.append("200일선 데이터 없음")
        elif not a:
            fails.append("주가 < 200일선")
    m = int(p.get("min_rs") or 0)
    if m:
        rs = r.get("rs")
        if _missing(rs):
            fails.append("RS 데이터 없음")
        elif rs < m:
            fails.append(f"RS {int(rs)} < {m}")
    return (not fails), fails


def apply_rules(rows: list[dict], aaii: dict | None = None, trend: dict | None = None):
    """AAII 조건·추세 조건·커버리지 판정을 (재)적용해 정렬된 DataFrame 반환. 재조회 없이 조건만 바꿀 때도 사용."""
    aaii = {**AAII_DEFAULT, **(aaii or {})}
    out = []
    for r in rows:
        r = dict(r)
        ok, checks, fails = aaii_check(r, aaii)
        r["aaii_pass"], r["aaii_fail"] = ok, ", ".join(fails)
        r.update({f"chk_{i}": v for i, v in enumerate(checks.values())})
        t_ok, t_fails = trend_check(r, trend)
        r["trend_ok"], r["trend_fail"] = t_ok, ", ".join(t_fails)
        r["trend_on"] = bool((trend or {}).get("trend_on"))
        r["final_pass"] = ok and t_ok
        r["fetch_failed"] = bool(r.get("error"))
        r["covered"] = not _missing(r.get("analysts")) and r["analysts"] >= aaii["min_analysts"]
        r["rank_ok"] = r["covered"] and t_ok
        out.append(r)
    df = pd.DataFrame(out)
    if not df.empty:
        df = df.sort_values(["rank_ok", "score"], ascending=[False, False]).reset_index(drop=True)
    return df


# ======================================================================
# 실적 모멘텀 점수 (100점)
# ======================================================================
WEIGHTS = {"전망상향": 30, "EPS성장": 20, "서프라이즈": 20, "상대강도": 15, "밸류": 10, "재무": 5}


def _lin(x, full):
    """0 이하 0점, full 이상 1, 그 사이 선형"""
    if _missing(x) or x <= 0:
        return 0.0
    return min(x / full, 1.0)


def score(r: dict, min_analysts=5):
    """반환 (총점, 항목별 점수 dict, 내역 문자열)."""
    pts = {}
    # 1) 전망치 상향 (30): 크기 20 (올해·내년 각 10, +5%에서 만점) + 폭 10 (하향 0건 5, 상향 비율 50%에서 5)
    n = r.get("analysts")
    if _missing(n) or n < 3:                 # 커버리지가 너무 적으면 신뢰할 수 없음
        pts["전망상향"] = 0.0
    else:
        mag = 10 * _lin(r.get("fy1_rev30"), 0.05) + 10 * _lin(r.get("fy2_rev30"), 0.05)
        breadth = (5.0 if r.get("down30") == 0 else 0.0) + 5 * _lin(r.get("up_ratio"), 0.5)
        pts["전망상향"] = mag + breadth
    # 2) 분기 EPS 성장·가속 (20): 전년동기 대비 성장 12 + 가속 8
    qg = r.get("q_growth")
    qg = None if _missing(qg) else qg
    g = 0.0 if qg is None else 12.0 if qg >= 0.25 else 8.0 if qg >= 0.15 else 4.0 if qg > 0 else 0.0
    prev = r.get("q_growth_prev")
    prev = None if _missing(prev) else prev
    ann = r.get("a_growth")
    ann = None if _missing(ann) else ann
    acc = 0.0
    if qg is not None and qg > 0:
        if prev is not None:
            acc = 8.0 if qg > prev else 0.0          # 직전 분기 성장률보다 빨라짐
        elif ann is not None:
            acc = 8.0 if qg > ann else 0.0           # (직전 분기 비교 불가 시) 연간 성장률보다 빠름
    pts["EPS성장"] = g + acc
    # 3) 어닝서프라이즈 (20): 최근 분기 서프라이즈 12 + 최근 4분기 상회 횟수 ×2 (최대 8)
    s = r.get("surprise_last")
    s = None if _missing(s) else s
    sp = 0.0 if s is None else 12.0 if s >= 0.10 else 9.0 if s >= 0.05 else 6.0 if s >= 0.02 else 3.0 if s > 0 else 0.0
    beats = r.get("surprise_beats")
    pts["서프라이즈"] = sp + (0.0 if _missing(beats) else 2.0 * min(beats, 4))
    # 4) 상대강도 (15): RS 등급
    rs = r.get("rs")
    rs = None if _missing(rs) else rs
    pts["상대강도"] = 0.0 if rs is None else 15.0 if rs >= 90 else 12.0 if rs >= 80 else 9.0 if rs >= 70 \
        else 6.0 if rs >= 60 else 3.0 if rs >= 50 else 0.0
    # 5) 밸류에이션 (10): forward PEG (주가/올해 예상 EPS ÷ 내년 예상 성장률%)
    peg, pe = r.get("peg"), r.get("fwd_pe_calc")
    if _missing(peg) or _missing(pe) or pe > 100:
        pts["밸류"] = 0.0
    else:
        pts["밸류"] = 10.0 if peg <= 1 else 7.0 if peg <= 1.5 else 4.0 if peg <= 2 else 2.0 if peg <= 3 else 0.0
    # 6) 현금흐름·재무 (5): 잉여현금흐름 흑자 3 (없으면 영업현금흐름 흑자 2) + 부채비율 100% 미만 또는 순현금 2
    fcf, ocf, de = r.get("fcf"), r.get("ocf"), r.get("de_ratio")
    cf = 3.0 if (not _missing(fcf) and fcf > 0) else 2.0 if (_missing(fcf) and not _missing(ocf) and ocf > 0) else 0.0
    cash, debt = r.get("cash"), r.get("debt")
    lev = 2.0 if ((not _missing(de) and de < 100) or (not _missing(cash) and not _missing(debt) and cash > debt)) else 0.0
    pts["재무"] = cf + lev
    total = round(sum(pts.values()), 1)
    detail = " ".join(f"{k}{v:.0f}" for k, v in pts.items()) + f" = {total:.0f}"
    return total, pts, detail


# ======================================================================
# 손절·매도 가격 추천
# ======================================================================
STOP_ATR_MULT = 2.0              # 손절폭 = 2 × ATR(14) ...
STOP_MIN, STOP_MAX = 0.05, 0.10  # ... 단 -5% ~ -10% 사이로 제한
TARGET1 = 0.20                   # 1차 매도(익절) +20%


# ======================================================================
# 매수 타점 — '종목 추천'과 '즉시 매수'를 구분
# ======================================================================
OVERHEAT_10D = 0.15           # 최근 10거래일 +15% 이상 → 단기 과열
OVERHEAT_MA20 = 0.10          # 20일선보다 +10% 이상 위 → 단기 과열
SPIKE_RET, SPIKE_VOL, SPIKE_DAYS = 0.05, 2.0, 10   # 실적 발표 추정 반응: 하루 ±5%↑ & 거래량 2배↑ (최근 10거래일)
PULLBACK_BAND = 0.05          # 눌림목 매수 구간: 50일선 ~ +5%
STRUCT_BUF = 0.03             # 구조적 손절: 지지선(피벗·50일선) -3%
MAX_LOSS = 0.10               # 손절폭 상한 (-10%)
PRICED_IN_HIGH = 0.30         # 90일 주가 상승률 - 90일 전망 상향률 ≥ 30%p → 선반영 큼
VOLATILE_ATR = 0.06           # 하루 평균 변동(ATR) 6%↑ → 변동성 큼
NOW_BUY, WAIT = "🟢 즉시 매수 가능", "⏳ 대기"


def timing(df: pd.DataFrame, r: dict, region="US", bench_close=None, market: dict | None = None, now_utc=None):
    """매수 타점 판정. 반환 dict (verdict, verdict_reason, method, zone_lo/hi, entry/stop …)."""
    import buypoint
    out = {"verdict": WAIT}
    if df is None or len(df) < 220:
        out["verdict_reason"] = "가격 데이터 부족"
        return out
    c = df["Close"].astype(float)
    v = df["Volume"].astype(float).fillna(0) if "Volume" in df else pd.Series(0.0, index=c.index)
    price = float(c.iloc[-1])
    ma20, ma50, ma200 = c.iloc[-20:].mean(), c.iloc[-50:].mean(), c.iloc[-200:].mean()
    ma50_prev = c.iloc[-60:-10].mean()
    trend_ok = bool(price > ma50 > ma200)
    ret10 = price / c.iloc[-11] - 1
    ext20 = price / ma20 - 1
    overheated = bool(ret10 >= OVERHEAT_10D or ext20 >= OVERHEAT_MA20)
    # 실적 발표(추정) 반응: 최근 10거래일 중 하루 ±5%↑ & 거래량 50일 평균 2배↑
    vol50 = v.rolling(50).mean().shift(1)
    chg = c.pct_change()
    spikes = [i for i in range(len(c) - SPIKE_DAYS, len(c))
              if abs(chg.iloc[i]) >= SPIKE_RET and vol50.iloc[i] > 0 and v.iloc[i] >= SPIKE_VOL * vol50.iloc[i]]
    spike_up = spike_dn = None
    for i in spikes:
        txt = f"{c.index[i]:%m-%d} {chg.iloc[i]:+.0%} (거래량 {v.iloc[i] / vol50.iloc[i]:.1f}배)"
        if chg.iloc[i] > 0:
            spike_up = (len(c) - 1 - i, txt, float(c.iloc[i - 1]))
        else:
            spike_dn = (len(c) - 1 - i, txt)
    out.update(trend_ok=trend_ok, ret10=ret10, ext20=ext20, ma50=ma50, ma200=ma200,
               spike_txt=" / ".join(t for t in ((spike_up or (0, ""))[1], (spike_dn or (0, ""))[1]) if t) or "-")
    # 선반영: 90일 주가 상승률 vs 90일 EPS 전망 상향률
    p90 = c.asof(c.index[-1] - pd.Timedelta(days=90))
    ret90 = price / p90 - 1 if not _missing(p90) and p90 > 0 else None
    rev90 = revision(r.get("fy2_eps"), r.get("fy2_eps_90d"))
    if rev90 is None:
        rev90 = revision(r.get("fy1_eps"), r.get("fy1_eps_90d"))
    pi = None if ret90 is None or rev90 is None else ret90 - rev90
    out.update(ret90=ret90, rev90=rev90, priced_in=pi,
               priced_in_txt="-" if pi is None else ("선반영 큼" if pi >= PRICED_IN_HIGH else
                                                      "덜 반영" if pi <= -0.10 else "적정"))
    # 매수 구간
    bp = buypoint.analyze(df, region, bench_close, now_utc)
    st = bp.get("bp_status")
    zone = None
    if st == "매수 구간":
        piv = bp["pivot"]
        zone = ("돌파형(피벗 돌파)", piv, piv * 1.05, piv * (1 - STRUCT_BUF), True,
                f"{bp.get('pattern', '')} 피벗 {piv:,.2f} 거래량 동반 돌파 (+5% 이내)")
    elif trend_ok and ma50 > ma50_prev and 0 <= price / ma50 - 1 <= PULLBACK_BAND:
        zone = ("눌림목형(50일선)", ma50, ma50 * (1 + PULLBACK_BAND), ma50 * (1 - STRUCT_BUF), True,
                f"상승 추세 중 50일선 {ma50:,.2f} 부근 (0~+5%)")
    elif st in ("피벗 근접", "돌파(거래량 부족)", "피벗 위(돌파 미확인)", "베이스 형성 중") and bp.get("pivot"):
        piv = bp["pivot"]
        zone = ("돌파형(대기)", piv, piv * 1.05, piv * (1 - STRUCT_BUF), False,
                f"피벗 {piv:,.2f} 거래량 동반 돌파 시 ({bp.get('pattern', '')})")
    elif trend_ok:
        zone = ("눌림목형(대기)", ma50, ma50 * (1 + PULLBACK_BAND), ma50 * (1 - STRUCT_BUF), False,
                f"50일선 {ma50:,.2f} 부근으로 눌릴 때")
    blockers, cautions = [], []
    if not trend_ok:
        blockers.append("추세 미달(주가>50일선>200일선 아님)")
    if overheated:
        blockers.append(f"단기 과열(10일 {ret10:+.0%}, 20일선 대비 {ext20:+.0%})")
    if spike_up and (overheated or price >= spike_up[2] * 1.10):
        blockers.append(f"실적 발표(추정) 급등 {spike_up[0]}일 후 — 1~2주 정리 대기")
    if spike_dn:
        blockers.append(f"거래량 동반 급락 {spike_dn[0]}일 전 — 안정 대기")
    if zone is None:
        blockers.append("유효한 매수 구간 없음 (추세 회복·새 베이스 대기)")
    elif not zone[4]:
        blockers.append("매수 구간 밖 — " + zone[5])
    if pi is not None and pi >= PRICED_IN_HIGH:
        cautions.append(f"선반영 큼(90일 주가 {ret90:+.0%} vs 전망 {rev90:+.0%})")
    atr = r.get("atr_pct")
    if not _missing(atr) and atr >= VOLATILE_ATR:
        cautions.append(f"변동성 큼(하루 평균 {atr:.0%}) — 수량 축소")
    peg = r.get("peg")
    if not _missing(peg) and peg > 2:
        cautions.append(f"PEG {peg:.1f} 고평가")
    if market and not market.get("buy_ok", True):
        cautions.append(f"시장 {market.get('state')}")
    # 손절·목표 (매수 구간 기준)
    if zone:
        entry = price if zone[4] else zone[2]
        stop = max(zone[3], entry * (1 - MAX_LOSS))
        if zone[3] < entry * (1 - MAX_LOSS):
            cautions.append("지지선이 멀어 손절 -10%로 제한")
        out.update(method=zone[0], zone_lo=zone[1], zone_hi=zone[2], zone_note=zone[5],
                   timing_entry=entry, timing_stop=stop)
    else:
        out.update(method="-", zone_note="-")
    out["verdict"] = NOW_BUY if not blockers else WAIT
    out["verdict_reason"] = " / ".join(blockers) if blockers else ("매수 구간 안 · 추세 OK · 과열 아님 — " + zone[5])
    out["cautions"] = ", ".join(cautions) if cautions else "-"
    return out


def exit_plan(r: dict):
    """손절가·매도가와 보유 시 점검 신호.
    매수 타점(timing)이 계산돼 있으면 그 매수 구간 기준, 없으면 현재가 기준 변동성 손절."""
    price = r.get("price")
    if _missing(price) or price <= 0:
        return {}
    if not _missing(r.get("timing_entry")) and not _missing(r.get("timing_stop")):
        entry, stop = r["timing_entry"], r["timing_stop"]
        sp = 1 - stop / entry
    else:
        entry = price
        atr = r.get("atr_pct")
        sp = STOP_MAX if _missing(atr) else min(max(STOP_ATR_MULT * atr, STOP_MIN), STOP_MAX)
        stop = price * (1 - sp)
    t1 = entry * (1 + TARGET1)
    tm = r.get("target_mean")
    t_an = tm if not _missing(tm) and (r.get("target_n") or 0) >= 3 else None
    warn = []
    for tag, lab in (("fy1", "올해"), ("fy2", "내년")):
        e, e7 = r.get(f"{tag}_eps"), r.get(f"{tag}_eps_7d")
        if not _missing(e) and not _missing(e7) and e7 > 0 and e < e7 * 0.999:
            warn.append(f"{lab} 전망 7일 하향")
    dn = r.get("down30")
    if not _missing(dn) and dn > 0:
        warn.append(f"30일 하향 {int(dn)}건")
    ma50 = r.get("ma50")
    if not _missing(ma50) and price < ma50:
        warn.append("50일선 아래")
    if t_an is not None and t_an <= price:
        warn.append("애널리스트 목표가 도달")
    return {"entry": entry, "stop": stop, "stop_pct": -sp, "target1": t1, "target_analyst": t_an,
            "upside_analyst": (t_an / price - 1) if t_an else None, "rr": TARGET1 / sp if sp > 0 else None,
            "sell_watch": ", ".join(warn) if warn else "이상 없음"}


# ======================================================================
# 스캔
# ======================================================================
def _bench_close(bench, market):
    b = (bench or {}).get("US" if market == "US" else market)
    return None if b is None else b["Close"]


def run_scan(universe: list[dict], *, aaii: dict | None = None, trend: dict | None = None, log=print,
             progress=None, prices=None, fetch_fn=None, bench: dict | None = None):
    """반환 (결과 DataFrame, prices dict)."""
    import screener
    fetch_fn = fetch_fn or fetch_all
    meta = {u["ticker"]: u for u in universe}
    if prices is None:
        log(f"가격 데이터 다운로드 중... ({len(meta)}종목)")
        prices = screener.download_prices(list(meta), log=log,
                                          progress=(lambda a, b: progress("가격", a, b)) if progress else None)
    # RS 등급 (시장별 백분위)
    rows = []
    for t, u in meta.items():
        df = prices.get(t)
        r = {**u}
        if df is not None and len(df):
            c = df["Close"].astype(float)
            r["price"] = float(c.iloc[-1])
            r["rs_raw"] = screener.rs_raw(c)
            r["rs_raw_1m"] = screener.rs_raw(c, 21)
            r["ret_1m"] = c.iloc[-1] / c.iloc[-22] - 1 if len(c) > 22 else None
            r["from_high"] = c.iloc[-1] / c.iloc[-252:].max() - 1
            r["above_200"] = bool(c.iloc[-1] > c.rolling(200).mean().iloc[-1]) if len(c) >= 200 else None
            r["above_50"] = bool(c.iloc[-1] > c.rolling(50).mean().iloc[-1]) if len(c) >= 50 else None
            r["data_date"] = str(df.index[-1])[:10]
            r["ma50"] = float(c.iloc[-50:].mean()) if len(c) >= 50 else None
            if {"High", "Low"} <= set(df.columns) and len(c) > 15:
                h, lo = df["High"].astype(float), df["Low"].astype(float)
                tr = pd.concat([h - lo, (h - c.shift()).abs(), (lo - c.shift()).abs()], axis=1).max(axis=1)
                r["atr_pct"] = float(tr.iloc[-14:].mean() / c.iloc[-1])
        rows.append(r)
    for grp in ("KR", "US"):
        sub = [r for r in rows if (r["market"] == "US") == (grp == "US") and not _missing(r.get("rs_raw"))]
        if sub:
            screener.add_rs_rating(sub)
    markets = {}
    for mk in ("KOSPI", "KOSDAQ", "US"):
        b = (bench or {}).get(mk)
        if b is not None:
            markets[mk] = screener.market_direction(b, region=screener.region_of_index(mk))
    log(f"애널리스트 전망치·서프라이즈·재무 조회 중... ({len(meta)}종목)")
    data = fetch_fn(list(meta.values()), progress=(lambda a, b: progress("전망치", a, b)) if progress else None)
    out = []
    for r in rows:
        d = data.get(r["ticker"], {})
        r.update({k: v for k, v in d.items() if k not in ("ticker",)})
        if r.get("name") == r["ticker"] and d.get("yname"):
            r["name"] = d["yname"]
        add_metrics(r)
        total, pts, detail = score(r)
        r["score"], r["score_detail"] = total, detail
        r.update({f"pt_{k}": v for k, v in pts.items()})
        try:
            r.update(timing(prices.get(r["ticker"]), r, "US" if r["market"] == "US" else "KR",
                            _bench_close(bench, r["market"]), markets.get(r["market"])))
        except Exception as e:  # noqa: BLE001
            r.update(verdict=WAIT, verdict_reason=f"타점 계산 오류: {e}"[:80])
        r.update(exit_plan(r))
        out.append(r)
    df = apply_rules(out, aaii, trend)
    if (trend or {}).get("trend_on") and not df.empty:
        log(f"주가 추세 조건 적용: AAII 충족 {int(df['aaii_pass'].sum())} → 추세까지 충족 {int(df['final_pass'].sum())}종목")
    nf = int(df["fetch_failed"].sum()) if not df.empty else 0
    if nf:
        log(f"⚠ 전망치를 받지 못한 {nf}종목은 조건 판정에서 빠졌습니다 ('전체 결과' 탭의 '조회 오류' 칸) — 잠시 뒤 다시 스캔하세요")
    log(f"완료: AAII 조건 충족 {int(df['aaii_pass'].sum()) if not df.empty else 0}종목, "
        f"커버리지(애널리스트 {(aaii or AAII_DEFAULT).get('min_analysts', 5)}명↑) {int(df['covered'].sum()) if not df.empty else 0}종목")
    return df, prices


# ======================================================================
# 간이 검증 — 과거 시점(30·60일 전)에 알 수 있던 전망치 변화로 그룹을 나눠, 그 뒤 실제 수익률 비교
# ======================================================================
def _ret_since(df, days):
    if df is None or len(df) < 30:
        return None
    c = df["Close"].astype(float)
    t0 = c.index[-1] - pd.Timedelta(days=days)
    p0 = c.asof(t0)
    return None if _missing(p0) or p0 <= 0 else float(c.iloc[-1] / p0 - 1)


def _trend_at(df, days):
    """days 일 전 시점의 (200일선 위 여부, RS 원점수) — 그 시점까지의 가격만 사용."""
    import screener
    if df is None or len(df) < 260:
        return None, np.nan
    c = df["Close"].astype(float)
    c0 = c[c.index <= c.index[-1] - pd.Timedelta(days=days)]
    if len(c0) < 253:
        return None, np.nan
    above = bool(c0.iloc[-1] > c0.iloc[-200:].mean())
    return above, screener.rs_raw(c0)


def validate(res: pd.DataFrame, prices: dict, bench: dict | None = None):
    """룩어헤드 없는 간이 검증.
    T-60 시점: 그 때 알 수 있던 '60일 전 vs 90일 전' 컨센서스 변화 → T-60 이후 지금까지 수익률
    T-30 시점: '30일 전 vs 60일 전' 변화 → T-30 이후 지금까지 수익률
    수익률은 같은 시장 유니버스 평균 대비 초과수익으로도 표시 (시장 전체 등락 효과 제거)."""
    if res is None or res.empty:
        return pd.DataFrame()
    rows = []
    need = [f"fy{k}_eps_{x}" for k in (1, 2) for x in ("30d", "60d", "90d")]
    res = res.copy()
    for col in need:
        if col not in res:
            res[col] = np.nan
    for days, a, b in ((60, "60d", "90d"), (30, "30d", "60d")):
        d = res.copy()
        d["r1"] = [revision(x, y) for x, y in zip(d.get(f"fy1_eps_{a}"), d.get(f"fy1_eps_{b}"))]
        d["r2"] = [revision(x, y) for x, y in zip(d.get(f"fy2_eps_{a}"), d.get(f"fy2_eps_{b}"))]
        d["fwd"] = [_ret_since(prices.get(t), days) for t in d["ticker"]]
        past = [_trend_at(prices.get(t), days) for t in d["ticker"]]
        d["above200_then"] = [x[0] for x in past]
        d["rs_raw_then"] = [x[1] for x in past]
        d = d[d["fwd"].notna() & d["r1"].notna() & d["r2"].notna()]
        for grp, label in (("KR", "국장"), ("US", "미장")):
            g = d[(d["market"] == "US") == (grp == "US")]
            if len(g) < 10:
                continue
            base = g["fwd"].mean()
            avg_rev = (g["r1"] + g["r2"]) / 2
            rs_then = g["rs_raw_then"].rank(pct=True) * 99           # 그 시점의 RS 등급 (같은 시장 내 백분위)
            trend_then = (g["above200_then"] == True) & (rs_then >= 70)  # noqa: E712

            def row(mask, name):
                s = g[mask]
                if not len(s):
                    return
                rows.append({"시점": f"{days}일 전", "시장": label, "그룹": name, "종목 수": len(s),
                             "이후 평균 수익률": s["fwd"].mean(), "유니버스 평균": base,
                             "초과수익": s["fwd"].mean() - base, "승률(유니버스 평균 초과)": (s["fwd"] > base).mean()})
            aaii_then = (g["r1"] >= 0.05) & (g["r2"] >= 0.05)
            row(aaii_then, "그때 올해·내년 전망 +5%↑ (AAII형)")
            row(aaii_then & trend_then, "  └ AAII형 + 그때 추세 조건(200일선 위·RS 70↑)")
            row(aaii_then & ~trend_then, "  └ AAII형 중 그때 추세 조건 미달")
            row(trend_then, "그때 추세 조건만 충족 (전망치 무관)")
            row((g["r1"] > 0) & (g["r2"] > 0) & ~((g["r1"] >= 0.05) & (g["r2"] >= 0.05)), "그때 상향 (5% 미만)")
            row((g["r1"] <= 0) | (g["r2"] <= 0), "그때 하향 또는 변화 없음")
            q = pd.qcut(avg_rev.rank(method="first"), 5, labels=False)
            for k, name in ((4, "상향률 상위 20%"), (0, "상향률 하위 20%")):
                row(q == k, name)
    return pd.DataFrame(rows)


# ======================================================================
# 기록 (스냅샷·선정 종목 추적)
# ======================================================================
def data_dir():
    base = os.environ.get("APPDATA") or os.path.join(os.path.expanduser("~"), ".config")
    d = os.path.join(base, "EarningsMomentum")
    os.makedirs(d, exist_ok=True)
    return d


SNAP_COLS = ["ticker", "name", "market", "price", "fy1_eps", "fy1_eps_7d", "fy1_eps_30d", "fy1_eps_60d", "fy1_eps_90d",
             "fy2_eps", "fy2_eps_7d", "fy2_eps_30d", "fy2_eps_60d", "fy2_eps_90d", "fy1_up30", "fy1_down30",
             "fy2_up30", "fy2_down30", "fy1_analysts", "fy2_analysts", "surprise_last", "q_growth", "rs",
             "score", "aaii_pass"]


def save_snapshot(res: pd.DataFrame, when: dt.datetime | None = None):
    """스캔 결과를 날짜별로 저장 → 나중에 '그때의 전망치'로 백테스트할 수 있는 자료가 쌓인다."""
    when = when or dt.datetime.now()
    d = os.path.join(data_dir(), "snapshots")
    os.makedirs(d, exist_ok=True)
    cols = [c for c in SNAP_COLS if c in res.columns]
    path = os.path.join(d, f"{when:%Y%m%d_%H%M}.csv")
    res[cols].assign(scan_time=when.isoformat(timespec="minutes")).to_csv(path, index=False, encoding="utf-8-sig")
    return path


def record_picks(res: pd.DataFrame, top_n=30, when: dt.datetime | None = None):
    """AAII 통과 종목 + 점수 상위 종목을 추적 목록에 추가."""
    when = when or dt.datetime.now()
    if res.empty:
        return 0
    cov = res[res["rank_ok"]] if "rank_ok" in res else res[res["covered"]]
    on = bool(res["trend_on"].any()) if "trend_on" in res else False
    tag = " +추세" if on else ""
    passed = res[res["final_pass"]] if "final_pass" in res else res[res["aaii_pass"]]
    picks = pd.concat([passed.assign(list=f"AAII 5% 상향{tag}"),
                       cov.head(top_n).assign(list=f"점수 상위 {top_n}{tag}")])
    if picks.empty:
        return 0
    cols = [c for c in ("ticker", "name", "market", "price", "score", "list", "stop", "target1") if c in picks]
    rec = picks[cols].assign(date=when.strftime("%Y-%m-%d"))
    path = os.path.join(data_dir(), "picks.csv")
    old = pd.read_csv(path) if os.path.exists(path) else pd.DataFrame()
    allp = pd.concat([old, rec], ignore_index=True).drop_duplicates(["date", "ticker", "list"], keep="last")
    allp.to_csv(path, index=False, encoding="utf-8-sig")
    return len(rec)


def load_picks():
    path = os.path.join(data_dir(), "picks.csv")
    return pd.read_csv(path) if os.path.exists(path) else pd.DataFrame()


def _exit_outcome(df, p):
    """선정 다음 날부터 손절가·1차 매도가 중 먼저 닿은 쪽 (같은 날 둘 다면 보수적으로 손절)."""
    stop, tgt = getattr(p, "stop", None), getattr(p, "target1", None)
    if _missing(stop) or _missing(tgt) or "Low" not in df or "High" not in df:
        return "-"
    path = df[df.index > pd.Timestamp(p.date)]
    for d, row in path.iterrows():
        if row["Low"] <= stop:
            return f"손절 ({d:%m-%d}, {stop / p.price - 1:+.1%})"
        if row["High"] >= tgt:
            return f"1차 매도 ({d:%m-%d}, {tgt / p.price - 1:+.1%})"
    return "보유 중"


def tracking(picks: pd.DataFrame, prices: dict, bench: dict):
    """선정일 이후 수익률 vs 같은 기간 지수. 반환 (선정일·목록별 요약, 종목별)."""
    if picks is None or picks.empty:
        return pd.DataFrame(), pd.DataFrame()
    rows = []
    for p in picks.itertuples(index=False):
        df = prices.get(p.ticker)
        if df is None or _missing(p.price) or p.price <= 0:
            continue
        now = float(df["Close"].iloc[-1])
        bkey = "US" if p.market == "US" else p.market
        b = (bench or {}).get(bkey)
        bret = None
        if b is not None:
            c = b["Close"]
            b0 = c.asof(pd.Timestamp(p.date))
            bret = float(c.iloc[-1] / b0 - 1) if not _missing(b0) and b0 > 0 else None
        ret = now / p.price - 1
        outcome = _exit_outcome(df, p)
        rows.append({"선정일": p.date, "목록": p.list, "ticker": p.ticker, "name": p.name, "market": p.market,
                     "선정가": p.price, "현재가": now, "수익률": ret, "같은기간 지수": bret,
                     "초과수익": None if bret is None else ret - bret,
                     "손절가": getattr(p, "stop", None), "1차 매도가": getattr(p, "target1", None), "손절·매도 결과": outcome})
    det = pd.DataFrame(rows)
    if det.empty:
        return det, det
    summ = (det.groupby(["선정일", "목록"])
            .agg(종목수=("ticker", "count"), 평균수익률=("수익률", "mean"), 같은기간지수=("같은기간 지수", "mean"),
                 평균초과수익=("초과수익", "mean"), 지수초과비율=("초과수익", lambda s: (s > 0).mean()))
            .reset_index().sort_values("선정일", ascending=False))
    return summ, det.sort_values(["선정일", "수익률"], ascending=[False, False])


def load_settings():
    path = os.path.join(data_dir(), "settings.json")
    d = {"kr": True, "us": True, "kr_n": "300", "ndx": True, "top": "30", **AAII_DEFAULT, **TREND_DEFAULT}
    try:
        with open(path, encoding="utf-8") as f:
            d.update(json.load(f))
    except (OSError, ValueError):
        pass
    return d


def save_settings(d):
    try:
        with open(os.path.join(data_dir(), "settings.json"), "w", encoding="utf-8") as f:
            json.dump(d, f, ensure_ascii=False, indent=1)
    except OSError:
        pass
