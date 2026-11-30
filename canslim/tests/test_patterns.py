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


# ---------------- 오닐 원칙 대조 테스트 ----------------
def cup(depth, n=60, top=100.0):
    return list(top - top * depth * np.sin(np.linspace(0, np.pi, n)))


def test_oneil_prior_uptrend_required():
    flat_prior = [100.0] * 200                                   # 베이스 전 상승 없음
    c_ = cup(0.25); c_[-1] = 98
    hnd = seg(98, 92, 6)[1:] + seg(92, 95, 5)[1:]
    h, l, c = hlc(flat_prior + c_ + hnd)
    b = buypoint.find_base(h, l, len(c), c=c)
    assert b["pattern"] == "컵앤핸들" and b["pattern_valid"] is False and "선행 상승" in b["invalid_reason"]
    r = {"bp_status": "매수 구간", "pattern": b["pattern"], "pattern_valid": False,
         "invalid_reason": b["invalid_reason"], "pivot_note": "컵앤핸들 ..."}
    act, why = buypoint.decide(r, {"buy_ok": True, "state": "상승 추세"},
                               {"price": 102, "ma50": 95, "ma200": 80, "rs": 90, "q_growth": 0.5, "a_growth": 0.3})
    assert act == "🔵 피벗 유효성 확인 필요" and "오닐 조건 미달" in why


def test_oneil_cup_deeper_than_33pct_is_not_cup():
    c_ = cup(0.40); c_[-1] = 97
    hnd = seg(97, 90, 6)[1:] + seg(90, 93, 5)[1:]
    h, l, c = hlc(prior() + c_ + hnd)
    b = buypoint.find_base(h, l, len(c), c=c)
    assert b["pattern_valid"] is False and "깊이" in b["invalid_reason"]


def test_oneil_handle_must_be_upper_half_and_max_12pct():
    c_ = cup(0.30); c_[-1] = 95                                  # 컵 100→70→95, 중간값 85
    low_half = seg(95, 84.5, 6)[1:] + seg(84.5, 88, 5)[1:]       # 깊이 11%지만 컵 아래쪽 절반
    h, l, c = hlc(prior() + c_ + low_half)
    assert buypoint.find_base(h, l, len(c), c=c)["pattern"] != "컵앤핸들"
    c2 = cup(0.30); c2[-1] = 98
    too_deep = seg(98, 86, 6)[1:] + seg(86, 90, 5)[1:]           # 핸들 깊이 12.8% > 12%
    h, l, c = hlc(prior() + c2 + too_deep)
    assert buypoint.find_base(h, l, len(c), c=c)["pattern"] != "컵앤핸들"


def test_oneil_cup_with_handle_needs_7_weeks():
    c_ = cup(0.25, n=24); c_[-1] = 98                            # 컵 5주 + 핸들 1주 = 6주
    hnd = seg(98, 93, 6)[1:]
    h, l, c = hlc(prior() + c_ + hnd)
    b = buypoint.find_base(h, l, len(c), c=c)
    assert b is None or b["pattern"] != "컵앤핸들"


def test_oneil_double_bottom_second_low_must_undercut():
    no_undercut = seg(100, 80, 20)[1:] + seg(80, 90, 15)[1:] + seg(90, 82.5, 15)[1:] + seg(82.5, 88, 12)[1:]
    h, l, c = hlc(prior() + no_undercut)                         # 둘째 저점이 3% 높음
    assert buypoint.find_base(h, l, len(c), c=c)["pattern"] != "이중 바닥"


def test_oneil_flat_base_limits():
    wide = [90.5 + 8.5 * np.sin(i / 3) for i in range(40)]         # 82~99: 깊이 17% → 평평한 베이스 아님
    h, l, c = hlc(prior() + wide)
    assert buypoint.find_base(h, l, len(c), c=c)["pattern"] != "평평한 베이스"
    short = [96 + 3 * np.sin(i / 3) for i in range(20)]           # 4주 → 베이스 아님
    h, l, c = hlc(prior() + short)
    assert buypoint.find_base(h, l, len(c), c=c) is None


def test_handle_volume_dry_up_note():
    c_ = cup(0.25); c_[-1] = 98
    hnd = seg(98, 92, 6)[1:] + seg(92, 95, 5)[1:]
    h, l, c = hlc(prior() + c_ + hnd)
    v = np.full(len(c), 1e6); v[-10:] = 5e5                       # 손잡이 구간 거래량 감소
    b = buypoint.find_base(h, l, len(c), c=c, v=v)
    assert b["pattern"] == "컵앤핸들" and b["handle_vol_dry"] is True
    idx = pd.bdate_range(end="2026-11-27", periods=len(c))
    assert "핸들 거래량 감소 ✔" in buypoint.base_note(b, idx)
