import os, sys
import numpy as np, pandas as pd
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import buypoint, screener


def seg(a, b, n):
    return list(np.linspace(a, b, n))


def hlc(close):
    c = np.asarray(close, float)
    return c * 1.005, c * 0.995, c


def prior():
    return seg(50, 100, 200)


def test_cup_with_handle():
    cup = list(100 - 25 * np.sin(np.linspace(0, np.pi, 60)))          # 100 → 75 → 100 (6주↑, 깊이 25%)
    cup[-1] = 98
    handle = seg(98, 92, 6)[1:] + seg(92, 95, 5)[1:]                   # 2주, 깊이 ~6%
    h, l, c = hlc(prior() + cup + handle)
    b = buypoint.find_base(h, l, len(c), c=c)
    assert b["pattern"] == "컵앤핸들", b["pattern"]
    assert b["pivot"] == h[b["low"]:].max()             # 피벗 = 핸들 고점(컵 오른쪽 고점)
    assert b["pivot"] < b["left_high"]                   # 좌측 고점(100.5)이 아님


def test_double_bottom_and_breakout():
    w = seg(100, 80, 20)[1:] + seg(80, 90, 15)[1:] + seg(90, 79.5, 15)[1:] + seg(79.5, 88, 12)[1:]
    h, l, c = hlc(prior() + w)
    b = buypoint.find_base(h, l, len(c), c=c)
    assert b["pattern"] == "이중 바닥", b["pattern"]
    assert abs(b["pivot"] - 90 * 1.005) < 0.1          # 피벗 = 중간 고점
    labels = [m[2] for m in b["marks"]]
    assert labels == ["좌측 고점", "첫 저점", "중간 고점", "둘째 저점"]
    # 다음 날 중간 고점 위로 마감 → 돌파
    h2, l2, c2 = hlc(prior() + w + [91.5])
    bo = buypoint.breakout_at(h2, l2, c2, len(c2) - 1)
    assert bo and bo["pattern"] == "이중 바닥"


def test_double_bottom_already_broken_is_ignored():
    w = seg(100, 80, 20)[1:] + seg(80, 90, 15)[1:] + seg(90, 79.5, 15)[1:] + seg(79.5, 95, 10)[1:] + seg(95, 88, 8)[1:]
    h, l, c = hlc(prior() + w)
    b = buypoint.find_base(h, l, len(c), c=c)
    assert b["pattern"] != "이중 바닥"                # W 는 이미 95까지 돌파한 뒤라 현재 패턴이 아님


def test_flat_base():
    flat = [96 + 3 * np.sin(i / 3) for i in range(40)]
    h, l, c = hlc(prior() + flat)
    b = buypoint.find_base(h, l, len(c), c=c)
    assert b["pattern"] == "평평한 베이스" and abs(b["pivot"] - 100.5) < 0.1


def test_base_restart_uses_recent_structure():
    # 오래된 고점(100) → 30% 하락 → 고점 근처(98)까지 회복 → 그 뒤 6주 평평한 횡보
    old = seg(100, 70, 30)[1:] + seg(70, 98, 40)[1:]
    flat = [94 + 2.5 * np.sin(i / 3) for i in range(35)]
    h, l, c = hlc(prior() + old + flat)
    b = buypoint.find_base(h, l, len(c), c=c)
    assert b["restarted_from"] is not None and b["depth"] < 0.15, b


def test_entry_based_stop_and_position():
    df_c = prior() + list(100 - 12 * np.sin(np.linspace(0, np.pi, 40))) + [102.5]
    idx = pd.bdate_range(end="2026-11-27", periods=len(df_c))
    c = np.asarray(df_c)
    vol = np.full(len(c), 1e6); vol[-1] = 2e6
    df = pd.DataFrame({"Close": c, "High": c * 1.005, "Low": c * 0.995, "Volume": vol}, index=idx)
    r = buypoint.analyze(df)
    assert r["bp_status"] == "매수 구간"
    assert r["entry_basis"].startswith("현재가") and abs(r["stop"] - 102.5 * 0.93) < 1e-6   # 피벗이 아닌 현재가 기준
    assert r["bo_vol_ok"] and r["need_vol"] > 0 and r["pivot_note"]
    pos = buypoint.position({"price": 90.0, "ma50": 95}, 100.0)
    assert pos["sell_signal"].startswith("🔴") and abs(pos["stop"] - 93) < 1e-9
    assert buypoint.position({"price": 121.0}, 100.0)["sell_signal"].startswith("💰")


def test_rank_order_and_score_detail():
    assert buypoint.rank_of(buypoint.BUY_NOW, "매수 구간") < buypoint.rank_of("🟡 약한 신호", "매수 구간") \
        < buypoint.rank_of("⏸ 시장 약세", "매수 구간") < buypoint.rank_of("👀 ...", "피벗 근접") \
        < buypoint.rank_of("-", "베이스 형성 중") < buypoint.rank_of("✋", "추격 금지")
    row = {"q_growth": 0.3, "a_growth": 0.1, "from_high": -0.02, "ud_ratio": 1.3, "vol_surge": 1.0,
           "rs": 92, "inst": 0.5, "market": "US"}
    sc, flags = screener.score_leader(row, 1.0)
    assert flags["score_detail"] == "C20 A8 N15 S6 L25 I5 M10 = 89" and sc == 89
