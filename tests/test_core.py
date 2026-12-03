import numpy as np
import pandas as pd

from screener.backtest import breakeven_winrate, simulate
from screener.config import Config
from screener.data import is_excluded_name, parse_fundamentals
from screener.indicators import add_indicators, atr, market_uptrend, rsi


def bars(rows):
    df = pd.DataFrame(rows, columns=["open", "high", "low", "close"], dtype=float)
    df.index = pd.bdate_range("2024-01-01", periods=len(df))
    return df


def sig(df, i=0):
    s = pd.Series(False, index=df.index)
    s.iloc[i] = True
    return s


CFG = Config(cost=0.0)


def test_target_hit():
    df = bars([[100] * 4, [100, 101, 99, 100], [100, 111, 99, 110], [110] * 4])
    (t,) = simulate(df, sig(df), CFG)
    assert t["reason"] == "target" and abs(t["ret"] - 0.10) < 1e-9 and t["days"] == 2


def test_stop_wins_when_both_touched():
    df = bars([[100] * 4, [100, 112, 94, 100], [100] * 4])
    (t,) = simulate(df, sig(df), CFG)
    assert t["reason"] == "stop" and abs(t["ret"] + 0.05) < 1e-9


def test_gap_down_exits_at_open():
    df = bars([[100] * 4, [100, 101, 99, 100], [90, 91, 89, 90], [90] * 4])
    (t,) = simulate(df, sig(df), CFG)
    assert t["reason"] == "stop" and abs(t["ret"] + 0.10) < 1e-9


def test_time_exit_and_no_overlap():
    df = bars([[100] * 4] * 30)
    s = pd.Series(True, index=df.index)
    tr = simulate(df, s, CFG)
    assert tr[0]["reason"] == "time" and tr[0]["days"] == 21 and tr[0]["ret"] == 0
    assert len(tr) == 1  # 두 번째 거래는 데이터 끝에서 미청산이라 제외


def test_cost_and_breakeven():
    df = bars([[100] * 4, [100, 111, 99, 110], [110] * 4])
    (t,) = simulate(df, sig(df), Config(cost=0.003))
    assert abs(t["ret"] - 0.097) < 1e-9
    assert abs(breakeven_winrate(Config(cost=0.0)) - 1 / 3) < 1e-9


def test_indicators():
    up = pd.Series(np.arange(1.0, 101.0))
    assert rsi(up).iloc[-1] == 100
    assert rsi(pd.Series(np.arange(100.0, 0.0, -1))).iloc[-1] == 0
    df = pd.DataFrame({"open": 100.0, "high": 102.0, "low": 98.0, "close": 100.0, "volume": 1000.0},
                      index=pd.bdate_range("2024-01-01", periods=150))
    assert abs(atr(df).iloc[-1] - 4) < 1e-9
    d = add_indicators(df).iloc[-1]
    assert abs(d["atr_pct"] - 0.04) < 1e-9 and d["disparity20"] == 100 and d["vol_ratio"] == 1
    assert d["adv20"] == 100_000 and d["ret20"] == 0
    assert market_uptrend(up).iloc[-1] and not market_uptrend(up[::-1].reset_index(drop=True)).iloc[-1]


def test_exclusions():
    assert is_excluded_name("005935", "삼성전자우")
    assert is_excluded_name("123450", "어떤스팩10호")
    assert not is_excluded_name("005930", "삼성전자")


def test_parse_fundamentals():
    keys = ["202409", "202412", "202503", "202506", "202509", "202512"]
    col = lambda vals: {k: {"value": v} for k, v in zip(keys, vals)}
    j = {"financeInfo": {
        "trTitleList": [{"isConsensus": "Y" if k == "202512" else "N", "key": k} for k in keys],
        "rowList": [{"title": "영업이익", "columns": col(["1,000", "-", "200", "300", "1,500", "9,999"])},
                    {"title": "부채비율", "columns": col(["50", "50", "50", "50", "120.5", "-"])},
                    {"title": "BPS", "columns": col(["1", "1", "1", "1", "2,000", "-"])}]}}
    f = parse_fundamentals(j)
    assert f["quarter"] == "202509" and f["op_latest"] == 1500 and abs(f["op_yoy"] - 0.5) < 1e-9
    assert f["op_ttm"] is None  # 4개 분기 중 결측이 있으면 합산하지 않는다
    assert f["debt_ratio"] == 120.5 and f["bps"] == 2000


def test_dart_quarters_and_events():
    from datetime import date

    from screener import dart
    from screener.screen import add_earnings_conditions, fund_ok

    assert dart.quarter_end("202512") == date(2025, 12, 31) and dart.quarter_end("202509") == date(2025, 9, 30)
    assert dart.expected_quarter(date(2026, 2, 5)) == "202512"
    assert dart.expected_quarter(date(2026, 11, 4)) == "202609"
    q = [{"quarter": "202509", "filed": "20251114", "op": 150.0, "op_prev": 100.0, "sales": 11.0, "sales_prev": 10.0}]
    ev = dart.build_events(q, ["20251105", "20260205"])
    assert ev[0]["date"] == pd.Timestamp("2025-11-05") and ev[0]["provisional"]
    assert ev[1]["quarter"] == "202512" and ev[1]["op"] is None  # 정기보고서 전: 재무 수치 없음
    cfg = Config()
    assert fund_ok(ev[0], cfg) is True and fund_ok(ev[1], cfg) is None
    assert fund_ok({**q[0], "op_prev": 140.0}, cfg) is False        # +7%는 기준 미달
    assert fund_ok({**q[0], "op_prev": -5.0}, cfg) is True          # 흑자 전환
    assert fund_ok({**q[0], "sales": 9.0}, cfg) is False            # 매출 감소

    idx = pd.bdate_range("2025-09-01", periods=80)
    d = pd.DataFrame({"close": 100.0, "volume": 1000.0}, index=idx)
    i0 = idx.searchsorted(pd.Timestamp("2025-11-05"))
    d.iloc[i0, d.columns.get_loc("volume")] = 2000.0
    d.iloc[i0 + 1:, d.columns.get_loc("close")] = 105.0
    c = pd.DataFrame(index=idx)
    add_earnings_conditions(d, c, ev[:1], cfg)
    assert not c["a_window"].iloc[i0] and c["a_window"].iloc[i0 + 1:i0 + 6].all() and not c["a_window"].iloc[i0 + 6]
    row = c.iloc[i0 + 1]
    assert row["a_fund"] and row["a_post_ret"] and row["a_vol"]
    assert abs(d["a_post"].iloc[i0 + 1] - 0.05) < 1e-9 and d["a_volx"].iloc[i0 + 1] == 2.0


def test_cache_survives_corrupt_file(tmp_path):
    from screener import paths

    p = tmp_path / "c" / "x.json"
    assert paths.read_json(p) is None            # 없는 파일
    p.parent.mkdir()
    p.write_bytes(b"")                           # 쓰다 만 빈 파일
    assert paths.read_json(p) is None
    p.write_bytes("삼성".encode("cp949"))          # 예전 방식(cp949)으로 저장된 파일
    assert paths.read_json(p) is None
    paths.write_json(p, {"name": "삼성전자㈜ ⓢ"})
    assert paths.read_json(p) == {"name": "삼성전자㈜ ⓢ"}
    assert list(p.parent.iterdir()) == [p]       # 임시 파일이 남지 않는다
