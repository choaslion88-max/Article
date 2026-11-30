"""매수 시점 판단 (오닐식 베이스 패턴 → 피벗 돌파).

1. 베이스(바닥 다지기 구간) 찾기 — find_base()
   좌측 고점 = 최근 최대 39주(단기 13주) 안의 최고가, 그 뒤 최소 5주 이상 횡보/조정, 깊이 50%(단기 25%) 이하
   패턴을 판별해 오닐의 정의대로 피벗(매수 기준가)을 정한다.
   - 컵앤핸들   : 컵(깊이 12%↑, 6주↑) 오른쪽이 좌측 고점의 85% 이상 회복 후 1~5주, 깊이 2~12%의
                  손잡이(핸들)가 컵의 위쪽 절반에 형성 → 피벗 = 핸들 고점
   - 이중 바닥  : 저점 두 개(차이 4% 이내, 2주 이상 간격) 사이에 7% 이상 반등한 중간 고점 → 피벗 = 중간 고점
   - 평평한 베이스: 깊이 15% 이하, 5주 이상 → 피벗 = 베이스 최고가
   - 컵(손잡이 없음): 깊이 12%↑, 7주↑, 오른쪽이 좌측 고점의 85% 이상 회복 → 피벗 = 좌측 고점
   - 베이스(패턴 불명확): 위에 해당하지 않음 → 피벗 = 구간 최고가 (신뢰도 낮음)
2. 상태 판정
   - 매수 구간   : 최근 10일 안에 피벗을 종가로 처음 돌파, 현재가가 피벗~+5% 이내,
                   돌파일 거래량 ≥ 50일 평균 × 1.4
   - 돌파(거래량 부족): 위와 같지만 거래량 기준 미달
   - 추격 금지   : 피벗보다 5% 넘게 오름
   - 돌파 실패   : 돌파 후 피벗 -3% 아래로 다시 내려옴
   - 피벗 근접   : 피벗 아래 5% 이내 → 돌파 시 매수 감시
   - 베이스 형성 중 / 베이스 없음(신고가 진행) / 베이스 너무 깊음
3. 손절·목표는 '실제 매수가' 기준: 지금 매수 가능한 종목은 현재가, 아직 돌파 전이면 피벗(돌파 시 매수),
   관심종목에 내 매수가를 입력했으면 그 가격.  손절 -7%, 1차 목표 +20% (오닐: 7~8% 손절, 20~25% 익절)
4. 기술적 매수 조건 = 매수 구간 + 시장(M) '상승 추세'/'상승 전환 확인(팔로스루)'
   + 주가 > 50일선 > 200일선 + RS 80 이상 (5년 백테스트에서 이 조건일 때 지수 대비 초과수익이 뚜렷)
5. 최종 판단: 기술적 매수 조건을 모두 충족해도
   - C(최근 분기 EPS +25% 이상) 미충족 → '🔵 기술적 매수 후보(C 미충족)'
   - 베이스 패턴 불명확 → '🔵 피벗 유효성 확인 필요' (+ 피벗 산정 근거 표시)
   - 둘 다 → 두 사유를 함께 표시. 둘 다 통과해야 '🟢 지금 매수!'
"""
from __future__ import annotations

import numpy as np
import pandas as pd

MIN_BASE = 25            # 베이스 최소 5주
BO_VOL = 1.4             # 돌파일 거래량 ≥ 50일 평균 × 1.4
MAX_EXT = 0.05           # 피벗 대비 +5% 이내만 매수
STOP = 0.07
TARGET = 0.20
BUY_NOW = "🟢 지금 매수!"
MIN_RS_BUY = 80

HANDLE_MIN, HANDLE_MAX, HANDLE_MAX_DEPTH = 4, 25, 0.12
DB_TOL, DB_MIN_GAP, DB_MIN_RISE = 0.04, 10, 0.07
FLAT_MAX = 0.15
CUP_MIN_DEPTH = 0.12
CUP_MAX_DEPTH = 0.33          # 오닐: 컵 깊이 12~33% (그보다 깊으면 실패 위험 큼)
PRIOR_UP_CUP = 0.30           # 오닐: 베이스 전 30% 이상 상승 (컵앤핸들·이중 바닥·컵)
PRIOR_UP_FLAT = 0.20          # 평평한 베이스: 직전 20% 이상 상승 뒤의 횡보
DB_UNDERCUT_TOL = 0.01        # 이중 바닥 둘째 저점: 첫 저점을 밑돌거나 1% 이내

TIERS = ((195, 0.50, "장기"), (65, 0.25, "단기"))

# 화면 정렬 순서 (행동 우선)
ACTION_ORDER = [BUY_NOW, "🔵", "🟡", "⚪", "⚠", "⏸"]
STATUS_ORDER = {"피벗 근접": 6, "돌파(거래량 부족)": 7, "피벗 위(돌파 미확인)": 7, "베이스 형성 중": 8,
                "추격 금지": 9, "돌파 실패": 10, "베이스 없음": 11, "베이스 너무 깊음": 12, "데이터 부족": 13}
RANK_TEXT = "정렬 기준: ① 판단(🟢 지금 매수 → 🔵 기술적 매수 후보·피벗 확인 필요 → 🟡 약한 신호 → ⚪ 데이터 부족 → ⚠/⏸ 시장 대기 → 👀 피벗 근접 → 돌파·거래량 부족 → 베이스 형성 중 → 추격 금지 → 돌파 실패) ② 같은 단계 안에서는 CAN SLIM 점수 높은 순"


# ======================================================================
# 베이스 패턴 인식
# ======================================================================
def _local_lows(l, a, b, w=5):
    out = []
    for i in range(a, b):
        lo, hi = max(a, i - w), min(b, i + w + 1)
        if l[i] <= l[lo:hi].min():
            out.append(i)
    return out


def find_base(h, l, end, lookback=195, max_depth=0.50, c=None, v=None):
    """bar `end` 직전까지(end 미포함)의 베이스와 패턴. 없으면 None.
    반환 dict: pattern, pivot, pivot_idx, peak, low, depth, length, marks[(idx, price, label)], handle(a, b)
    c(종가)를 주면 '이미 돌파가 끝난 이중 바닥'을 걸러낸다."""
    start = max(0, end - lookback)
    if end - start < MIN_BASE:
        return None
    pk = start + int(np.argmax(h[start:end]))
    if end - pk < MIN_BASE:
        return None
    # 베이스 재시작: 좌측 고점 이후 10%↑ 조정 → 다시 고점의 95%↑까지 회복(3주↑ 뒤)했다면
    # 그 회복 고점부터 새 베이스로 본다 (오래된 구조가 아니라 가장 최근 베이스로 피벗을 잡기 위함)
    restarted = None
    for _ in range(4):
        left = h[pk]
        run_min = np.minimum.accumulate(l[pk:end])
        j = np.arange(pk, end)
        ok = ((h[pk:end] >= left * 0.95) & (np.r_[np.inf, run_min[:-1]] <= left * 0.90)
              & (j >= pk + 15) & (j <= end - MIN_BASE))
        if not ok.any():
            break
        s2 = int(j[ok][0])                       # 조정 후 처음 고점 근처로 회복한 지점
        pk2 = s2 + int(np.argmax(h[s2:end]))     # 그 이후의 최고가 = 새 베이스의 좌측 고점
        if end - pk2 < MIN_BASE or pk2 == pk:
            break
        restarted = restarted if restarted is not None else pk
        pk = pk2
    lo = pk + int(np.argmin(l[pk:end]))
    left, base_low = h[pk], l[lo]
    depth = 1 - base_low / left
    if depth > max_depth:
        return None
    length = end - pk
    mid = (left + base_low) / 2
    b = {"peak": pk, "low": lo, "depth": depth, "length": length, "left_high": left, "base_low": base_low,
         "marks": [(pk, left, "좌측 고점"), (lo, base_low, "저점")], "handle": None, "restarted_from": restarted}

    # 오닐: 베이스 이전에 의미 있는 상승(컵·이중 바닥 30%↑, 평평한 베이스 20%↑)이 있어야 한다
    src = c if c is not None else l
    a0 = max(0, pk - 130)
    prior_up = left / src[a0:pk].min() - 1 if pk - a0 >= 20 else None
    b["prior_up"] = prior_up

    def finish(pattern, pivot, pivot_idx, cup_like):
        """모양으로 정한 패턴·피벗에 오닐 조건(선행 상승·깊이) 충족 여부를 붙인다."""
        why = []
        need = PRIOR_UP_CUP if cup_like else PRIOR_UP_FLAT
        if prior_up is not None and prior_up < need:
            why.append(f"선행 상승 {prior_up:.0%} < {need:.0%}")
        if cup_like and depth > CUP_MAX_DEPTH:
            why.append(f"깊이 {depth:.0%} > 33%")
        b.update(pattern=pattern, pivot=pivot, pivot_idx=pivot_idx, pattern_valid=not why,
                 invalid_reason=", ".join(why) or None)
        return b

    # 1) 컵앤핸들 모양: 컵(깊이 12%↑) 오른쪽 고점(R)이 좌측 고점 85%↑, 이후 1~5주·깊이 2~12% 손잡이,
    #    손잡이는 베이스 위쪽 절반 & 50일선 위, 손잡이 포함 7주↑
    if depth >= CUP_MIN_DEPTH and lo < end - 1:
        R = lo + 1 + int(np.argmax(h[lo + 1:end]))
        hlen = end - 1 - R
        if R - pk >= 30 and h[R] >= left * 0.85 and h[R] > mid and HANDLE_MIN <= hlen <= HANDLE_MAX:
            hl = R + 1 + int(np.argmin(l[R + 1:end]))
            hd = 1 - l[hl] / h[R]
            above_ma = True
            if c is not None and hl >= 49:
                above_ma = bool(l[hl] >= c[hl - 49:hl + 1].mean())
            if 0.02 <= hd <= HANDLE_MAX_DEPTH and l[hl] > mid and above_ma:
                b.update(handle=(R, end - 1), handle_depth=hd)
                if v is not None and R >= 50:
                    b["handle_vol_dry"] = bool(np.nanmean(v[R + 1:end]) < np.nanmean(v[R - 50:R]))
                b["marks"] += [(R, h[R], "핸들 고점"), (hl, l[hl], "핸들 저점")]
                return finish("컵앤핸들", h[R], R, True)

    # 2) 이중 바닥 모양: W자. 두 저점 차이 4% 이내·2주↑ 간격, 둘째 저점이 첫 저점을 밑돌거나(언더컷) 1% 이내,
    #    중간 고점은 7%↑ 반등했지만 좌측 고점 아래, 깊이 12%↑, 7주↑
    if depth >= CUP_MIN_DEPTH and length >= 35:
        # 베이스 최저점(lo)과, 거기서 2주 이상 떨어진 저점들 중 가장 낮은 것을 W의 두 바닥으로 사용
        lows = [i for i in _local_lows(l, pk + 3, end - 2)
                if l[i] <= base_low * (1 + DB_TOL) and abs(i - lo) >= DB_MIN_GAP]
        if lows:
            other = min(lows, key=lambda i: l[i])
            a, z = min(lo, other), max(lo, other)
            M = a + int(np.argmax(h[a:z + 1]))
            broken = c is not None and z + 1 < end and c[z + 1:end].max() > h[M]   # 이미 돌파가 끝난 W
            undercut = l[z] <= l[a] * (1 + DB_UNDERCUT_TOL)
            if (a < M < z and h[M] / max(l[a], l[z]) - 1 >= DB_MIN_RISE and h[M] < left
                    and not broken and undercut):
                b["marks"] = [(pk, left, "좌측 고점"), (a, l[a], "첫 저점"), (M, h[M], "중간 고점"),
                              (z, l[z], "둘째 저점")]
                return finish("이중 바닥", h[M], M, True)

    # 3) 평평한 베이스: 5주↑, 깊이 15% 이하 (선행 상승 20%↑ 필요)
    if depth <= FLAT_MAX:
        return finish("평평한 베이스", left, pk, False)

    # 4) 컵(손잡이 없음): 깊이 12%↑, 7주↑, 오른쪽이 좌측 고점 85%↑ 회복
    recovered = h[lo:end].max() >= left * 0.85
    if length >= 35 and recovered:
        return finish("컵(손잡이 없음)", left, pk, True)

    # 5) 불명확 — 어떤 모양에도 맞지 않는 이유
    why = []
    if length < 35:
        why.append(f"기간 {length / 5:.1f}주 < 7주이고 깊이 {depth:.0%} > 15%")
    if not recovered:
        why.append("오른쪽이 좌측 고점의 85%까지 회복하지 못함")
    b.update(pattern=UNCLEAR_PATTERN, pivot=left, pivot_idx=pk, pattern_valid=False,
             unclear_reason=", ".join(why) or "컵·이중바닥·평평한 베이스 모양이 아님")
    return b


def base_note(b: dict, idx) -> str:
    """피벗 산출 근거 문장 (+ 오닐 조건 미달이면 그 이유)."""
    txt = _base_note(b, idx)
    if b.get("invalid_reason"):
        txt += f" ⚠ 오닐 조건 미달: {b['invalid_reason']}"
    return txt


def _base_note(b: dict, idx) -> str:
    d = lambda i: pd.Timestamp(idx[i]).strftime("%y-%m-%d")  # noqa: E731
    p = lambda x: f"{x:,.2f}" if x < 1000 else f"{x:,.0f}"  # noqa: E731
    pat, wk = b["pattern"], b["length"] / 5
    pu = b.get("prior_up")
    tail = f" · 깊이 {b['depth']:.0%} · {wk:.0f}주" + (f" · 선행 상승 {pu:.0%}" if pu is not None else "")
    if pat == "컵앤핸들":
        R = b["pivot_idx"]
        dry = b.get("handle_vol_dry")
        vol = "" if dry is None else f", 핸들 거래량 감소 {'✔' if dry else '✘'}"
        return (f"컵앤핸들: 좌측고점 {d(b['peak'])} {p(b['left_high'])} → 저점 {d(b['low'])} {p(b['base_low'])}"
                f" → 핸들 고점 {d(R)} {p(b['pivot'])} = 피벗 (핸들 깊이 {b['handle_depth']:.0%}{vol})" + tail)
    if pat == "이중 바닥":
        (_, _, _), (a, la, _), (M, hm, _), (z, lz, _) = b["marks"]
        return (f"이중 바닥: 저점 {d(a)} {p(la)} / {d(z)} {p(lz)}, 중간 고점 {d(M)} {p(hm)} = 피벗"
                f" (좌측고점 {d(b['peak'])} {p(b['left_high'])})" + tail)
    if pat == "베이스(패턴 불명확)":
        return (f"베이스(패턴 불명확 — {b.get('unclear_reason')}): 구간 최고가 {d(b['pivot_idx'])} {p(b['pivot'])} = 피벗,"
                f" 저점 {d(b['low'])} {p(b['base_low'])}" + tail)
    return f"{pat}: 구간 최고가 {d(b['pivot_idx'])} {p(b['pivot'])} = 피벗, 저점 {d(b['low'])} {p(b['base_low'])}" + tail


def breakout_at(h, l, c, i, v=None):
    """bar i 종가가 직전 베이스의 피벗을 처음 돌파했는가 → base dict(+kind) 또는 None.
    라이브 판정과 백테스트가 같은 함수를 쓴다."""
    if i < 1:
        return None
    for lb, md, kind in TIERS:
        b = find_base(h, l, i, lb, md, c, v)
        if b and c[i] > b["pivot"] and c[i - 1] <= b["pivot"] * 1.0001:
            b["kind"] = kind
            return b
    return None


def current_base(h, l, end, c=None, v=None):
    for lb, md, kind in TIERS:
        b = find_base(h, l, end, lb, md, c, v)
        if b:
            b["kind"] = kind
            return b
    return None


# ======================================================================
# RS선
# ======================================================================
def rs_line_info(c: pd.Series, bench: pd.Series | None):
    """RS선(종목÷지수)의 52주 신고가 여부와 추세.
    rs_new_high: RS선이 52주 최고치(0.5% 이내) / rs_lead: 그런데 주가는 아직 고점 -3% 아래(선행 신고가)
    rs_off_high: RS선의 52주 고점 대비 위치 / rs_trend: RS선이 50일 평균 위 & 50일 평균 상승 = '상승'"""
    if bench is None or len(bench) < 200:
        return {}
    b = bench.reindex(c.index).ffill()
    rs = (c / b).dropna()
    if len(rs) < 200:
        return {}
    hi = rs.iloc[-252:].max()
    off = rs.iloc[-1] / hi - 1
    ma = rs.rolling(50).mean()
    up = bool(rs.iloc[-1] > ma.iloc[-1] and ma.iloc[-1] > ma.iloc[-11])
    new_high = off >= -0.005
    lead = bool(new_high and c.iloc[-1] < c.iloc[-252:].max() * 0.97)
    if lead:
        text = "★ 선행 신고가"
    elif new_high:
        text = "✔ 52주 신고가"
    else:
        text = f"✘ 고점 {off:+.0%} · {'상승' if up else '하락'}"
    return {"rs_new_high": bool(new_high), "rs_lead": lead, "rs_off_high": off,
            "rs_trend": "상승" if up else "하락", "rs_line": text}


def rs_line_flag(c: pd.Series, bench: pd.Series | None):
    """(하위 호환) '선행★' / '신고가' / '' / None"""
    info = rs_line_info(c, bench)
    if not info:
        return None
    return "선행★" if info["rs_lead"] else "신고가" if info["rs_new_high"] else ""


# ======================================================================
# 종목 분석
# ======================================================================
def analyze(df: pd.DataFrame, region: str = "KR", bench: pd.Series | None = None, now_utc=None):
    if df is None or len(df) < 120:
        return {"bp_status": "데이터 부족"}
    h = df["High"].astype(float).values if "High" in df else df["Close"].astype(float).values
    l = df["Low"].astype(float).values if "Low" in df else df["Close"].astype(float).values
    c = df["Close"].astype(float).values
    v = df["Volume"].astype(float).fillna(0).values
    t = len(c) - 1
    vol50 = pd.Series(v).rolling(50).mean().shift(1).values  # 당일 제외 50일 평균

    # 장중이면 오늘 거래량을 하루 전체 예상치로 환산
    import session
    vf = session.intraday_factor(region, df.index[-1], now_utc)
    v = v.copy()
    if vf:
        v[t] = v[t] / vf

    out = {"vol_est": bool(vf), "vol50": vol50[t], "need_vol": vol50[t] * BO_VOL if vol50[t] > 0 else np.nan,
           "today_vol": v[t], "today_vol_ratio": v[t] / vol50[t] if vol50[t] > 0 else np.nan}
    out.update(rs_line_info(df["Close"].astype(float), bench))

    # --- 1) 최근 10일 내 돌파 이벤트 (가장 최근 것)
    base, bo = None, None
    for i in range(t, max(t - 10, 60), -1):
        b = breakout_at(h, l, c, i, v)
        if b:
            base, bo = b, i
            break

    if base is not None:
        pivot = base["pivot"]
        volr = v[bo] / vol50[bo] if vol50[bo] and vol50[bo] > 0 else np.nan
        ext = c[t] / pivot - 1
        out.update(bo_days=t - bo, bo_vol=volr, bo_date=df.index[bo], ext=ext,
                   bo_vol_ok=bool(not np.isnan(volr) and volr >= BO_VOL))
        if c[t] < pivot * 0.97:
            st = "돌파 실패"
        elif c[t] < pivot:
            st = "피벗 근접"          # 돌파 후 피벗 바로 아래로 되밀림 → 재돌파 감시
        elif ext > MAX_EXT:
            st = "추격 금지"
        elif out["bo_vol_ok"]:
            st = "매수 구간"
        else:
            st = "돌파(거래량 부족)"
        end = bo
    else:
        base = current_base(h, l, t + 1, c, v)
        if base is not None:
            ext = c[t] / base["pivot"] - 1
            out["ext"] = ext
            if ext > MAX_EXT:
                st = "추격 금지"
            elif ext > 0:
                st = "피벗 위(돌파 미확인)"     # 피벗 위지만 최근 10일 내 거래량 실린 첫 돌파가 없음
            else:
                st = "피벗 근접" if ext >= -0.05 else "베이스 형성 중"
            end = t + 1
        else:
            # 유효한 베이스가 없으므로 피벗·손절·목표가를 제시하지 않는다 (고점 대비 거리만 참고용).
            pk = max(0, t - 195) + int(np.argmax(h[max(0, t - 195):t + 1]))
            out.update(from_pivot_high=c[t] / h[pk] - 1)
            st = "베이스 없음" if t - pk < MIN_BASE else "베이스 너무 깊음"

    out["bp_status"] = st
    if base is not None:
        idx = df.index
        out.update(pivot=base["pivot"], pattern=base["pattern"], base_kind=base["kind"],
                   pattern_valid=base.get("pattern_valid", True), invalid_reason=base.get("invalid_reason"),
                   base_weeks=base["length"] / 5, base_depth=base["depth"],
                   pivot_note=base_note(base, idx), pivot_date=idx[base["pivot_idx"]],
                   base_start=idx[base["peak"]], base_end=idx[min(end, t)],
                   base_marks=[(idx[i], float(p), lab) for i, p, lab in base["marks"]],
                   handle=(idx[base["handle"][0]], idx[base["handle"][1]]) if base.get("handle") else None,
                   buy_hi=base["pivot"] * (1 + MAX_EXT))
        # 손절·목표의 기준 매수가
        if st in ("매수 구간", "돌파(거래량 부족)"):
            out["entry_ref"], out["entry_basis"] = c[t], "현재가(지금 매수 시)"
        elif st in ("피벗 근접", "베이스 형성 중"):
            out["entry_ref"], out["entry_basis"] = base["pivot"], "피벗(돌파 시 매수)"
        elif st == "피벗 위(돌파 미확인)":
            out["entry_ref"], out["entry_basis"] = c[t], "현재가(매수 시)"
        elif st == "돌파 실패":
            out["entry_ref"], out["entry_basis"] = base["pivot"], "피벗(돌파일 매수 가정)"
        if out.get("entry_ref"):
            out["stop"] = out["entry_ref"] * (1 - STOP)
            out["target"] = out["entry_ref"] * (1 + TARGET)
    return out


def _missing(x):
    return x is None or (isinstance(x, float) and np.isnan(x))


def strong_stock(row: dict | None):
    """지금 매수의 종목 조건: 주가 > 50일선 > 200일선 & RS 80 이상.
    현재가·50일선·200일선·RS 중 하나라도 없으면 None (→ 매수 신호를 내지 않는다)."""
    if not row or any(_missing(row.get(k)) for k in ("price", "ma50", "ma200", "rs")):
        return None
    return bool(row["price"] > row["ma50"] > row["ma200"] and row["rs"] >= MIN_RS_BUY)


NO_DATA = "⚪ 데이터 부족(RS·이동평균) — 매수 신호 보류"


UNCLEAR_PATTERN = "베이스(패턴 불명확)"
C_MIN = 0.25            # C: 최근 분기 EPS 전년동기 대비 +25% 이상 (점수 배점의 C 기준과 동일)
LABEL_NO_C = "기술적 매수 후보(C 미충족)"
LABEL_PIVOT = "피벗 유효성 확인 필요"


def final_checks(bp: dict, row: dict | None):
    """기술적 매수 조건을 모두 충족한 종목의 최종 확인.
    반환: (미충족 항목 라벨 목록, 사유 설명 목록). 둘 다 비어 있으면 '지금 매수!'."""
    labels, reasons = [], []
    qg = (row or {}).get("q_growth")
    note = (row or {}).get("q_eps_note")
    note = None if _missing(note) else note
    if _missing(qg) or qg < C_MIN:
        labels.append(LABEL_NO_C)
        if _missing(qg):
            cur = {"흑자전환": "흑자전환(증가율 산정 불가)", "적자지속": "적자 지속"}.get(note, "EPS 데이터 없음")
        else:
            cur = f"{qg:+.0%}" + (f" ({note})" if note else "")
        reasons.append(f"C 미충족: 최근 분기 EPS 전년동기 대비 {cur} (기준 +25% 이상, 순이익으로 대체하지 않음)")
    if bp.get("pattern") == UNCLEAR_PATTERN:
        labels.append(LABEL_PIVOT)
        reasons.append("베이스 패턴 불명확 → 피벗 산정 근거: " + str(bp.get("pivot_note") or "구간 최고가"))
    elif bp.get("pattern_valid") is False:
        labels.append(LABEL_PIVOT)
        reasons.append(f"{bp.get('pattern')} 모양이지만 오닐 조건 미달({bp.get('invalid_reason')}) → 피벗 산정 근거: "
                       + str(bp.get("pivot_note") or ""))
    return labels, reasons


def decide(bp: dict, market: dict | None, row: dict | None = None):
    """최종 매수 판단 → (판단 문구, 판단 사유). 매수 시점 분석·점수·가격은 바꾸지 않고 문구만 결정한다."""
    act = _technical_action(bp, market, row)
    if act != BUY_NOW:
        return act, ""
    labels, reasons = final_checks(bp, row)
    if not labels:
        return BUY_NOW, ""
    return "🔵 " + " · ".join(labels), " / ".join(reasons)


def action(bp: dict, market: dict | None, row: dict | None = None):
    return decide(bp, market, row)[0]


def _technical_action(bp: dict, market: dict | None, row: dict | None = None):
    st = bp.get("bp_status")
    state = (market or {}).get("state", "")
    buy_ok = (market or {}).get("buy_ok", False)
    if st == "매수 구간":
        if buy_ok:
            strong = strong_stock(row)
            if strong is None:
                return NO_DATA
            if strong is False:
                return "🟡 약한 신호(RS·추세 부족)"
            return BUY_NOW
        if state.startswith("조정"):
            return "⚠ 시장 조정 — 소량만"
        return "⏸ 시장 약세 — 보류"
    if st in ("피벗 근접", "돌파(거래량 부족)", "피벗 위(돌파 미확인)"):
        return "👀 피벗 돌파+거래량 확인 시 매수" + ("" if buy_ok else " (시장 확인 필요)")
    if st == "추격 금지":
        return "✋ 눌림 후 재진입 대기"
    if st == "돌파 실패":
        return "❌ 보유 시 손절 점검"
    return "-"


def rank_of(action_text: str, status: str) -> int:
    a = str(action_text or "")
    for i, prefix in enumerate(ACTION_ORDER):
        if a.startswith(prefix):
            return i
    return STATUS_ORDER.get(status, 14)


# ======================================================================
# 보유 종목(내 매수가) 관리
# ======================================================================
def position(row: dict, buy_price: float) -> dict:
    """내 매수가 기준 손익·손절·목표·매도 신호."""
    price = row.get("price")
    if not buy_price or price is None:
        return {}
    stop, target = buy_price * (1 - STOP), buy_price * (1 + TARGET)
    pnl = price / buy_price - 1
    sig = "보유"
    if price <= stop:
        sig = "🔴 손절! (매수가 -7% 이탈)"
    elif pnl >= TARGET:
        sig = "💰 익절 검토 (+20% 도달)"
    elif row.get("ma50") and price < row["ma50"] and (row.get("today_vol_ratio") or 0) >= BO_VOL:
        sig = "⚠ 50일선 대량 이탈"
    return {"buy_price": buy_price, "pnl": pnl, "stop": stop, "target": target,
            "entry_ref": buy_price, "entry_basis": "내 매수가", "sell_signal": sig}


def annotate(rows: list[dict], prices: dict, markets: dict, bench: dict | None = None):
    """rows 각 종목에 매수 시점 정보 추가 (in-place)."""
    import session
    bench = bench or {}
    for r in rows:
        b = bench.get(r["market"])
        bp = analyze(prices.get(r["ticker"]), session.region_of(r["market"]),
                     b["Close"] if b is not None else None)
        r.update(bp)
        m = markets.get(r["market"]) or {}
        r["m_state"] = m.get("state", "-")
        r["action"], r["buy_reason"] = decide(bp, m, r)
        r["bp_rank"] = rank_of(r["action"], bp.get("bp_status"))
        if r.get("buy_price"):
            r.update(position(r, r["buy_price"]))
    return rows


def buy_table(ldf: pd.DataFrame, tdf: pd.DataFrame):
    """주도주 + 추세전환 후보를 합쳐 '행동 우선순위 → 점수' 순으로 정렬."""
    parts = []
    if not ldf.empty:
        parts.append(ldf.assign(source="주도주"))
    if not tdf.empty:
        parts.append(tdf.assign(source="추세전환"))
    if not parts:
        return pd.DataFrame()
    df = pd.concat(parts, ignore_index=True)
    df = (df.sort_values(["bp_rank", "cs_score"], ascending=[True, False])
            .groupby("ticker", as_index=False, sort=False).agg(
                {**{c: "first" for c in df.columns if c not in ("ticker", "source")},
                 "source": lambda s: "+".join(dict.fromkeys(s))}))
    df["_us"] = df["market"] == "US"
    df = df.sort_values(["_us", "bp_rank", "cs_score"], ascending=[True, True, False]).drop(columns="_us")
    return df.reset_index(drop=True)
