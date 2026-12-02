"""조건을 불리언 열로 만들고, 스크린 A/B 통과 종목을 뽑는다."""
import pandas as pd

from . import data
from .config import Config
from .indicators import add_indicators, market_uptrend

# 공통 필터 조건 이름
BASE = ["mktcap", "adv20", "atr", "market", "listed"]
OVERHEAT = ["ret20_cap", "disparity_cap", "vol_cap"]
B_CORE = ["b_drop", "b_oversold"]


def conditions(df: pd.DataFrame, shares: float, uptrend: pd.Series, cfg: Config) -> pd.DataFrame:
    """지표가 붙은 일봉에 조건별 True/False 열을 만든다. 모두 당일 종가 기준으로 확정되는 값이다."""
    c = pd.DataFrame(index=df.index)
    c["mktcap"] = df["close"] * shares >= cfg.min_mktcap   # 현재 주식 수 x 당시 종가로 근사
    c["adv20"] = df["adv20"] >= cfg.min_adv20
    c["atr"] = df["atr_pct"].between(cfg.atr_min, cfg.atr_max)
    c["market"] = uptrend.astype("boolean").reindex(df.index).ffill().fillna(False).astype(bool)
    if not cfg.use_market_filter:
        c["market"] = True
    c["listed"] = df["age"] >= cfg.min_listing_days
    c["ret20_cap"] = df["ret20"] <= cfg.max_ret20
    c["disparity_cap"] = df["disparity20"] <= cfg.max_disparity20
    c["vol_cap"] = df["vol_ratio"] <= cfg.max_vol_ratio
    c["b_drop"] = (df["ret5"] <= cfg.b_ret5) | (df["ret20"] <= cfg.b_ret20)
    c["b_oversold"] = (df["rsi14"] <= cfg.b_rsi) | (df["disparity20"] <= cfg.b_disparity20)
    c["b_ma120"] = df["close"] > df["ma120"]
    return c


def b_condition_names(cfg: Config) -> list[str]:
    return BASE + B_CORE + (["b_ma120"] if cfg.b_require_ma120 else [])


def load_market(cfg: Config, years: int):
    """유니버스, 종목별 지표·조건, 지수 추세를 한 번에 준비한다."""
    uni = data.universe(cfg.min_mktcap)
    idx = {m: data.ohlcv(s, years) for m, s in data.INDEX.items()}
    missing = [m for m, d in idx.items() if d is None]
    if missing:
        raise RuntimeError(f"지수 시세를 받지 못했습니다: {missing}")
    trend = {m: market_uptrend(d["close"]) for m, d in idx.items()}
    uni["symbol"] = uni["code"] + uni["market"].map(data.SUFFIX)
    px = data.ohlcv_many(uni["symbol"].tolist(), years)
    frames = {}
    for r in uni.itertuples():
        d = px.get(r.symbol)
        if d is None or len(d) < 130 or d["close"].iloc[-1] <= 0:
            continue
        d = add_indicators(d)
        shares = r.mktcap / r.close if r.close > 0 else 0
        frames[r.code] = (d, conditions(d, shares, trend[r.market], cfg))
    return uni.set_index("code"), frames, trend


def scan(cfg: Config, years: int = 2) -> dict[str, pd.DataFrame]:
    """오늘(최근 거래일) 기준 스크린 A/B 통과 종목."""
    uni, frames, trend = load_market(cfg, years)
    asof = max(d.index[-1] for d, _ in frames.values())
    rows = []
    for code, (d, c) in frames.items():
        if d.index[-1] != asof:
            continue  # 최근 거래일 시세가 없는 종목(정지 등)
        last, cl = d.iloc[-1], c.iloc[-1]
        rows.append({
            "code": code, "name": uni.at[code, "name"], "market": uni.at[code, "market"],
            "close": last["close"], "mktcap_억": round(uni.at[code, "mktcap"] / 1e8),
            "adv20_억": round(last["adv20"] / 1e8, 1), "atr_pct": round(last["atr_pct"] * 100, 2),
            "ret5": round(last["ret5"] * 100, 1), "ret20": round(last["ret20"] * 100, 1),
            "disparity20": round(last["disparity20"], 1), "rsi14": round(last["rsi14"], 1),
            "vol_ratio": round(last["vol_ratio"], 2), "above_ma120": bool(cl["b_ma120"]),
            "base_ok": bool(cl[BASE].all()), "overheat_ok": bool(cl[OVERHEAT].all()),
            "b_tech_ok": bool(cl[b_condition_names(cfg)].all()),
        })
    t = pd.DataFrame(rows).set_index("code")
    need = t.index[(t["base_ok"] & t["overheat_ok"]) | t["b_tech_ok"]].tolist()
    t = t.join(data.fundamentals_many(need)) if need else t.assign(
        quarter=None, op_latest=None, op_yoy=None, op_ttm=None, debt_ratio=None, bps=None)
    num = ["op_latest", "op_yoy", "op_ttm", "debt_ratio", "bps"]
    t[num] = t[num].apply(pd.to_numeric, errors="coerce")
    t["pbr"] = (t["close"] / t["bps"]).where(t["bps"] > 0).round(2)
    t["op_yoy"] = (t["op_yoy"] * 100).round(1)

    # 스크린 A: 컨센서스·발표일 데이터가 없어 '전년 동기 대비' 대체 조건만 적용한다.
    a = t[t["base_ok"] & t["overheat_ok"]]
    pbr_median = a["pbr"].median()
    a = a[(a["op_latest"] > 0) & (a["op_yoy"] >= cfg.a_min_op_yoy * 100) & (a["pbr"] <= pbr_median)]
    # 스크린 B: 기술 조건 + 최근 4분기 합산 영업이익 흑자 + 부채비율
    b = t[t["b_tech_ok"]]
    b = b[(b["op_ttm"] > 0) & (b["debt_ratio"] <= cfg.b_max_debt_ratio)]

    drop = ["base_ok", "overheat_ok", "b_tech_ok", "bps"]
    info = pd.DataFrame([{
        "asof": asof.date(), "universe": len(t), "base_ok": int(t["base_ok"].sum()),
        "pbr_median_of_A_pool": pbr_median,
        **{f"{m}_uptrend": bool(s.iloc[-1]) for m, s in trend.items()},
    }])
    return {"A": a.drop(columns=drop).sort_values("op_yoy", ascending=False),
            "B": b.drop(columns=drop).sort_values("ret20"), "info": info}
