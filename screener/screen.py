"""조건을 불리언 열로 만들고, 스크린 A/B 통과 종목을 뽑는다."""
from datetime import date, timedelta

import numpy as np
import pandas as pd

from . import dart, data, paths
from .config import Config
from .indicators import add_indicators, market_uptrend

BASE = ["mktcap", "adv20", "atr", "market", "listed"]              # 공통 필터
OVERHEAT = ["ret20_cap", "disparity_cap", "vol_cap"]               # 과열 배제
B_CORE = ["b_drop", "b_oversold"]
A_NAMES = BASE + ["ret20_cap", "disparity_cap", "a_window", "a_fund", "a_post_ret", "a_vol", "a_ma20", "a_rs"]
A_EVENT_COLS = ["a_window", "a_fund", "a_post_ret", "a_vol"]


def conditions(df: pd.DataFrame, shares: float, idx_close: pd.Series, cfg: Config) -> pd.DataFrame:
    """지표가 붙은 일봉에 조건별 True/False 열을 만든다. 모두 당일 종가 기준으로 확정되는 값이다."""
    def on_dates(s, fill):
        return s.reindex(df.index).ffill().fillna(fill)

    c = pd.DataFrame(index=df.index)
    c["mktcap"] = df["close"] * shares >= cfg.min_mktcap   # 현재 주식 수 x 당시 종가로 근사
    c["adv20"] = df["adv20"] >= cfg.min_adv20
    c["atr"] = df["atr_pct"].between(cfg.atr_min, cfg.atr_max)
    c["market"] = on_dates(market_uptrend(idx_close).astype("boolean"), False).astype(bool) \
        if cfg.use_market_filter else True
    c["listed"] = df["age"] >= cfg.min_listing_days
    c["ret20_cap"] = df["ret20"] <= cfg.max_ret20
    c["disparity_cap"] = df["disparity20"] <= cfg.max_disparity20
    c["vol_cap"] = df["vol_ratio"] <= cfg.max_vol_ratio
    c["b_drop"] = (df["ret5"] <= cfg.b_ret5) | (df["ret20"] <= cfg.b_ret20)
    c["b_oversold"] = (df["rsi14"] <= cfg.b_rsi) | (df["disparity20"] <= cfg.b_disparity20)
    c["b_ma120"] = df["close"] > df["ma120"]
    c["a_ma20"] = df["close"] > df["ma20"]
    c["a_rs"] = df["ret20"] > on_dates(idx_close.pct_change(20), np.nan)  # 최근 20일 시장 대비 강세
    return c


def fund_ok(ev: dict, cfg: Config):
    """실적 조건: 흑자, 영업이익 전년 동기 대비 증가(흑자 전환 포함), 매출 증가. 수치가 없으면 None."""
    op, op_prev, sales, sales_prev = (ev.get(k) for k in ("op", "op_prev", "sales", "sales_prev"))
    if op is None or op_prev is None:
        return None
    if op <= 0:
        return False
    if op_prev > 0 and op / op_prev - 1 < cfg.a_min_op_yoy:
        return False
    if not sales or not sales_prev or sales_prev <= 0:
        return False
    return sales / sales_prev - 1 > cfg.a_min_sales_yoy


def add_earnings_conditions(d: pd.DataFrame, c: pd.DataFrame, events: list[dict], cfg: Config) -> None:
    """실적 공개일 기준 조건. 공시 시각을 알 수 없어 공개일 다음 거래일 종가부터 신호로 쓴다."""
    n = len(d)
    close, vol = d["close"].to_numpy(), d["volume"].to_numpy()
    flags = {k: np.zeros(n, dtype=bool) for k in A_EVENT_COLS}
    info = {k: np.full(n, np.nan) for k in ("a_days", "a_post", "a_volx", "a_op_yoy", "a_sales_yoy")}
    edate = np.full(n, np.datetime64("NaT"), dtype="datetime64[ns]")
    for ev in events:
        i0 = int(d.index.searchsorted(ev["date"]))  # 공개일(휴장일이면 다음 거래일)
        if i0 < 20 or i0 + 1 >= n:
            continue
        base_vol = vol[i0 - 20:i0].mean()
        volx = max(vol[i0], vol[i0 + 1]) / base_vol if base_vol > 0 else np.nan
        ok = fund_ok(ev, cfg)
        op, opp, sa, sap = (ev.get(k) for k in ("op", "op_prev", "sales", "sales_prev"))
        for t in range(i0 + 1, min(i0 + cfg.a_max_days, n - 1) + 1):
            post = close[t] / close[i0 - 1] - 1
            flags["a_window"][t] = True
            flags["a_fund"][t] = bool(ok)
            flags["a_post_ret"][t] = 0 <= post <= cfg.a_max_post_ret
            flags["a_vol"][t] = volx >= cfg.a_min_vol_mult
            info["a_days"][t], info["a_post"][t], info["a_volx"][t] = t - i0, post, volx
            info["a_op_yoy"][t] = op / opp - 1 if op is not None and opp and opp > 0 else np.nan
            info["a_sales_yoy"][t] = sa / sap - 1 if sa is not None and sap and sap > 0 else np.nan
            edate[t] = np.datetime64(ev["date"])
    for k, v in flags.items():
        c[k] = v
    for k, v in info.items():
        d[k] = v
    d["a_date"] = edate


def b_condition_names(cfg: Config) -> list[str]:
    return BASE + B_CORE + (["b_ma120"] if cfg.b_require_ma120 else [])


def fill_recent_from_naver(events: dict[str, list[dict]], days: int = 20) -> None:
    """정기보고서 전이라 DART 재무가 없는 최근 잠정실적은 네이버 분기 재무로 채운다(스캔 전용)."""
    cut = pd.Timestamp(date.today() - timedelta(days=days))
    for code, evs in events.items():
        if not evs or evs[-1].get("op") is not None or evs[-1]["date"] < cut:
            continue
        f = data.fundamentals(code)
        if f and f.get("quarter") == evs[-1]["quarter"] and f.get("op_latest") is not None:
            sy = f.get("sales_yoy")
            evs[-1].update(op=f["op_latest"], op_prev=f.get("op_prev"),
                           sales=None if sy is None else 1 + sy, sales_prev=None if sy is None else 1.0)


def load_market(cfg: Config, years: int, earnings: bool = False, naver_fill: bool = False):
    """유니버스, 종목별 (지표, 조건), 실적 이벤트를 준비한다."""
    paths.say("종목 목록과 지수 시세를 받는 중")
    uni = data.universe(cfg.min_mktcap)
    idx = {m: data.ohlcv(s, years) for m, s in data.INDEX.items()}
    missing = [m for m, d in idx.items() if d is None]
    if missing:
        raise RuntimeError(f"지수 시세를 받지 못했습니다: {missing}")
    uni["symbol"] = uni["code"] + uni["market"].map(data.SUFFIX)
    paths.say(f"일봉 시세를 받는 중 ({len(uni)}종목)")
    px = data.ohlcv_many(uni["symbol"].tolist(), years)
    events = {}
    if earnings:
        paths.say("DART 실적 공시일과 분기 재무를 받는 중")
        start = date.today() - timedelta(days=365 * years + 120)
        events = dart.earnings_events(uni["code"].tolist(), start)
        if naver_fill:
            fill_recent_from_naver(events)
    paths.say("지표와 조건을 계산하는 중")
    frames = {}
    for r in uni.itertuples():
        d = px.get(r.symbol)
        if d is None or len(d) < 130 or d["close"].iloc[-1] <= 0:
            continue
        d = add_indicators(d)
        shares = r.mktcap / r.close if r.close > 0 else 0
        c = conditions(d, shares, idx[r.market]["close"], cfg)
        if earnings:
            add_earnings_conditions(d, c, events.get(r.code, []), cfg)
        frames[r.code] = (d, c)
    trend = {m: bool(market_uptrend(d["close"]).iloc[-1]) for m, d in idx.items()}
    return uni.set_index("code"), frames, events, trend


def scan(cfg: Config, years: int = 2) -> dict[str, pd.DataFrame]:
    """오늘(최근 거래일) 기준 스크린 A/B 통과 종목. DART 키가 없으면 A는 건너뛴다."""
    use_a = dart.api_key() is not None
    uni, frames, _, trend = load_market(cfg, years, earnings=use_a, naver_fill=use_a)
    asof = max(d.index[-1] for d, _ in frames.values())
    rows = []
    for code, (d, c) in frames.items():
        if d.index[-1] != asof:
            continue  # 최근 거래일 시세가 없는 종목(정지 등)
        last, cl = d.iloc[-1], c.iloc[-1]
        row = {
            "code": code, "name": uni.at[code, "name"], "market": uni.at[code, "market"],
            "close": last["close"], "mktcap_억": round(uni.at[code, "mktcap"] / 1e8),
            "adv20_억": round(last["adv20"] / 1e8, 1), "atr_pct": round(last["atr_pct"] * 100, 2),
            "ret5": round(last["ret5"] * 100, 1), "ret20": round(last["ret20"] * 100, 1),
            "disparity20": round(last["disparity20"], 1), "rsi14": round(last["rsi14"], 1),
            "vol_ratio": round(last["vol_ratio"], 2), "above_ma120": bool(cl["b_ma120"]),
            "b_ok": bool(cl[b_condition_names(cfg)].all()), "a_ok": bool(use_a and cl[A_NAMES].all()),
        }
        if use_a and cl["a_window"]:
            row.update({"실적공개일": last["a_date"].date(), "경과일": int(last["a_days"]),
                        "공개후등락": round(last["a_post"] * 100, 1), "거래량배수": round(last["a_volx"], 2),
                        "영업이익YoY": round(last["a_op_yoy"] * 100, 1), "매출YoY": round(last["a_sales_yoy"] * 100, 1)})
        rows.append(row)
    t = pd.DataFrame(rows).set_index("code")

    tech = ["name", "market", "close", "mktcap_억", "adv20_억", "atr_pct", "ret5", "ret20", "disparity20", "rsi14"]
    a_cols = ["실적공개일", "경과일", "공개후등락", "거래량배수", "영업이익YoY", "매출YoY"]
    a = t[t["a_ok"]].reindex(columns=tech + a_cols).sort_values("영업이익YoY", ascending=False)

    # 스크린 B: 기술 조건 + 최근 4분기 합산 영업이익 흑자 + 부채비율
    b = t[t["b_ok"]]
    fin = data.fundamentals_many(b.index.tolist()) if len(b) else pd.DataFrame(columns=["op_ttm", "debt_ratio"])
    b = b.join(fin[["op_ttm", "debt_ratio"]].apply(pd.to_numeric, errors="coerce"))
    b = b[(b["op_ttm"] > 0) & (b["debt_ratio"] <= cfg.b_max_debt_ratio)]
    b = b.reindex(columns=tech + ["vol_ratio", "above_ma120", "op_ttm", "debt_ratio"]).sort_values("ret20")

    info = pd.DataFrame([{"asof": asof.date(), "universe": len(t),
                          **{f"{m}_uptrend": v for m, v in trend.items()},
                          "실적공개_5일내": int(t["실적공개일"].notna().sum()) if "실적공개일" in t else None}])
    return {"A": a, "B": b, "info": info, "use_a": use_a}
