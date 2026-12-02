"""스크린 B(낙폭과대) 기술 조건 + 청산 규칙 백테스트.

신호: 당일 종가에 조건 충족 -> 다음 거래일 시가 진입.
청산: +10% 익절 / -5% 손절 / 21거래일 시한. 같은 날 둘 다 닿으면 손절로 처리(보수적).
"""
import numpy as np
import pandas as pd

from .config import Config
from .screen import A_NAMES, b_condition_names, load_market


def simulate(df: pd.DataFrame, signal: pd.Series, cfg: Config) -> list[dict]:
    """한 종목의 거래 목록. 보유 중에는 새 신호를 무시한다."""
    o, h, l, c = (df[k].to_numpy() for k in ("open", "high", "low", "close"))
    sig = signal.to_numpy(dtype=bool)
    dates = df.index
    trades, i, n = [], 0, len(df)
    while i < n - 1:
        if not sig[i]:
            i += 1
            continue
        e = i + 1
        entry = o[e]
        if not np.isfinite(entry) or entry <= 0:
            i += 1
            continue
        tp, sl = entry * (1 + cfg.take_profit), entry * (1 - cfg.stop_loss)
        last = min(e + cfg.max_hold - 1, n - 1)
        reason, px, x = "open", c[last], last
        for j in range(e, last + 1):
            if j > e and o[j] <= sl:
                reason, px, x = "stop", o[j], j       # 갭 하락: 시가 청산
                break
            if j > e and o[j] >= tp:
                reason, px, x = "target", o[j], j     # 갭 상승: 시가 청산
                break
            if l[j] <= sl:
                reason, px, x = "stop", sl, j
                break
            if h[j] >= tp:
                reason, px, x = "target", tp, j
                break
        else:
            reason = "time" if last == e + cfg.max_hold - 1 else "open"
        if reason != "open":  # 데이터 끝에서 아직 미청산인 거래는 제외
            trades.append({"signal": dates[i], "entry": dates[e], "exit": dates[x],
                           "reason": reason, "ret": px / entry - 1 - cfg.cost, "days": x - e + 1})
        i = x + 1
    return trades


def breakeven_winrate(cfg: Config) -> float:
    """익절·손절만 있다고 볼 때 본전 승률(비용 반영)."""
    win, loss = cfg.take_profit - cfg.cost, cfg.stop_loss + cfg.cost
    return loss / (win + loss)


def summarize(tr: pd.DataFrame) -> dict:
    if tr.empty:
        return {"trades": 0}
    r = tr["ret"]
    return {
        "trades": len(tr),
        "win_rate": round((r > 0).mean() * 100, 1),
        "target_rate": round((tr["reason"] == "target").mean() * 100, 1),
        "stop_rate": round((tr["reason"] == "stop").mean() * 100, 1),
        "time_rate": round((tr["reason"] == "time").mean() * 100, 1),
        "avg_ret": round(r.mean() * 100, 2),
        "payoff": round(r[r > 0].mean() / -r[r <= 0].mean(), 2) if (r > 0).any() and (r <= 0).any() else None,
        "profit_factor": round(r[r > 0].sum() / -r[r <= 0].sum(), 2) if (r <= 0).any() else None,
        "median_ret": round(r.median() * 100, 2),
        "avg_days": round(tr["days"].mean(), 1),
    }


def run_set(frames: dict, names: list[str], cfg: Config) -> pd.DataFrame:
    out = []
    for code, (d, c) in frames.items():
        for t in simulate(d, c[names].all(axis=1), cfg):
            out.append({"code": code, **t})
    return pd.DataFrame(out)


def backtest(cfg: Config, years: int = 5, screen: str = "A") -> dict[str, pd.DataFrame]:
    uni, frames, _, _ = load_market(cfg, years, earnings=screen == "A")
    names = A_NAMES if screen == "A" else b_condition_names(cfg)
    tr = run_set(frames, names, cfg)
    if not tr.empty:
        tr.insert(1, "name", tr["code"].map(uni["name"]))

    rows = [{"variant": "전체 조건", **summarize(tr)}]
    for drop in names:  # 조건을 하나씩 뺐을 때
        if screen == "A" and drop == "a_window":
            continue  # 실적 공개 구간 자체를 빼면 다른 전략이 된다
        rows.append({"variant": f"- {drop} 제외",
                     **summarize(run_set(frames, [x for x in names if x != drop], cfg))})
    if screen == "B" and "b_ma120" not in names:
        rows.append({"variant": "+ b_ma120 추가", **summarize(run_set(frames, names + ["b_ma120"], cfg))})

    by_year = pd.DataFrame()
    if not tr.empty:
        by_year = pd.DataFrame([{"year": y, **summarize(g)}
                                for y, g in tr.groupby(tr["entry"].dt.year)])
    return {"trades": tr, "ablation": pd.DataFrame(rows), "by_year": by_year}
