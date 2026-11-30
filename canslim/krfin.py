"""국장 재무·수급 데이터 (네이버 증권 비공식 웹 API).

Yahoo 는 한국 종목의 분기 EPS·기관 보유 데이터가 자주 비어 있어서, 국장은 네이버를 우선 사용한다.
- /finance/quarter : 최근 5개 분기 실적 + 다음 분기 컨센서스 (EPS, 매출액, 당기순이익)
- /finance/annual  : 최근 3개 연도 실적 + 올해 컨센서스
- /integration     : 외국인 보유율, 최근 일별 외국인·기관 순매수, 증권사 목표주가
"""
from __future__ import annotations

import requests

BASE = "https://m.stock.naver.com/api/stock/{code}/{path}"
HEADERS = {"User-Agent": "Mozilla/5.0"}


def _num(v):
    if v is None:
        return None
    s = str(v).replace(",", "").replace("+", "").replace("%", "").strip()
    if s in ("", "-", "N/A"):
        return None
    try:
        return float(s)
    except ValueError:
        return None


def _get(code, path, timeout=8):
    r = requests.get(BASE.format(code=code, path=path), headers=HEADERS, timeout=timeout)
    r.raise_for_status()
    return r.json()


def _table(js):
    """financeInfo → ({row_title: {period: value}}, [실적 기간(오래된→최신)], [컨센서스 기간])"""
    fi = js.get("financeInfo") or {}
    actual = [t["key"] for t in fi.get("trTitleList", []) if t.get("isConsensus") == "N"]
    cons = [t["key"] for t in fi.get("trTitleList", []) if t.get("isConsensus") == "Y"]
    rows = {}
    for r in fi.get("rowList", []):
        rows[r["title"]] = {k: _num(v.get("value")) for k, v in (r.get("columns") or {}).items()}
    return rows, sorted(actual), sorted(cons)


def _growth(new, old):
    if new is None or old is None:
        return None
    if old <= 0:
        return 1.0 if new > 0 else None   # 흑자전환 → +100% 로 간주
    return new / old - 1


def annual_growth(vals):
    """연간 EPS 성장률: 흑자인 해를 기준으로 가능한 가장 긴 기간(최대 3년) CAGR.
    기준연도가 모두 적자면 흑자전환(+100%) 또는 None."""
    vals = [v for v in vals if v is not None]
    if len(vals) < 2:
        return None
    new = vals[-1]
    for n in range(min(3, len(vals) - 1), 0, -1):
        old = vals[-1 - n]
        if old > 0 and new > 0:
            return (new / old) ** (1 / n) - 1
    return _growth(new, vals[-2])


def _series(rows, actual, *names):
    for n in names:
        if n in rows:
            vals = [rows[n].get(k) for k in actual]
            if sum(v is not None for v in vals) >= 2:
                return vals
    return None


def fundamentals_kr(code: str):
    res = {"q_growth": None, "q_growth_prev": None, "a_growth": None, "rev_growth": None,
           "eps_est_growth": None, "inst": None, "flow_days": None, "flow_net": None,
           "target_price": None, "fin_src": "네이버"}
    # --- 분기: 최근 분기 EPS 전년동기 대비 (5개 분기 → 최신 vs 4분기 전)
    try:
        rows, act, cons = _table(_get(code, "finance/quarter"))
        eps = _series(rows, act, "EPS", "지배주주순이익", "당기순이익")
        if eps and len(eps) >= 5:
            res["q_growth"] = _growth(eps[-1], eps[-5])
        if eps and len(eps) >= 6:
            res["q_growth_prev"] = _growth(eps[-2], eps[-6])
        elif eps and len(eps) >= 2 and eps[-2] is not None and eps[-1] is not None:
            # 전년동기 비교 불가 시: 직전분기 대비 증가를 가속 판단 보조로 사용
            res["q_qoq"] = _growth(eps[-1], eps[-2])
        rev = _series(rows, act, "매출액")
        if rev and len(rev) >= 5:
            res["rev_growth"] = _growth(rev[-1], rev[-5])
    except Exception:  # noqa: BLE001
        pass
    # --- 연간: 최근 최대 3년 EPS CAGR + 올해 컨센서스 성장률
    try:
        rows, act, cons = _table(_get(code, "finance/annual"))
        eps = _series(rows, act, "EPS", "지배주주순이익", "당기순이익")
        if eps:
            vals = [v for v in eps if v is not None]
            res["a_growth"] = annual_growth(vals)
            if cons and "EPS" in rows and vals:
                est = rows["EPS"].get(cons[0])
                res["eps_est_growth"] = _growth(est, vals[-1])
    except Exception:  # noqa: BLE001
        pass
    # --- 수급: 외국인 보유율, 최근 일별 외국인+기관 순매수
    try:
        js = _get(code, "integration")
        for it in js.get("totalInfos") or []:
            if it.get("code") == "foreignRate":
                fr = _num(it.get("value"))
                res["inst"] = fr / 100 if fr is not None else None
        deals = js.get("dealTrendInfos") or []
        if deals:
            nets = [(_num(d.get("foreignerPureBuyQuant")) or 0) + (_num(d.get("organPureBuyQuant")) or 0)
                    for d in deals]
            res["flow_days"] = f"{sum(n > 0 for n in nets)}/{len(nets)}"
            res["flow_net"] = sum(nets)
        tp = _num((js.get("consensusInfo") or {}).get("priceTargetMean"))
        res["target_price"] = tp
    except Exception:  # noqa: BLE001
        pass
    return res
