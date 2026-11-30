"""매수 시점 판단 (오닐식 베이스 → 피벗 돌파).

1. 베이스(바닥 다지기 구간) 찾기
   - 최근 최대 39주 안의 최고가(좌측 고점)를 피벗(매수 기준가)으로 잡음
   - 베이스 기간 5주(25거래일) 이상, 깊이(고점→저점) 50% 이하일 때만 유효
   - 39주 베이스가 50%보다 깊으면 최근 13주 안의 단기 베이스(깊이 25% 이하)로 재시도
2. 상태 판정
   - 매수 구간   : 최근 10일 안에 피벗을 종가로 돌파, 현재가가 피벗~+5% 이내,
                   돌파일 거래량이 50일 평균의 1.4배 이상
   - 돌파(거래량 부족): 위와 같지만 거래량 1.4배 미만
   - 추격 금지   : 피벗보다 5% 넘게 오름
   - 돌파 실패   : 돌파 후 피벗 -3% 아래로 다시 내려옴
   - 피벗 근접   : 피벗 아래 5% 이내 → 돌파 시 매수 감시
   - 베이스 형성 중 / 베이스 없음(신고가 진행) / 베이스 너무 깊음
3. 손절가 = 피벗 -7%, 1차 목표 = 피벗 +20%  (오닐: 7~8% 손절, 20~25% 익절)
4. 최종 판단: 시장(M)이 '상승 추세' 또는 '상승 전환 확인(팔로스루)'일 때만 매수 가능
"""
from __future__ import annotations

import numpy as np
import pandas as pd

MIN_BASE = 25          # 5주
BO_VOL = 1.4           # 돌파일 거래량 배수 기준
MAX_EXT = 0.05         # 피벗 대비 +5% 이내만 매수
STOP = 0.07
TARGET = 0.20
BUY_NOW = "🟢 지금 매수!"

# 상태별 정렬 우선순위
PRIORITY = {"매수 구간": 0, "피벗 근접": 1, "돌파(거래량 부족)": 2, "베이스 형성 중": 3,
            "추격 금지": 4, "베이스 없음": 5, "돌파 실패": 6, "베이스 너무 깊음": 7, "데이터 부족": 8}


def _base_at(h, l, end, lookback, max_depth):
    """bar `end` 직전까지(end 미포함)의 베이스. 반환 (pivot, peak_idx, depth) 또는 None."""
    start = max(0, end - lookback)
    if end - start < MIN_BASE:
        return None
    seg = h[start:end]
    pk = start + int(np.argmax(seg))
    pivot = h[pk]
    if end - pk < MIN_BASE:
        return None
    low = l[pk:end].min()
    depth = 1 - low / pivot
    if depth > max_depth:
        return None
    return pivot, pk, depth


def analyze(df: pd.DataFrame):
    if df is None or len(df) < 120:
        return {"bp_status": "데이터 부족"}
    h = df["High"].astype(float).values if "High" in df else df["Close"].astype(float).values
    l = df["Low"].astype(float).values if "Low" in df else df["Close"].astype(float).values
    c = df["Close"].astype(float).values
    v = df["Volume"].astype(float).fillna(0).values
    t = len(c) - 1
    vol50 = pd.Series(v).rolling(50).mean().shift(1).values  # 당일 제외 50일 평균

    tiers = ((195, 0.50, "장기"), (65, 0.25, "단기"))

    # --- 1) 최근 10일 내 돌파 이벤트 (가장 최근 것)
    event = None
    for i in range(t, max(t - 10, 60), -1):
        for lb, md, kind in tiers:
            b = _base_at(h, l, i, lb, md)
            if b and c[i] > b[0] and c[i - 1] <= b[0] * 1.0001:
                event = (i, *b, kind)
                break
        if event:
            break

    out = {}
    if event:
        i, pivot, pk, depth, kind = event
        volr = v[i] / vol50[i] if vol50[i] and vol50[i] > 0 else np.nan
        ext = c[t] / pivot - 1
        out.update(pivot=pivot, base_weeks=(i - pk) / 5, base_depth=depth, bo_days=t - i,
                   bo_vol=volr, ext=ext, base_kind=kind)
        if c[t] < pivot * 0.97:
            st = "돌파 실패"
        elif c[t] < pivot:
            st = "피벗 근접"          # 돌파 후 피벗 바로 아래로 되밀림 → 재돌파 감시
        elif ext > MAX_EXT:
            st = "추격 금지"
        elif not np.isnan(volr) and volr >= BO_VOL:
            st = "매수 구간"
        else:
            st = "돌파(거래량 부족)"
    else:
        base = None
        for lb, md, kind in tiers:
            base = _base_at(h, l, t + 1, lb, md)
            if base:
                break
        if base:
            pivot, pk, depth = base
            ext = c[t] / pivot - 1
            out.update(pivot=pivot, base_weeks=(t + 1 - pk) / 5, base_depth=depth, ext=ext, base_kind=kind)
            st = "피벗 근접" if ext >= -0.05 else "베이스 형성 중"
        else:
            # 최근 25일 안에 고점이 있으면 → 베이스 없이 상승 중, 아니면 너무 깊음
            pk = max(0, t - 195) + int(np.argmax(h[max(0, t - 195):t + 1]))
            pivot = h[pk]
            out.update(pivot=pivot, ext=c[t] / pivot - 1)
            st = "베이스 없음" if t - pk < MIN_BASE else "베이스 너무 깊음"

    out["bp_status"] = st
    p = out.get("pivot")
    if p:
        out["buy_hi"] = p * (1 + MAX_EXT)
        out["stop"] = p * (1 - STOP)
        out["target"] = p * (1 + TARGET)
    return out


def action(bp: dict, market: dict | None):
    st = bp.get("bp_status")
    state = (market or {}).get("state", "")
    buy_ok = (market or {}).get("buy_ok", False)
    if st == "매수 구간":
        if buy_ok:
            return BUY_NOW
        if state.startswith("조정"):
            return "⚠ 시장 조정 — 소량만"
        return "⏸ 시장 약세 — 보류"
    if st in ("피벗 근접", "돌파(거래량 부족)"):
        return "👀 피벗 돌파+거래량 확인 시 매수" + ("" if buy_ok else " (시장 확인 필요)")
    if st == "추격 금지":
        return "✋ 눌림 후 재진입 대기"
    if st == "돌파 실패":
        return "❌ 보유 시 손절 점검"
    return "-"


def annotate(rows: list[dict], prices: dict, markets: dict):
    """rows 각 종목에 매수 시점 정보 추가 (in-place)."""
    for r in rows:
        bp = analyze(prices.get(r["ticker"]))
        r.update(bp)
        r["action"] = action(bp, markets.get(r["market"]))
        r["bp_rank"] = PRIORITY.get(bp.get("bp_status"), 9)
    return rows


def buy_table(ldf: pd.DataFrame, tdf: pd.DataFrame):
    """주도주 + 추세전환 후보를 합쳐 매수 시점 순으로 정렬."""
    parts = []
    if not ldf.empty:
        parts.append(ldf.assign(source="주도주"))
    if not tdf.empty:
        parts.append(tdf.assign(source="추세전환"))
    if not parts:
        return pd.DataFrame()
    df = pd.concat(parts, ignore_index=True)
    df = (df.sort_values(["bp_rank", "score"], ascending=[True, False])
            .groupby("ticker", as_index=False, sort=False).agg(
                {**{c: "first" for c in df.columns if c not in ("ticker", "source")},
                 "source": lambda s: "+".join(dict.fromkeys(s))}))
    df["_us"] = df["market"] == "US"
    df = df.sort_values(["_us", "bp_rank", "score"], ascending=[True, True, False]).drop(columns="_us")
    return df.reset_index(drop=True)
