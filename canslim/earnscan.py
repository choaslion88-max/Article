"""실적 스크리너 통합 엔진 — 스캔 한 번으로 '실적 모멘텀'과 '실적 변곡점'을 함께 계산한다.

  실적 모멘텀 (earnmom)   : 애널리스트 전망치 상향(AAII 5% 상향) + 모멘텀 점수 + 매수 등급 S·A·B·C
  실적 변곡점 (inflection): 미래 이익 급증 + 구체적 촉매(공시·리포트) + 주가 덜 반영 + 매수 타이밍

두 전략은 같은 종목 목록·가격·Yahoo 전망치를 쓴다. 따로 돌리면 같은 데이터를 두 번 받으므로,
여기서는 한 번 받아 두 전략이 나눠 쓴다 (datacache.session — '저장 데이터 재사용'을 꺼도 스캔 안에서는 한 번만 받음).
'종합' 표는 두 전략의 판정을 나란히 놓고 둘 다 충족한 종목을 먼저 보여 준다.
종합 판단은 새 점수가 아니라 두 판정을 묶어 보여 주는 표시다 (검증된 기준이 아님 — 추적 탭에서 성과 확인).
"""
from __future__ import annotations

import datetime as dt
import os
import threading

import pandas as pd

import datacache
import earnmom as em
import health
import inflection as ei
import quality

BOTH_NOW = "⭐ 둘 다 충족 · 지금 매수 구간"
BOTH_RISK = "⭐ 둘 다 충족 · ⚠ 위험 신호 확인"       # 매수 구간이지만 매수 보류 사유(위험 점검)가 있음
BOTH_WAIT = "⭐ 둘 다 충족 · 매수 구간 대기"
BOTH = (BOTH_NOW, BOTH_RISK, BOTH_WAIT)
INF_NOW = "🚀🟢 변곡점 · 지금 매수 구간"
MOM_NOW = "📊🟢 모멘텀 등급 {g} · 지금 매수 구간"
INF_RISK = "🚀⚠ 변곡점 · 위험 신호 확인"
INF_WAIT = "🚀⏳ 변곡점 · 매수 구간 대기"
MOM_WAIT = "📊 모멘텀 후보 (등급 {g})"
IDEA = "💡 촉매 있음 · 전망 미반영"
COMBO_LIST = "⭐ 둘 다 충족(변곡점+모멘텀)"
MOM_OK_SCORE = em.GRADE_B          # 모멘텀 쪽 '충족' = AAII 충족 또는 점수 80↑ (등급 A·B 기준과 같은 값)


def _m(x):
    return x is None or (isinstance(x, float) and pd.isna(x))


def _get(row, key, default=None):
    v = row.get(key) if row is not None else None
    return default if _m(v) else v


def _stop_now(now, stop, price):
    return stop if now and stop is not None and price is not None and stop < price else None


def _timing(a, b):
    """매수 타이밍: 모멘텀 결과가 있으면 그 판정, 없으면(이벤트 탐색 등으로 변곡점에만 있는 종목) 변곡점 쪽 판정."""
    src = a if a is not None else b
    timing = _get(a, "verdict") if a is not None else _get(b, "t_verdict")
    now = timing == em.NOW_BUY
    return {
        "timing": timing or "-", "timing_reason": _get(a, "verdict_reason") or _get(b, "t_reason", "-"),
        "method": _get(a, "method") or _get(b, "t_method", "-"),
        "zone_lo": _get(a, "zone_lo") if a is not None else _get(b, "t_zone_lo"),
        "zone_hi": _get(a, "zone_hi") if a is not None else _get(b, "t_zone_hi"),
        # 차트 손절가는 '지금 매수 구간'일 때만 (대기 종목의 손절가는 앞으로 살 자리 기준이라 현재가보다 높을 수 있음)
        "stop": _stop_now(now, _get(a, "timing_stop") if a is not None else _get(b, "t_stop"), _get(src, "price")),
    }


def combine(em_res: pd.DataFrame, ei_res: pd.DataFrame):
    """두 결과를 종목별로 묶어 종합 표를 만든다. 반환 DataFrame (종합 판단 순서로 정렬)."""
    e = {r["ticker"]: r for r in em_res.to_dict("records")} if em_res is not None and not em_res.empty else {}
    i = {r["ticker"]: r for r in ei_res.to_dict("records")} if ei_res is not None and not ei_res.empty else {}
    rows = []
    for t in dict.fromkeys(list(i) + list(e)):
        a, b = e.get(t), i.get(t)
        grade = _get(a, "grade", "-")
        aaii = bool(_get(a, "aaii_pass", False))
        ms = _get(a, "score")
        mom_ok = a is not None and not _get(a, "fetch_failed", False) and (aaii or (ms is not None and ms >= MOM_OK_SCORE))
        iv = _get(b, "verdict")
        inf_buy = iv == ei.BUY
        tm = _timing(a, b)
        src = a if a is not None else b
        zone = tm["timing"] == em.NOW_BUY                    # 차트로는 매수 구간
        risk = quality.blocked(src)                          # 위험 점검의 매수 보류 사유
        now = zone and not risk
        if inf_buy and mom_ok:
            combo, order = (BOTH_NOW, 0) if now else (BOTH_RISK, 1) if zone else (BOTH_WAIT, 2)
        elif inf_buy and now:
            combo, order = INF_NOW, 3
        elif grade in ("S", "A", "B"):                       # 등급 S·A·B 는 위험 신호가 없을 때만 나온다
            combo, order = MOM_NOW.format(g=grade), 4
        elif inf_buy and zone:
            combo, order = INF_RISK, 5
        elif inf_buy:
            combo, order = INF_WAIT, 6
        elif grade in ("C", "대기"):
            combo, order = MOM_WAIT.format(g=grade), 7
        elif iv == ei.IDEA:
            combo, order = IDEA, 8
        else:
            continue
        rows.append({
            "ticker": t, "code": _get(src, "code", t), "name": _get(src, "name", t), "market": _get(src, "market"),
            "price": _get(src, "price"), "combo": combo, "_o": order,
            # 변곡점
            "ei_verdict": iv or "-", "ei_score": _get(b, "score"), "cat_summary": _get(b, "cat_summary", "-"),
            "upside": _get(b, "upside"), "fair_value": _get(b, "fair_value"), "ntm_growth": _get(b, "ntm_growth"),
            "turnaround": bool(_get(b, "turnaround", False)), "ei_reason": _get(b, "verdict_reason", "-"),
            # 모멘텀
            "grade": grade, "em_score": ms, "aaii": aaii, "fy1_rev30": _get(a, "fy1_rev30"),
            "fy2_rev30": _get(a, "fy2_rev30"), "grade_reason": _get(a, "grade_reason", "-"),
            "data_txt": _get(a, "data_txt", "-"), "rs": _get(a, "rs"),
            **tm,                                                    # 매수 타이밍 (같은 판정)
            "risk_txt": _get(src, "risk_txt", "-"), "risk_block": _get(src, "risk_block", ""),
            "earn_date": _get(src, "rk_earn_date"), "days_to_earn": _get(src, "days_to_earn"),
            "review_line": _get(b, "review_line"),
            "sector": _get(src, "sector"), "industry": _get(src, "industry"),
        })
    df = pd.DataFrame(rows)
    if df.empty:
        return df
    df["_s"] = df[["ei_score", "em_score"]].max(axis=1)
    return (df.sort_values(["_o", "_s"], ascending=[True, False]).drop(columns=["_s"]).reset_index(drop=True))


def record_combo_picks(combo: pd.DataFrame, when: dt.datetime | None = None):
    """'둘 다 충족' 종목을 추적 목록(실적 변곡점 쪽 picks.csv)에 따로 기록 — 두 전략을 겹쳤을 때 더 나은지 보려고."""
    when = when or dt.datetime.now()
    if combo is None or combo.empty:
        return 0
    sub = combo[combo["combo"].isin(BOTH)]
    if sub.empty:
        return 0
    rec = pd.DataFrame({
        "ticker": sub["ticker"], "name": sub["name"], "market": sub["market"], "price": sub["price"],
        "score": sub["ei_score"], "list": COMBO_LIST,
        "stop": sub["stop"].where(sub["stop"].notna(), sub["review_line"]),
        "target1": sub["fair_value"].where(sub["fair_value"] > sub["price"]), "date": when.strftime("%Y-%m-%d")})
    path = os.path.join(ei.data_dir(), "picks.csv")
    old = pd.read_csv(path) if os.path.exists(path) else pd.DataFrame()
    allp = pd.concat([old, rec], ignore_index=True).drop_duplicates(["date", "ticker", "list"], keep="last")
    allp.to_csv(path, index=False, encoding="utf-8-sig")
    return len(rec)


def _shared(em_res):
    """모멘텀 결과에서 변곡점 쪽 위험 점검에 넘길 값 (업종 강도)."""
    if em_res is None or em_res.empty or "group_rs" not in em_res:
        return {}
    return {r["ticker"]: {"group_rs": r.get("group_rs"), "group_n": r.get("group_n")}
            for r in em_res[["ticker", "group_rs", "group_n"]].to_dict("records") if not _m(r.get("group_rs"))}


def run(universe: list[dict], *, aaii=None, trend=None, top=30, bounce_mode=None, top_n=40, discover=False,
        sec_ua=None, ai=None, manual=None, markets=None, bench=None, log=print, progress=None, prices=None,
        fetch_em=None, fetch_ei=None, collect_fn=None, today=None, stage2_fn=None):
    """반환 (모멘텀 결과, 변곡점 결과, prices, 종합 표).
    모멘텀을 먼저 돌려 기본 종목의 가격·전망치를 받고, 변곡점은 그 데이터를 재사용하면서
    이벤트 탐색·내 촉매로 추가된 종목만 더 받는다."""
    with datacache.session():
        log("===== 1/2 실적 모멘텀 (AAII·점수·등급) =====")
        em_res, prices = em.run_scan(universe, aaii=aaii, trend=trend, log=log, progress=progress, prices=prices,
                                     fetch_fn=fetch_em, bench=bench, top_n=top, bounce_mode=bounce_mode,
                                     stage2_fn=stage2_fn, today=today)
        log("===== 2/2 실적 변곡점 (미래 이익·촉매) — 받아 둔 가격·전망치 재사용 =====")
        ei_res, prices = ei.run_scan(universe, log=log, progress=progress, prices=prices, fetch_fn=fetch_ei,
                                     top_n=top_n, manual=manual, discover=discover, sec_ua=sec_ua, ai=ai, today=today,
                                     collect_fn=collect_fn, markets=markets, bench=bench, bounce_mode=bounce_mode,
                                     price_period=em.PRICE_PERIOD, fill_prices=True, shared=_shared(em_res),
                                     stage2_fn=stage2_fn)
    return em_res, ei_res, prices, combine(em_res, ei_res)


# ======================================================================
# 설정 → 스캔 → 기록 (화면과 자동 스캔이 함께 쓴다)
# ======================================================================
def load_universe(cfg: dict, log=print):
    import universe
    uni = []
    if cfg.get("kr"):
        uni += universe.load_kr(int(cfg.get("kr_n") or 300), log=log)
    if cfg.get("us"):
        uni += universe.load_us(bool(cfg.get("ndx", True)), log=log)
        seen = {u["ticker"] for u in uni}
        uni += [u for u in universe.load_us_ext(bool(cfg.get("mid")), bool(cfg.get("small")), log=log)
                if u["ticker"] not in seen]
    for u in uni:
        u.setdefault("code", u["ticker"])
    return uni


def load_bench(log=print):
    import screener
    import universe
    b = screener.download_prices(list(universe.BENCHMARKS.values()), log=log)
    return {k: b.get(v) for k, v in universe.BENCHMARKS.items()}


def settings():
    """통합 설정: 종목 범위는 변곡점 설정(중형·소형주 포함)을 기준으로, 전략별 옵션은 각 설정 파일에서."""
    ce, ci = em.load_settings(), ei.load_settings()
    return ce, ci


def _opts(ce: dict, ci: dict):
    return {"aaii": {k: ce[k] for k in ("min_rev", "min_analysts", "down_scope") if k in ce},
            "trend": {k: ce[k] for k in ("trend_on", "above_200", "min_rs") if k in ce},
            "top": int(ce.get("top") or 30), "bounce_mode": ce.get("bounce_mode"), "sec_ua": ci.get("sec_ua"),
            "ai": {"on": bool(ci.get("ai_on")), "key": ci.get("ai_key"), "model": ci.get("ai_model"),
                   "max": ci.get("ai_max")}}


def scan_all(ce: dict, ci: dict, log=print, progress=None):
    """설정대로 통합 스캔 + 스냅샷·추적 기록·데이터 점검. 반환 dict."""
    uni = load_universe(ci, log)
    log(f"총 {len(uni)}종목 — 전망치 조회 후 상위 종목의 공시·리포트를 읽습니다.")
    bench = load_bench(log)
    o = _opts(ce, ci)
    top = o["top"]
    em_res, ei_res, prices, combo = run(
        uni, aaii=o["aaii"], trend=o["trend"], top=top, bounce_mode=o["bounce_mode"],
        top_n=int(ci.get("top_n") or 40), discover=bool(ci.get("discover")), sec_ua=o["sec_ua"], ai=o["ai"],
        markets={m for m, on in (("KR", ci.get("kr")), ("US", ci.get("us"))) if on}, bench=bench, log=log,
        progress=progress)
    ml = market_line(em_res)
    if ml:
        log("시장 국면 — " + ml)
    warns = health.check("earnings", uni, prices, em_res, bench)
    for w in warns:
        log("⚠ " + w)
    val = em.validate(em_res, prices, bench)
    s1, s2 = em.save_snapshot(em_res), ei.save_snapshot(ei_res)
    n = em.record_picks(em_res, top_n=top) + ei.record_picks(ei_res) + record_combo_picks(combo)
    log(f"스냅샷 저장: {s1} · {s2}")
    log(f"추적 목록에 {n}건 기록 (모멘텀 전략 ①~⑤ · 변곡점 🚀/💡 · ⭐ 둘 다 충족)")
    out = {"em": em_res, "ei": ei_res, "prices": prices, "bench": bench, "combo": combo, "val": val,
           "warnings": warns, "universe": uni, "top": top}
    check_holdings(out, ce, ci, log)
    return out


def check_holdings(out: dict, ce: dict, ci: dict, log=print, items=None, lookup_fn=None):
    """💼 보유 종목 점검. 스캔 범위 밖의 보유 종목은 그 종목만 따로 조회해 결과에 넣는다(추적 목록에는 기록하지 않음)."""
    import holdings
    items = holdings.load() if items is None else items
    if not items:
        out["holdings"] = pd.DataFrame()
        return out["holdings"]
    have = set()
    for k in ("em", "ei"):
        if out.get(k) is not None and not out[k].empty:
            have |= set(out[k]["ticker"])
    for st in holdings.stocks(items):
        if st["ticker"] in have:
            continue
        log(f"💼 보유 종목 {st['name']} ({st['ticker']}) — 스캔 범위 밖이라 따로 조회합니다")
        try:
            patch, msg = (lookup_fn or lookup)(st, out, ce, ci, log=log)
        except Exception as e:  # noqa: BLE001
            log(f"  조회 실패: {e}")
            continue
        if patch:
            out.update(patch)
        else:
            log("  " + msg)
    out["holdings"] = holdings.evaluate(items, out)
    df = out["holdings"]
    log(holdings.summary(df))
    for r in df[df["status"].isin([holdings.SELL, holdings.WATCH])].to_dict("records"):
        log(f"  {r['status']} {r['name']} ({r['ticker']}): {r['alerts']}")
    return df


def summary(out: dict):
    """자동 스캔 기록용 한 줄 요약."""
    combo, em_res, ei_res = out["combo"], out["em"], out["ei"]
    c = combo["combo"] if not combo.empty else pd.Series(dtype=str)
    g = em_res["grade"].value_counts() if not em_res.empty and "grade" in em_res else pd.Series(dtype=int)
    v = ei_res["verdict"] if not ei_res.empty else pd.Series(dtype=str)
    a = ei_res["action"] if "action" in ei_res else pd.Series(dtype=str)
    return {"둘 다 충족": int(c.isin(BOTH).sum()), "그중 지금 매수 구간": int((c == BOTH_NOW).sum()),
            "변곡점 후보": int((v == ei.BUY).sum()), "변곡점 🟢": int((a == ei.BUY_NOW_ACTION).sum()),
            "모멘텀 등급": " ".join(f"{k}{int(g.get(k, 0))}" for k in ("S", "A", "B", "C", "대기")),
            "AAII 충족": int(em_res["aaii_pass"].sum()) if not em_res.empty else 0,
            **_hold_summary(out.get("holdings"))}


def market_line(em_res) -> str:
    """시장별 국면 한 줄 — 'KOSPI 반등 시도 5일째(신규 매수 보류) · KOSDAQ 상승 전환 확인 · 미장 조정/혼조(주의)'."""
    if em_res is None or em_res.empty or "market_state" not in em_res:
        return ""
    parts = []
    for mk, lab in (("KOSPI", "KOSPI"), ("KOSDAQ", "KOSDAQ"), ("US", "미장")):
        sub = em_res[em_res["market"] == mk]
        st = next((x for x in sub["market_state"] if isinstance(x, str) and x), None) if len(sub) else None
        if not st:
            continue
        keys = next((k for k in sub["risk_keys"] if isinstance(k, str)), "") if "risk_keys" in sub else ""
        note = "(신규 매수 보류)" if "market_down" in keys else "(주의)" if "market_weak" in keys else ""
        parts.append(f"{lab} {st}{note}")
    return " · ".join(parts)


def _hold_summary(df):
    if df is None or df.empty:
        return {}
    import holdings
    c = df["status"].value_counts()
    red = df[df["status"] == holdings.SELL]
    return {"보유 종목": f"{len(df)}종목 (🔴 매도 검토 {int(c.get(holdings.SELL, 0))} · 🟡 주의 {int(c.get(holdings.WATCH, 0))})",
            **({"🔴 매도 검토": ", ".join(str(x) for x in red["name"].head(8))} if len(red) else {})}


# ======================================================================
# 종목 검색 — 스캔 결과에서 찾기 · 스캔에 없는 종목은 한 종목만 지금 조회
# ======================================================================
NO_COMBO = "해당 없음"
_listing: list = []
_listing_lock = threading.Lock()


def index(out: dict | None):
    """스캔 결과에 있는 모든 종목을 검색용 한 줄로. 반환 [{ticker, code, name, market, yname, combo, ...}]"""
    if not out:
        return []
    em_res, ei_res, combo = out.get("em"), out.get("ei"), out.get("combo")
    e = {r["ticker"]: r for r in em_res.to_dict("records")} if em_res is not None and not em_res.empty else {}
    i = {r["ticker"]: r for r in ei_res.to_dict("records")} if ei_res is not None and not ei_res.empty else {}
    c = {r["ticker"]: r for r in combo.to_dict("records")} if combo is not None and not combo.empty else {}
    looked = set(out.get("looked_up") or [])
    rows = []
    for t in dict.fromkeys(list(c) + list(e) + list(i)):
        a, b = e.get(t), i.get(t)
        src = a if a is not None else b
        rows.append({
            "ticker": t, "code": _get(src, "code", t), "name": _get(src, "name", t), "market": _get(src, "market", "-"),
            "yname": _get(a, "yname") or _get(b, "yname") or "", "price": _get(src, "price"),
            "combo": c[t]["combo"] if t in c else NO_COMBO,
            "ei_verdict": _get(b, "verdict", "-"), "ei_score": _get(b, "score"),
            "grade": _get(a, "grade", "-"), "em_score": _get(a, "score"), "timing": _timing(a, b)["timing"],
            "in_combo": t in c, "in_em": a is not None, "in_ei": b is not None,
            "investigated": bool(_get(b, "investigated", False)), "looked_up": t in looked, "scanned": True})
    return rows


def listing(log=print):
    """검색용 전체 종목 목록 — 국장 전 종목(보통주) + 미장 S&P500·나스닥100·S&P400·S&P600. 한 번 읽으면 기억한다."""
    with _listing_lock:                               # 검색 창이 연달아 불러도 목록은 한 번만 읽는다
        if not _listing:
            _listing.extend(_load_listing(log))
    return _listing


def _load_listing(log):
    import universe
    quiet = lambda m: None  # noqa: E731
    out, seen = [], set()
    for load in (lambda: universe.load_kr(5000, log=quiet), lambda: universe.load_us(True, log=quiet),
                 lambda: universe.load_us_ext(True, True, log=quiet)):
        try:
            items = load()
        except Exception as ex:  # noqa: BLE001
            log(f"종목 목록 일부를 읽지 못했습니다: {ex.__class__.__name__}")
            items = []
        for u in items:
            if u["ticker"] not in seen:
                seen.add(u["ticker"])
                out.append({**u, "code": u.get("code") or u["ticker"]})
    return out


def outside(q: str, scanned: set, log=print, stocks=None, limit: int = 40):
    """스캔 결과에 없는 종목 중 검색어에 맞는 것. 목록에 없는 미장 티커(예: TSM)는 티커 그대로 후보에 넣는다."""
    import stocksearch
    stocks = listing(log) if stocks is None else stocks
    hits = [dict(s, scanned=False) for s in stocksearch.find(q, stocks, limit=limit + len(scanned))
            if s["ticker"] not in scanned][:limit]
    t = stocksearch.us_ticker(q)
    known = scanned | {s["ticker"] for s in stocks}
    if t and t not in known:                          # 이름으로 찾은 종목들 뒤에 둔다 (lg → LG전자 … 다음에 'LG 티커')
        hits.append({"ticker": t, "code": t, "name": t, "market": "US", "scanned": False, "raw": True})
    return hits


def _fp(v, market):
    return "-" if _m(v) else (f"{v:,.0f}" if market != "US" and v >= 1000 else f"{v:,.2f}")


def _pc(v, digits=0):
    return "-" if _m(v) else f"{v * 100:+.{digits}f}%"


def _n(v):
    return "-" if _m(v) else f"{v:.0f}"


def _rows(ticker: str, out: dict):
    """그 종목의 (모멘텀 행, 변곡점 행, 종합 행) — 없으면 None."""
    def one(df):
        if df is None or df.empty:
            return None
        return next(iter(df[df["ticker"] == ticker].to_dict("records")), None)
    return one(out.get("em")), one(out.get("ei")), one(out.get("combo"))


def brief(ticker: str, out: dict):
    """차트 제목·가격선에 쓸 한 줄 (⭐ 종합 표에 없는 종목도). 스캔 결과에 없으면 None."""
    a, b, c = _rows(ticker, out)
    if c is not None:
        return c
    if a is None and b is None:
        return None
    src = a if a is not None else b
    return {"ticker": ticker, "code": _get(src, "code", ticker), "name": _get(src, "name", ticker),
            "market": _get(src, "market"), "price": _get(src, "price"), "combo": NO_COMBO, **_timing(a, b),
            "fair_value": _get(b, "fair_value"), "review_line": _get(b, "review_line")}


def card(ticker: str, out: dict):
    """검색한 종목의 두 전략 판정을 한 화면 분량의 글로. 반환 [(문장, 태그)] — 태그 'h' = 제목, 'warn' = 주의."""
    a, b, c = _rows(ticker, out)
    if a is None and b is None:
        return [("스캔 결과에 없는 종목입니다.", "warn")]
    src = a if a is not None else b
    mk = _get(src, "market", "-")
    L = []
    ind = " / ".join(x for x in (_get(src, "sector"), _get(src, "industry")) if isinstance(x, str) and x)
    L.append((f"[{mk}] {_get(src, 'name', ticker)} ({_get(src, 'code', ticker)})   현재가 {_fp(_get(src, 'price'), mk)}"
              + (f"   {ind}" if ind else ""), "h"))
    if ticker in (out.get("looked_up") or []):
        L.append(("검색으로 따로 조회한 종목입니다 — RS·업종 PER·적정가치는 이번에 스캔한 종목들과 비교한 값입니다.", "warn"))
    L.append(("", None))
    L.append((f"⭐ 종합 판단: {c['combo']}" if c else
              f"⭐ 종합 판단: {NO_COMBO} — 변곡점 후보도, 모멘텀 후보(AAII 충족 · {em.GRADE_C_MIN}점↑ · 점수 상위)도 아니어서 ⭐ 종합 표에는 없습니다.",
              "h"))
    L.append(("", None))
    # 변곡점
    if b is None:
        L.append(("🚀 실적 변곡점: 결과 없음 (이 종목은 변곡점 스캔 대상이 아니었습니다)", "h"))
    else:
        L.append((f"🚀 실적 변곡점: {_get(b, 'verdict', '-')} · 총점 {_n(_get(b, 'score'))}점"
                  + ("" if _get(b, "investigated", False) else "   (촉매 조사 안 함 — 정량 점수 상위가 아니어서)"), "h"))
        if _get(b, "error"):
            L.append((f"   ⚠ 조회 오류: {_get(b, 'error')}", "warn"))
        L.append((f"   판정 사유: {_get(b, 'verdict_reason', '-')}", None))
        g = "흑자 전환" if _get(b, "turnaround", False) else _pc(_get(b, "ntm_growth"))
        L.append((f"   향후 4분기 EPS 증가율 {g} · 적정가치 {_fp(_get(b, 'fair_value'), mk)} (상승 여력 {_pc(_get(b, 'upside'))})"
                  f" · 정량 점수 {_n(_get(b, 'quant'))}", None))
        L.append((f"   핵심 촉매: {_get(b, 'cat_summary', '-')}", None))
    L.append(("", None))
    # 모멘텀
    if a is None:
        L.append(("📊 실적 모멘텀: 결과 없음 (이벤트 탐색·내 촉매로 변곡점 쪽에만 들어온 종목)", "h"))
    else:
        g = _get(a, "grade", "-")
        L.append((f"📊 실적 모멘텀: 등급 {g}" + (f" ({_get(a, 'grade_reason')})" if _get(a, "grade_reason") else
                                              " (후보 아님)" if g == "-" else "") + f" · 점수 {_n(_get(a, 'score'))}점", "h"))
        if _get(a, "error"):
            L.append((f"   ⚠ 조회 오류: {_get(a, 'error')} — 잠시 뒤 다시 스캔하면 대부분 해결됩니다.", "warn"))
        L.append((f"   점수 내역: {_get(a, 'score_detail', '-')}", None))
        L.append(("   AAII 5% 상향: " + ("✔ 충족" if _get(a, "aaii_pass", False) else
                                       f"✘ 미충족 — {_get(a, 'aaii_fail') or '-'}"), None))
        L.append((f"   올해 전망 30일 {_pc(_get(a, 'fy1_rev30'), 1)} · 내년 전망 30일 {_pc(_get(a, 'fy2_rev30'), 1)}"
                  f" · 애널리스트 {_n(_get(a, 'analysts'))}명 · RS {_n(_get(a, 'rs'))}"
                  + (f" ({_get(a, 'rs_note')})" if _get(a, "rs_note") else ""), None))
        L.append((f"   전망치 데이터 검증: {_get(a, 'data_txt', '-')}", None))
    L.append(("", None))
    # 위험 점검
    L.append(("⚠ 위험 점검 (사면 안 되는 이유)", "h"))
    for key, mark, tag in (("risk_block", "⛔ 매수 보류", "warn"), ("risk_warn", "△ 주의", None), ("risk_good", "✚ 긍정", None)):
        v = _get(src, key)
        if isinstance(v, str) and v:
            for part in v.split("; "):
                L.append((f"   {mark}: {part}", tag))
    if not any(isinstance(_get(src, k), str) and _get(src, k) for k in ("risk_block", "risk_warn", "risk_good")):
        L.append(("   ✔ 특이사항 없음" if _get(src, "risk_txt") else "   (점검 자료 없음)", None))
    ed = _get(src, "rk_earn_date")
    extra = [f"다음 실적 발표 {ed}{'(추정)' if _get(src, 'rk_earn_est') is True else ''}" if ed else "",
             f"확인 못 한 항목: {_get(src, 'risk_miss')}" if _get(src, "risk_miss") else ""]
    if any(extra):
        L.append(("   " + " · ".join(x for x in extra if x), None))
    L.append(("", None))
    # 타이밍
    tm = _timing(a, b)
    L.append((f"⏱ 매수 타이밍: {tm['timing']}", "h"))
    L.append((f"   사유: {tm['timing_reason'] or '-'}", None))
    if not _m(tm["zone_lo"]) and not _m(tm["zone_hi"]):
        L.append((f"   매수 방식 {tm['method']} · 매수 구간 {_fp(tm['zone_lo'], mk)} ~ {_fp(tm['zone_hi'], mk)}"
                  + (f" · 손절가(차트) {_fp(tm['stop'], mk)}" if not _m(tm["stop"]) else ""), None))
    L.append(("", None))
    L.append(("※ 후보·등급은 '사라'가 아니라 조사할 종목이라는 표시입니다. 자세한 근거는 아래 버튼으로 각 표에서 확인하세요.", None))
    return L


def lookup(stock: dict, out: dict, ce: dict, ci: dict, log=print, progress=None, *, fetch_em=None, fetch_ei=None,
           collect_fn=None, today=None, prices=None, manual=None, stage2_fn=None):
    """스캔 결과에 없는 종목 하나를 지금 조회한다 (전체를 다시 스캔하지 않음).
    RS 백분위·업종 PER·적정가치처럼 다른 종목과 비교해 정하는 값은 이미 스캔한 종목들과 견주어 계산한다.
    반환 (바꿀 결과 dict 또는 None, 안내 문구). out 은 건드리지 않는다 — 화면 쪽에서 out.update(patch) 한다."""
    stock = {**stock}
    t = stock["ticker"]
    stock.setdefault("code", t[:6] if t[:6].isdigit() else t)
    stock.setdefault("name", t)
    o = _opts(ce, ci)
    if manual is None:
        import catalyst as cat
        manual = cat.load_manual()
    manual = [m for m in manual if str(m.get("ticker", "")).upper() == t.upper()]
    em_prev, ei_prev, bench = out["em"], out["ei"], out.get("bench") or {}
    with datacache.session():
        em_new, pr = em.run_scan([stock], aaii=o["aaii"], trend=o["trend"], log=log, progress=progress, prices=prices,
                                 fetch_fn=fetch_em, bench=bench, top_n=o["top"], bounce_mode=o["bounce_mode"],
                                 peers=em_prev, stage2_fn=stage2_fn, today=today)
        df = pr.get(t)
        if df is None or not len(df):
            return None, (f"'{t}' 의 가격 데이터를 찾지 못했습니다. 티커(코드)가 맞는지 확인하세요 "
                          "(미장은 Yahoo 티커 — 예: TSM, BRK-B).")
        ei_new, pr = ei.run_scan([stock], log=log, progress=progress, prices=pr, fetch_fn=fetch_ei, top_n=1,
                                 manual=manual, discover=False, sec_ua=o["sec_ua"], ai=o["ai"], today=today,
                                 collect_fn=collect_fn, markets=None, bench=bench, bounce_mode=o["bounce_mode"],
                                 price_period=em.PRICE_PERIOD, fill_prices=True, peers=ei_prev,
                                 shared=_shared(em_new), stage2_fn=stage2_fn)

    def merge(prev, new):
        if prev is None or prev.empty:
            return new
        return pd.concat([prev[prev["ticker"] != t], new], ignore_index=True)
    # 등급(점수 순위)을 전체 종목 기준으로 다시 매긴다 — '조건 다시 적용'과 같은 계산
    em_all = em.apply_rules(merge(em_prev, em_new).to_dict("records"), o["aaii"], o["trend"], o["top"])
    ei_all = ei.sort_result(merge(ei_prev, ei_new))
    name = next(iter(em_all[em_all["ticker"] == t]["name"]), t)
    patch = {"em": em_all, "ei": ei_all, "prices": {**out["prices"], **{k: v for k, v in pr.items() if v is not None}},
             "combo": combine(em_all, ei_all), "looked_up": list(dict.fromkeys(list(out.get("looked_up") or []) + [t]))}
    return patch, f"{name} ({t}) 조회 완료 — 결과 표에 넣었습니다 (다음 전체 스캔 때는 다시 빠집니다)."

