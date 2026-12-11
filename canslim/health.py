"""스캔 결과 점검 — 데이터가 소리 없이 깨졌을 때 경고한다 (세 스크리너 공통).

점검 항목
  1) 국장 목록: 삼성전자가 없거나 상위 5위 밖이면 → 시총순 목록을 못 받았을 수 있음 (예: KRX 시가총액 빈 값 → 가나다순)
  2) 미장 목록: 400종목 미만이면 → S&P500 목록을 못 받아 내장 목록을 썼을 수 있음
  3) 가격: 받지 못한 종목 비율, 마지막 가격 날짜가 오래됐는지, 벤치마크 지수 누락
  4) 전망치: 조회 실패 비율, '전망치 없음' 비율 (기준값 + 최근 스캔 대비 급증)
최근 스캔 기록은 저장소(datacache)의 health 폴더에 남겨 다음 스캔과 비교한다.
"""
from __future__ import annotations

import datetime as dt
import json
import os

import pandas as pd

PRICE_MISSING_MAX = 0.10      # 가격을 못 받은 종목이 10% 넘음
FETCH_FAILED_MAX = 0.10       # 전망치 조회 실패 10% 넘음
NO_EST_MAX = {"US": 0.15, "KR": 0.35}   # '전망치 없음' 비율 기준 (국장은 애널리스트 없는 종목이 원래 많음)
JUMP = 0.15                   # 최근 스캔들(중앙값)보다 15%p 넘게 늘면 급증
EPS_DERIVED_NOTE = 0.20       # 미장에서 EPS 를 순이익 ÷ 주식 수로 계산한 종목이 20% 넘으면 알림
STALE_DAYS = 6                # 마지막 가격이 6일(달력) 넘게 오래됨 — 주말·연휴 감안
US_MIN = 400
HISTORY_KEEP = 30


def _region(m):
    return "US" if m == "US" else "KR"


def _hist_path(app):
    import datacache
    d = os.path.join(datacache.root(), "health")
    os.makedirs(d, exist_ok=True)
    return os.path.join(d, f"{app}.json")


def load_history(app):
    try:
        with open(_hist_path(app), encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return []


def _save_history(app, rec):
    hist = (load_history(app) + [rec])[-HISTORY_KEEP:]
    try:
        with open(_hist_path(app), "w", encoding="utf-8") as f:
            json.dump(hist, f, ensure_ascii=False, indent=1)
    except OSError:
        pass


def _last_date(df):
    try:
        return pd.Timestamp(df.index[-1]).tz_localize(None).normalize() if getattr(df.index, "tz", None) else \
            pd.Timestamp(df.index[-1]).normalize()
    except Exception:  # noqa: BLE001
        return None


def check(app: str, universe: list[dict], prices: dict | None, res: pd.DataFrame | None = None,
          bench: dict | None = None, *, est_cols=("fy1_eps", "fy2_eps"), today=None, save=True):
    """반환 경고 문장 목록 (없으면 빈 목록). res 가 있으면 전망치 비율도 본다."""
    today = pd.Timestamp(today or dt.date.today()).normalize()
    warns = []
    prices = prices or {}
    # 1) 국장 목록
    kr = [u for u in universe if _region(u.get("market")) == "KR" and not u.get("discovered")]
    if len(kr) >= 50:
        codes = [str(u.get("code") or u.get("ticker", ""))[:6] for u in kr]
        if "005930" not in codes:
            warns.append("국장 목록에 삼성전자가 없음 — 시가총액 순서 목록을 받지 못했을 수 있음 (KRX·네이버 확인 필요)")
        elif codes.index("005930") >= 5:
            warns.append(f"국장 목록에서 삼성전자가 {codes.index('005930') + 1}위 — 시가총액 순서가 이상함")
    # 2) 미장 목록
    us = [u for u in universe if _region(u.get("market")) == "US" and not u.get("discovered")]
    if us and len(us) < US_MIN:
        warns.append(f"미장 목록이 {len(us)}종목뿐 — S&P500 목록을 받지 못해 내장 목록을 썼을 수 있음")
    # 3) 가격
    stats = {"time": dt.datetime.now().isoformat(timespec="minutes"), "app": app}
    for reg, grp in (("KR", kr), ("US", us)):
        if not grp:
            continue
        have = [u for u in grp if u["ticker"] in prices]
        miss = len(grp) - len(have)
        stats[f"{reg}_n"], stats[f"{reg}_price_missing"] = len(grp), miss / len(grp)
        label = "국장" if reg == "KR" else "미장"
        if miss / len(grp) > PRICE_MISSING_MAX:
            ex = ", ".join([str(u.get("name") or u["ticker"]) for u in grp if u["ticker"] not in prices][:5])
            warns.append(f"{label} 가격을 받지 못한 종목 {miss}/{len(grp)}개 ({miss / len(grp):.0%}) — 예: {ex}")
        dates = [d for d in (_last_date(prices[u["ticker"]]) for u in have) if d is not None]
        if dates:
            newest = max(dates)
            if (today - newest).days > STALE_DAYS:
                warns.append(f"{label} 가격이 {newest:%Y-%m-%d}에서 멈춤 ({(today - newest).days}일 전) — 가격 데이터가 갱신되지 않음")
            old = sum(1 for d in dates if (newest - d).days > 7)
            if old / len(dates) > PRICE_MISSING_MAX:
                warns.append(f"{label} 가격이 일주일 넘게 오래된 종목 {old}개 — 거래정지·상장폐지이거나 데이터 오류")
    if bench is not None:
        need = (["KOSPI", "KOSDAQ"] if kr else []) + (["US"] if us else [])
        lost = [k for k in need if bench.get(k) is None]
        if lost:
            warns.append(f"벤치마크 지수({', '.join(lost)})를 받지 못함 — 시장 방향·초과수익 계산이 빠짐")
    # 4) 전망치
    if res is not None and not res.empty and "market" in res:
        hist = load_history(app)
        for reg in ("KR", "US"):
            g = res[res["market"].map(_region) == reg]
            if len(g) < 20:
                continue
            label = "국장" if reg == "KR" else "미장"
            failed = g["error"].notna() & (g["error"].astype(str) != "") if "error" in g else pd.Series(False, index=g.index)
            cols = [c for c in est_cols if c in g]
            no_est = (~failed) & (g[cols].isna().all(axis=1) if cols else False)
            fr, nr = float(failed.mean()), float(no_est.mean())
            stats[f"{reg}_failed"], stats[f"{reg}_no_est"] = fr, nr
            if fr > FETCH_FAILED_MAX:
                warns.append(f"{label} 전망치 조회 실패 {int(failed.sum())}/{len(g)}개 ({fr:.0%}) — Yahoo 요청 제한 가능성. "
                             "몇 분 뒤 다시 스캔하면 실패한 종목만 이어서 받음")
            prev = [h.get(f"{reg}_no_est") for h in hist[-5:] if h.get(f"{reg}_no_est") is not None]
            base = float(pd.Series(prev).median()) if prev else None
            if nr > NO_EST_MAX[reg]:
                warns.append(f"{label} '전망치 없음' {int(no_est.sum())}/{len(g)}개 ({nr:.0%}) — 평소보다 많음, 데이터 확인 필요")
            elif base is not None and nr - base > JUMP:
                warns.append(f"{label} '전망치 없음'이 최근 스캔 {base:.0%} → 이번 {nr:.0%}로 급증 — 데이터 확인 필요")
    # 5) 재무 항목 — Yahoo 가 EPS 를 비워 보내 순이익 ÷ 주식 수로 계산한 종목이 많으면 알린다 (2026-12 부터 관찰)
    if res is not None and not res.empty and "market" in res and "q_eps_src" in res:
        g = res[res["market"].map(_region) == "US"]
        if len(g) >= 20:
            der = float((g["q_eps_src"] == "계산").mean())
            stats["US_eps_derived"] = der
            if der > EPS_DERIVED_NOTE:
                warns.append(f"미장 {int((g['q_eps_src'] == '계산').sum())}/{len(g)}종목({der:.0%})은 Yahoo 응답에 EPS 항목이 없어 "
                             "순이익 ÷ 주식 수로 계산한 EPS 를 썼음('·계산' 표시) — 보고된 EPS 와 판정이 달라지는 경우는 드묾(418종목 중 1종목)")
    if save:
        stats["warnings"] = len(warns)
        _save_history(app, stats)
    return warns


def text(warns):
    return "" if not warns else "⚠ 데이터 이상 경고\n" + "\n".join("• " + w for w in warns)
