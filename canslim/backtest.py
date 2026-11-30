"""백테스트: 과거에 '매수 신호'가 떴던 날 샀다면 어땠을까.

신호 판정은 라이브와 같은 buypoint.breakout_at() 을 사용한다.
- 진입: 피벗 돌파일 종가 (거래량 ≥ 평균 1.4배, 피벗 대비 +5% 이내)
- 청산: 손절 -7% / 익절 +20% / 최대 60거래일 보유 후 종가 (먼저 오는 것)
        같은 날 손절·익절 가격을 모두 지나면 보수적으로 손절 처리, 갭 하락·상승은 시가 체결
- 같은 종목은 보유 중 새 신호를 받지 않음

한계 (결과 해석 시 주의)
- 현재 상장 종목만 대상 → 상장폐지·편출 종목이 빠져 결과가 실제보다 좋게 나오는 '생존 편향'
- 과거 분기 실적 이력이 없어 C·A(실적) 조건은 반영하지 못함 → 기술적 신호만 검증
- 수수료·세금·슬리피지 미반영
"""
from __future__ import annotations

import numpy as np
import pandas as pd

import buypoint
import screener

STOP, TARGET, MAX_HOLD = 0.07, 0.20, 60


def _rs_rank_panel(prices: dict, tickers: list[str]):
    """종목×날짜 RS 등급(1~99) — 같은 지역(국장/미장) 안에서 날마다 백분위."""
    if not tickers:
        return pd.DataFrame()
    close = pd.DataFrame({t: prices[t]["Close"] for t in tickers}).sort_index().ffill(limit=5)
    raw = (0.4 * (close / close.shift(63)) + 0.2 * (close / close.shift(126))
           + 0.2 * (close / close.shift(189)) + 0.2 * (close / close.shift(252)) - 1)
    return (raw.rank(axis=1, pct=True) * 99).clip(1, 99)


def _market_ok_series(df: pd.DataFrame | None, start: int = 220):
    """날짜별 시장(M) 매수 허용 여부 (라이브와 같은 market_direction 을 그날까지의 데이터로 계산)."""
    if df is None or len(df) < start + 1:
        return pd.Series(dtype=bool)
    vals = {}
    for i in range(start, len(df)):
        vals[df.index[i]] = screener.market_direction(df.iloc[: i + 1])["buy_ok"]
    return pd.Series(vals)


def _exit(o, h, l, c, i, entry):
    stop_px, tgt_px = entry * (1 - STOP), entry * (1 + TARGET)
    last = min(i + MAX_HOLD, len(c) - 1)
    for j in range(i + 1, last + 1):
        if o[j] <= stop_px:
            return j, o[j], "손절(갭)"
        if l[j] <= stop_px:
            return j, stop_px, "손절"
        if o[j] >= tgt_px:
            return j, o[j], "익절(갭)"
        if h[j] >= tgt_px:
            return j, tgt_px, "익절"
    if last < i + MAX_HOLD:
        return last, c[last], "보유중"
    return last, c[last], "기간만료"


def find_trades(prices: dict, meta: dict, bench: dict, progress=None, log=print):
    """prices: {ticker: OHLCV df}, meta: {ticker: market}, bench: {'KOSPI'|'KOSDAQ'|'US': df}"""
    regions = {"KR": [t for t in prices if meta[t] != "US"], "US": [t for t in prices if meta[t] == "US"]}
    rs_panels = {r: _rs_rank_panel(prices, ts) for r, ts in regions.items()}
    log("  날짜별 시장(M) 상태 계산 중...")
    m_ok = {mk: _market_ok_series(bench.get(mk)) for mk in ("KOSPI", "KOSDAQ", "US")}

    trades = []
    tickers = list(prices)
    for n, t in enumerate(tickers, 1):
        df = prices[t]
        if len(df) < 300:
            continue
        mk = meta[t]
        region = "US" if mk == "US" else "KR"
        o = df["Open"].astype(float).values
        h = df["High"].astype(float).values
        l = df["Low"].astype(float).values
        c = df["Close"].astype(float).values
        v = df["Volume"].astype(float).fillna(0).values
        vol50 = pd.Series(v).rolling(50).mean().shift(1).values
        ma50 = pd.Series(c).rolling(50).mean().values
        ma200 = pd.Series(c).rolling(200).mean().values
        volr_all = v / np.where(vol50 > 0, vol50, np.nan)                # 거래량 기준 미달 날은 건너뜀 (빠른 1차 필터)
        b = bench.get(mk)
        rs_line = None
        if b is not None:
            ratio = (df["Close"] / b["Close"].reindex(df.index).ffill()).values
            rs_line = pd.Series(ratio).rolling(252, min_periods=200).max().values, ratio
        rs_rank = rs_panels[region][t].reindex(df.index) if t in rs_panels[region] else None
        mser = m_ok.get(mk)

        busy_until = -1
        for i in range(260, len(c)):
            if i <= busy_until or not (volr_all[i] >= buypoint.BO_VOL and c[i] > c[i - 1]):
                continue
            bo = buypoint.breakout_at(h, l, c, i)
            if not bo:
                continue
            pivot, pk, depth, kind = bo["pivot"], bo["peak"], bo["depth"], bo["kind"]
            volr = volr_all[i]
            ext = c[i] / pivot - 1
            if not (volr >= buypoint.BO_VOL and ext <= buypoint.MAX_EXT):
                continue
            entry = c[i]
            j, px, why = _exit(o, h, l, c, i, entry)
            busy_until = j
            d0, d1 = df.index[i], df.index[j]
            bret = np.nan
            if b is not None:
                bc = b["Close"]
                try:
                    bret = bc.asof(d1) / bc.asof(d0) - 1
                except Exception:  # noqa: BLE001
                    pass
            rl = None
            if rs_line is not None and not np.isnan(rs_line[0][i]):
                rl = bool(rs_line[1][i] >= rs_line[0][i] * 0.995)
            trades.append({
                "ticker": t, "market": mk, "date": d0, "exit_date": d1, "entry": entry, "exit": px,
                "ret": px / entry - 1, "days": j - i, "reason": why, "bench_ret": bret,
                "vol_ratio": volr, "ext": ext, "depth": depth, "base_weeks": (i - pk) / 5, "base_kind": kind,
                "pattern": bo["pattern"], "pivot": pivot,
                "rs": float(rs_rank.iloc[i]) if rs_rank is not None and not np.isnan(rs_rank.iloc[i]) else np.nan,
                "trend_ok": bool(c[i] > ma50[i] > ma200[i]),
                "market_ok": bool(mser.asof(d0)) if mser is not None and len(mser) and d0 >= mser.index[0] else None,
                "rs_line_high": rl,
            })
        if progress and (n % 20 == 0 or n == len(tickers)):
            progress(n, len(tickers))
    return pd.DataFrame(trades)


def _stats(df: pd.DataFrame, label: str):
    if df.empty:
        return {"조건": label, "신호 수": 0}
    done = df[df["reason"] != "보유중"]
    r = done["ret"] if not done.empty else df["ret"]
    return {
        "조건": label,
        "신호 수": len(df),
        "승률": (r > 0).mean(),
        "평균 수익": r.mean(),
        "중앙값": r.median(),
        "익절 도달": (done["reason"].str.startswith("익절")).mean() if not done.empty else np.nan,
        "손절": (done["reason"].str.startswith("손절")).mean() if not done.empty else np.nan,
        "평균 보유일": done["days"].mean() if not done.empty else np.nan,
        "같은기간 지수": done["bench_ret"].mean() if not done.empty else np.nan,
        "초과수익": (r - done["bench_ret"]).mean() if not done.empty else np.nan,
    }


def summarize(trades: pd.DataFrame):
    if trades.empty:
        return pd.DataFrame([{"조건": "신호 없음", "신호 수": 0}])
    t = trades
    mo = t["market_ok"] == True  # noqa: E712
    buy_now = mo & t["trend_ok"]
    strong = buy_now & (t["rs"] >= 80)
    groups = [
        ("① 전체 돌파 신호 (거래량 1.4배↑, 피벗 +5% 이내)", t),
        ("② ① + 시장 OK", t[mo]),
        ("③ ② + 주가>50일선>200일선", t[buy_now]),
        ("④ ③ + RS 80↑  = 기술적 매수 조건(🟢·🔵)", t[strong]),
        ("⑤ ④ + RS 90↑", t[buy_now & (t["rs"] >= 90)]),
        ("⑥ ④ + RS선 신고가", t[strong & (t["rs_line_high"] == True)]),  # noqa: E712
        ("⑦ ④ + 거래량 2배↑", t[strong & (t["vol_ratio"] >= 2.0)]),
        ("⑧ 시장 약세일 때 돌파 (보류했어야 할 신호)", t[t["market_ok"] == False]),  # noqa: E712
        ("⑨ 시장 OK지만 RS 80 미만/추세 미달 (🟡 약한 신호)", t[mo & ~strong]),
        ("⑩ ④ + 패턴 명확 (🟢 조건 중 검증 가능한 부분 · C는 과거 실적 없어 미반영)",
         t[strong & (t["pattern"] != buypoint.UNCLEAR_PATTERN)]),
        ("⑪ ④ 중 패턴 불명확 (🔵 피벗 유효성 확인 필요)", t[strong & (t["pattern"] == buypoint.UNCLEAR_PATTERN)]),
    ]
    rows = []
    for label, g in groups:
        rows.append(_stats(g, label))
    for pat in ("컵앤핸들", "이중 바닥", "평평한 베이스", "컵(손잡이 없음)", "베이스(패턴 불명확)"):
        g = t[strong & (t["pattern"] == pat)]
        if len(g):
            rows.append(_stats(g, f"  패턴 {pat} — 기술적 매수 조건"))
    for pat in ("컵앤핸들", "이중 바닥", "평평한 베이스", "컵(손잡이 없음)", "베이스(패턴 불명확)"):
        g = t[t["pattern"] == pat]
        if len(g):
            rows.append(_stats(g, f"  패턴 {pat} — 전체 돌파"))
    for mk in ("KOSPI", "KOSDAQ", "US"):
        g = t[strong & (t["market"] == mk)]
        if len(g):
            rows.append(_stats(g, f"  {mk} — 기술적 매수 조건"))
    for y in sorted(t["date"].dt.year.unique()):
        g = t[strong & (t["date"].dt.year == y)]
        if len(g):
            rows.append(_stats(g, f"  {y}년 — 기술적 매수 조건"))
    return pd.DataFrame(rows)


def run(universe: list[dict], bench: dict | None = None, period="5y", log=print, progress=None):
    import universe as uni_mod
    meta = {u["ticker"]: u["market"] for u in universe}
    if bench is None:
        bidx = screener.download_prices(list(uni_mod.BENCHMARKS.values()), period=period, log=log)
        bench = {k: bidx.get(v) for k, v in uni_mod.BENCHMARKS.items()}
    log(f"백테스트용 {period} 가격 다운로드... ({len(meta)}종목)")
    prices = screener.download_prices(list(meta), period=period, log=log,
                                      progress=(lambda a, b: progress("백테스트 가격", a, b)) if progress else None)
    log(f"  유효 {len(prices)}종목 → 과거 신호 탐색 중...")
    trades = find_trades(prices, meta, bench, log=log,
                         progress=(lambda a, b: progress("신호 탐색", a, b)) if progress else None)
    names = {u["ticker"]: u["name"] for u in universe}
    if not trades.empty:
        trades["name"] = trades["ticker"].map(names)
        trades = trades.sort_values("date", ascending=False).reset_index(drop=True)
    return summarize(trades), trades, prices, bench
