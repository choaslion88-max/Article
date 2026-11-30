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


def _ev(prices, rows):
    base = {"region": "KR", "market": "KOSPI", "ext": 0.01, "vol_ratio": 2.0, "depth": 0.1, "base_weeks": 6,
            "base_kind": "장기", "pattern": "평평한 베이스", "pattern_valid": True, "rs": 90.0,
            "trend_ok": True, "rs_line_high": None, "market_ok_close": True}
    return pd.DataFrame([{**base, **r, "date": prices[r["ticker"]].index[r["i"]]} for r in rows])


def _px(opens, closes):
    idx = pd.bdate_range(end="2026-11-27", periods=len(closes))
    c = np.asarray(closes, float)
    o = np.asarray(opens, float)
    return pd.DataFrame({"Open": o, "High": np.maximum(o, c) * 1.002, "Low": np.minimum(o, c) * 0.998,
                         "Close": c, "Volume": 1e6}, index=idx)


def test_next_open_entry_and_gap_skip():
    closes = [100] * 10 + [102] + list(np.linspace(103, 125, 20))
    opens = [100] * 10 + [100] + [103] + list(np.linspace(103.5, 124, 19))
    p = {"A": _px(opens, closes)}
    ev = _ev(p, [{"ticker": "A", "i": 10, "pivot": 100.5}])
    tr = backtest.simulate(ev, p, entry="next_open")
    assert len(tr) == 1 and tr.iloc[0]["entry"] == 103 and tr.iloc[0]["entry_date"] == p["A"].index[11]
    assert tr.iloc[0]["reason"].startswith("익절")
    opens2 = list(opens); opens2[11] = 110                         # 피벗+5%(105.5) 위로 갭 상승 → 미체결
    p2 = {"A": _px(opens2, closes)}
    tr2 = backtest.simulate(_ev(p2, [{"ticker": "A", "i": 10, "pivot": 100.5}]), p2, entry="next_open")
    assert tr2.empty and tr2.attrs["skipped"]["gap_up"] == 1


def test_costs_reduce_return():
    closes = [100] * 10 + [102] + list(np.linspace(103, 125, 20))
    opens = [100] * 11 + list(np.linspace(102.5, 124, 20))
    p = {"A": _px(opens, closes)}
    ev = _ev(p, [{"ticker": "A", "i": 10, "pivot": 100.5}])
    g = backtest.simulate(ev, p, entry="close", costs=False).iloc[0]
    n = backtest.simulate(ev, p, entry="close", costs=True).iloc[0]
    k = backtest.COSTS["KR"]
    expect = g["exit"] * (1 - k["sell"] - k["slip"]) / (g["entry"] * (1 + k["buy"] + k["slip"])) - 1
    assert abs(n["ret"] - expect) < 1e-12 and n["ret"] < g["ret"]


def test_independent_simulation_per_condition():
    closes = [100] * 10 + [102] + [103] * 5 + [104] + [104.5] * 30       # 신호 2개 (10일, 16일), 60일 보유 중 겹침
    opens = list(closes)
    p = {"A": _px(opens, closes)}
    ev = _ev(p, [{"ticker": "A", "i": 10, "pivot": 100.5, "market_ok_close": False},
                 {"ticker": "A", "i": 16, "pivot": 103.5, "market_ok_close": True}])
    shared = backtest.simulate(ev, p)                                     # 첫 신호가 둘째 신호를 막음
    assert list(shared["i"]) == [10]
    indep = backtest.simulate(ev[ev["market_ok_close"]], p)               # 시장 OK 조건만 독립 매매
    assert list(indep["i"]) == [16]
