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
def _yahoo_frames(ticker, retries=4):
    """반환 (Lazy, 전망치 묶음, 실적 발표 이력, 기업 정보). 요청 제한이면 RuntimeError ('전망치 없음'으로 넘기지 않음)."""
    import ydata
    lz, tv, info, eh = ydata.estimates(ticker, retries)
    return lz, tv, eh, info


def _trend_end_dates(tk):
    import ydata
    return ydata.trend_end_dates(tk)


def _ts_date(x):
    """Yahoo info 의 유닉스 시각(초) → 'YYYY-MM-DD'"""
    v = _num(x)
    if v is None or v <= 0:
        return None
    try:
        return dt.datetime.fromtimestamp(v, dt.timezone.utc).date().isoformat()
    except (OverflowError, OSError, ValueError):
        return None


def fetch_one(ticker: str, market: str):
    """한 종목의 전망치·서프라이즈·밸류·재무·실적성장. 실패하면 {'error': ...}."""
    import krfin
    import screener
    rec = {"ticker": ticker}
    try:
        lz, tv, eh, info = _yahoo_frames(ticker)
    except Exception as e:  # noqa: BLE001
        return {**rec, "error": str(e)}
    import ydata
    tr, rv, ee = tv.get("tr"), tv.get("rv"), tv.get("ee")
    for per, tag in (("0y", "fy1"), ("+1y", "fy2")):
        rec[f"{tag}_eps"] = _get(tr, per, "current")
        for lag, key in (("7daysAgo", "7d"), ("30daysAgo", "30d"), ("60daysAgo", "60d"), ("90daysAgo", "90d")):
            rec[f"{tag}_eps_{key}"] = _get(tr, per, lag)
        rec[f"{tag}_up30"] = _get(rv, per, "upLast30days")
        rec[f"{tag}_down30"] = _get(rv, per, "downLast30days")
        rec[f"{tag}_analysts"] = _get(ee, per, "numberOfAnalysts")
        rec[f"{tag}_growth"] = _get(ee, per, "growth")
        rec[f"{tag}_avg"] = _get(ee, per, "avg")                 # 컨센서스 표의 평균 (추세 표 'current'와 같아야 정상)
        rec[f"{tag}_year_ago"] = _get(ee, per, "yearAgoEps")     # 그 회계연도의 1년 전 실적
    # 국장: Yahoo 에 전망치가 정말 없으면 네이버 컨센서스(WiseReport)로 보충 — 상향·하향 건수는 없음
    ends = tv.get("ends") or {}
    if market != "US" and _missing(rec.get("fy1_eps")) and _missing(rec.get("fy2_eps")):
        import krcons
        c = krcons.safe_consensus(ticker[:6])
        if c:
            for tag in ("fy1", "fy2"):
                for k in ("eps", "eps_7d", "eps_30d", "eps_90d"):
                    rec[f"{tag}_{k}"] = c.get(f"{tag}_{k}")
                rec[f"{tag}_eps_60d"] = rec[f"{tag}_up30"] = rec[f"{tag}_down30"] = rec[f"{tag}_avg"] = None
                rec[f"{tag}_analysts"] = c.get("analysts")
            rec["fy1_year_ago"], rec["fy2_year_ago"] = c.get("fy0_eps"), c.get("fy1_eps")
            rec["est_src"] = c["est_src"]
            ends = {"0y": c.get("fy1_end"), "+1y": c.get("fy2_end")}
    # 전망치 검증용: 회계연도 종료일, 직전 회계연도 말·최근 분기, 통화
    rec["fy1_end"], rec["fy2_end"] = ends.get("0y"), ends.get("+1y")
    rec["last_fye"], rec["mrq"] = _ts_date(info.get("lastFiscalYearEnd")), _ts_date(info.get("mostRecentQuarter"))
    ccy = None
    if tr is not None and "currency" in getattr(tr, "columns", []):
        try:
            ccy = str(tr["currency"].dropna().iloc[0])
        except (IndexError, KeyError):
            ccy = None
    rec["eps_ccy"] = ("KRW" if rec.get("est_src") else ccy) or info.get("financialCurrency")
    rec["price_ccy"] = info.get("currency")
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
    rec["industry"] = info.get("industry")
    rec["target_mean"] = _num(info.get("targetMeanPrice"))
    rec["target_n"] = _num(info.get("numberOfAnalystOpinions"))
    rec["yname"] = info.get("shortName") or info.get("longName")
    # 실제 분기 EPS 성장 (C 와 같은 기준: EPS 만, 흑자전환은 증가율로 보지 않음)
    if market != "US":
        k = krfin.fundamentals_kr(ticker[:6], flows=False)               # 수급(외국인·기관)은 이 전략에 안 씀
        for f in ("q_growth", "q_eps_note", "q_growth_prev", "a_growth", "a_eps_note", "per_hist", "eps_last_fy", "eps_years"):
            rec[f] = k.get(f)
        rec["eps_src"] = "네이버"
    else:
        try:
            # 발표 EPS 행이 없는 종목은 환산 EPS(순이익 ÷ 주식 수)로 계산하고 q_eps_derived 로 표시한다 (CAN SLIM 의 C 와 같은 함수)
            rec.update({k: v for k, v in screener.quarterly_eps_growth(ydata.q_income(ticker, lz)).items() if v is not None})
            a = screener._stmt_row(ydata.a_income(ticker, lz), screener.EPS_KEYS)
            if a is not None:
                vals = [float(x) for x in a.values]
                rec["a_growth"], rec["a_eps_note"] = krfin.annual_growth(vals), krfin.annual_note(vals)
                # 과거 PER 계산용 (회계연도 말 날짜, 연간 EPS) — 주가는 스캔 때 받은 가격으로 맞춘다
                rec["eps_hist"] = [(str(d)[:10], float(x)) for d, x in a.items()]
                rec["eps_last_fy"] = vals[-1]
                rec["eps_years"] = vals
        except Exception:  # noqa: BLE001
            pass
        rec["eps_src"] = "Yahoo"
    # 위험 점검용 값 (실적 발표일·공매도·내부자·전망 편차 / 주식 수·매출·영업이익률·현금흐름) — 국장도 Yahoo 재무 표 사용
    try:
        stmt = ydata.statements(ticker, lz)
    except Exception:  # noqa: BLE001
        stmt = None
    import quality
    rec.update(quality.raw_fields(info, tv, stmt))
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


RETRY_PASSES = ((1, 2), (3, 1))   # (기다림 배수, 동시 요청 수): 실패 종목만 30초 뒤 2개씩, 그래도 남으면 90초 뒤 1개씩


def fetch_all(items: list[dict], workers=8, progress=None, log=print, retry_wait=30, fetch=None):
    """전체 조회(동시 8개 — Yahoo 요청 간격은 ydata 의 속도 조절이 따로 지키고, 동시 수는 네이버 응답 대기를 줄이는 용도)
    → 실패 종목만 쉬었다가 천천히 다시 조회(최대 2번).
    그래도 실패한 종목은 결과에서 '조회 실패'로 표시된다 (조용히 빠지지 않게).
    받은 종목은 저장되므로, 다시 스캔하면 실패한 종목만 새로 받는다."""
    fetch = fetch or fetch_one
    return retry_fetch(items, fetch, workers, progress, log, retry_wait)


def retry_fetch(items, fetch, workers, progress, log, retry_wait):
    out = {}
    _fetch_pass(items, workers, progress, out, fetch)
    failed = [u for u in items if out.get(u["ticker"], {}).get("error")]
    if not failed:
        return out
    for mult, w in RETRY_PASSES:
        if not failed:
            break
        wait = retry_wait * mult
        log(f"  전망치 조회 실패 {len(failed)}종목 (Yahoo 요청 제한 등) → {wait}초 뒤 천천히 다시 조회")
        time.sleep(wait)
        _fetch_pass(failed, w, None, out, fetch)
        failed = [u for u in failed if out.get(u["ticker"], {}).get("error")]
    still = [u["ticker"] for u in failed]
    log(f"  최종 실패 {len(still)}종목" + (f": {', '.join(still[:15])}{' …' if len(still) > 15 else ''}"
                                        " — 몇 분 뒤 다시 스캔하면 실패한 종목만 이어서 받습니다" if still else ""))
    return out


# ======================================================================
# 지표 계산
# ======================================================================
def revision(cur, ago):
    """컨센서스 변화율. 과거 값이 0 이하(적자 전망)면 비율로 계산하지 않는다(None)."""
    if _missing(cur) or _missing(ago) or ago <= 0:
        return None
    return cur / ago - 1


# ======================================================================
# 전망치 데이터 검증 — '하향 0건'과 '데이터 없음', '같은 회계연도 비교'를 구분한다
# ======================================================================
SMALL_BASE_YIELD = 0.005      # 30일 전 EPS ÷ 주가 < 0.5% (PER 200배↑) → 0에 가까운 기저, 상향률 왜곡
COUNT_MOVE = 0.01             # 전망치가 1% 넘게 움직였는데 상향·하향 모두 0건 → 수정 건수 데이터 불일치
ROLL_SURE_DAYS = 30           # 직전 회계연도 말 이후 30일 이내에 '올해'가 이미 새 회계연도 (표시용)
ROLL_MAYBE_DAYS = 120         # 30~120일: 연간 실적 발표(=전환)가 최근 30일 안이었을 수 있음 (표시용)
TABLE_MISMATCH = 0.02         # 추세 표 'current'와 컨센서스 표 'avg'가 2% 넘게 다름


def _date(x):
    if _missing(x) or not x:
        return None
    try:
        return pd.Timestamp(str(x)[:10]).normalize()
    except (ValueError, TypeError):
        return None


def _ccy_mismatch(r):
    a, b = r.get("eps_ccy"), r.get("price_ccy")
    return bool(a) and bool(b) and isinstance(a, str) and isinstance(b, str) and a.upper() != b.upper()


def rev_checked(cur, ago, price=None, ccy_mismatch=False):
    """상향률과 그 품질. 반환 (상향률 또는 None, 사유 또는 None).
    None 이면 비율을 믿을 수 없다는 뜻이고, 사유에 왜 그런지 적는다 ('데이터 없음'과 구분)."""
    if _missing(cur) or _missing(ago):
        return None, "데이터 없음"
    if ago <= 0:
        return None, "흑자 전환 전망 — 30일 전 적자 전망이라 비율 계산 불가" if cur > 0 else \
            "적자 전망 — 비율 계산 불가"
    if not ccy_mismatch and not _missing(price) and price > 0 and ago / price < SMALL_BASE_YIELD:
        return None, f"기저 작음 — 30일 전 EPS가 주가의 {ago / price:.2%}(PER 200배↑)라 상향률이 부풀려짐"
    rev = cur / ago - 1
    return rev, ("적자 전환 전망" if cur <= 0 else None)


def fy_rollover(r: dict, today=None):
    """최근 30일 안에 Yahoo '올해(0y)'가 다음 회계연도로 바뀌었을 가능성.
    반환 '확실' | '가능' | '아님' | '모름'.
    - 올해 전망의 회계연도 종료일(fy1_end)이 있으면: 직전 회계연도 말(fy1_end - 1년)로부터 며칠 지났는지로 판단
      (그 뒤 분기 실적까지 이미 발표됐으면(mrq) 전환은 오래전이므로 '아님')
    - 없으면: 직전 회계연도 말(last_fye)과 최근 보고 분기(mrq)가 같은지(=방금 연간 실적 발표)로 판단"""
    today = _date(today) or _date(r.get("data_date")) or pd.Timestamp.today().normalize()
    end = _date(r.get("fy1_end"))
    if end is not None:
        prev = end - pd.DateOffset(years=1)
        days = (today - prev).days
        mrq = _date(r.get("mrq"))
        if mrq is not None and (mrq - prev).days > 10 and days > ROLL_SURE_DAYS:
            return "아님"                             # 결산 뒤 다음 분기 실적까지 발표 → 전환은 30일보다 훨씬 전
    else:
        last, mrq = _date(r.get("last_fye")), _date(r.get("mrq"))
        if last is None or mrq is None:
            return "모름"
        if abs((mrq - last).days) > 10:              # 연간(4분기)이 아직 발표 전이거나, 이미 다음 분기까지 발표됨
            return "아님"
        days = (today - last).days
    if days < 0:
        return "모름"
    if days <= ROLL_SURE_DAYS:
        return "확실"
    if days <= ROLL_MAYBE_DAYS:
        return "가능"
    return "아님"


def verify_estimates(r: dict, today=None):
    """전망치 데이터 검증. r 에 검증된 값(fy*_rev30, fy*_up30v, fy*_down30v)과 사유를 채운다.
    hard(판정 불가 → 해당 값 None) 와 soft(값은 쓰되 '추가 검토') 를 구분한다.
    회계연도 전환은 표시만 한다 (Yahoo 가 같은 회계연도 기준으로 과거 값을 주는 것을 실데이터로 확인)."""
    price = r.get("price")
    mis = _ccy_mismatch(r)
    hard, soft = [], []
    # 1) 적자·흑자 전환, 0에 가까운 기저
    for tag, lab in (("fy1", "올해"), ("fy2", "내년")):
        rev, note = rev_checked(r.get(f"{tag}_eps"), r.get(f"{tag}_eps_30d"), price, mis)
        r[f"{tag}_rev30"], r[f"{tag}_rev_note"] = rev, note
        if rev is None and note and note != "데이터 없음":
            hard.append(f"{lab}: {note.split(' — ')[0]}")
    # 2) 같은 회계연도 비교인지 — Yahoo 의 '올해(0y)'는 연간 실적 발표 때 다음 회계연도로 넘어간다.
    #    실데이터 확인(2026-12-02, 최근 75일 안에 전환된 29종목): 30·60·90일 전 값은 '새 회계연도'의 과거 전망이었다
    #    (예: 10월 결산 KEYS 의 90일 전 값이 작년 실적보다 +16.5%, AMAT +43.8% — 지난 회계연도 전망일 수 없음).
    #    즉 Yahoo 는 같은 회계연도 기준으로 과거 값을 주므로 무효 처리하지 않고, 전환 구간이라는 표시만 남긴다.
    roll = fy_rollover(r, today)
    r["fy_roll"] = roll
    r["fy_check"] = {"모름": "확인 불가(회계연도 정보 없음)", "아님": "일치"}.get(
        roll, "최근 회계연도 전환 — 과거 값도 같은(새) 회계연도 기준")
    # 3) 하향 0건과 데이터 누락 구분 — 전망치가 움직였는데 상향·하향이 모두 0이면 건수 자료가 비어 있는 것
    for tag, lab in (("fy1", "올해"), ("fy2", "내년")):
        up, dn = r.get(f"{tag}_up30"), r.get(f"{tag}_down30")
        up = None if _missing(up) else up
        dn = None if _missing(dn) else dn
        cur, ago = r.get(f"{tag}_eps"), r.get(f"{tag}_eps_30d")
        move = abs(cur / ago - 1) if not _missing(cur) and not _missing(ago) and ago != 0 else None
        if up == 0 and dn == 0 and move is not None and move >= COUNT_MOVE:
            hard.append(f"{lab}: 전망 {move:.0%} 변동인데 상향·하향 0건(건수 자료 누락 의심)")
            up = dn = None
        r[f"{tag}_up30v"], r[f"{tag}_down30v"] = up, dn
    # 4) 전망치 표끼리 일치하는지 (추세 표 current vs 컨센서스 표 avg)
    for tag, lab in (("fy1", "올해"), ("fy2", "내년")):
        a, c = r.get(f"{tag}_avg"), r.get(f"{tag}_eps")
        if not _missing(a) and not _missing(c) and c != 0 and abs(a / c - 1) > TABLE_MISMATCH:
            soft.append(f"{lab} 전망치 표 불일치({c:.2f} vs {a:.2f})")
    if mis:
        soft.append(f"통화 다름(EPS {r.get('eps_ccy')}, 주가 {r.get('price_ccy')}) — PER 계산 제외")
    if r.get("est_src"):
        soft.append(f"전망치 출처: {r['est_src']} — 최근 3개월 평균, 상향·하향 건수 없음")
    r["data_hard"] = ", ".join(dict.fromkeys(hard))
    r["data_soft"] = ", ".join(dict.fromkeys(soft))
    r["data_ok"] = not hard
    r["data_txt"] = ("✔ 이상 없음" if not hard and not soft else
                     "; ".join(x for x in (("✘ " + r["data_hard"]) if hard else "",
                                           ("△ " + r["data_soft"]) if soft else "") if x))
    return r


def add_metrics(r: dict, today=None):
    verify_estimates(r, today)
    an = [x for x in (r.get("fy1_analysts"), r.get("fy2_analysts")) if not _missing(x)]
    r["analysts"] = max(an) if an else None
    u1, u2, d1, d2 = r.get("fy1_up30v"), r.get("fy2_up30v"), r.get("fy1_down30v"), r.get("fy2_down30v")
    # 올해·내년 둘 다 있어야 합계를 낸다 — 한쪽이 없는데 '하향 0건'으로 보지 않는다
    r["up30"] = None if u1 is None or u2 is None else u1 + u2
    r["down30"] = None if d1 is None or d2 is None else d1 + d2
    a1, a2 = r.get("fy1_analysts"), r.get("fy2_analysts")
    denom = None if _missing(a1) or _missing(a2) else a1 + a2
    r["up_ratio"] = r["up30"] / denom if denom and r["up30"] is not None else None
    # forward PEG = (주가 / 올해 예상 EPS) ÷ 내년 예상 EPS 성장률(%)  — EPS·주가 통화가 다르면 계산하지 않는다
    price, e1, e2 = r.get("price"), r.get("fy1_eps"), r.get("fy2_eps")
    ok_px = not _missing(price) and not _ccy_mismatch(r)
    if ok_px and not _missing(e1) and not _missing(e2) and e1 > 0 and e2 > e1:
        pe = price / e1
        g = (e2 / e1 - 1) * 100
        r["fwd_pe_calc"], r["fwd_growth"], r["peg"] = pe, g / 100, pe / g
    else:
        r["fwd_pe_calc"] = price / e1 if ok_px and not _missing(e1) and e1 > 0 else None
        r["fwd_growth"] = (e2 / e1 - 1) if not _missing(e1) and not _missing(e2) and e1 > 0 else None
        r["peg"] = None
    valuation(r, today)
    return r


# ======================================================================
# 밸류에이션 — 선행 PER, 업종 대비, 과거 대비 (표시 + 지나치면 '추가 검토')
# ======================================================================
VAL_SECTOR_MAX = 2.0          # 선행 PER 이 같은 시장·업종 중앙값의 2배 이상
VAL_HIST_MAX = 1.5            # 선행 PER 이 과거 PER 중앙값의 1.5배 이상
PE_CAP = 200                  # 이 이상은 이상치로 보고 비교에서 제외
MIN_PEERS = 5                 # 업종 중앙값을 내려면 비교 종목 5개 이상


def _pe_ok(x):
    return not _missing(x) and 0 < x < PE_CAP


def valuation(r: dict, today=None):
    """선행 PER(가능하면 12개월 가중, 아니면 올해 기준)과 과거 PER 중앙값. 업종 비교는 scan 단계(sector_pe)에서."""
    price, e1, e2 = r.get("price"), r.get("fy1_eps"), r.get("fy2_eps")
    r["pe_fwd"], r["pe_fwd_basis"] = None, None
    if not _missing(price) and not _ccy_mismatch(r) and not _missing(e1):
        end = _date(r.get("fy1_end"))
        today = _date(today) or _date(r.get("data_date")) or pd.Timestamp.today().normalize()
        if end is not None and not _missing(e2):
            w = min(max((end - today).days / 365.0, 0.0), 1.0)       # 올해 남은 비중
            ntm = w * e1 + (1 - w) * e2
            if ntm > 0:
                r["pe_fwd"], r["pe_fwd_basis"] = price / ntm, "12개월"
        if r["pe_fwd"] is None and e1 > 0:
            r["pe_fwd"], r["pe_fwd_basis"] = price / e1, "올해"
    # 과거 PER: 국장은 네이버 연간 PER, 미장은 회계연도 말 주가 ÷ 그해 EPS (scan 단계에서 eps_hist 로 계산해 넣음)
    hist = r.get("per_hist")
    r["pe_hist_med"], r["pe_hist_n"] = None, 0
    if isinstance(hist, (list, tuple)):
        vals = [float(x) for x in hist if _pe_ok(_num(x))]
        r["pe_hist_med"] = float(np.median(vals)) if len(vals) >= 2 else None
        r["pe_hist_n"] = len(vals)
    last = r.get("eps_last_fy")
    r["pe_trailing"] = (price / last if not _missing(price) and not _missing(last) and last > 0
                        and not _ccy_mismatch(r) else None)
    pf, ph = r.get("pe_fwd"), r.get("pe_hist_med")
    r["pe_vs_hist"] = pf / ph if _pe_ok(pf) and _pe_ok(ph) else None
    return r


def hist_pe_from_prices(eps_hist, close: pd.Series | None):
    """미장: 회계연도 말 종가 ÷ 그해 EPS. 흑자 연도만, 2개 이상일 때 목록 반환."""
    if close is None or not eps_hist:
        return None
    out = []
    for d, eps in eps_hist:
        if _missing(eps) or eps <= 0:
            continue
        t = _date(d)
        if t is None or t < close.index[0]:
            continue
        p = close.asof(t)
        if not _missing(p) and p > 0:
            out.append(float(p / eps))
    return out or None


def sector_pe(rows: list[dict]):
    """같은 시장(국장/미장)·같은 업종의 선행 PER 중앙값과 그 대비 배수. 그리고 밸류 부담 플래그."""
    groups: dict = {}
    for r in rows:
        sec = r.get("sector")
        if not sec or not isinstance(sec, str) or not _pe_ok(r.get("pe_fwd")):
            continue
        groups.setdefault(("US" if r.get("market") == "US" else "KR", sec), []).append(r["pe_fwd"])
    for r in rows:
        key = ("US" if r.get("market") == "US" else "KR", r.get("sector"))
        vals = groups.get(key, [])
        med = float(np.median(vals)) if len(vals) >= MIN_PEERS else None
        r["pe_sector"] = med
        r["pe_vs_sector"] = r["pe_fwd"] / med if med and _pe_ok(r.get("pe_fwd")) else None
        flags = []
        vs, vh = r.get("pe_vs_sector"), r.get("pe_vs_hist")
        if not _missing(vs) and vs >= VAL_SECTOR_MAX:
            flags.append(f"선행 PER 업종의 {vs:.1f}배")
        if not _missing(vh) and vh >= VAL_HIST_MAX:
            flags.append(f"선행 PER 과거 중앙값의 {vh:.1f}배")
        r["val_flag"] = ", ".join(flags)
    return rows


# ======================================================================
# AAII 5% 상향 조건
# ======================================================================
def aaii_check(r: dict, p: dict | None = None):
    """반환 (통과 여부, {조건: True/False/None}, 탈락 사유 목록).
    검증된 값(verify_estimates)을 쓴다: 비율을 믿을 수 없거나 건수 자료가 비면 None(판정 불가)이며 사유를 그대로 보여준다."""
    p = {**AAII_DEFAULT, **(p or {})}
    th = p["min_rev"]
    c, why = {}, {}
    for tag, lab in (("fy1", "올해"), ("fy2", "내년")):
        k = f"{lab} EPS 전망 +{th:.0%}↑"
        rv = r.get(f"{tag}_rev30")
        c[k] = None if rv is None else rv >= th
        why[k] = r.get(f"{tag}_rev_note") or "데이터 없음"
    d1, d2 = r.get("fy1_down30v", r.get("fy1_down30")), r.get("fy2_down30v", r.get("fy2_down30"))
    k = "최근 30일 하향 0건"
    if p["down_scope"] == "fy1":
        c[k] = None if _missing(d1) else d1 == 0
    else:
        c[k] = None if _missing(d1) or _missing(d2) else (d1 == 0 and d2 == 0)
    why[k] = "하향 건수 자료 없음(0건으로 보지 않음)"
    n = r.get("fy1_analysts")
    k = f"애널리스트 {p['min_analysts']}명↑"
    c[k] = None if _missing(n) else n >= p["min_analysts"]
    why[k] = "데이터 없음"
    # 전망치를 실제로 올린 애널리스트가 있어야 한다 (컨센서스 상승이 애널리스트 구성 변화 때문일 수 있음)
    u1, u2 = r.get("fy1_up30v", r.get("fy1_up30")), r.get("fy2_up30v", r.get("fy2_up30"))
    k = "상향 애널리스트 있음"
    c[k] = None if _missing(u1) or _missing(u2) else (u1 >= 1 and u2 >= 1)
    why[k] = "상향 건수 자료 없음"
    fails = []
    for k, v in c.items():
        if v is None:
            fails.append(f"{k}: {why[k]}")
        elif not v:
            fails.append(k + (" (올해 또는 내년 상향 0명 — 구성 변화로 오른 컨센서스일 수 있음)" if k == "상향 애널리스트 있음" else ""))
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


# ======================================================================
# 매수 등급 — 'AAII 충족'과 '복합 점수'를 구분한다
#   S  AAII 충족 + 85점↑ + 매수 구간       A  AAII 충족 + 75점↑ + 매수 구간
#   B  AAII 미충족 + 80점↑ + 매수 구간     C  매수 구간이지만 위 기준 미달이거나 추가 검토 사유 있음
#   대기  후보(AAII 충족·고득점)지만 기술적 매수 조건 미충족
#   점수 기준은 백테스트를 위한 초기 제안값이며, 실제 수익률로 검증한 값이 아니다 (📈 추적 탭에서 등급별 성과 확인).
# ======================================================================
GRADE_S, GRADE_A, GRADE_B = 85, 75, 80
GRADE_C_MIN = 70              # AAII 미충족이라도 이 점수 이상(또는 점수 상위 N)이면 후보
BUY_GRADES = ("S", "A", "B", "C")
GRADE_ORDER = {"S": 0, "A": 1, "B": 2, "C": 3, "대기": 4, "-": 5}


def review_flags(r: dict):
    """'추가 검토 필요' 사유: 데이터 검증 실패·경고, 밸류 부담."""
    out = []
    if r.get("data_hard"):
        out.append("데이터 검증 실패: " + str(r["data_hard"]))
    if r.get("data_soft"):
        out.append("데이터 확인: " + str(r["data_soft"]))
    if r.get("val_flag"):
        out.append("밸류 부담: " + str(r["val_flag"]))
    import quality
    if quality.blocked(r):                                # 실적 발표 임박·희석·현금흐름·거래대금·시장 하락 등
        out.append("위험 신호: " + str(r["risk_block"]))
    return out


def grade_of(r: dict, in_top: bool = False):
    """반환 (등급, 사유). 등급 '-' 는 후보가 아님."""
    if r.get("fetch_failed") or not r.get("covered"):
        return "-", ""
    aaii, sc = bool(r.get("aaii_pass")), float(r.get("score") or 0)
    if not (aaii or sc >= GRADE_C_MIN or in_top):
        return "-", ""
    if r.get("verdict") != NOW_BUY:
        return "대기", "기술적 매수 조건 미충족"
    rv = review_flags(r)
    if not rv:
        if aaii and sc >= GRADE_S:
            return "S", f"AAII 충족 + {sc:.0f}점(≥{GRADE_S}) + 매수 구간"
        if aaii and sc >= GRADE_A:
            return "A", f"AAII 충족 + {sc:.0f}점(≥{GRADE_A}) + 매수 구간"
        if not aaii and sc >= GRADE_B:
            return "B", f"AAII 미충족 + {sc:.0f}점(≥{GRADE_B}) + 매수 구간"
    why = "; ".join(rv) if rv else (f"AAII 충족이나 {sc:.0f}점(<{GRADE_A})" if aaii
                                    else f"AAII 미충족, {sc:.0f}점(<{GRADE_B})")
    return "C", "추가 검토 — " + why


def apply_rules(rows: list[dict], aaii: dict | None = None, trend: dict | None = None, top_n: int = 30):
    """AAII 조건·추세 조건·커버리지·등급을 (재)적용해 정렬된 DataFrame 반환. 재조회 없이 조건만 바꿀 때도 사용."""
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
    # 점수 순위 (추세 옵션과 무관하게 커버리지 종목 중) → 등급
    elig = sorted((r for r in out if r["covered"] and not r["fetch_failed"]),
                  key=lambda r: -(r.get("score") or 0))
    for k, r in enumerate(elig, 1):
        r["score_rank"] = k
    for r in out:
        g, why = grade_of(r, in_top=(r.get("score_rank") or 10 ** 9) <= top_n)
        if g != "-" and eps_mark(r):                     # 등급에 들어간 'EPS 성장' 점수가 환산 EPS 기준임을 사유에 남긴다
            why += f" · ※분기 EPS는 {eps_mark(r)}"
        r["grade"], r["grade_reason"] = g, why
        r["grade_ord"] = GRADE_ORDER[g]
    df = pd.DataFrame(out)
    if not df.empty:
        df = df.sort_values(["rank_ok", "score"], ascending=[False, False]).reset_index(drop=True)
    return df


# ======================================================================
# 업종 중복·높은 상관 경고 — 같은 재료(예: 유가)에 몰아서 베팅하지 않도록
# ======================================================================
SECTOR_MAX = 2                # 같은 업종은 등급·점수 높은 순으로 2종목까지 권장
CORR_HIGH = 0.70              # 최근 120거래일 일간 수익률 상관 0.7 이상 → 사실상 같은 움직임
CORR_DAYS = 120


def _grp_of(r):
    for k in ("industry", "sector"):
        v = r.get(k)
        if isinstance(v, str) and v.strip():
            return v.strip()
    return None


def portfolio_overlap(cands: pd.DataFrame, prices: dict | None = None):
    """매수 가능 종목(S·A·B·C) 사이의 업종 중복과 높은 상관을 표시.
    반환 (cands + overlap_txt·overlap_cut 칸, 경고 문장 목록)."""
    df = cands.copy()
    df["overlap_txt"], df["overlap_cut"] = "-", False
    if df.empty or "grade" not in df:
        return df, []
    df["industry_grp"] = [_grp_of(r) for r in df.to_dict("records")]
    buy = df[df["grade"].isin(BUY_GRADES)].copy()
    if buy.empty:
        return df, []
    buy["_o"] = buy["grade"].map(GRADE_ORDER)
    buy = buy.sort_values(["_o", "score"], ascending=[True, False])
    notes: dict = {i: [] for i in buy.index}
    warns = []
    for grp, sub in buy.groupby("industry_grp", sort=False):
        if len(sub) < 2:
            continue
        names = "·".join(str(x) for x in sub["name"])
        warns.append(f"업종 중복: {grp} {len(sub)}종목 ({names})"
                     + (f" — 같은 업종은 상위 {SECTOR_MAX}종목까지 권장" if len(sub) > SECTOR_MAX else ""))
        for k, i in enumerate(sub.index, 1):
            t = f"업종 중복: {grp} {len(sub)}종목 중 {k}위"
            if k > SECTOR_MAX:
                t += f" · 분산 한도 초과(상위 {SECTOR_MAX}종목만 권장)"
                df.loc[i, "overlap_cut"] = True
            notes[i].append(t)
    # 업종 정보가 없거나 다른 업종이라도 같이 움직이는 종목
    if prices:
        rets = {}
        for i, r in buy.iterrows():
            p = prices.get(r["ticker"])
            if p is not None and len(p) > CORR_DAYS:
                rets[i] = p["Close"].astype(float).pct_change().iloc[-CORR_DAYS:]
        if len(rets) >= 2:
            cm = pd.DataFrame(rets).corr(min_periods=60)
            for i in cm.index:
                peers = [(j, cm.loc[i, j]) for j in cm.columns if j != i and cm.loc[i, j] >= CORR_HIGH]
                if peers:
                    peers.sort(key=lambda x: -x[1])
                    notes[i].append("상관 높음: " + ", ".join(f"{df.loc[j, 'name']} {c:.2f}" for j, c in peers[:4]))
            pairs = sorted({tuple(sorted((i, j))) for i in cm.index for j in cm.columns
                            if i != j and cm.loc[i, j] >= CORR_HIGH
                            and df.loc[i, "industry_grp"] != df.loc[j, "industry_grp"]})
            if pairs:
                warns.append("업종은 달라도 같이 움직이는 종목(120일 상관 ≥ 0.7): "
                             + ", ".join(f"{df.loc[i, 'name']}–{df.loc[j, 'name']}" for i, j in pairs[:6]))
    for i, ts in notes.items():
        if ts:
            df.loc[i, "overlap_txt"] = " / ".join(ts)
    return df, warns


def candidates(res: pd.DataFrame, prices: dict | None = None):
    """🟢/⏳ 탭에 보여줄 후보 (등급 '-' 제외). 추세 옵션이 켜져 있으면 추세 미달 종목은 뺀다.
    반환 (등급순 정렬된 후보, 업종 중복 경고 목록)."""
    if res is None or res.empty or "grade" not in res:
        return pd.DataFrame(), []
    rec = res[res["grade"] != "-"]
    if "trend_on" in rec and rec["trend_on"].any():
        rec = rec[rec["trend_ok"]]
    rec = rec.sort_values(["grade_ord", "score"], ascending=[True, False])
    return portfolio_overlap(rec, prices)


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
    mark = eps_mark(r)                         # 분기 EPS 가 환산값(순이익 ÷ 주식 수)이면 점수 내역에 밝힌다
    detail = (" ".join(f"{k}{v:.0f}" + ("※" if mark and k == "EPS성장" else "") for k, v in pts.items())
              + f" = {total:.0f}" + (f" · ※분기 EPS: {mark}" if mark else ""))
    return total, pts, detail


def eps_mark(r: dict, short: bool = False) -> str:
    """분기 EPS 증가율을 환산 EPS 로 계산한 종목의 표시 문구 (발표 EPS 면 빈 문자열)."""
    import screener
    return screener.derived_mark(r, short)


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

# 50일선 반등 확인 — 50일선 근처에 왔다는 것만으로 사지 않는다 (하락 중인 종목을 잡지 않도록)
BOUNCE_LOOKBACK = 5           # 최근 5거래일 안에
BOUNCE_TOUCH = 0.02           #   저가가 50일선 +2% 이내까지 내려왔고 (50일선 터치)
BOUNCE_BREAK = 0.02           #   종가가 50일선보다 2% 넘게 아래로 마감한 날이 없으며 (지지 유지)
BOUNCE_RECENT = 3             # 최근 3거래일 안에 (터치한 날 또는 그 뒤)
BOUNCE_VOL = 1.0              #   양봉·전일 대비 상승·거래량이 직전 5일 평균보다 많은 반등일이 있을 것


def bounce_arrays(df: pd.DataFrame):
    """반등 판정에 쓰는 배열 (종가·고가·저가·시가·거래량·50일선). 백테스트도 같은 배열·같은 판정을 쓴다."""
    c = df["Close"].astype(float).to_numpy()
    n = len(c)
    h = df["High"].astype(float).to_numpy() if "High" in df else c
    lo = df["Low"].astype(float).to_numpy() if "Low" in df else c
    o = df["Open"].astype(float).to_numpy() if "Open" in df else None
    v = df["Volume"].astype(float).fillna(0).to_numpy() if "Volume" in df else np.zeros(n)
    ma = pd.Series(c).rolling(50).mean().to_numpy()
    return c, h, lo, o, v, ma


BOUNCE_MODES = {
    "support": "지지 유지 (최근 5일 50일선 -2% 이탈 마감 없음)",
    "or": "지지 유지 + 터치 후 반등(양봉 또는 반등 거래량)",
    "and": "지지 유지 + 터치 후 반등(양봉 그리고 반등 거래량)",
    "off": "확인 안 함 (예전 규칙)",
}
BOUNCE_MODE = "support"       # 기본값: 5년 백테스트에서 효과가 확인된 부분만 (EARNINGS_MOMENTUM.md 참고)


def bounce_at(a, i: int, idx=None, mode: str | None = None):
    """i 번째 날 기준 50일선 지지·반등 확인. a = bounce_arrays(...). 반환 (확인 여부, 설명).
    mode: 'support' 지지 유지만 / 'or' 지지 + 터치 후 (양봉 또는 반등 거래량) / 'and' 지지 + 터치 후 (양봉 그리고 반등 거래량)
          / 'off' 확인 안 함.  양봉 = 종가 > 시가 (시가가 없으면 종가가 하루 범위의 위쪽 절반)."""
    mode = mode or BOUNCE_MODE
    if mode == "off":
        return True, "확인 안 함"
    c, h, lo, o, v, ma = a
    if i < 60 or np.isnan(ma[i - BOUNCE_LOOKBACK]):
        return False, "가격 데이터 부족"
    day = (lambda k: f"{idx[k]:%m-%d}") if idx is not None else (lambda k: f"{k - i:+d}일")
    win = range(i - BOUNCE_LOOKBACK + 1, i + 1)
    broke = [k for k in win if c[k] < ma[k] * (1 - BOUNCE_BREAK)]
    if broke:
        return False, f"{day(broke[-1])} 50일선 -2% 아래 마감 — 지지 실패"
    if c[i] < ma[i]:
        return False, "현재 50일선 아래"
    touch = [k for k in win if lo[k] <= ma[k] * (1 + BOUNCE_TOUCH)]
    if mode == "support":
        return True, ("50일선 터치 후 지지 유지" if touch else "50일선 위에서 지지 유지(아직 터치 전)")
    if not touch:
        return False, "아직 50일선까지 눌리지 않음(최근 5일 저가가 50일선 +2% 위)"
    if v[i - BOUNCE_LOOKBACK - BOUNCE_RECENT:i + 1].sum() <= 0:
        return False, "거래량 데이터 없음 — 반등 거래량 확인 불가"
    seen = []
    for j in range(i, i - BOUNCE_RECENT, -1):
        if j < touch[0]:
            break
        up = c[j] > c[j - 1]
        if o is not None and not np.isnan(o[j]):
            bull = c[j] > o[j]
        else:
            bull = h[j] > lo[j] and (c[j] - lo[j]) / (h[j] - lo[j]) >= 0.5
        pv = float(np.mean(v[j - 5:j]))
        vol_ok = pv > 0 and v[j] > pv * BOUNCE_VOL
        hit = up and ((bull and vol_ok) if mode == "and" else (bull or vol_ok))
        if hit:
            if c[i] < lo[j]:
                return False, f"{day(j)} 반등 후 반등일 저가 이탈 — 반등 실패"
            what = "·".join(x for x, ok in (("양봉", bull), (f"거래량 {v[j] / pv:.1f}배" if pv > 0 else "", vol_ok)) if ok)
            return True, f"{day(j)} 50일선 지지 후 반등 ({what})"
        seen.append("상승 마감 아님" if not up else "양봉·반등 거래량 부족" if mode == "and" else "양봉도 반등 거래량도 아님")
    return False, "50일선 터치 후 반등 미확인 (" + ("·".join(dict.fromkeys(seen)) or "터치 이후 반등일 없음") + ")"


def ma50_bounce(df: pd.DataFrame, mode: str | None = None):
    """마지막 날 기준 50일선 지지·반등 확인. 반환 (확인 여부, 설명)."""
    if df is None or len(df) < 60:
        return False, "가격 데이터 부족"
    return bounce_at(bounce_arrays(df), len(df) - 1, df.index, mode)


def timing(df: pd.DataFrame, r: dict, region="US", bench_close=None, market: dict | None = None, now_utc=None,
           bounce_mode: str | None = None):
    """매수 타점 판정. 반환 dict (verdict, verdict_reason, method, zone_lo/hi, entry/stop …).
    bounce_mode: 눌림목형의 50일선 확인 강도 (BOUNCE_MODES, 기본 BOUNCE_MODE)."""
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
    wait_why = None
    out["bounce_txt"] = "-"
    if st == "매수 구간":
        piv = bp["pivot"]
        zone = ("돌파형(피벗 돌파)", piv, piv * 1.05, piv * (1 - STRUCT_BUF), True,
                f"{bp.get('pattern', '')} 피벗 {piv:,.2f} 거래량 동반 돌파 (+5% 이내)")
    elif trend_ok and ma50 > ma50_prev and 0 <= price / ma50 - 1 <= PULLBACK_BAND:
        # 50일선 근처라는 것만으로는 사지 않는다: 최근 50일선을 깨고 내려간 종목(지지 실패)은 대기
        mode = bounce_mode or BOUNCE_MODE
        ok, btxt = ma50_bounce(df, mode)
        out["bounce_txt"] = "-" if mode == "off" else ("✔ " if ok else "✘ ") + btxt
        need = "지지 확인" if mode == "support" else "반등 확인"
        if ok:
            label = {"support": "눌림목형(50일선 지지)", "off": "눌림목형(50일선)"}.get(mode, "눌림목형(50일선 반등)")
            zone = (label, ma50, ma50 * (1 + PULLBACK_BAND), ma50 * (1 - STRUCT_BUF), True,
                    f"상승 추세 중 50일선 {ma50:,.2f} 부근 (0~+5%)" + ("" if mode == "off" else f" — {btxt}"))
        else:
            zone = (f"눌림목형({need} 대기)", ma50, ma50 * (1 + PULLBACK_BAND), ma50 * (1 - STRUCT_BUF), False,
                    f"50일선 {ma50:,.2f} " + ("지지 회복(5일간 -2% 이탈 마감 없음) 확인 시" if mode == "support"
                                             else "지지 후 반등(양봉·반등 거래량) 확인 시"))
            wait_why = f"50일선 {need} 안 됨 — {btxt}"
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
        blockers.append(wait_why or ("매수 구간 밖 — " + zone[5]))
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


PRICE_PERIOD = "5y"           # 과거 PER(회계연도 말 주가 ÷ 그해 EPS)을 계산하려면 4~5년 주가가 필요


def risk_checks(rows, ctx, prices, markets, aaii, trend, top_n, stage2_fn=None, progress=None, log=print, today=None):
    """위험 점검(quality)을 행에 채운다. 국장 '후보' 종목만 희석 공시(DART)·수급(네이버)을 더 받는다."""
    import quality
    quality.add_group_rs(rows + ctx)
    pre = apply_rules(rows, aaii, trend, top_n)                    # 후보(등급이 매겨지는 종목)를 먼저 가린다
    cand = set(pre[pre["grade"] != "-"]["ticker"]) if not pre.empty else set()
    todo = [r for r in rows if r["ticker"] in cand and r.get("market") != "US"]
    if todo:
        from concurrent.futures import ThreadPoolExecutor, as_completed
        fn = stage2_fn or quality.stage2_kr
        log(f"위험 점검: 국장 후보 {len(todo)}종목의 희석 공시·수급 조회 중...")
        with ThreadPoolExecutor(max_workers=4) as ex:
            futs = {ex.submit(fn, r, today): r for r in todo}
            for i, f in enumerate(as_completed(futs), 1):
                try:
                    futs[f].update(f.result() or {})
                except Exception:  # noqa: BLE001
                    pass
                if progress:
                    progress("공시·수급", i, len(futs))
    for r in rows:
        r.update(quality.assess(r, price_df=prices.get(r["ticker"]), market=markets.get(r.get("market")), today=today))
    nb = sum(1 for r in rows if r["ticker"] in cand and quality.blocked(r))
    if cand:
        log(f"위험 점검: 후보 {len(cand)}종목 중 매수 보류 사유 {nb}종목 ('위험 점검' 칸)")


RS_MIN_PEERS = 30             # 종목 하나만 따로 조회할 때: 같은 시장의 비교 종목이 이보다 적으면 RS 를 매기지 않는다


def run_scan(universe: list[dict], *, aaii: dict | None = None, trend: dict | None = None, log=print,
             progress=None, prices=None, fetch_fn=None, bench: dict | None = None, top_n: int = 30,
             bounce_mode: str | None = None, peers: pd.DataFrame | None = None, stage2_fn=None, today=None):
    """반환 (결과 DataFrame, prices dict).
    peers: 이미 스캔한 결과(종목 검색으로 한 종목만 더 조회할 때). RS 백분위·업종 PER 중앙값처럼 다른 종목과
    비교해 정하는 값을 이 종목들과 견주어 계산한다. peers 의 값은 바꾸지 않는다."""
    import screener
    fetch_fn = fetch_fn or fetch_all
    meta = {u["ticker"]: u for u in universe}
    ctx = [] if peers is None or peers.empty else [p for p in peers.to_dict("records") if p.get("ticker") not in meta]
    if prices is None:
        log(f"가격 데이터 다운로드 중... ({len(meta)}종목)")
        prices = screener.download_prices(list(meta), period=PRICE_PERIOD, log=log,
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
        if not sub:
            continue
        if peers is None:
            screener.add_rs_rating(sub)
            continue
        ref = [{"rs_raw": p["rs_raw"], "rs_raw_1m": p.get("rs_raw_1m")} for p in ctx
               if (p.get("market") == "US") == (grp == "US") and not _missing(p.get("rs_raw"))]
        if len(ref) >= RS_MIN_PEERS:
            screener.add_rs_rating(sub + ref)                       # 이미 스캔한 종목들 사이에서의 백분위
        else:
            for r in sub:
                r["rs"] = r["rs_1m"] = None
                r["rs_note"] = f"RS 비교 불가 — 스캔 결과에 같은 시장 종목이 {len(ref)}개뿐"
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
        if r.get("eps_hist") and not r.get("per_hist"):          # 미장 과거 PER = 회계연도 말 종가 ÷ 그해 EPS
            p = prices.get(r["ticker"])
            r["per_hist"] = hist_pe_from_prices(r["eps_hist"], None if p is None else p["Close"].astype(float))
        add_metrics(r)
        total, pts, detail = score(r)
        r["score"], r["score_detail"] = total, detail
        r.update({f"pt_{k}": v for k, v in pts.items()})
        try:
            r.update(timing(prices.get(r["ticker"]), r, "US" if r["market"] == "US" else "KR",
                            _bench_close(bench, r["market"]), markets.get(r["market"]), bounce_mode=bounce_mode))
        except Exception as e:  # noqa: BLE001
            r.update(verdict=WAIT, verdict_reason=f"타점 계산 오류: {e}"[:80])
        r.update(exit_plan(r))
        out.append(r)
    sector_pe(out + ctx)                                            # ctx 는 복사본 — 업종 중앙값 계산에만 쓴다
    risk_checks(out, ctx, prices, markets, aaii, trend, top_n, stage2_fn, progress, log, today)
    df = apply_rules(out, aaii, trend, top_n)
    if (trend or {}).get("trend_on") and not df.empty:
        log(f"주가 추세 조건 적용: AAII 충족 {int(df['aaii_pass'].sum())} → 추세까지 충족 {int(df['final_pass'].sum())}종목")
    nf = int(df["fetch_failed"].sum()) if not df.empty else 0
    if nf:
        log(f"⚠ 전망치를 받지 못한 {nf}종목은 조건 판정에서 빠졌습니다 ('전체 결과' 탭의 '조회 오류' 칸) — 잠시 뒤 다시 스캔하세요")
    log(f"완료: AAII 조건 충족 {int(df['aaii_pass'].sum()) if not df.empty else 0}종목, "
        f"커버리지(애널리스트 {(aaii or AAII_DEFAULT).get('min_analysts', 5)}명↑) {int(df['covered'].sum()) if not df.empty else 0}종목")
    if not df.empty:
        nh = int((~df["data_ok"]).sum()) if "data_ok" in df else 0
        roll = int((df["fy_roll"].isin(["확실", "가능"])).sum()) if "fy_roll" in df else 0
        log(f"전망치 검증: 판정 불가(검증 실패) {nh}종목, 최근 회계연도 전환 구간 {roll}종목 — '전체 결과' 탭의 '데이터 검증' 칸")
        g = df["grade"].value_counts()
        log("등급: " + ", ".join(f"{k} {int(g.get(k, 0))}" for k in ("S", "A", "B", "C", "대기")))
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
             "score", "aaii_pass",
             # 전망치 검증·밸류·등급 — 나중에 '그때 알 수 있던 정보'로 백테스트할 때 필요
             "fy1_end", "fy2_end", "fy1_year_ago", "fy1_avg", "fy2_avg", "last_fye", "mrq", "eps_ccy", "price_ccy",
             "fy_roll", "fy1_up30v", "fy1_down30v", "fy2_up30v", "fy2_down30v", "data_hard", "data_soft",
             "pe_fwd", "pe_fwd_basis", "pe_sector", "pe_hist_med", "pe_trailing", "sector", "industry",
             "verdict", "method", "grade", "est_src",
             # 위험 점검 — 어떤 경고가 실제로 손실을 막았는지 나중에 검증하려고 남긴다
             "risk_keys", "risk_block", "rk_earn_date", "rk_shares_yoy", "rk_ocf", "rk_ni", "rk_rev_yoy", "rk_opm_ttm",
             "rk_short_pct", "rk_disp", "group_rs", "avg_value", "market_state"]


def save_snapshot(res: pd.DataFrame, when: dt.datetime | None = None):
    """스캔 결과를 날짜별로 저장 → 나중에 '그때의 전망치'로 백테스트할 수 있는 자료가 쌓인다."""
    when = when or dt.datetime.now()
    d = os.path.join(data_dir(), "snapshots")
    os.makedirs(d, exist_ok=True)
    cols = [c for c in SNAP_COLS if c in res.columns]
    path = os.path.join(d, f"{when:%Y%m%d_%H%M}.csv")
    res[cols].assign(scan_time=when.isoformat(timespec="minutes")).to_csv(path, index=False, encoding="utf-8-sig")
    return path


# ======================================================================
# 전략별 성과 추적 — 추가한 조건이 실제로 수익률을 높이는지 보려고 단계별로 따로 기록한다.
# 화면의 추세 옵션을 켜고 끄는 것과 무관하게, 스캔할 때마다 다섯 전략을 모두 기록한다.
# ======================================================================
STRAT_TREND = {"trend_on": True, "above_200": True, "min_rs": 70}   # ② 에 쓰는 추세 조건 (고정)
HORIZON = 20                                                     # 고정 보유 기간 비교 (20거래일 ≈ 1개월)


def strategy_masks(res: pd.DataFrame, top_n: int = 30):
    """{전략 이름: 선정 여부 Series}. 단계별로 조건을 하나씩 더한다."""
    if res is None or res.empty:
        return {}
    aaii = res["aaii_pass"].fillna(False).astype(bool) if "aaii_pass" in res else pd.Series(False, index=res.index)
    trend = pd.Series([trend_check(r, STRAT_TREND)[0] for r in res.to_dict("records")], index=res.index)
    now = (res["verdict"] == NOW_BUY) if "verdict" in res else pd.Series(False, index=res.index)
    cov = res["covered"].astype(bool) if "covered" in res else pd.Series(True, index=res.index)
    if "fetch_failed" in res:
        cov &= ~res["fetch_failed"].astype(bool)
    top_idx = res[cov].sort_values("score", ascending=False).head(top_n).index
    top = pd.Series(res.index.isin(top_idx), index=res.index)
    grade = res["grade"].isin(["S", "A", "B"]) if "grade" in res else pd.Series(False, index=res.index)
    return {
        "① AAII 원형": aaii,
        "② AAII+추세(200일선·RS70)": aaii & trend,
        "③ AAII+추세+매수 타점": aaii & trend & now,
        f"④ 복합 점수 상위 {top_n}": top,
        "⑤ 최종 등급 S·A·B": grade,
    }


def record_picks(res: pd.DataFrame, top_n=30, when: dt.datetime | None = None):
    """전략별 선정 종목을 추적 목록에 추가 (선정일 가격 기준)."""
    when = when or dt.datetime.now()
    if res is None or res.empty:
        return 0
    parts = [res[m].assign(list=name) for name, m in strategy_masks(res, top_n).items() if m.any()]
    if not parts:
        return 0
    picks = pd.concat(parts)
    cols = [c for c in ("ticker", "name", "market", "price", "score", "grade", "list", "stop", "target1") if c in picks]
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
    if stop >= p.price or tgt <= p.price:
        return "- (대기 종목: 손절·매도가가 '앞으로 살 자리' 기준)"     # 선정가가 아닌 다른 매수가를 가정한 값
    path = df[df.index > pd.Timestamp(p.date)]
    for d, row in path.iterrows():
        if row["Low"] <= stop:
            return f"손절 ({d:%m-%d}, {stop / p.price - 1:+.1%})"
        if row["High"] >= tgt:
            return f"1차 매도 ({d:%m-%d}, {tgt / p.price - 1:+.1%})"
    return "보유 중"


def _ret_after(c: pd.Series, date, n: int):
    """선정일(그날 종가 이전 마지막 거래일) 이후 n 거래일 수익률. 아직 n 거래일이 안 지났으면 None."""
    after = c[c.index > pd.Timestamp(date)]
    p0 = c.asof(pd.Timestamp(date))
    if len(after) < n or _missing(p0) or p0 <= 0:
        return None
    return float(after.iloc[n - 1] / p0 - 1)


def tracking(picks: pd.DataFrame, prices: dict, bench: dict):
    """선정일 이후 수익률 vs 같은 기간 지수. 반환 (선정일·목록별 요약, 종목별)."""
    if picks is None or picks.empty:
        return pd.DataFrame(), pd.DataFrame()
    rows = []
    for p in picks.itertuples(index=False):
        df = prices.get(p.ticker)
        if df is None or _missing(p.price) or p.price <= 0:
            continue
        c = df["Close"].astype(float)
        now = float(c.iloc[-1])
        bkey = "US" if p.market == "US" else p.market
        b = (bench or {}).get(bkey)
        bret = bh = None
        if b is not None:
            bc = b["Close"].astype(float)
            b0 = bc.asof(pd.Timestamp(p.date))
            bret = float(bc.iloc[-1] / b0 - 1) if not _missing(b0) and b0 > 0 else None
            bh = _ret_after(bc, p.date, HORIZON)
        ret = now / p.price - 1
        h = _ret_after(c, p.date, HORIZON)
        if h is not None:                                  # 선정가(스캔 때 가격) 기준으로 맞춤
            p0 = c.asof(pd.Timestamp(p.date))
            h = (1 + h) * p0 / p.price - 1
        outcome = _exit_outcome(df, p)
        g = getattr(p, "grade", None)
        rows.append({"선정일": p.date, "목록": p.list, "ticker": p.ticker, "name": p.name, "market": p.market,
                     "등급": g if isinstance(g, str) else "-",
                     "선정가": p.price, "현재가": now, "수익률": ret, "같은기간 지수": bret,
                     "초과수익": None if bret is None else ret - bret,
                     f"{HORIZON}일 수익률": h, f"{HORIZON}일 초과": None if h is None or bh is None else h - bh,
                     "손절가": getattr(p, "stop", None), "1차 매도가": getattr(p, "target1", None), "손절·매도 결과": outcome})
    det = pd.DataFrame(rows)
    if det.empty:
        return det, det
    summ = (det.groupby(["선정일", "목록"])
            .agg(종목수=("ticker", "count"), 평균수익률=("수익률", "mean"), 같은기간지수=("같은기간 지수", "mean"),
                 평균초과수익=("초과수익", "mean"), 지수초과비율=("초과수익", lambda s: (s > 1e-9).mean()))
            .reset_index().sort_values("선정일", ascending=False))
    return summ, det.sort_values(["선정일", "수익률"], ascending=[False, False])


def _perf_block(d: pd.DataFrame, label: str):
    hc = f"{HORIZON}일 초과"
    by_date = d.groupby("선정일")["초과수익"].mean()
    m = d[hc].dropna() if hc in d else pd.Series(dtype=float)
    return {"구분": label, "스캔일 수": int(d["선정일"].nunique()), "선정 건수": len(d),
            "평균 수익률": d["수익률"].mean(), "평균 초과수익": d["초과수익"].mean(),
            "지수 초과 비율": (d["초과수익"] > 1e-9).mean() if d["초과수익"].notna().any() else None,
            "스캔일 평균 초과": by_date.mean() if len(by_date) else None,
            f"{HORIZON}일 경과 건수": len(m), f"{HORIZON}일 평균 초과": m.mean() if len(m) else None}


def strategy_summary(det: pd.DataFrame):
    """전략별(①~⑤) + 등급별 성과 비교.
    - 평균 수익률·초과수익: 선정일부터 지금까지 (선정일마다 기간이 다름)
    - 스캔일 평균 초과: 스캔일마다 동일 비중 포트폴리오로 보고 평균 (자주 스캔한 날에 치우치지 않게)
    - 20일 평균 초과: 선정 후 20거래일이 지난 건만, 같은 기간으로 맞춘 비교"""
    if det is None or det.empty:
        return pd.DataFrame()
    rows = [_perf_block(d, name) for name, d in sorted(det.groupby("목록"), key=lambda x: str(x[0]))]
    uniq = det.drop_duplicates(["선정일", "ticker"])
    for g in ("S", "A", "B", "C", "대기"):
        d = uniq[uniq["등급"] == g] if "등급" in uniq else uniq.iloc[0:0]
        if len(d):
            rows.append(_perf_block(d, f"  등급 {g}"))
    return pd.DataFrame(rows)


def load_settings():
    path = os.path.join(data_dir(), "settings.json")
    d = {"kr": True, "us": True, "kr_n": "300", "ndx": True, "top": "30", "bounce_mode": BOUNCE_MODE,
         **AAII_DEFAULT, **TREND_DEFAULT}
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
