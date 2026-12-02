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

import pandas as pd

import datacache
import earnmom as em
import health
import inflection as ei

BOTH_NOW = "⭐ 둘 다 충족 · 지금 매수 구간"
BOTH_WAIT = "⭐ 둘 다 충족 · 매수 구간 대기"
INF_NOW = "🚀🟢 변곡점 · 지금 매수 구간"
MOM_NOW = "📊🟢 모멘텀 등급 {g} · 지금 매수 구간"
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
        timing = _get(a, "verdict") if a is not None else _get(b, "t_verdict")
        now = timing == em.NOW_BUY
        if inf_buy and mom_ok:
            combo, order = (BOTH_NOW, 0) if now else (BOTH_WAIT, 1)
        elif inf_buy and now:
            combo, order = INF_NOW, 2
        elif grade in ("S", "A", "B"):
            combo, order = MOM_NOW.format(g=grade), 3
        elif inf_buy:
            combo, order = INF_WAIT, 4
        elif grade in ("C", "대기"):
            combo, order = MOM_WAIT.format(g=grade), 5
        elif iv == ei.IDEA:
            combo, order = IDEA, 6
        else:
            continue
        src = a if a is not None else b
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
            # 매수 타이밍 (같은 판정)
            "timing": timing or "-", "timing_reason": _get(a, "verdict_reason") or _get(b, "t_reason", "-"),
            "method": _get(a, "method") or _get(b, "t_method", "-"),
            "zone_lo": _get(a, "zone_lo") if a is not None else _get(b, "t_zone_lo"),
            "zone_hi": _get(a, "zone_hi") if a is not None else _get(b, "t_zone_hi"),
            # 차트 손절가는 '지금 매수 구간'일 때만 (대기 종목의 손절가는 앞으로 살 자리 기준이라 현재가보다 높을 수 있음)
            "stop": _stop_now(now, _get(a, "timing_stop") if a is not None else _get(b, "t_stop"), _get(src, "price")),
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
    sub = combo[combo["combo"].isin([BOTH_NOW, BOTH_WAIT])]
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


def run(universe: list[dict], *, aaii=None, trend=None, top=30, bounce_mode=None, top_n=40, discover=False,
        sec_ua=None, ai=None, manual=None, markets=None, bench=None, log=print, progress=None, prices=None,
        fetch_em=None, fetch_ei=None, collect_fn=None, today=None):
    """반환 (모멘텀 결과, 변곡점 결과, prices, 종합 표).
    모멘텀을 먼저 돌려 기본 종목의 가격·전망치를 받고, 변곡점은 그 데이터를 재사용하면서
    이벤트 탐색·내 촉매로 추가된 종목만 더 받는다."""
    with datacache.session():
        log("===== 1/2 실적 모멘텀 (AAII·점수·등급) =====")
        em_res, prices = em.run_scan(universe, aaii=aaii, trend=trend, log=log, progress=progress, prices=prices,
                                     fetch_fn=fetch_em, bench=bench, top_n=top, bounce_mode=bounce_mode)
        log("===== 2/2 실적 변곡점 (미래 이익·촉매) — 받아 둔 가격·전망치 재사용 =====")
        ei_res, prices = ei.run_scan(universe, log=log, progress=progress, prices=prices, fetch_fn=fetch_ei,
                                     top_n=top_n, manual=manual, discover=discover, sec_ua=sec_ua, ai=ai, today=today,
                                     collect_fn=collect_fn, markets=markets, bench=bench, bounce_mode=bounce_mode,
                                     price_period=em.PRICE_PERIOD, fill_prices=True)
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


def scan_all(ce: dict, ci: dict, log=print, progress=None):
    """설정대로 통합 스캔 + 스냅샷·추적 기록·데이터 점검. 반환 dict."""
    uni = load_universe(ci, log)
    log(f"총 {len(uni)}종목 — 전망치 조회 후 상위 종목의 공시·리포트를 읽습니다.")
    bench = load_bench(log)
    top = int(ce.get("top") or 30)
    em_res, ei_res, prices, combo = run(
        uni, aaii={k: ce[k] for k in ("min_rev", "min_analysts", "down_scope") if k in ce},
        trend={k: ce[k] for k in ("trend_on", "above_200", "min_rs") if k in ce}, top=top,
        bounce_mode=ce.get("bounce_mode"), top_n=int(ci.get("top_n") or 40), discover=bool(ci.get("discover")),
        sec_ua=ci.get("sec_ua"),
        ai={"on": bool(ci.get("ai_on")), "key": ci.get("ai_key"), "model": ci.get("ai_model"), "max": ci.get("ai_max")},
        markets={m for m, on in (("KR", ci.get("kr")), ("US", ci.get("us"))) if on}, bench=bench, log=log,
        progress=progress)
    warns = health.check("earnings", uni, prices, em_res, bench)
    for w in warns:
        log("⚠ " + w)
    val = em.validate(em_res, prices, bench)
    s1, s2 = em.save_snapshot(em_res), ei.save_snapshot(ei_res)
    n = em.record_picks(em_res, top_n=top) + ei.record_picks(ei_res) + record_combo_picks(combo)
    log(f"스냅샷 저장: {s1} · {s2}")
    log(f"추적 목록에 {n}건 기록 (모멘텀 전략 ①~⑤ · 변곡점 🚀/💡 · ⭐ 둘 다 충족)")
    return {"em": em_res, "ei": ei_res, "prices": prices, "bench": bench, "combo": combo, "val": val,
            "warnings": warns, "universe": uni, "top": top}


def summary(out: dict):
    """자동 스캔 기록용 한 줄 요약."""
    combo, em_res, ei_res = out["combo"], out["em"], out["ei"]
    c = combo["combo"] if not combo.empty else pd.Series(dtype=str)
    g = em_res["grade"].value_counts() if not em_res.empty and "grade" in em_res else pd.Series(dtype=int)
    v = ei_res["verdict"] if not ei_res.empty else pd.Series(dtype=str)
    a = ei_res["action"] if "action" in ei_res else pd.Series(dtype=str)
    return {"둘 다 충족": int(c.isin([BOTH_NOW, BOTH_WAIT]).sum()), "그중 지금 매수 구간": int((c == BOTH_NOW).sum()),
            "변곡점 후보": int((v == ei.BUY).sum()), "변곡점 🟢": int((a == ei.BUY_NOW_ACTION).sum()),
            "모멘텀 등급": " ".join(f"{k}{int(g.get(k, 0))}" for k in ("S", "A", "B", "C", "대기")),
            "AAII 충족": int(em_res["aaii_pass"].sum()) if not em_res.empty else 0}
