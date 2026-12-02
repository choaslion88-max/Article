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
    good = {"price": 102, "ma50": 95, "ma200": 80, "rs": 90, "q_growth": 0.30, "a_growth": 0.30}
    weak = {"price": 102, "ma50": 95, "ma200": 80, "rs": 60, "q_growth": 0.30, "a_growth": 0.30}
    up = {"buy_ok": True, "state": "상승 추세"}
    assert r["pattern"] != buypoint.UNCLEAR_PATTERN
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


def test_final_decision_c_and_pivot_checks():
    r = buypoint.analyze(base_then([102, 102.5]))
    up = {"buy_ok": True, "state": "상승 추세"}
    row = {"price": 102, "ma50": 95, "ma200": 80, "rs": 90, "a_growth": 0.30}
    before = {k: r[k] for k in ("pivot", "buy_hi", "stop", "target", "bp_status")}

    # 1) C 미충족 (분기 EPS +10%) → 기술적 매수 후보
    act, why = buypoint.decide(r, up, {**row, "q_growth": 0.10})
    assert act == "🔵 기술적 매수 후보(C 미충족)" and "+10%" in why and "+25%" in why
    # C 데이터 없음도 미충족으로 표시
    act, why = buypoint.decide(r, up, {**row, "q_growth": float("nan")})
    assert act == "🔵 기술적 매수 후보(C 미충족)" and "데이터 없음" in why

    # 2) 패턴 불명확 → 피벗 유효성 확인 필요 + 피벗 산정 근거
    unclear = {**r, "pattern": buypoint.UNCLEAR_PATTERN, "pivot_note": "베이스(패턴 불명확): 구간 최고가 26-10-07 320,000 = 피벗"}
    act, why = buypoint.decide(unclear, up, {**row, "q_growth": 0.40})
    assert act == "🔵 피벗 유효성 확인 필요" and "320,000" in why

    # 3) 둘 다 → 두 사유 함께
    act, why = buypoint.decide(unclear, up, {**row, "q_growth": 0.05})
    assert act == "🔵 기술적 매수 후보(C 미충족) · 피벗 유효성 확인 필요"
    assert "C 미충족" in why and "피벗 산정 근거" in why

    # 기술적 조건이 미달이면 기존 판단 그대로 (C·패턴 검사는 지금 매수 후보에만 적용)
    down = {"buy_ok": False, "state": "하락 추세"}
    act_d, why_d = buypoint.decide(unclear, down, {**row, "q_growth": 0.05})
    assert act_d == "⏸ 시장 약세 — 보류" and "시장(M)" in why_d and "C +5%" in why_d   # 사유: 시장 + 실적·패턴
    # 가격·손절·목표는 바뀌지 않음
    assert {k: r[k] for k in before} == before
    # 정렬: 지금 매수 → 🔵 → 🟡
    assert buypoint.rank_of(buypoint.BUY_NOW, "매수 구간") < buypoint.rank_of(act, "매수 구간") \
        < buypoint.rank_of("🟡 약한 신호", "매수 구간")


def test_missing_rs_or_ma_blocks_buy_signal():
    r = buypoint.analyze(base_then([102, 102.5]))
    up = {"buy_ok": True, "state": "상승 추세"}
    full = {"price": 102, "ma50": 95, "ma200": 80, "rs": 90, "q_growth": 0.4, "a_growth": 0.3}
    assert buypoint.decide(r, up, full)[0] == buypoint.BUY_NOW
    for k, bad in (("rs", None), ("rs", float("nan")), ("ma50", None), ("ma200", float("nan"))):
        act, why = buypoint.decide(r, up, {**full, k: bad})
        assert act == buypoint.NO_DATA and "데이터 없음" in why, (k, act, why)
    assert buypoint.rank_of(buypoint.NO_DATA, "매수 구간") > buypoint.rank_of("🟡 약한 신호", "매수 구간")


def test_a_requirement_and_combined_labels():
    r = buypoint.analyze(base_then([102, 102.5]))
    up = {"buy_ok": True, "state": "상승 추세"}
    row = {"price": 102, "ma50": 95, "ma200": 80, "rs": 90, "q_growth": 0.40}
    act, why = buypoint.decide(r, up, {**row, "a_growth": 0.18})
    assert act == "🔵 기술적 매수 후보(A 미충족)" and "+18%" in why and "연간 EPS" in why
    act, _ = buypoint.decide(r, up, {**row, "q_growth": 0.1, "a_growth": None, "a_eps_note": "흑자전환"})
    assert act == "🔵 기술적 매수 후보(C·A 미충족)"
    act, why = buypoint.decide(r, up, {**row, "a_growth": 0.30})
    assert act == buypoint.BUY_NOW and "모든 조건 충족" in why


def test_pre_breakout_watch_split_and_reasons():
    near = {"bp_status": "피벗 근접", "pivot": 100.0, "pattern": "평평한 베이스", "pattern_valid": True,
            "need_vol": 1.4e6, "ext": -0.02}
    up = {"buy_ok": True, "state": "상승 추세"}
    q = {"price": 98, "ma50": 95, "ma200": 80, "rs": 90, "q_growth": 0.4, "a_growth": 0.3}
    act, why = buypoint.decide(near, up, q)
    assert act == buypoint.WATCH_OK and "자격 충족" in why and "1,400,000주" in why
    act, why = buypoint.decide(near, {"buy_ok": False, "state": "반등 시도 5일째"}, q)
    assert act.startswith(buypoint.WATCH_OK) and "시장 확인 필요" in act and "반등 시도 5일째" in why
    # 실적·RS 미달 → 돌파해도 매수 불가인 관찰 종목
    act, why = buypoint.decide(near, up, {**q, "q_growth": 0.03, "rs": 58})
    assert act == buypoint.OBSERVE and "C +3%" in why and "RS 58 < 80" in why
    act, why = buypoint.decide({**near, "pattern_valid": False, "invalid_reason": "선행 상승 15% < 30%"}, up, q)
    assert act == buypoint.OBSERVE and "패턴 오닐 조건 미달" in why
    weak_vol = {**near, "bp_status": "돌파(거래량 부족)", "bo_vol": 0.87, "ext": 0.02}
    act, why = buypoint.decide(weak_vol, up, q)
    assert act == buypoint.WATCH_OK and "0.87배 < 1.4배" in why
    assert buypoint.rank_of(buypoint.WATCH_OK, "피벗 근접") < buypoint.rank_of(buypoint.OBSERVE, "피벗 근접") \
        < buypoint.rank_of("-", "베이스 형성 중")
    # 그 밖의 상태도 사유가 채워진다
    for st, extra in (("추격 금지", {"ext": 0.08}), ("돌파 실패", {}), ("베이스 형성 중", {"ext": -0.12}),
                      ("베이스 없음", {}), ("베이스 너무 깊음", {})):
        assert buypoint.decide({"bp_status": st, "pivot": 100.0, **extra}, up, q)[1], st


# ---------------------------------------------------------------- 🏅 RS 90↑
def _r(**kw):
    base = {"ticker": "A", "name": "A", "market": "US", "price": 110.0, "ma50": 100.0, "ma200": 90.0, "rs": 95,
            "cs_score": 70.0, "bp_status": "매수 구간", "action": buypoint.BUY_NOW}
    base.update(kw)
    return base


def test_rs90_group_stages():
    g = buypoint.rs90_group
    assert g(_r(rs=89)) is None and g(_r(rs=None)) is None and g(_r(rs=float("nan"))) is None   # RS 90 미만은 대상 아님
    assert g(_r()) == (buypoint.RS90_HIT, 0) and g(_r(rs=90))[1] == 0
    # 🔵(C·패턴 미충족)도 '지금 해당' — 백테스트한 조합에는 실적·패턴 조건이 없다
    assert g(_r(action="🔵 기술적 매수 후보(C 미충족)")) == (buypoint.RS90_HIT, 0)
    for st in ("피벗 근접", "돌파(거래량 부족)", "피벗 위(돌파 미확인)"):
        assert g(_r(bp_status=st, action=buypoint.WATCH_OK)) == (buypoint.RS90_WAIT, 1)
        assert g(_r(bp_status=st, action=buypoint.OBSERVE))[1] == 1           # 실적 미달로 '관찰만'이어도 이 조합에서는 돌파 대기
    w = g(_r(bp_status="피벗 근접", action=buypoint.WATCH_OK + " (시장 확인 필요)"))
    assert w[1] == 1 and "시장 확인 필요" in w[0]
    assert g(_r(action="⏸ 시장 약세 — 보류")) == (buypoint.RS90_MARKET, 2)
    assert g(_r(action="⚠ 시장 조정 — 소량만")) == (buypoint.RS90_MARKET, 2)
    assert g(_r(bp_status="추격 금지", action="✋ 눌림 후 재진입 대기")) == (buypoint.RS90_CHASE, 3)
    weak = g(_r(price=95.0, action="🟡 약한 신호(RS·추세 부족)"))               # 주가 < 50일선 → 추세 미달
    assert weak[1] == 4 and "추세 미달" in weak[0]
    base = g(_r(bp_status="베이스 형성 중", action="-"))
    assert base[1] == 4 and "베이스 형성 중" in base[0]


def test_rs90_table_orders_and_dedupes():
    rows = [_r(ticker="LOW", rs=80),                                             # RS 90 미만 → 빠짐
            _r(ticker="WAIT", rs=99, bp_status="피벗 근접", action=buypoint.WATCH_OK),
            _r(ticker="HIT1", rs=91), _r(ticker="HIT2", rs=97), _r(ticker="HIT2", rs=97),   # 중복(주도주+추세전환)
            _r(ticker="KR", market="KOSPI", rs=92, bp_status="베이스 형성 중", action="-")]
    df = buypoint.rs90_table(rows)
    assert list(df["ticker"]) == ["KR", "HIT2", "HIT1", "WAIT"]                  # 국장 먼저 → 단계 순 → RS 높은 순
    assert list(df["rs90_order"]) == [4, 0, 0, 1] and df.loc[1, "rs90_group"] == buypoint.RS90_HIT
    assert buypoint.rs90_table([]).empty and buypoint.rs90_table(None).empty and buypoint.rs90_table([_r(rs=50)]).empty

