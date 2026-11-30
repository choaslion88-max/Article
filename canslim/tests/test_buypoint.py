import os, sys
import numpy as np, pandas as pd
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import buypoint, screener


def frame(close, vol=None):
    close = np.asarray(close, float)
    idx = pd.bdate_range(end="2026-11-27", periods=len(close))
    vol = np.full(len(close), 1e6) if vol is None else np.asarray(vol, float)
    return pd.DataFrame({"Close": close, "High": close * 1.005, "Low": close * 0.995, "Volume": vol}, index=idx)


def base_then(after, vol_mult=2.0):
    up = np.linspace(50, 100, 200)                           # 선행 상승
    base = 100 - 12 * np.sin(np.linspace(0, np.pi, 40))      # 8주, 깊이 ~12% 컵
    base[-5:] = np.linspace(97, 99.5, 5)                     # 오른쪽 고점 부근
    close = np.concatenate([up, base, after])
    vol = np.full(len(close), 1e6)
    vol[len(up) + len(base)] = vol_mult * 1e6                # 돌파일
    return frame(close, vol)


def test_buy_zone():
    r = buypoint.analyze(base_then([102, 102.5]))
    assert r["bp_status"] == "매수 구간", r
    assert abs(r["pivot"] - 100.5) < 0.6 and r["base_weeks"] >= 5
    good = {"price": 102, "ma50": 95, "ma200": 80, "rs": 90}
    weak = {"price": 102, "ma50": 95, "ma200": 80, "rs": 60}
    up = {"buy_ok": True, "state": "상승 추세"}
    assert buypoint.action(r, up, good) == buypoint.BUY_NOW
    assert buypoint.action(r, up, weak).startswith("🟡")
    assert buypoint.action(r, {"buy_ok": False, "state": "하락 추세"}).startswith("⏸")


def test_low_volume_and_extended_and_failed():
    assert buypoint.analyze(base_then([102], vol_mult=1.0))["bp_status"] == "돌파(거래량 부족)"
    assert buypoint.analyze(base_then([102, 106, 110]))["bp_status"] == "추격 금지"
    assert buypoint.analyze(base_then([102, 99, 96]))["bp_status"] == "돌파 실패"
    assert buypoint.analyze(base_then([102, 99.8]))["bp_status"] == "피벗 근접"


def test_near_pivot_and_no_base():
    up = np.linspace(50, 100, 200)
    base = 100 - 10 * np.sin(np.linspace(0, np.pi, 40))
    base[-3:] = [97, 98, 98.5]
    assert buypoint.analyze(frame(np.concatenate([up, base])))["bp_status"] == "피벗 근접"
    nb = buypoint.analyze(frame(np.linspace(50, 150, 300)))
    assert nb["bp_status"] == "베이스 없음" and "pivot" not in nb and "stop" not in nb


def test_follow_through():
    down = np.linspace(100, 80, 230)                 # -20% 하락
    rally = [80.5, 80.8, 81.0, 81.1]                 # 반등 1~4일
    c = np.concatenate([down, rally])
    v = np.full(len(c), 1e6)
    r = screener.rally_status(frame(c, v))
    assert r["kind"] == "rally" and r["day"] == 4, r
    c2 = np.concatenate([c, [83.0]]); v2 = np.append(v, 1.5e6)   # 5일째 +2.3% & 거래량 증가
    r2 = screener.rally_status(frame(c2, v2))
    assert r2["kind"] == "ftd" and r2["ftd_ago"] == 0, r2
    md = screener.market_direction(frame(c2, v2))
    assert md["buy_ok"] and "팔로스루" in md["state"]
