"""미래 실적 변곡점 스크리너 (Forward Earnings Catalyst Scanner) — 엔진.

찾는 것: 이미 돈을 잘 버는 기업이 아니라, 앞으로 돈을 많이 벌 수밖에 없는 구체적인 계기가 있는데
시장이 그 규모를 과소평가하는 기업 (예: GTA6 출시 6~12개월 전의 테이크투).

점수 (100점, 백테스트 전 초기 설계값):
  미래 실적 개선 촉매 30 : 6~12개월 안에 실현될 구체적 사업 이벤트 (catalyst.py)
  미래 이익 증가율   25 : 향후 4개 분기(NTM) 이익 30%↑ 증가 또는 흑자 전환 + 2년 누적 이익 증가
  주가 선반영 여부   25 : 이익 증가율 vs 6개월 주가 상승률 괴리, 업종 적정 멀티플 기준 상승 여력, 실적 미달 시 하락 위험
  실적 전망치 변화   10 : 최근 90일 컨센서스(올해·내년 EPS) 상향
  실적 실현 가능성   10 : 수주잔고·계약부채(선수금·예약판매)·공급계약, 매출 동반 성장, 재무 건전성
  ※ 적자 기업이라는 이유로 제외하지 않고, 52주 신고가 근접 같은 주가 조건도 넣지 않는다.

2단계로 계산한다.
  1단계(전체 종목): 전망치·주가·재무로 '정량 점수'(미래 이익·선반영·전망 변화·재무)
  2단계(정량 상위 + 내 촉매 입력 종목 + 공시 이벤트 탐색 종목): 공시·리포트·뉴스에서 촉매를 찾고 수주잔고를 확인
"""
from __future__ import annotations

import datetime as dt
import json
import os
from concurrent.futures import ThreadPoolExecutor, as_completed

import numpy as np
import pandas as pd

import catalyst as cat

WEIGHTS = {"촉매": 30, "미래이익": 25, "선반영": 25, "전망변화": 10, "실현가능성": 10}
GROWTH_FULL = 0.30          # 향후 4개 분기 이익 +30% 에서 만점
CUM2_FULL = 0.60            # 2년 누적(작년 → 내년) +60% 에서 만점
GAP_FULL = 0.50             # (이익 증가율 - 6개월 주가 상승률) 50%p 에서 만점
UPSIDE_FULL = 0.40          # 적정가치 대비 상승 여력 40% 에서 만점
REV_FULL = 0.15             # 90일 전망 상향 15% 에서 만점
MISS, DERATE = 0.70, 0.80   # 하락 위험 시나리오: 이익이 전망의 70%, 멀티플 20% 할인
PE_MIN, PE_MAX = 6.0, 40.0  # 적정 멀티플 범위 제한
LOW_PE_RATIO, UPSIDE_CAP = 0.4, 1.0   # 자기 PER 이 업종의 40% 미만이면 '경기 정점·일회성 이익' 의심 → 여력 +100% 상한, 점수 절반
BUY_MIN_UPSIDE = 0.0         # 🚀 변곡점 후보는 현재가가 적정가치보다 낮아야(상승 여력 > 0) 한다

DISCOVER_MAX_US, DISCOVER_MAX_KR = 150, 100   # 이벤트 탐색으로 추가할 최대 종목 수
BUY, CHECK, IDEA, PRICED, WATCH, NODATA = ("🚀 변곡점 후보", "🔎 촉매 확인 필요", "💡 촉매 있음·전망 미반영",
                                           "⚠ 선반영 큼", "· 관찰", "－ 전망치 없음")
FAILED = "⛔ 조회 실패"          # Yahoo 요청 제한 등으로 전망치를 못 받음 — '전망치 없음'과 구분
DOWNREV = "📉 전망치 하향 중"     # 후보 조건은 맞지만 최근 30일 전망치가 꺾이는 중
VERDICT_ORDER = [BUY, IDEA, CHECK, PRICED, DOWNREV, WATCH, NODATA, FAILED]
DOWN_NTM = -0.03             # 향후 4개 분기 EPS 전망이 30일 사이 -3% 이하
DOWN_MIN, DOWN_RATIO = 3, 2  # 또는 30일 하향 3건↑ & 상향의 2배↑ (그리고 향후 4개 분기 전망이 오르지 않음)


def _num(x):
    try:
        v = float(x)
        return None if np.isnan(v) or np.isinf(v) else v
    except (TypeError, ValueError):
        return None


def _m(x):
    return x is None or (isinstance(x, float) and np.isnan(x))


def _get(df, row, col):
    try:
        return _num(df.loc[row, col])
    except Exception:  # noqa: BLE001
        return None


def _lin(x, full):
    if _m(x) or x <= 0:
        return 0.0
    return min(x / full, 1.0)


# ======================================================================
# 1) 데이터 수집
# ======================================================================
def _yahoo(ticker, retries=4):
    """반환 (eps_trend, eps_revisions, earnings_estimate, revenue_estimate, info, earnings_history).
    저장해 둔 부분은 재사용(ydata). 요청 제한이면 RuntimeError — '전망치 없음'으로 넘기지 않는다."""
    import ydata
    _, tv, info, eh = ydata.estimates(ticker, retries)
    info = dict(info or {})
    info["_ends"] = tv.get("ends") or {}                # 올해·내년 전망의 회계연도 종료일 (향후 4분기 가중치에 사용)
    return tv.get("tr"), tv.get("rv"), tv.get("ee"), tv.get("re"), info, eh


def _naver_kr(code):
    """국장 보강: 최근 4개 분기 EPS 합(TTM), 부채비율, 당좌비율, 연간 EPS 실적."""
    import krfin
    out = {}
    try:
        rows, act, cons = krfin._table(krfin._get(code, "finance/quarter"))
        eps = [rows.get("EPS", {}).get(k) for k in act]
        eps = [v for v in eps if v is not None]
        if len(eps) >= 4:
            out["ttm_eps_naver"] = float(sum(eps[-4:]))
    except Exception:  # noqa: BLE001
        pass
    try:
        rows, act, cons = krfin._table(krfin._get(code, "finance/annual"))
        if act:
            last = act[-1]
            out["debt_ratio_kr"] = rows.get("부채비율", {}).get(last)
            out["quick_ratio_kr"] = rows.get("당좌비율", {}).get(last)
            out["eps_hist"] = [rows.get("EPS", {}).get(k) for k in act]
    except Exception:  # noqa: BLE001
        pass
    return out


def fetch_one(ticker: str, market: str):
    rec = {"ticker": ticker}
    try:
        tr, rv, ee, re_, info, eh = _yahoo(ticker)
    except Exception as e:  # noqa: BLE001
        return {**rec, "error": str(e)}
    for per, tag in (("0y", "fy1"), ("+1y", "fy2"), ("0q", "q0"), ("+1q", "q1")):
        rec[f"{tag}_eps"] = _get(tr, per, "current") if _get(tr, per, "current") is not None else _get(ee, per, "avg")
        for lag, key in (("7daysAgo", "7d"), ("30daysAgo", "30d"), ("90daysAgo", "90d")):
            v = _get(tr, per, lag)
            rec[f"{tag}_eps_{key}"] = None if v == 0 else v          # 0.0 은 '자료 없음'으로 본다
        rec[f"{tag}_analysts"] = _get(ee, per, "numberOfAnalysts")
        rec[f"{tag}_ago"] = _get(ee, per, "yearAgoEps")
        rec[f"{tag}_up30"] = _get(rv, per, "upLast30days")
        rec[f"{tag}_down30"] = _get(rv, per, "downLast30days")
    ends = info.get("_ends") or {}
    rec["fy1_end"], rec["fy2_end"] = ends.get("0y"), ends.get("+1y")
    rec["fy0_eps"] = rec.pop("fy1_ago")
    fill = None
    if market != "US" and _m(rec.get("fy1_eps")) and _m(rec.get("fy2_eps")):
        import krcons                                   # Yahoo 에 전망치가 정말 없는 국장 종목 → 네이버 컨센서스
        fill = krcons.safe_consensus(ticker[:6]) or None
    if fill:
        for tag in ("fy1", "fy2"):
            for k in ("eps", "eps_7d", "eps_30d", "eps_90d"):
                rec[f"{tag}_{k}"] = fill.get(f"{tag}_{k}")
            rec[f"{tag}_analysts"] = fill.get("analysts")
            rec[f"{tag}_up30"] = rec[f"{tag}_down30"] = None
        rec["fy0_eps"] = fill.get("fy0_eps") if not _m(fill.get("fy0_eps")) else rec.get("fy0_eps")
        rec["fy1_end"], rec["fy2_end"] = fill.get("fy1_end"), fill.get("fy2_end")
        rec["est_src"] = fill["est_src"]
    rec.pop("fy2_ago", None)
    rec["rev0"] = _get(re_, "0y", "yearAgoRevenue")
    rec["rev1"] = _get(re_, "0y", "avg")
    rec["rev2"] = _get(re_, "+1y", "avg")
    if fill:                                              # 매출도 같은 출처로 (단위가 달라 섞지 않음)
        rec["rev0"], rec["rev1"], rec["rev2"] = fill.get("fy0_sales"), fill.get("fy1_sales"), fill.get("fy2_sales")
    for k_in, k_out in (("trailingEps", "ttm_eps"), ("marketCap", "mcap"), ("debtToEquity", "de_ratio"),
                        ("currentRatio", "current_ratio"), ("totalCash", "cash"), ("totalDebt", "debt"),
                        ("freeCashflow", "fcf"), ("operatingCashflow", "ocf"), ("targetMeanPrice", "target_mean"),
                        ("numberOfAnalystOpinions", "target_n"), ("lastFiscalYearEnd", "fy_end_ts")):
        rec[k_out] = _num(info.get(k_in))
    rec["ttm_eps_gaap"] = rec["ttm_eps"]
    # 최근 4개 분기 실적 EPS — 전망치와 같은 기준(조정 EPS)인 실적 발표 이력을 우선 사용 (GAAP 과 섞이면 가짜 흑자전환 발생)
    if eh is not None and not getattr(eh, "empty", True) and "epsActual" in eh.columns:
        a = pd.to_numeric(eh["epsActual"], errors="coerce")
        try:
            a = a.sort_index()
        except Exception:  # noqa: BLE001
            pass
        a = a.dropna()
        if len(a) >= 4:
            rec["ttm_eps"] = float(a.iloc[-4:].sum())
            rec["ttm_src"] = "실적 발표 이력"
    rec["sector"], rec["industry"] = info.get("sector"), info.get("industry")
    rec["currency"], rec["fin_currency"] = info.get("currency"), info.get("financialCurrency")
    # 전망치(EPS) 통화 — Yahoo 전망치 표가 알려 주는 값. 재무제표 통화와 다를 수 있다
    # (예: TSM 은 재무제표가 TWD 지만 전망치는 ADR 기준 USD, ASML 은 전망치가 EUR).
    if fill:
        rec["eps_ccy"] = "KRW"
    elif tr is not None and "currency" in getattr(tr, "columns", []):
        try:
            rec["eps_ccy"] = str(tr["currency"].dropna().iloc[0])
        except (IndexError, KeyError):
            pass
    rec["yname"] = info.get("shortName") or info.get("longName")
    # 위험 점검용 값 (모멘텀과 같은 요청을 재사용)
    try:
        import ydata
        stmt = ydata.statements(ticker)
    except Exception:  # noqa: BLE001
        stmt = None
    import quality
    rec.update(quality.raw_fields(info, {"tr": tr, "rv": rv, "ee": ee}, stmt))
    if market != "US":
        rec.update(_naver_kr(ticker[:6]))
        if _m(rec.get("ttm_eps")) and not _m(rec.get("ttm_eps_naver")):
            rec["ttm_eps"] = rec["ttm_eps_naver"]
            rec["ttm_src"] = "네이버 분기 EPS"
    return rec


def _fetch_pass(items, workers, progress, out, fetch):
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


def fetch_all(items, workers=8, progress=None, log=print, retry_wait=30, fetch=None):
    """실적 모멘텀과 같은 방식: 실패 종목만 30초·90초 뒤 천천히 다시 조회."""
    import earnmom
    return earnmom.retry_fetch(items, fetch or fetch_one, workers, progress, log, retry_wait)


# ======================================================================
# 2) 지표
# ======================================================================
def change(cur, ago):
    """전망치 변화율. 적자 전망이 줄거나 흑자로 바뀌어도 '+'(개선)로 계산. 기준이 0 이면 None. ±200% 제한."""
    if _m(cur) or _m(ago) or ago == 0:
        return None
    v = (cur - ago) / abs(ago)
    return max(-2.0, min(2.0, v))


def fy_fraction(r, today):
    """올해(FY1) 회계연도 경과 비율 (0~1)과 결산월.
    FY1 전망의 종료일(fy1_end)이 있으면 그 날짜까지 남은 기간으로 직접 계산한다 — 결산이 끝났는데 아직 실적
    발표 전이라 '올해'가 끝난 회계연도를 가리키는 경우(경과 100%)나 결산월이 바뀐 회사도 맞게 처리된다.
    없으면 직전 결산일(없으면 12월 결산 가정)로부터 추정."""
    end = r.get("fy1_end")
    if isinstance(end, str) and end:
        try:
            e = dt.date.fromisoformat(end[:10])
            return 1.0 - min(max((e - today).days / 365.25, 0.0), 1.0), e.month
        except ValueError:
            pass
    ts = r.get("fy_end_ts")
    if not _m(ts):
        last = dt.datetime.fromtimestamp(ts, dt.timezone.utc).date()
    else:
        last = dt.date(today.year - 1, 12, 31)
    return min(max((today - last).days / 365.25, 0.0), 1.0), last.month


def price_metrics(df: pd.DataFrame | None):
    if df is None or len(df) < 30:
        return {}
    c = df["Close"].astype(float)
    p = float(c.iloc[-1])
    out = {"price": p, "data_date": str(df.index[-1])[:10]}

    def ret(days):
        p0 = c.asof(c.index[-1] - pd.Timedelta(days=days))
        return None if _m(p0) or p0 <= 0 else p / p0 - 1
    out["ret_6m"], out["ret_3m"], out["ret_12m"] = ret(182), ret(91), ret(365)
    if len(c) >= 200:
        ma50, ma200 = c.iloc[-50:].mean(), c.iloc[-200:].mean()
        out["ma50"], out["ma200"] = float(ma50), float(ma200)
        out["trend_txt"] = ("상승 추세(주가>50일>200일)" if p > ma50 > ma200 else
                            "200일선 위" if p > ma200 else "200일선 아래")
    out["from_high"] = p / c.iloc[-252:].max() - 1
    return out


def add_metrics(r: dict, today: dt.date | None = None):
    today = today or dt.date.today()
    frac, fy_month = fy_fraction(r, today)
    r["fy_end_month"] = fy_month
    e0, e1, e2, ttm = r.get("fy0_eps"), r.get("fy1_eps"), r.get("fy2_eps"), r.get("ttm_eps")
    # 향후 4개 분기(NTM) EPS = 올해 남은 기간 + 내년 경과분 (회계연도 경과 비율로 가중)
    ntm = None if _m(e1) or _m(e2) else e1 * (1 - frac) + e2 * frac
    r["ntm_eps"] = ntm
    # 30일 전 같은 가중치로 본 향후 4개 분기 EPS → 전망이 꺾이는지
    e1_30, e2_30 = r.get("fy1_eps_30d"), r.get("fy2_eps_30d")
    ntm30 = None if _m(e1_30) or _m(e2_30) else e1_30 * (1 - frac) + e2_30 * frac
    r["ntm_chg30"] = (ntm / ntm30 - 1) if ntm is not None and ntm30 is not None and ntm30 > 0 else None
    r["turnaround"] = bool(ntm is not None and not _m(ttm) and ttm <= 0 < ntm)
    r["ntm_growth"] = (ntm / ttm - 1) if ntm is not None and not _m(ttm) and ttm > 0 else None
    r["fy2_growth"] = (e2 / e1 - 1) if not _m(e1) and not _m(e2) and e1 > 0 else None
    r["cum2"] = (e2 / e0 - 1) if not _m(e0) and not _m(e2) and e0 > 0 else None
    r["turn2"] = bool(not _m(e0) and not _m(e2) and e0 <= 0 < e2)
    r["loss_narrow"] = bool(not _m(e2) and e2 < 0 and not _m(e0) and e0 < 0 and e2 > e0 * 0.5)
    # 매출 동반 성장
    r0, r1, r2 = r.get("rev0"), r.get("rev1"), r.get("rev2")
    r["rev_g1"] = (r1 / r0 - 1) if not _m(r0) and not _m(r1) and r0 > 0 else None
    r["rev_g2"] = (r2 / r1 - 1) if not _m(r1) and not _m(r2) and r1 > 0 else None
    # 전망치 변화
    r["fy1_rev90"] = change(e1, r.get("fy1_eps_90d"))
    r["fy2_rev90"] = change(e2, r.get("fy2_eps_90d"))
    ups = [x for x in (r.get("fy1_up30"), r.get("fy2_up30")) if not _m(x)]
    dns = [x for x in (r.get("fy1_down30"), r.get("fy2_down30")) if not _m(x)]
    r["up30"] = sum(ups) if ups else None
    r["down30"] = sum(dns) if dns else None
    an = [x for x in (r.get("fy1_analysts"), r.get("fy2_analysts")) if not _m(x)]
    r["analysts"] = max(an) if an else None
    # 이익 증가율(괴리 계산용): 흑자 전환은 100%로 본다
    g = 1.0 if r["turnaround"] else r["ntm_growth"]
    r["growth_for_gap"] = None if g is None else min(g, 1.0)
    r["gap"] = None if r["growth_for_gap"] is None or _m(r.get("ret_6m")) else r["growth_for_gap"] - r["ret_6m"]
    # 주가와 전망치의 통화가 다르면 PER·적정가치를 계산하지 않는다. 전망치 통화를 알면 그것으로, 모르면 재무제표 통화로 판단.
    ec = r.get("eps_ccy") if isinstance(r.get("eps_ccy"), str) and r.get("eps_ccy") else r.get("fin_currency")
    r["est_ccy"] = ec if isinstance(ec, str) and ec else None
    r["fx_mismatch"] = bool(isinstance(r.get("currency"), str) and r.get("currency") and r["est_ccy"]
                            and r["currency"].upper() != r["est_ccy"].upper() and r.get("market") == "US")
    return r


def apply_valuation(rows: list[dict], exclude_self: bool = False):
    """업종(없으면 섹터·시장) 중앙값 '내년 EPS 기준 PER'을 적정 멀티플로 써서 적정가치·상승 여력·하락 위험 계산.
    exclude_self=True 이면 중앙값을 낼 때 그 종목 자신은 뺀다 (주도주 스크리너가 쓴다 — 자기 PER 이 곧 중앙값이 되어
    '현재가 = 적정가'로 나오는 것을 막는다)."""
    def region(r):
        return "US" if r.get("market") == "US" else "KR"
    pes = []
    for i, r in enumerate(rows):
        p, e2 = r.get("price"), r.get("fy2_eps")
        if not _m(p) and not _m(e2) and e2 > 0 and not r.get("fx_mismatch"):
            pe = p / e2
            if 3 <= pe <= 80:
                pes.append((region(r), r.get("industry"), r.get("sector"), pe, i))
    pe_df = pd.DataFrame(pes, columns=["region", "industry", "sector", "pe", "i"])
    for i, r in enumerate(rows):
        r["fair_pe"] = r["fair_pe_basis"] = r["fair_value"] = r["upside"] = r["bear_value"] = r["downside"] = None
        p, e2 = r.get("price"), r.get("fy2_eps")
        if pe_df.empty or _m(p) or _m(e2) or e2 <= 0 or r.get("fx_mismatch"):
            continue
        reg = pe_df[pe_df["region"] == region(r)]
        if exclude_self:
            reg = reg[reg["i"] != i]
        pe, basis = None, None
        for col, lab in (("industry", "업종"), ("sector", "섹터")):
            g = reg[reg[col] == r.get(col)] if r.get(col) else reg.iloc[0:0]
            if len(g) >= 5:
                pe, basis = float(g["pe"].median()), f"{lab} 중앙값({len(g)}개)"
                break
        if pe is None and len(reg) >= 5:
            pe, basis = float(reg["pe"].median()), f"시장 중앙값({len(reg)}개)"
        if pe is None:
            continue
        pe = min(max(pe, PE_MIN), PE_MAX)
        own = p / e2
        fair = e2 * pe
        bear = e2 * MISS * pe * DERATE
        anomaly = own < pe * LOW_PE_RATIO
        up = fair / p - 1
        r.update(fair_pe=pe, fair_pe_basis=basis, fair_value=fair, upside=min(up, UPSIDE_CAP) if anomaly else up,
                 bear_value=bear, downside=bear / p - 1, pe_fy2=own, pe_anomaly=anomaly)
    return rows


# ======================================================================
# 3) 점수
# ======================================================================
def quant_points(r: dict):
    """촉매·수주잔고를 뺀 정량 점수. 반환 {항목: 점수} 와 메모."""
    pts, notes = {}, []
    # --- 미래 이익 (25)
    ntm_p = 0.0
    if r.get("turnaround"):
        ntm_p = 15.0
        notes.append("향후 4분기 흑자 전환")
    elif not _m(r.get("ntm_growth")):
        ntm_p = 15 * _lin(r["ntm_growth"], GROWTH_FULL)
    st = 0.0
    if r.get("turn2"):
        st = 10.0
    elif not _m(r.get("cum2")):
        st = 10 * _lin(r["cum2"], CUM2_FULL)
    elif not _m(r.get("fy2_growth")):
        st = 10 * _lin(r["fy2_growth"], GROWTH_FULL)
    elif r.get("loss_narrow"):
        st = 4.0
        notes.append("적자 축소")
    fut = ntm_p + st
    n = r.get("analysts")
    if not _m(n) and n < 3 and fut > 0:
        fut *= 0.5
        notes.append(f"애널리스트 {int(n)}명(신뢰 낮음)")
    elif _m(n) and r.get("est_src") and fut > 0:
        fut *= 0.5
        notes.append("추정기관 수 미상(신뢰 낮음)")
    if r.get("est_src"):
        notes.append(f"전망치: {r['est_src']}")
    pts["미래이익"] = fut
    # --- 선반영 (25)
    gap_p = 10 * _lin(r.get("gap"), GAP_FULL)
    up_p = 10 * _lin(r.get("upside"), UPSIDE_FULL)
    if r.get("pe_anomaly"):
        up_p *= 0.5
        notes.append(f"내년 PER {r.get('pe_fy2', 0):.1f}배 — 업종 대비 지나치게 낮음(경기 정점·일회성 이익 의심)")
    asym = 0.0
    up, dn = r.get("upside"), r.get("downside")
    if not _m(dn):
        if dn >= 0:
            asym = 5.0
        elif not _m(up) and up > 0:
            rr = up / abs(dn)
            asym = 5.0 if rr >= 2 else 3.0 if rr >= 1 else 1.0 if rr >= 0.5 else 0.0
    pts["선반영"] = gap_p + up_p + asym
    # --- 전망 변화 (10)
    rv = 6 * _lin(r.get("fy2_rev90"), REV_FULL) + 2 * _lin(r.get("fy1_rev90"), REV_FULL)
    u, d = r.get("up30"), r.get("down30")
    if not _m(u) and not _m(d):
        rv += 2.0 if (d == 0 and u > 0) else 1.0 if u > d else 0.0
    pts["전망변화"] = rv
    # --- 실현 가능성 중 매출·재무 (6) — 수주잔고 4점은 2단계에서
    g = max([x for x in (r.get("rev_g1"), r.get("rev_g2")) if not _m(x)], default=None)
    rev_p = 0.0 if g is None else 3.0 if g >= 0.10 else 1.5 if g >= 0.03 else 0.0
    health = 0.0
    cash, debt, de = r.get("cash"), r.get("debt"), r.get("de_ratio")
    dr_kr = r.get("debt_ratio_kr")
    if (not _m(cash) and not _m(debt) and cash > debt) or (r.get("market") == "US" and not _m(de) and de < 100) or \
            (r.get("market") != "US" and not _m(dr_kr) and dr_kr < 150):
        health += 1.5
    fcf = r.get("fcf")
    if not _m(fcf) and fcf > 0:
        health += 1.5
    elif not _m(fcf) and fcf < 0 and not _m(cash) and cash / abs(fcf) >= 2:
        health += 0.75
        notes.append("적자 현금흐름(현금 2년치↑)")
    pts["재무"] = rev_p + health
    return pts, notes


def backlog_points(r: dict):
    """수주잔고·계약부채(미장 SEC) 또는 최근 180일 공급계약 합계(국장 DART) → 4점."""
    for key in ("rpo_yoy", "cl_yoy"):
        g = r.get(key)
        if not _m(g):
            return (4.0 if g >= 0.15 else 2.0 if g >= 0 else 0.0), key
    pct = r.get("contract_pct_180d")
    if not _m(pct) and pct > 0:
        return (4.0 if pct >= 30 else 2.0 if pct >= 10 else 1.0), "contract"
    return 0.0, None


def final_score(r: dict):
    qp, notes = quant_points(r)
    bp, _ = backlog_points(r)
    pts = {"촉매": float(r.get("cat_points") or 0.0), "미래이익": qp["미래이익"], "선반영": qp["선반영"],
           "전망변화": qp["전망변화"], "실현가능성": qp["재무"] + bp}
    total = round(sum(pts.values()), 1)
    detail = " ".join(f"{k}{v:.0f}" for k, v in pts.items()) + f" = {total:.0f}"
    return total, pts, detail, notes


def revision_down(r: dict):
    """최근 30일 전망치가 꺾이는 중이면 그 내용(문자열), 아니면 None."""
    chg, u, d = r.get("ntm_chg30"), r.get("up30"), r.get("down30")
    chg = None if _m(chg) else chg
    parts = []
    if chg is not None and chg <= DOWN_NTM:
        parts.append(f"향후 4개 분기 EPS 전망 30일 {chg:+.1%}")
    if not _m(d) and d >= DOWN_MIN and d >= DOWN_RATIO * (0 if _m(u) else u) and (chg is None or chg <= 0):
        parts.append(f"30일 하향 {int(d)}건 vs 상향 {0 if _m(u) else int(u)}건")
    return ", ".join(parts) or None


def verdict(r: dict):
    """판정과 사유."""
    if r.get("error") and _m(r.get("fy2_eps")) and _m(r.get("fy1_eps")):
        return FAILED, f"전망치를 받지 못함 — {str(r['error'])[:90]}. 몇 분 뒤 다시 스캔하면 받은 종목은 건너뛰고 이어서 받음"
    if _m(r.get("fy2_eps")) and _m(r.get("fy1_eps")):
        if (r.get("pt_촉매") or 0) >= 12:
            return IDEA, "애널리스트 전망치는 없지만 구체적 촉매가 확인됨 — 직접 실적 규모를 추정해 볼 것"
        return NODATA, "애널리스트 전망치 없음"
    c, f, p = r.get("pt_촉매") or 0, r.get("pt_미래이익") or 0, r.get("pt_선반영") or 0
    investigated = bool(r.get("investigated"))
    total = r.get("score") or 0
    no_px = _m(r.get("gap")) and _m(r.get("upside"))
    if no_px and (f >= 12 or c >= 12):
        return WATCH, "주가·밸류 자료가 없어 선반영 여부를 판단할 수 없음"
    if total >= 60 and c >= 12 and f >= 12 and p >= 10:
        up, fair = r.get("upside"), r.get("fair_value")
        down = revision_down(r)
        if down:                                          # 전망치가 꺾이는 중이면 추천하지 않음
            extra = " · 현재가도 적정가치 이상" if not _m(up) and up <= BUY_MIN_UPSIDE else ""
            return DOWNREV, f"촉매·이익 증가는 있지만 최근 전망치가 꺾이는 중 — {down}{extra}"
        if not _m(up) and up <= BUY_MIN_UPSIDE:          # 현재가가 이미 적정가치 이상 → '덜 반영'이 아님
            fv = f"{fair:,.0f}" if not _m(fair) and fair >= 1000 else (f"{fair:,.2f}" if not _m(fair) else "-")
            return PRICED, (f"촉매·이익 증가는 있지만 현재가가 적정가치({fv}, 업종 PER 기준)를 이미 넘음 — "
                            f"상승 여력 {up:+.0%}")
        if _m(up):                                        # 적정가치를 계산하지 못함 → 괴리로만 판단했다는 것을 밝힌다
            e2 = r.get("fy2_eps")
            why = (f"주가 {r.get('currency')} · 전망치 {r.get('est_ccy')} 통화 다름" if r.get("fx_mismatch")
                   else "내년 EPS 전망이 없거나 적자" if _m(e2) or e2 <= 0 else "비교할 같은 업종·시장 종목 부족")
            return BUY, ("구체적 촉매 + 큰 이익 증가 전망 + 괴리(이익 증가율 − 주가 상승률) 기준으로는 덜 반영 — "
                         f"⚠ 적정가치 계산 불가({why})라 '현재가 < 적정가치'는 확인하지 못함")
        return BUY, "구체적 촉매 + 큰 이익 증가 전망 + 주가가 아직 덜 반영(적정가치 아래)"
    if p < 8 and (f >= 12 or c >= 12):
        return PRICED, "이익 증가가 예상되지만 주가가 이미 많이 오름(괴리 작음·상승 여력 적음)"
    if f >= 12 and c < 12:
        return CHECK, ("숫자는 변곡점이지만 공시·리포트에서 구체적 촉매를 못 찾음 — 직접 확인 필요" if investigated
                       else "숫자는 변곡점 — 촉매 조사 대상에서 빠짐(상위 종목만 조사)")
    if c >= 12 and f < 12:
        return IDEA, "구체적 촉매는 있지만 전망치에 큰 이익 증가가 아직 안 잡힘 — 시장이 과소평가 중일 수 있음"
    return WATCH, "점수 미달"


# ======================================================================
# 매수 타이밍 — '무엇을 살지'(변곡점 판정)와 '언제 살지'(실적 모멘텀의 매수 구간 판정)를 합친다
# ======================================================================
BUY_NOW_ACTION = "🚀🟢 변곡점 · 지금 매수 구간"
BUY_RISK_ACTION = "🚀⚠ 변곡점 · 위험 신호 확인"       # 매수 구간이지만 매수 보류 사유(실적 발표 임박·희석·시장 하락 등)가 있음
BUY_WAIT_ACTION = "🚀⏳ 변곡점 · 매수 구간 대기"


def attach_timing(r: dict, df, bench_close=None, market=None, bounce_mode=None):
    """실적 모멘텀의 timing() 결과를 t_ 접두어로 붙인다 (판정 칸 'verdict' 를 덮어쓰지 않게).
    추세(주가>50일선>200일선)·단기 과열·실적 발표 급등/급락·매수 구간(돌파형 피벗 / 눌림목 50일선 지지)."""
    import earnmom as em
    if df is None or len(df) < 30:
        r.update(t_verdict=em.WAIT, t_reason="가격 데이터 부족")
        return r
    x = dict(r)
    if {"High", "Low"} <= set(df.columns) and len(df) > 15:
        c, h, lo = (df[k].astype(float) for k in ("Close", "High", "Low"))
        tr = pd.concat([h - lo, (h - c.shift()).abs(), (lo - c.shift()).abs()], axis=1).max(axis=1)
        x["atr_pct"] = float(tr.iloc[-14:].mean() / c.iloc[-1])
    t = em.timing(df, x, "US" if r.get("market") == "US" else "KR", bench_close, market, bounce_mode=bounce_mode)
    entry, stop = t.get("timing_entry"), t.get("timing_stop")
    r.update(t_verdict=t.get("verdict"), t_reason=t.get("verdict_reason"), t_method=t.get("method"),
             t_zone_lo=t.get("zone_lo"), t_zone_hi=t.get("zone_hi"), t_entry=entry, t_stop=stop,
             t_stop_pct=(stop / entry - 1) if not _m(stop) and not _m(entry) and entry > 0 else None,
             t_cautions=t.get("cautions"), t_bounce=t.get("bounce_txt"))
    return r


def action_of(r: dict):
    """최종 판단: 변곡점 후보 중 지금 매수 구간인지."""
    import earnmom as em
    import quality
    if r.get("verdict") != BUY:
        return "-"
    if r.get("t_verdict") != em.NOW_BUY:
        return BUY_WAIT_ACTION
    return BUY_RISK_ACTION if quality.blocked(r) else BUY_NOW_ACTION


def hold_checks(r: dict):
    w = []
    for tag, lab in (("fy1", "올해"), ("fy2", "내년")):
        e, e7 = r.get(f"{tag}_eps"), r.get(f"{tag}_eps_7d")
        if not _m(e) and not _m(e7) and e < e7 - abs(e7) * 0.001:
            w.append(f"{lab} 전망 7일 하향")
    if not _m(r.get("down30")) and r["down30"] > 0:
        w.append(f"30일 하향 {int(r['down30'])}건")
    if not _m(r.get("fair_value")) and not _m(r.get("price")) and r["price"] >= r["fair_value"]:
        w.append("적정가치 도달")
    if r.get("cat_neg") not in (None, "-", ""):
        w.append("촉매 부정 신호")
    if not _m(r.get("ma200")) and not _m(r.get("price")) and r["price"] < r["ma200"]:
        w.append("200일선 아래")
    return ", ".join(w) if w else "이상 없음"


def rescore(r: dict):
    total, pts, detail, notes = final_score(r)
    r["score"], r["score_detail"] = total, detail
    r.update({f"pt_{k}": v for k, v in pts.items()})
    r["quant"] = round(pts["미래이익"] + pts["선반영"] + pts["전망변화"] + quant_points(r)[0]["재무"], 1)
    r["notes"] = ", ".join(notes) if notes else "-"
    r["verdict"], r["verdict_reason"] = verdict(r)
    r["hold_check"] = hold_checks(r)
    r["review_line"] = r["price"] * 0.75 if not _m(r.get("price")) else None
    return r


# ======================================================================
# 4) 스캔
# ======================================================================
def _region(market) -> str:
    return "US" if market == "US" else "KR"


def run_scan(universe: list[dict], *, log=print, progress=None, prices=None, fetch_fn=None, top_n=40,
             manual=None, discover=False, sec_ua=None, ai=None, today=None, collect_fn=None, markets=None,
             bench: dict | None = None, bounce_mode: str | None = None, price_period: str | None = None,
             fill_prices: bool = False, peers: pd.DataFrame | None = None, shared: dict | None = None,
             stage2_fn=None):
    """반환 (결과 DataFrame, prices). ai = {"key":..., "model":..., "max":..} 이면 상위 종목을 Claude로 추가 분석.
    markets: 화면에서 고른 시장 {"KR", "US"} — 이벤트 탐색·내 촉매 입력 종목도 이 시장만 넣는다 (None 이면 전부).
    peers: 이미 스캔한 결과(종목 검색으로 한 종목만 더 조회할 때) — 적정 PER(업종 중앙값)을 이 종목들과 함께 계산한다.
    shared: {티커: {group_rs, group_n, rs}} — 모멘텀 쪽에서 구한 업종 강도(위험 점검에 사용)."""
    import screener
    today = today or dt.date.today()
    fetch_fn = fetch_fn or fetch_all
    collect_fn = collect_fn or cat.collect
    manual = cat.load_manual() if manual is None else manual
    markets = set(markets) if markets else {"KR", "US"}
    meta = {u["ticker"]: dict(u) for u in universe if _region(u.get("market")) in markets}
    # 내 촉매 입력 종목은 유니버스에 없어도 포함 (선택한 시장만)
    skipped = 0
    for it in manual:
        t = str(it.get("ticker", "")).upper()
        if not t:
            continue
        mk = it.get("market") or ("US" if not t[:6].isdigit() else "KOSPI")
        if _region(mk) not in markets:
            skipped += 1
            continue
        if t not in meta:
            meta[t] = {"ticker": t, "code": t[:6] if t[:6].isdigit() else t, "name": it.get("name") or t, "market": mk}
    manual = [it for it in manual if _region(it.get("market") or ("US" if not str(it.get("ticker", ""))[:6].isdigit()
                                                                 else "KOSPI")) in markets]
    if skipped:
        log(f"내 촉매 입력 중 선택하지 않은 시장 {skipped}종목은 제외")
    found = {}
    if discover:
        log("공시·리포트에서 이벤트 먼저 찾기 (유니버스 밖 종목 포함, 선택한 시장만)...")
    if discover and "US" in markets:
        try:
            hits = cat.sec_discover(sec_ua, today=today, log=log)
            hits = dict(sorted(hits.items(), key=lambda kv: -len(kv[1]))[:DISCOVER_MAX_US])   # 여러 번 언급된 순
            for t, h in hits.items():
                found[t] = "SEC 공시: " + ", ".join(sorted({x[0] for x in h})[:3])
                meta.setdefault(t, {"ticker": t, "code": t, "name": t, "market": "US", "discovered": True})
            log(f"  미장 공시 검색: {len(hits)}개 회사")
        except Exception as e:  # noqa: BLE001
            log(f"  미장 공시 검색 실패: {e}")
    if discover and "KR" in markets:
        try:
            hits = cat.naver_discover(today=today)
            hits = dict(sorted(hits.items(), key=lambda kv: -len(kv[1]))[:DISCOVER_MAX_KR])
            kr_all = {u["code"]: u for u in _kr_listing(log)}
            n = 0
            for code, titles in hits.items():
                u = kr_all.get(code)
                if not u:
                    continue
                found[u["ticker"]] = "리포트: " + titles[0][:60]
                meta.setdefault(u["ticker"], {**u, "discovered": True})
                n += 1
            log(f"  국장 리포트 검색: {n}개 종목")
        except Exception as e:  # noqa: BLE001
            log(f"  국장 리포트 검색 실패: {e}")
    pkw = {"period": price_period} if price_period else {}
    if prices is None:
        log(f"가격 데이터 다운로드 중... ({len(meta)}종목)")
        prices = screener.download_prices(list(meta), log=log, **pkw,
                                          progress=(lambda a, b: progress("가격", a, b)) if progress else None)
    elif fill_prices:                                 # 넘겨받은 가격에 없는 종목(이벤트 탐색·내 촉매)만 더 받는다
        need = [t for t in meta if t not in prices]
        if need:
            log(f"가격 데이터 추가 다운로드... ({len(need)}종목)")
            prices = {**prices, **screener.download_prices(need, log=log, **pkw)}
    log(f"애널리스트 전망치·재무 조회 중... ({len(meta)}종목)")
    data = fetch_fn(list(meta.values()), progress=(lambda a, b: progress("전망치", a, b)) if progress else None)
    rows = []
    for t, u in meta.items():
        r = {**u, **{k: v for k, v in data.get(t, {}).items() if k != "ticker"}}
        if (not r.get("name") or r.get("name") == t) and r.get("yname"):
            r["name"] = r["yname"]
        r.setdefault("code", t)
        r.update(price_metrics(prices.get(t)))
        if t in found:
            r["discovered_by"] = found[t]
        if shared and t in shared:
            r.update({k: v for k, v in shared[t].items() if k not in r})
        add_metrics(r, today)
        rows.append(r)
    # 너무 작은 발견 종목(시총 3억달러 미만)은 제외
    rows = [r for r in rows if not (r.get("discovered") and r.get("market") == "US" and (r.get("mcap") or 0) < 3e8)]
    have = {r["ticker"] for r in rows}
    ctx = [] if peers is None or peers.empty else [p for p in peers.to_dict("records") if p.get("ticker") not in have]
    apply_valuation(rows + ctx)                                     # ctx 는 복사본 — 업종 PER 중앙값 계산에만 쓴다
    for r in rows:
        rescore(r)
    # 2단계: 촉매 조사 대상
    man_t = {str(it.get("ticker", "")).upper() for it in manual}
    targets = set()
    for grp in ("US", "KR"):
        g = [r for r in rows if (r.get("market") == "US") == (grp == "US") and not _m(r.get("fy2_eps"))]
        g.sort(key=lambda r: -r["quant"])
        targets |= {r["ticker"] for r in g[:top_n]}
    targets |= {r["ticker"] for r in rows if r["ticker"] in man_t or r["ticker"] in found}
    todo = [r for r in rows if r["ticker"] in targets]
    log(f"촉매 조사: {len(todo)}종목 (정량 점수 시장별 상위 {top_n} + 내 촉매 {len(man_t)} + 이벤트 탐색 {len(found)})")

    import quality
    s2 = stage2_fn or quality.stage2_kr

    def work(r):
        try:
            res = collect_fn(r, ua=sec_ua, today=today, manual=manual, fy_end_month=r.get("fy_end_month") or 12)
        except Exception as e:  # noqa: BLE001
            res = {"cat_errors": str(e)[:80]}
        if r.get("market") != "US":                      # 국장 조사 종목: 희석 공시·수급 (위험 점검)
            try:
                res = {**res, **(s2(r, today) or {})}
            except Exception:  # noqa: BLE001
                pass
        return r["ticker"], res
    by_t = {r["ticker"]: r for r in rows}
    with ThreadPoolExecutor(max_workers=4) as ex:
        futs = [ex.submit(work, r) for r in todo]
        for i, f in enumerate(as_completed(futs), 1):
            t, res = f.result()
            by_t[t].update(res)
            by_t[t]["investigated"] = True
            if progress:
                progress("촉매", i, len(futs))
    for r in todo:
        rescore(r)
    # (선택) AI 분석
    if ai and ai.get("on"):
        cand = sorted(todo, key=lambda r: -r["score"])[: int(ai.get("max") or 15)]
        log(f"Claude AI 촉매 분석: {len(cand)}종목 (모델 {ai.get('model') or cat.AI_MODEL_DEFAULT})")
        for i, r in enumerate(cand, 1):
            try:
                ev, neg, summ = cat.ai_analyze(r, r.get("docs_for_ai") or [], r.get("evidence") or [],
                                               api_key=ai.get("key") or None, model=ai.get("model") or None, today=today)
                allev = sorted((r.get("evidence") or []) + ev, key=lambda e: -e["score"])
                allneg = (r.get("negatives") or []) + neg
                p, s, top, nh = cat.points(allev, allneg)
                r.update(evidence=allev[:25], negatives=allneg, ai_summary=summ, cat_points=p, cat_summary=s,
                         cat_types=", ".join(e["type"] for e in top[:3]) or "-",
                         cat_when=top[0]["timing"] if top else "-",
                         cat_neg=" / ".join(n["text"][:60] for n in nh[:2]) or "-")
                rescore(r)
            except Exception as e:  # noqa: BLE001
                r["ai_summary"] = f"AI 분석 실패: {str(e)[:80]}"
                if i == 1:
                    log(f"  AI 분석 실패: {e} — 나머지는 규칙 기반 결과만 사용")
                    break
            if progress:
                progress("AI", i, len(cand))
    # 매수 타이밍 (실적 모멘텀과 같은 판정) — 촉매 조사 종목만
    mk_dir = {}
    for mk in ("KOSPI", "KOSDAQ", "US"):
        b = (bench or {}).get(mk)
        if b is not None:
            try:
                mk_dir[mk] = screener.market_direction(b, region=screener.region_of_index(mk))
            except Exception:  # noqa: BLE001
                pass
    for r in todo:
        b = (bench or {}).get("US" if r.get("market") == "US" else r.get("market"))
        try:
            attach_timing(r, prices.get(r["ticker"]), None if b is None else b["Close"], mk_dir.get(r.get("market")),
                          bounce_mode)
        except Exception as e:  # noqa: BLE001
            r.update(t_verdict=None, t_reason=f"타이밍 계산 오류: {e}"[:80])
    for r in rows:                                       # 위험 점검 → '지금 매수 구간'에서 뺄지 결정
        mk = r.get("market")
        r.update(quality.assess(r, price_df=prices.get(r["ticker"]), market=mk_dir.get(mk), today=today))
        r["action"] = action_of(r)
    for r in rows:
        r.pop("docs_for_ai", None)
        r["backlog_txt"] = backlog_text(r)
    df = sort_result(pd.DataFrame(rows))
    nf = int(df["error"].notna().sum()) if "error" in df else 0
    if nf:
        log(f"⚠ 전망치를 받지 못한 {nf}종목은 정량 점수가 비어 있습니다 — 잠시 뒤 다시 스캔하세요")
    log(f"완료: {BUY} {int((df['verdict'] == BUY).sum()) if not df.empty else 0}종목, "
        f"{IDEA} {int((df['verdict'] == IDEA).sum()) if not df.empty else 0}종목")
    return df, prices


def sort_result(df: pd.DataFrame):
    """결과 표 정렬: 촉매 조사 종목 먼저 → 판정 순 → 지금 매수 구간 먼저 → 총점 높은 순."""
    if df is None or df.empty:
        return df
    df = df.copy()
    df["investigated"] = df.get("investigated", pd.Series(False, index=df.index)).fillna(False).astype(bool)
    df["_o"] = df["verdict"].map({v: i for i, v in enumerate(VERDICT_ORDER)}).fillna(9)
    df["_a"] = df["action"].map({BUY_NOW_ACTION: 0, BUY_RISK_ACTION: 1}).fillna(2) if "action" in df else 2
    return df.sort_values(["investigated", "_o", "_a", "score"], ascending=[False, True, True, False],
                          na_position="last").drop(columns=["_o", "_a"]).reset_index(drop=True)


def backlog_text(r):
    if not _m(r.get("rpo_yoy")) or not _m(r.get("rpo")):
        g = r.get("rpo_yoy")
        return f"수주잔고 ${r['rpo'] / 1e9:,.2f}B" + ("" if _m(g) else f" ({g:+.0%} YoY)")
    if not _m(r.get("cl")):
        g = r.get("cl_yoy")
        return f"계약부채 ${r['cl'] / 1e9:,.2f}B" + ("" if _m(g) else f" ({g:+.0%} YoY)")
    if not _m(r.get("contract_pct_180d")) and r["contract_pct_180d"] > 0:
        return f"180일 공급계약 합계 매출 대비 {r['contract_pct_180d']:.1f}%"
    return "-"


_kr_cache = []


def _kr_listing(log=print):
    if not _kr_cache:
        import universe
        _kr_cache.extend(universe.load_kr(5000, log=lambda m: None))
    return _kr_cache


# ======================================================================
# 5) 기록·추적
# ======================================================================
def data_dir():
    base = os.environ.get("APPDATA") or os.path.join(os.path.expanduser("~"), ".config")
    d = os.path.join(base, "EarningsInflection")
    os.makedirs(d, exist_ok=True)
    return d


SNAP_COLS = ["ticker", "name", "market", "price", "fy0_eps", "fy1_eps", "fy2_eps", "fy1_eps_90d", "fy2_eps_90d",
             "ttm_eps", "ntm_eps", "ntm_growth", "cum2", "ret_6m", "gap", "fair_value", "upside", "downside",
             "fy2_rev90", "cat_points", "cat_types", "cat_when", "score", "verdict", "ntm_chg30", "up30", "down30",
             "t_verdict", "t_method", "t_entry", "t_stop", "action", "est_src", "fy1_end", "fy2_end",
             "risk_keys", "risk_block"]


def save_snapshot(res: pd.DataFrame, when: dt.datetime | None = None):
    when = when or dt.datetime.now()
    d = os.path.join(data_dir(), "snapshots")
    os.makedirs(d, exist_ok=True)
    path = os.path.join(d, f"{when:%Y%m%d_%H%M}.csv")
    cols = [c for c in SNAP_COLS if c in res.columns]
    res[cols].assign(scan_time=when.isoformat(timespec="minutes")).to_csv(path, index=False, encoding="utf-8-sig")
    return path


def record_picks(res: pd.DataFrame, top_n=20, when: dt.datetime | None = None):
    """🚀 변곡점 후보 + 💡 촉매 있음 + 총점 상위 → 추적 목록. 1차 매도 = 적정가치, 재검토선 = 선정가 -25%."""
    when = when or dt.datetime.now()
    if res.empty:
        return 0
    inv = res[res["investigated"] == True] if "investigated" in res else res  # noqa: E712
    picks = pd.concat([inv[inv["verdict"] == BUY].assign(list=BUY), inv[inv["verdict"] == IDEA].assign(list=IDEA),
                       inv[inv["verdict"] == DOWNREV].assign(list=DOWNREV),      # 새 규칙이 도움이 되는지 비교용
                       inv.sort_values("score", ascending=False).head(top_n).assign(list=f"총점 상위 {top_n}")])
    if picks.empty:
        return 0
    picks = picks.assign(stop=picks["review_line"], target1=picks["fair_value"].where(picks["fair_value"] > picks["price"]))
    if "action" in inv:
        now = inv[inv["action"] == BUY_NOW_ACTION]
        if len(now):
            now = now.assign(list="🚀🟢 변곡점+매수 구간", stop=now["t_stop"].where(now["t_stop"].notna(), now["review_line"]),
                             target1=now["fair_value"].where(now["fair_value"] > now["price"]))
            picks = pd.concat([picks, now])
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


DEFAULTS = {"kr": True, "us": True, "kr_n": "300", "ndx": True, "mid": True, "small": False, "top_n": "40",
            "discover": True, "sec_ua": cat.SEC_UA_DEFAULT, "ai_on": False, "ai_key": "", "ai_model": cat.AI_MODEL_DEFAULT,
            "ai_max": "15"}


def load_settings():
    d = dict(DEFAULTS)
    try:
        with open(os.path.join(data_dir(), "settings.json"), encoding="utf-8") as f:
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
