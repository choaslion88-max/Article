import os, sys
import numpy as np, pandas as pd
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import screener


def make(path):
    idx = pd.bdate_range(end="2026-11-27", periods=len(path))
    c = pd.Series(path, index=idx)
    v = pd.Series(1_000_000.0, index=idx)
    v.iloc[-3] = 3_000_000
    return pd.DataFrame({"Close": c, "Volume": v})


def leader():      # 꾸준한 상승
    return 100 * np.exp(np.linspace(0, 1.0, 500)) * (1 + 0.01*np.sin(np.arange(500)/5))

def turnaround():  # 1년 하락 후 반등
    down = 200 * np.exp(np.linspace(0, -0.8, 380))
    up = down[-1] * np.exp(np.linspace(0, 0.45, 120))
    return np.concatenate([down, up])

def laggard():
    return 100 * np.exp(np.linspace(0, -0.5, 500))


def test_scan():
    rng = np.random.default_rng(0)
    prices, uni = {}, []
    for i in range(30):
        kind = ["L", "T", "X"][i % 3]
        p = {"L": leader, "T": turnaround, "X": laggard}[kind]() * (1 + rng.normal(0, 0.003, 500))
        t = f"{kind}{i}"
        prices[t] = make(p)
        uni.append({"ticker": t, "code": t, "name": t, "market": "US"})
    bench = {"US": make(leader())}
    fake = lambda ts, progress=None: {t: {"q_growth": 0.4, "q_growth_prev": 0.2, "a_growth": 0.3,
                                          "inst": 0.5} for t in ts}
    l, t = screener.run_scan(uni, bench, top_n=10, prices=prices, fundamentals_fn=fake, log=lambda m: None)
    assert not l.empty and set(l["ticker"].head(5).str[0]) == {"L"}, l["ticker"].tolist()
    assert not t.empty and "T" in set(t["ticker"].str[0]), t["ticker"].tolist()
    assert "X" not in set(l["ticker"].str[0])
    print(l[["ticker", "score", "rs", "C", "N", "L", "M"]].head())
    print(t[["ticker", "score", "rs", "rs_1m", "signals"]].head())
    assert screener.market_direction(bench["US"])["state"] == "상승 추세"


def test_growth():
    assert screener._growth(2, 1) == 1.0
    assert screener._growth(1, -1) is None          # 흑자전환은 증가율(+100%)로 환산하지 않음
    assert screener._growth(-1, 1) == -2.0

if __name__ == "__main__":
    test_scan(); test_growth(); print("OK")
