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


def _get_raw(code, path, timeout=8):
    r = requests.get(BASE.format(code=code, path=path), headers=HEADERS, timeout=timeout)
    r.raise_for_status()
    return r.json()


ANNUAL_MAX = 3 * 86400        # 연간 표의 올해 컨센서스는 수시로 바뀌므로 최대 3일


def _ttl(path, js):
    """경로별 재사용 기간: 분기·연간 실적 표는 다음 실적이 나올 수 있는 날까지, 수급·목표가는 가격과 같은 기준."""
    import datacache as dc
    if path.startswith("finance/"):
        try:
            _, act, _ = _table(js)
        except Exception:  # noqa: BLE001
            act = []
        if path == "finance/annual":
            return min(dc.due_ttl(act[-1] if act else None, period_days=365), ANNUAL_MAX)
        return dc.due_ttl(act[-1] if act else None)
    return dc.price_ttl("KR")


def _get(code, path, timeout=8):
    """네이버 응답 (저장해 둔 것이 유효하면 재사용)."""
    import datacache as dc
    return dc.memo("naver", f"{code}_{path}", lambda: _get_raw(code, path, timeout),
                   lambda js: _ttl(path, js), keep=lambda js: isinstance(js, dict) and len(js) > 0)


def _table(js):
    """financeInfo → ({row_title: {period: value}}, [실적 기간(오래된→최신)], [컨센서스 기간])"""
    fi = js.get("financeInfo") or {}
    actual = [t["key"] for t in fi.get("trTitleList", []) if t.get("isConsensus") == "N"]
    cons = [t["key"] for t in fi.get("trTitleList", []) if t.get("isConsensus") == "Y"]
    rows = {}
    for r in fi.get("rowList", []):
        rows[r["title"]] = {k: _num(v.get("value")) for k, v in (r.get("columns") or {}).items()}
    return rows, sorted(actual), sorted(cons)


def growth_note(new, old):
    """전년 대비 증가율과 상태 라벨.
    반환 (증가율 또는 None, 라벨 또는 None)
      기준값 흑자       → (new/old - 1, None) — 새 값이 적자면 라벨 '적자전환'
      기준값 적자/0, 새 값 흑자 → (None, '흑자전환')  ※ 증가율로 환산하지 않는다
      기준값 적자/0, 새 값 적자 → (None, '적자지속')"""
    if new is None or old is None:
        return None, None
    if old > 0:
        g = new / old - 1
        return g, ("적자전환" if new <= 0 else None)
    return None, ("흑자전환" if new > 0 else "적자지속")


def _growth(new, old):
    return growth_note(new, old)[0]


def annual_growth(vals):
    """연간 EPS 성장률: 흑자인 해를 기준으로 가능한 가장 긴 기간(최대 3년) CAGR.
    흑자인 기준연도가 없으면 None (흑자전환은 annual_note 로 따로 표시)."""
    vals = [v for v in vals if v is not None]
    if len(vals) < 2:
        return None
    new = vals[-1]
    for n in range(min(3, len(vals) - 1), 0, -1):
        old = vals[-1 - n]
        if old > 0 and new > 0:
            return (new / old) ** (1 / n) - 1
    if vals[-2] > 0:                       # 직전 연도 흑자 → 적자전환 등 음(-)의 증가율
        return new / vals[-2] - 1
    return None


def annual_note(vals):
    vals = [v for v in vals if v is not None]
    if len(vals) < 2:
        return None
    return growth_note(vals[-1], vals[-2])[1]


def _series(rows, actual, *names):
    for n in names:
        if n in rows:
            vals = [rows[n].get(k) for k in actual]
            if sum(v is not None for v in vals) >= 2:
                return vals
    return None


def fundamentals_kr(code: str, flows: bool = True):
    """EPS 와 순이익을 엄격히 구분한다: C·A 는 EPS 만 사용하고, EPS 가 없으면 비워 둔다(순이익으로 대체하지 않음).
    순이익 증가율은 ni_* 로 따로 담는다. flows=False 면 수급(외국인·기관)·목표가 요청을 건너뛴다."""
    res = {"q_growth": None, "q_eps_note": None, "q_growth_prev": None, "a_growth": None, "a_eps_note": None,
           "ni_q_growth": None, "ni_q_note": None, "ni_a_growth": None, "rev_growth": None,
           "eps_est_growth": None, "inst": None, "flow_days": None, "flow_net": None,
           "target_price": None, "per_hist": None, "eps_last_fy": None, "eps_years": None, "fin_src": "네이버"}
    # --- 분기: 최근 분기 EPS 전년동기 대비 (5개 분기 → 최신 vs 4분기 전)
    try:
        rows, act, cons = _table(_get(code, "finance/quarter"))
        eps = _series(rows, act, "EPS")
        if eps and len(eps) >= 5:
            res["q_growth"], res["q_eps_note"] = growth_note(eps[-1], eps[-5])
        if eps and len(eps) >= 6:
            res["q_growth_prev"] = _growth(eps[-2], eps[-6])
        ni = _series(rows, act, "지배주주순이익", "당기순이익")
        if ni and len(ni) >= 5:
            res["ni_q_growth"], res["ni_q_note"] = growth_note(ni[-1], ni[-5])
        rev = _series(rows, act, "매출액")
        if rev and len(rev) >= 5:
            res["rev_growth"] = _growth(rev[-1], rev[-5])
    except Exception:  # noqa: BLE001
        pass
    # --- 연간: 최근 최대 3년 EPS CAGR + 올해 컨센서스 성장률
    try:
        rows, act, cons = _table(_get(code, "finance/annual"))
        eps = _series(rows, act, "EPS")
        if eps:
            vals = [v for v in eps if v is not None]
            res["a_growth"], res["a_eps_note"] = annual_growth(vals), annual_note(vals)
            if cons and vals:
                res["eps_est_growth"] = _growth(rows["EPS"].get(cons[0]), vals[-1])
            res["eps_last_fy"] = vals[-1] if vals else None
            res["eps_years"] = vals or None                 # 실제 연간 EPS (오래된 해 → 최근 해) — 평년 이익 계산용
        # 과거 PER (실적 연도만, 연말 주가 ÷ 그해 EPS — 네이버 계산값). 적자·이상치는 밸류 계산 때 거른다
        per = rows.get("PER") or rows.get("PER(배)")
        if per:
            res["per_hist"] = [per.get(k) for k in act if per.get(k) is not None] or None
        ni = _series(rows, act, "지배주주순이익", "당기순이익")
        if ni:
            res["ni_a_growth"] = annual_growth([v for v in ni if v is not None])
    except Exception:  # noqa: BLE001
        pass
    # --- 수급: 외국인 보유율, 최근 일별 외국인+기관 순매수
    if not flows:
        return res
    try:
        res.update(globals()["flows"](code))
    except Exception:  # noqa: BLE001
        pass
    return res


def flows(code: str):
    """수급만: 외국인 보유율(inst), 최근 일별 외국인+기관 순매수일 수(flow_days 'k/n')·순매수 합(flow_net), 목표주가."""
    out = {"inst": None, "flow_days": None, "flow_net": None, "target_price": None}
    js = _get(code, "integration")
    for it in js.get("totalInfos") or []:
        if it.get("code") == "foreignRate":
            fr = _num(it.get("value"))
            out["inst"] = fr / 100 if fr is not None else None
    deals = js.get("dealTrendInfos") or []
    if deals:
        nets = [(_num(d.get("foreignerPureBuyQuant")) or 0) + (_num(d.get("organPureBuyQuant")) or 0)
                for d in deals]
        out["flow_days"] = f"{sum(n > 0 for n in nets)}/{len(nets)}"
        out["flow_net"] = sum(nets)
    out["target_price"] = _num((js.get("consensusInfo") or {}).get("priceTargetMean"))
    return out
