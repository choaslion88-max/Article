"""백테스트: 과거에 '매수 신호'가 떴던 날 샀다면 어땠을까.

1) 신호 추출 (find_events) — 라이브와 같은 buypoint.breakout_at() 으로 피벗 돌파일을 모두 찾는다
   (돌파일 거래량 ≥ 50일 평균 × 1.4, 돌파일 종가가 피벗 +5% 이내).  신호마다 RS·추세·패턴·시장(M) 상태를 기록.
2) 매매 시뮬레이션 (simulate) — 조건마다 '그 조건을 만족한 신호만으로' 독립적으로 매매한다.
   같은 종목은 보유 중에 새 신호를 받지 않는다 (보유 여부도 그 조건의 매매 기준).
   - 진입 방식: 'close' = 돌파일 종가 / 'next_open' = 다음 거래일 시가
     (다음날 시가가 매수 범위(피벗 ~ +5%)를 벗어나면 미체결로 건너뜀)
   - 청산: 매수가 기준 손절 -7% / 익절 +20% / 최대 60거래일 보유 (먼저 오는 것)
     같은 날 손절·익절 가격을 모두 지나면 보수적으로 손절, 갭 하락·상승은 시가 체결
   - 비용(선택): 수수료·세금·슬리피지 (COSTS 참고)

한계 (결과 해석 시 주의)
- 현재 상장 종목만 대상 → 상장폐지·편출 종목이 빠져 결과가 실제보다 좋게 나오는 '생존 편향'
- 과거 분기 실적 이력이 없어 C·A(실적) 조건은 반영하지 못함 → 기술적 신호만 검증
- 지수 거래량은 Yahoo 데이터 (거래소 공식 수치와 단위가 다를 수 있음)
"""
from __future__ import annotations

import numpy as np
import pandas as pd

import buypoint
import screener

STOP, TARGET, MAX_HOLD = 0.07, 0.20, 60

# 비용 가정 (편도). 국장: 온라인 수수료 0.015%, 매도 시 증권거래세 등 0.20%, 슬리피지 0.10%
#                   미장: 국내 증권사 해외주식 수수료 0.07% 가정, 슬리피지 0.10% (환전 비용 제외)
COSTS = {
    "KR": {"buy": 0.00015, "sell": 0.00015 + 0.0020, "slip": 0.0010},
    "US": {"buy": 0.0007, "sell": 0.0007, "slip": 0.0010},
}
MODES = tuple(screener.RALLY_MODES)


def _rs_rank_panel(prices: dict, tickers: list[str]):
    """종목×날짜 RS 등급(1~99) — 같은 지역(국장/미장) 안에서 날마다 백분위."""
    if not tickers:
        return pd.DataFrame()
    close = pd.DataFrame({t: prices[t]["Close"] for t in tickers}).sort_index().ffill(limit=5)
    raw = (0.4 * (close / close.shift(63)) + 0.2 * (close / close.shift(126))
           + 0.2 * (close / close.shift(189)) + 0.2 * (close / close.shift(252)) - 1)
    return (raw.rank(axis=1, pct=True) * 99).clip(1, 99)


def _market_ok_series(df: pd.DataFrame | None, start: int = 220, mode: str | None = None):
    """날짜별 시장(M) 매수 허용 여부 (라이브와 같은 market_direction 을 그날까지의 데이터로 계산)."""
    if df is None or len(df) < start + 1:
        return pd.Series(dtype=bool)
    vals = {}
    for i in range(start, len(df)):
        vals[df.index[i]] = screener.market_direction(df.iloc[: i + 1], mode)["buy_ok"]
    return pd.Series(vals)


def _exit(o, h, l, c, i, entry, entry_at_open=False):
    """i = 진입일 인덱스. entry_at_open=True 면 i일 시가에 샀으므로 i일 장중부터 손절·익절 확인."""
    stop_px, tgt_px = entry * (1 - STOP), entry * (1 + TARGET)
    first = i if entry_at_open else i + 1
    last = min(i + MAX_HOLD, len(c) - 1)
    for j in range(first, last + 1):
        if j > i or not entry_at_open:
            if o[j] <= stop_px:
                return j, o[j], "손절(갭)"
            if o[j] >= tgt_px:
                return j, o[j], "익절(갭)"
        if l[j] <= stop_px:
            return j, stop_px, "손절"
        if h[j] >= tgt_px:
            return j, tgt_px, "익절"
    if last < i + MAX_HOLD:
        return last, c[last], "보유중"
    return last, c[last], "기간만료"


# ======================================================================
# 1) 신호 추출
# ======================================================================
def find_events(prices: dict, meta: dict, bench: dict, modes=MODES, progress=None, log=print):
    """prices: {ticker: OHLCV df}, meta: {ticker: market}, bench: {'KOSPI'|'KOSDAQ'|'US': df}
    반환: 신호 DataFrame (조건 판정에 필요한 값 + 시장 모드별 market_ok_<mode>)"""
    regions = {"KR": [t for t in prices if meta[t] != "US"], "US": [t for t in prices if meta[t] == "US"]}
    rs_panels = {r: _rs_rank_panel(prices, ts) for r, ts in regions.items()}
    log("  날짜별 시장(M) 상태 계산 중... (팔로스루 기준 " + ", ".join(screener.RALLY_MODES[m] for m in modes) + ")")
    m_ok = {(mk, m): _market_ok_series(bench.get(mk), mode=m) for mk in ("KOSPI", "KOSDAQ", "US") for m in modes}

    ev = []
    tickers = list(prices)
    for n, t in enumerate(tickers, 1):
        df = prices[t]
        if len(df) < 300:
            continue
        mk = meta[t]
        region = "US" if mk == "US" else "KR"
        h = df["High"].astype(float).values
        l = df["Low"].astype(float).values
        c = df["Close"].astype(float).values
        v = df["Volume"].astype(float).fillna(0).values
        vol50 = pd.Series(v).rolling(50).mean().shift(1).values
        volr_all = v / np.where(vol50 > 0, vol50, np.nan)
        ma50 = pd.Series(c).rolling(50).mean().values
        ma200 = pd.Series(c).rolling(200).mean().values
        b = bench.get(mk)
        rs_line = None
        if b is not None:
            ratio = (df["Close"] / b["Close"].reindex(df.index).ffill()).values
            rs_line = pd.Series(ratio).rolling(252, min_periods=200).max().values, ratio
        rs_rank = rs_panels[region][t].reindex(df.index) if t in rs_panels[region] else None

        for i in range(260, len(c)):
            if not (volr_all[i] >= buypoint.BO_VOL and c[i] > c[i - 1]):
                continue
            bo = buypoint.breakout_at(h, l, c, i, v)
            if not bo:
                continue
            ext = c[i] / bo["pivot"] - 1
            if ext > buypoint.MAX_EXT:
                continue
            d0 = df.index[i]
            rl = None
            if rs_line is not None and not np.isnan(rs_line[0][i]):
                rl = bool(rs_line[1][i] >= rs_line[0][i] * 0.995)
            rec = {
                "ticker": t, "market": mk, "region": region, "i": i, "date": d0, "pivot": bo["pivot"],
                "ext": ext, "vol_ratio": volr_all[i], "depth": bo["depth"], "base_weeks": (i - bo["peak"]) / 5,
                "base_kind": bo["kind"], "pattern": bo["pattern"],
                "pattern_valid": bool(bo.get("pattern_valid", True)) and bo["pattern"] != buypoint.UNCLEAR_PATTERN,
                "rs": float(rs_rank.iloc[i]) if rs_rank is not None and not np.isnan(rs_rank.iloc[i]) else np.nan,
                "trend_ok": bool(c[i] > ma50[i] > ma200[i]), "rs_line_high": rl,
            }
            for m in modes:
                ser = m_ok[(mk, m)]
                rec[f"market_ok_{m}"] = bool(ser.asof(d0)) if len(ser) and d0 >= ser.index[0] else None
            ev.append(rec)
        if progress and (n % 20 == 0 or n == len(tickers)):
            progress(n, len(tickers))
    return pd.DataFrame(ev)


# ======================================================================
# 2) 매매 시뮬레이션
# ======================================================================
def simulate(events: pd.DataFrame, prices: dict, bench: dict | None = None, entry="close", costs=False):
    """주어진 신호만으로 매매 (종목별로 보유 중이면 새 신호 무시). 반환: 거래 DataFrame (+ 미체결 수 attrs)."""
    trades, skipped = [], {"gap_up": 0, "gap_down": 0, "no_next": 0}
    if events is None or events.empty:
        out = pd.DataFrame()
        out.attrs["skipped"] = skipped
        return out
    for t, g in events.sort_values(["ticker", "i"]).groupby("ticker", sort=False):
        df = prices[t]
        o = df["Open"].astype(float).values
        h = df["High"].astype(float).values
        l = df["Low"].astype(float).values
        c = df["Close"].astype(float).values
        busy = -1
        for e in g.itertuples(index=False):
            i = e.i
            if i <= busy:
                continue
            if entry == "next_open":
                if i + 1 >= len(c):
                    skipped["no_next"] += 1
                    continue
                px = o[i + 1]
                if px > e.pivot * (1 + buypoint.MAX_EXT):
                    skipped["gap_up"] += 1          # 매수 범위(피벗 +5%) 위로 갭 상승 → 추격 금지
                    continue
                if px < e.pivot:
                    skipped["gap_down"] += 1        # 피벗 아래로 갭 하락 → 돌파 무효
                    continue
                ei, j, ex, why = i + 1, *_exit(o, h, l, c, i + 1, px, entry_at_open=True)
            else:
                px = c[i]
                ei, j, ex, why = i, *_exit(o, h, l, c, i, px)
            busy = j
            gross = ex / px - 1
            if costs:
                k = COSTS[e.region]
                net = ex * (1 - k["sell"] - k["slip"]) / (px * (1 + k["buy"] + k["slip"])) - 1
            else:
                net = gross
            d0, d1 = df.index[ei], df.index[j]
            bret = np.nan
            b = (bench or {}).get(e.market)
            if b is not None:
                try:
                    bret = b["Close"].asof(d1) / b["Close"].asof(d0) - 1
                except Exception:  # noqa: BLE001
                    pass
            trades.append({**e._asdict(), "entry_date": d0, "exit_date": d1, "entry": px, "exit": ex,
                           "gross_ret": gross, "ret": net, "days": j - ei, "reason": why, "bench_ret": bret})
    out = pd.DataFrame(trades)
    out.attrs["skipped"] = skipped
    return out


def _stats(df: pd.DataFrame, label: str, n_signals: int | None = None):
    sk = df.attrs.get("skipped", {}) if hasattr(df, "attrs") else {}
    miss = sum(sk.values()) if sk else 0
    if df.empty:
        return {"조건": label, "신호 수": n_signals or 0, "거래 수": 0, "미체결": miss}
    done = df[df["reason"] != "보유중"]
    r = done["ret"] if not done.empty else df["ret"]
    return {
        "조건": label,
        "신호 수": n_signals if n_signals is not None else len(df),
        "거래 수": len(df),
        "미체결": miss,
        "승률": (r > 0).mean(),
        "평균 수익": r.mean(),
        "중앙값": r.median(),
        "익절 도달": (done["reason"].str.startswith("익절")).mean() if not done.empty else np.nan,
        "손절": (done["reason"].str.startswith("손절")).mean() if not done.empty else np.nan,
        "평균 보유일": done["days"].mean() if not done.empty else np.nan,
        "같은기간 지수": done["bench_ret"].mean() if not done.empty else np.nan,
        "초과수익": (r - done["bench_ret"]).mean() if not done.empty else np.nan,
    }


def conditions(ev: pd.DataFrame, mode: str):
    """조건 이름 → 신호 선택 마스크. (C는 과거 실적이 없어 검증 불가)"""
    mo = ev[f"market_ok_{mode}"] == True  # noqa: E712
    weak_m = ev[f"market_ok_{mode}"] == False  # noqa: E712
    trend = mo & ev["trend_ok"]
    strong = trend & (ev["rs"] >= 80)
    return [
        ("① 전체 돌파 신호 (거래량 1.4배↑, 피벗 +5% 이내)", pd.Series(True, index=ev.index)),
        ("② ① + 시장 OK", mo),
        ("③ ② + 주가>50일선>200일선", trend),
        ("④ ③ + RS 80↑ = 기술적 매수 조건(🟢·🔵)", strong),
        ("⑤ ④ + 패턴 유효(오닐 조건 충족) = 🟢 (C 제외)", strong & ev["pattern_valid"]),
        ("⑥ ④ 중 패턴 불명확·조건 미달 = 🔵 피벗 확인 필요", strong & ~ev["pattern_valid"]),
        ("⑦ ④ + RS 90↑", strong & (ev["rs"] >= 90)),
        ("⑧ 시장 약세일 때 돌파 (보류해야 할 신호)", weak_m),
        ("⑨ 시장 OK지만 RS 80 미만/추세 미달 (🟡 약한 신호)", mo & ~strong),
    ]


def summarize_independent(ev: pd.DataFrame, prices: dict, bench: dict, mode: str | None = None,
                          entry="next_open", costs=True, extra=True):
    """조건마다 독립 시뮬레이션한 요약표 + 조건 ④/⑤ 의 거래 내역."""
    mode = mode or screener.RALLY_MODE
    rows, keep = [], {}
    if ev is None or ev.empty:
        return pd.DataFrame([{"조건": "신호 없음", "신호 수": 0}]), pd.DataFrame()
    for label, mask in conditions(ev, mode):
        tr = simulate(ev[mask], prices, bench, entry, costs)
        rows.append(_stats(tr, label, int(mask.sum())))
        keep[label[0]] = tr
    if extra:
        strong = conditions(ev, mode)[3][1]
        for pat in ("컵앤핸들", "이중 바닥", "평평한 베이스", "컵(손잡이 없음)", buypoint.UNCLEAR_PATTERN):
            m = strong & (ev["pattern"] == pat)
            if m.any():
                rows.append(_stats(simulate(ev[m], prices, bench, entry, costs), f"  패턴 {pat} — 기술적 매수 조건", int(m.sum())))
        for mk in ("KOSPI", "KOSDAQ", "US"):
            m = strong & (ev["market"] == mk)
            if m.any():
                rows.append(_stats(simulate(ev[m], prices, bench, entry, costs), f"  {mk} — 기술적 매수 조건", int(m.sum())))
        for y in sorted(ev["date"].dt.year.unique()):
            m = strong & (ev["date"].dt.year == y)
            if m.any():
                rows.append(_stats(simulate(ev[m], prices, bench, entry, costs), f"  {y}년 — 기술적 매수 조건", int(m.sum())))
    return pd.DataFrame(rows), keep.get("①", pd.DataFrame())


# ======================================================================
# (하위 호환) 공유 시뮬레이션 + 그룹 요약
# ======================================================================
def find_trades(prices: dict, meta: dict, bench: dict, progress=None, log=print):
    """모든 신호를 한 번에 매매(돌파일 종가, 비용 없음) — 이전 버전 방식."""
    ev = find_events(prices, meta, bench, modes=(screener.RALLY_MODE,), progress=progress, log=log)
    tr = simulate(ev, prices, bench, "close", False)
    if not tr.empty:
        tr["market_ok"] = tr[f"market_ok_{screener.RALLY_MODE}"]
    return tr


def summarize(trades: pd.DataFrame):
    """(이전 방식) 한 번의 공유 시뮬레이션 결과를 조건별로 나눠 집계."""
    if trades.empty:
        return pd.DataFrame([{"조건": "신호 없음", "신호 수": 0}])
    t = trades
    mo = t["market_ok"] == True  # noqa: E712
    strong = mo & t["trend_ok"] & (t["rs"] >= 80)
    groups = [("① 전체 돌파 신호", t), ("② ① + 시장 OK", t[mo]), ("④ 기술적 매수 조건", t[strong]),
              ("⑧ 시장 약세일 때 돌파", t[t["market_ok"] == False])]  # noqa: E712
    out = []
    for label, g in groups:
        s = _stats(g, label)
        s["신호 수"] = len(g)
        out.append(s)
    return pd.DataFrame(out)


def run(universe: list[dict], bench: dict | None = None, period="5y", log=print, progress=None,
        entry="next_open", costs=True, mode: str | None = None):
    import universe as uni_mod
    meta = {u["ticker"]: u["market"] for u in universe}
    if bench is None:
        bidx = screener.download_prices(list(uni_mod.BENCHMARKS.values()), period=period, log=log)
        bench = {k: bidx.get(v) for k, v in uni_mod.BENCHMARKS.items()}
    log(f"백테스트용 {period} 가격 다운로드... ({len(meta)}종목)")
    prices = screener.download_prices(list(meta), period=period, log=log,
                                      progress=(lambda a, b: progress("백테스트 가격", a, b)) if progress else None)
    log(f"  유효 {len(prices)}종목 → 과거 신호 탐색 중...")
    mode = mode or screener.RALLY_MODE
    ev = find_events(prices, meta, bench, modes=(mode,), log=log,
                     progress=(lambda a, b: progress("신호 탐색", a, b)) if progress else None)
    log(f"  신호 {len(ev)}건 → 조건별 독립 매매 시뮬레이션 ({'다음날 시가' if entry == 'next_open' else '돌파일 종가'} 매수, "
        f"비용 {'반영' if costs else '미반영'})")
    summ, trades = summarize_independent(ev, prices, bench, mode, entry, costs)
    names = {u["ticker"]: u["name"] for u in universe}
    if not trades.empty:
        trades["name"] = trades["ticker"].map(names)
        trades["market_ok"] = trades[f"market_ok_{mode}"]
        trades = trades.sort_values("entry_date", ascending=False).reset_index(drop=True)
    return summ, trades, prices, bench
