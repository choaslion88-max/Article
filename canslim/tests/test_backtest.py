import os, sys
import numpy as np, pandas as pd
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import backtest


def ohlc(close, vol):
    close = np.asarray(close, float)
    idx = pd.bdate_range(end="2026-11-27", periods=len(close))
    return pd.DataFrame({"Open": close, "High": close * 1.005, "Low": close * 0.995,
                         "Close": close, "Volume": vol}, index=idx)


def scenario(after):
    up = np.linspace(40, 100, 300)
    base = 100 - 12 * np.sin(np.linspace(0, np.pi, 40)); base[-5:] = np.linspace(97, 99.5, 5)
    close = np.concatenate([up, base, [102], after])
    vol = np.full(len(close), 1e6); vol[340] = 2.5e6
    return ohlc(close, vol)


def test_target_and_stop():
    bench = {"US": ohlc(np.linspace(100, 200, 420), np.full(420, 1e9))}
    win = scenario(np.linspace(102, 130, 40))          # +20% 도달
    lose = scenario(np.linspace(101, 90, 40))          # -7% 손절
    tr = backtest.find_trades({"W": win, "L": lose}, {"W": "US", "L": "US"}, bench, log=lambda m: None)
    assert len(tr) == 2, tr
    w = tr[tr.ticker == "W"].iloc[0]; l = tr[tr.ticker == "L"].iloc[0]
    assert w["reason"] == "익절" and abs(w["ret"] - 0.20) < 1e-9
    assert l["reason"] == "손절" and abs(l["ret"] + 0.07) < 1e-9
    assert w["market_ok"] and w["trend_ok"] and w["vol_ratio"] >= 2.4
    s = backtest.summarize(tr)
    row = s.iloc[0]
    assert row["신호 수"] == 2 and abs(row["승률"] - 0.5) < 1e-9 and abs(row["평균 수익"] - 0.065) < 1e-9
