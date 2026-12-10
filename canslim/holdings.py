"""💼 보유 종목 — 산 뒤 관리.

스캔할 때마다(매일 자동 스캔 포함) 보유 종목에 매도·주의 신호가 생겼는지 점검한다.
  🔴 매도 검토 : 손절가 이탈 · 전망치가 꺾이는 중(30일 하향)
  🟡 주의      : 촉매 부정 신호(연기·취소 등 — 키워드로 찾으므로 원문 확인) · 적정가치 도달 · 200일선/50일선 아래 ·
                 실적 발표 임박 · 위험 점검의 매수 보류 사유(희석·현금흐름 등)
  🟢 유지      : 위 신호 없음
매도 신호는 '팔아라'가 아니라 투자 이유가 아직 유효한지 다시 볼 때라는 표시다.

🔴 은 숫자로 확인되는 것만 둔다. 실데이터(2026-12-02)에서 촉매 부정 신호는 공시의 면책 문구가 걸린 오탐이 있었고,
200일선 아래는 시장이 약할 때 보유 종목 대부분에 해당해(6종목 중 5종목) 🟡 로 낮췄다.
"""
from __future__ import annotations

import datetime as dt
import json
import os

import numpy as np
import pandas as pd

import inflection as ei

FIELDS = ("ticker", "code", "name", "market", "buy_price", "buy_date", "qty", "stop", "memo")
DEFAULT_STOP = 0.10           # 손절가를 적지 않으면 매수가 −10% (실적 모멘텀의 손절폭 상한과 같은 값)
REV_DOWN = -0.03              # 올해·내년 EPS 전망이 30일 새 3% 넘게 하향
EARN_DAYS = 7
SELL, WATCH, HOLD, NODATA = "🔴 매도 검토", "🟡 주의", "🟢 유지", "· 스캔 후 점검"
ORDER = {SELL: 0, WATCH: 1, HOLD: 2, NODATA: 3}


def _m(x):
    return x is None or (isinstance(x, float) and np.isnan(x))


def _f(x):
    try:
        v = float(str(x).replace(",", "")) if isinstance(x, str) else float(x)
        return None if np.isnan(v) else v
    except (TypeError, ValueError):
        return None


def path():
    return os.path.join(ei.data_dir(), "holdings.json")


def load(file: str | None = None) -> list[dict]:
    """file 을 주면 그 파일에서 (주도주 스크리너는 보유 목록을 따로 둔다)."""
    try:
        with open(file or path(), encoding="utf-8") as f:
            items = json.load(f)
        return [h for h in items if isinstance(h, dict) and h.get("ticker")]
    except (OSError, ValueError):
        return []


def save(items: list[dict], file: str | None = None):
    with open(file or path(), "w", encoding="utf-8") as f:
        json.dump([{k: h.get(k) for k in FIELDS} for h in items], f, ensure_ascii=False, indent=1)


def clean(item: dict) -> dict:
    """입력값을 정리한다. 매수가가 없거나 0 이하이면 ValueError."""
    t = str(item.get("ticker") or "").strip().upper()
    bp = _f(item.get("buy_price"))
    if not t:
        raise ValueError("종목을 고르세요.")
    if bp is None or bp <= 0:
        raise ValueError("매수가를 숫자로 적어 주세요.")
    d = str(item.get("buy_date") or "").strip() or dt.date.today().isoformat()
    try:
        d = pd.Timestamp(d).date().isoformat()
    except Exception as e:  # noqa: BLE001
        raise ValueError("매수일은 2026-12-02 처럼 적어 주세요.") from e
    stop = _f(item.get("stop"))
    if stop is not None and stop >= bp:
        raise ValueError("손절가는 매수가보다 낮아야 합니다.")
    mk = item.get("market") or ("US" if not t[:6].isdigit() else "KOSPI")
    return {"ticker": t, "code": item.get("code") or (t[:6] if t[:6].isdigit() else t), "name": item.get("name") or t,
            "market": mk, "buy_price": bp, "buy_date": d, "qty": _f(item.get("qty")),
            "stop": stop if stop and stop > 0 else None, "memo": str(item.get("memo") or "").strip()}


def upsert(items: list[dict], item: dict) -> list[dict]:
    item = clean(item)
    return [h for h in items if h.get("ticker") != item["ticker"]] + [item]


def remove(items: list[dict], ticker: str) -> list[dict]:
    return [h for h in items if h.get("ticker") != ticker]


def stocks(items: list[dict]) -> list[dict]:
    """스캔 대상에 넣을 종목 dict 목록."""
    return [{"ticker": h["ticker"], "code": h.get("code") or h["ticker"], "name": h.get("name") or h["ticker"],
             "market": h.get("market") or "US"} for h in items]


def _ma(df, n):
    if df is None or "Close" not in df or len(df) < n:
        return None
    return float(df["Close"].astype(float).iloc[-n:].mean())


def check(h: dict, a: dict | None, b: dict | None, price_df=None, today: dt.date | None = None) -> dict:
    """보유 종목 하나를 점검한다. a = 모멘텀 행, b = 변곡점 행 (없으면 None)."""
    today = today or dt.date.today()
    bp = _f(h.get("buy_price"))
    src = a if a is not None else b
    price = _f(src.get("price")) if src is not None else None
    if price is None and price_df is not None and len(price_df):
        price = float(price_df["Close"].astype(float).iloc[-1])
    stop = _f(h.get("stop"))
    stop_txt = "" if stop else f"(기본 −{DEFAULT_STOP:.0%})"
    stop = stop or (bp * (1 - DEFAULT_STOP) if bp else None)
    try:
        days = (today - pd.Timestamp(h.get("buy_date")).date()).days
    except Exception:  # noqa: BLE001
        days = None
    row = {**{k: h.get(k) for k in FIELDS}, "price": price, "pnl": (price / bp - 1) if price and bp else None,
           "days": days, "stop_used": stop, "stop_note": stop_txt,
           "to_stop": (price / stop - 1) if price and stop else None}
    if src is None or price is None:
        return {**row, "status": NODATA, "alerts": "스캔 결과에 없음 — 스캔하면 점검합니다", "n_red": 0, "n_yellow": 0}
    red, yellow = [], []
    mk = h.get("market")
    fp = (lambda v: f"{v:,.0f}") if mk != "US" and price >= 1000 else (lambda v: f"{v:,.2f}")
    # 1 손절가 이탈
    if stop and price <= stop:
        red.append(f"손절가 {fp(stop)}{stop_txt} 이탈 (현재가 {fp(price)}, 매수가 대비 {price / bp - 1:+.1%})")
    # 2 전망치가 꺾이는 중
    down = ei.revision_down(b) if b is not None else None
    if down:
        red.append(f"전망치 하향 — {down}")
    else:
        for tag, lab in (("fy1", "올해"), ("fy2", "내년")):
            v = _f(a.get(f"{tag}_rev30")) if a is not None else None
            if v is not None and v <= REV_DOWN:
                red.append(f"{lab} EPS 전망 30일 {v:+.1%}")
                break
    # 3 촉매 부정 신호 — 키워드로 찾은 것이라 오탐이 있다 → 주의로만
    neg = b.get("cat_neg") if b is not None else None
    if isinstance(neg, str) and neg not in ("", "-"):
        yellow.append(f"촉매 부정 신호(원문 확인) — {neg[:70]}")
    # 4 추세
    ma200, ma50 = _ma(price_df, 200), _ma(price_df, 50)
    if ma200 and price < ma200:
        yellow.append(f"200일선({fp(ma200)}) 아래")
    elif ma50 and price < ma50:
        yellow.append(f"50일선({fp(ma50)}) 아래")
    # 5 적정가치 도달
    fair = _f(b.get("fair_value")) if b is not None else None
    if fair and price >= fair:
        yellow.append(f"적정가치 {fp(fair)} 도달 — 일부 매도 검토")
    # 6 실적 발표 임박
    n = _f(src.get("days_to_earn"))
    if n is not None and 0 <= n <= EARN_DAYS:
        est = "(추정)" if src.get("rk_earn_est") is True else ""
        yellow.append(f"실적 발표 D-{n:.0f}{est} — 보유한 채 발표를 맞을지 결정")
    # 7 위험 점검의 매수 보류 사유 (실적 발표는 위에서 다뤘으므로 제외)
    rb = src.get("risk_block")
    if isinstance(rb, str) and rb:
        rest = [x for x in rb.split("; ") if not x.startswith("실적 발표")]
        if rest:
            yellow.append("위험 점검: " + " · ".join(rest))
    status = SELL if red else WATCH if yellow else HOLD
    alerts = " / ".join([f"🔴 {x}" for x in red] + [f"🟡 {x}" for x in yellow]) or "이상 없음"
    return {**row, "status": status, "alerts": alerts, "n_red": len(red), "n_yellow": len(yellow),
            "fair_value": fair, "ei_verdict": b.get("verdict") if b is not None else None,
            "grade": a.get("grade") if a is not None else None,
            "fy1_rev30": _f(a.get("fy1_rev30")) if a is not None else None,
            "earn_date": src.get("rk_earn_date")}


def evaluate(items: list[dict], out: dict | None, today: dt.date | None = None) -> pd.DataFrame:
    """보유 종목 전체 점검표 (🔴 → 🟡 → 🟢 순)."""
    rows = []
    em_res = (out or {}).get("em")
    ei_res = (out or {}).get("ei")
    e = {r["ticker"]: r for r in em_res.to_dict("records")} if em_res is not None and not em_res.empty else {}
    i = {r["ticker"]: r for r in ei_res.to_dict("records")} if ei_res is not None and not ei_res.empty else {}
    prices = (out or {}).get("prices") or {}
    for h in items:
        t = h["ticker"]
        rows.append(check(h, e.get(t), i.get(t), prices.get(t), today))
    df = pd.DataFrame(rows)
    if df.empty:
        return df
    df["_o"] = df["status"].map(ORDER).fillna(9)
    return df.sort_values(["_o", "pnl"], ascending=[True, True], na_position="last").drop(columns="_o").reset_index(drop=True)


def summary(df: pd.DataFrame) -> str:
    if df is None or df.empty:
        return ""
    c = df["status"].value_counts()
    return f"💼 보유 {len(df)}종목 — 🔴 매도 검토 {int(c.get(SELL, 0))} · 🟡 주의 {int(c.get(WATCH, 0))} · 🟢 유지 {int(c.get(HOLD, 0))}"
