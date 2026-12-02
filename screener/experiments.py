"""스크린 B 변형 비교: ATR 대역 완화, 과열 필터, 반등 확인 조건, 청산 규칙."""
from dataclasses import replace

import pandas as pd

from .backtest import breakeven_winrate, run_set, summarize
from .config import Config
from .screen import BASE, OVERHEAT, load_market


def add_rebound_conditions(d: pd.DataFrame, c: pd.DataFrame, cfg: Config) -> None:
    """반등 확인용 조건 열을 c에 추가한다(모두 당일 종가 기준)."""
    rng = (d["high"] - d["low"]).replace(0, float("nan"))
    body = (d["close"] - d["open"]).abs()
    lower_wick = d[["open", "close"]].min(axis=1) - d["low"]
    c["atr_2_5"] = d["atr_pct"].between(0.02, 0.05)
    c["ret5_drop"] = d["ret5"] <= cfg.b_ret5
    c["rsi_recent"] = d["rsi14"].rolling(3).min() <= cfg.b_rsi       # 최근 3거래일 내 RSI 30 이하
    c["rsi_up"] = d["rsi14"] > d["rsi14"].shift(1)
    c["close_up"] = d["close"] > d["close"].shift(1)
    c["candle"] = (d["close"] > d["open"]) | (lower_wick >= 2 * body)  # 양봉 또는 긴 아랫꼬리
    c["close_pos"] = (d["close"] - d["low"]) / rng >= 0.7             # 종가가 당일 범위 상위 30%


REBOUND = ["ret5_drop", "rsi_recent", "rsi_up", "close_up", "candle", "close_pos"]


def run(cfg: Config, years: int = 5, screen: str = "B") -> pd.DataFrame:
    if screen == "A":
        return run_a(cfg, years)
    _, frames, _, _ = load_market(cfg, years)
    for d, c in frames.values():
        add_rebound_conditions(d, c, cfg)

    orig = BASE + ["b_drop", "b_oversold"]
    no_mkt = [x for x in orig if x != "market"]
    base_wide = [("atr_2_5" if x == "atr" else x) for x in BASE]
    reb = BASE + REBOUND
    short = replace(cfg, take_profit=0.07, stop_loss=0.04, max_hold=10)
    tight = replace(cfg, take_profit=0.05, stop_loss=0.03, max_hold=5)

    variants = [
        ("기존 B (+10/-5/21일)", orig, cfg),
        ("기존 B, ATR 2~5%", base_wide + ["b_drop", "b_oversold"], cfg),
        ("기존 B + 과열 필터 3종", orig + OVERHEAT, cfg),
        ("기존 B, 지수 필터 제외", no_mkt, cfg),
        ("기존 B (+7/-4/10일)", orig, short),
        ("기존 B (+5/-3/5일)", orig, tight),
        ("반등 확인 B (+10/-5/21일)", reb, cfg),
        ("반등 확인 B (+7/-4/10일)", reb, short),
        ("반등 확인 B (+5/-3/5일)", reb, tight),
        ("반등 확인 B, 지수 필터 제외 (+7/-4/10일)", [x for x in reb if x != "market"], short),
        ("반등 확인 B, 지수 제외 + 120일선 (+7/-4/10일)", [x for x in reb if x != "market"] + ["b_ma120"], short),
        ("반등 확인 B, ATR 2~5% (+7/-4/10일)", base_wide + REBOUND, short),
    ]
    rows = []
    for name, names, c in variants:
        tr = run_set(frames, names, c)
        row = {"variant": name, "breakeven": round(breakeven_winrate(c) * 100, 1), **summarize(tr)}
        if not tr.empty:  # 표본 외 확인: 기간을 앞뒤 절반으로 나눈 평균 수익률
            mid = tr["entry"].sort_values().iloc[len(tr) // 2]
            row["avg_ret_1st"] = round(tr.loc[tr["entry"] < mid, "ret"].mean() * 100, 2)
            row["avg_ret_2nd"] = round(tr.loc[tr["entry"] >= mid, "ret"].mean() * 100, 2)
        rows.append(row)

    # 기존 B 신호 중 과열 필터 3종을 위반하는 비율
    sig = viol = 0
    for d, c in frames.values():
        m = c[orig].all(axis=1)
        sig += int(m.sum())
        viol += int((m & ~c[OVERHEAT].all(axis=1)).sum())
    print(f"기존 B 신호일 {sig}건 중 과열 필터 위반 {viol}건 ({viol / max(sig, 1) * 100:.1f}%)\n")
    return pd.DataFrame(rows)


def run_a(cfg: Config, years: int = 5) -> pd.DataFrame:
    """스크린 A 변형 비교. 조건 임계값이 바뀌면 실적 조건 열을 다시 계산한다."""
    from .screen import A_NAMES, add_earnings_conditions

    _, frames, events, _ = load_market(cfg, years, earnings=True)
    for d, c in frames.values():
        c["atr_2_5"] = d["atr_pct"].between(0.02, 0.05)
        c["atr_2_4"] = d["atr_pct"].between(0.02, 0.04)

    def rows_for(label, names, c_cfg, recalc=None):
        if recalc is not None:  # 다른 임계값으로 실적 조건 재계산
            for code, (d, c) in frames.items():
                add_earnings_conditions(d, c, events.get(code, []), recalc)
        tr = run_set(frames, names, c_cfg)
        row = {"variant": label, "breakeven": round(breakeven_winrate(c_cfg) * 100, 1), **summarize(tr)}
        if not tr.empty:
            mid = tr["entry"].sort_values().iloc[len(tr) // 2]
            row["avg_ret_1st"] = round(tr.loc[tr["entry"] < mid, "ret"].mean() * 100, 2)
            row["avg_ret_2nd"] = round(tr.loc[tr["entry"] >= mid, "ret"].mean() * 100, 2)
        return row

    no = lambda *drop: [x for x in A_NAMES if x not in drop]
    swap = lambda new: [new if x == "atr" else x for x in A_NAMES]
    out = [
        rows_for("A 기본 (+10/-5/21일)", A_NAMES, cfg),
        rows_for("지수 필터 제외", no("market"), cfg),
        rows_for("ATR 2~5%", swap("atr_2_5"), cfg),
        rows_for("ATR 2~4%", swap("atr_2_4"), cfg),
        rows_for("ATR 조건 제외", no("atr"), cfg),
        rows_for("실적 조건 제외 (가격 반응만)", no("a_fund"), cfg),
        rows_for("거래량 1.5배 조건 제외", no("a_vol"), cfg),
        rows_for("과열 배제 2종 제외", no("ret20_cap", "disparity_cap"), cfg),
        rows_for("청산 +7/-4/10일", A_NAMES, replace(cfg, take_profit=0.07, stop_loss=0.04, max_hold=10)),
        rows_for("청산 +15/-5/21일", A_NAMES, replace(cfg, take_profit=0.15, stop_loss=0.05)),
        rows_for("청산 +10/-7/21일", A_NAMES, replace(cfg, stop_loss=0.07)),
    ]
    for label, alt in [
        ("영업이익 YoY +30% 이상", replace(cfg, a_min_op_yoy=0.30)),
        ("영업이익 YoY +50% 이상", replace(cfg, a_min_op_yoy=0.50)),
        ("공개 후 등락 0~15%", replace(cfg, a_max_post_ret=0.15)),
        ("공개 후 1~3거래일", replace(cfg, a_max_days=3)),
        ("거래량 2배 이상", replace(cfg, a_min_vol_mult=2.0)),
    ]:
        out.append(rows_for(label, A_NAMES, cfg, recalc=alt))
    return pd.DataFrame(out)
