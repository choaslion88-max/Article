import os, sys
import numpy as np, pandas as pd
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import screener

# 2026-11-11 ~ 11-30 실제 일봉 (Open, High, Low, Close, Volume)
KOSPI = [(5209.71, 5377.99, 5207.44, 5375.36, 234700), (5385.94, 5458.84, 5293.05, 5342.73, 244800),
         (5452.41, 5504.44, 5259.09, 5290.53, 247800), (5305.40, 5327.99, 5069.83, 5100.50, 221300),
         (5008.09, 5084.06, 4957.00, 4968.48, 194000), (5098.82, 5133.14, 4943.17, 5067.44, 219100),
         (5090.04, 5137.89, 4963.61, 5137.89, 195700), (4928.51, 4971.31, 4831.69, 4869.96, 206700),
         (4734.90, 4759.88, 4586.80, 4708.54, 218600), (4880.16, 5065.74, 4880.16, 5006.03, 194100),
         (4809.00, 4823.36, 4672.55, 4697.51, 205400), (4745.10, 4817.77, 4704.65, 4711.21, 171000),
         (4728.80, 4922.94, 4682.43, 4915.68, 187600), (5012.87, 5221.17, 5012.87, 5221.17, 232091)]
KOSDAQ = [(668.48, 705.10, 668.48, 705.10, 411900), (703.22, 711.86, 687.40, 696.53, 466000),
          (705.96, 725.81, 697.69, 699.66, 455500), (705.88, 708.34, 664.98, 665.65, 446400),
          (656.82, 665.79, 649.62, 650.06, 467100), (664.93, 674.30, 646.31, 662.81, 462800),
          (668.31, 684.81, 650.39, 684.81, 398800), (660.98, 665.15, 642.13, 645.68, 421800),
          (634.93, 645.93, 618.74, 635.45, 405900), (654.31, 670.95, 652.21, 665.88, 441900),
          (654.21, 658.67, 641.08, 650.64, 441500), (658.46, 673.57, 654.80, 655.71, 416800),
          (664.52, 710.90, 664.52, 708.99, 520300), (721.90, 736.55, 716.02, 736.55, 500122)]


def frame(rows, top):
    pre_c = np.linspace(top, rows[0][3] * 1.02, 220)               # 앞쪽은 하락 추세 (최근 구간보다 높게)
    pre = [(x, x * 1.005, x * 0.995, x, rows[0][4]) for x in pre_c]
    data = pre + rows
    idx = pd.bdate_range(end="2026-11-30", periods=len(data))
    return pd.DataFrame(data, columns=["Open", "High", "Low", "Close", "Volume"], index=idx)


def rs(df, mode, **kw):
    r = screener.rally_status(df, mode, **kw)
    return None if r is None else {k: r[k] for k in ("kind", "day", "ftd_ago") if k in r}


def test_modes_explain_kospi_kosdaq_split():
    ks, kq = frame(KOSPI, 6500), frame(KOSDAQ, 950)
    # 최저 종가 기준: 코스피 11-25 종가(4697.51)가 11-23 종가(4708.54) 아래 → 리셋 / 코스닥은 유지
    assert rs(ks, "close") == {"kind": "rally", "day": 3}
    assert rs(kq, "close") == {"kind": "ftd", "day": 4, "ftd_ago": 1}
    # 반등 직전 최저 장중저가 기준: 둘 다 11-23 저점을 지킴 → 11-27 팔로스루
    assert rs(ks, "bottom_low") == {"kind": "ftd", "day": 4, "ftd_ago": 1}
    assert rs(kq, "bottom_low") == {"kind": "ftd", "day": 4, "ftd_ago": 1}
    # 반등 1일째(11-24) 장중저가 기준: 둘 다 11-25 이탈 → 11-26이 새 1일째.
    # 코스피는 11-27 장중저가(4682.43)가 11-26 저가(4704.65)를 또 이탈 → 상승 마감한 11-27이 새 1일째 → 11-30은 2일째
    assert rs(ks, "day1_low") == {"kind": "rally", "day": 2}
    assert rs(kq, "day1_low") == {"kind": "rally", "day": 3}


def test_missing_volume_blocks_ftd():
    kq = frame(KOSDAQ, 950)
    kq.iloc[-2, kq.columns.get_loc("Volume")] = np.nan          # 팔로스루 날(11-27) 거래량 결측
    r = screener.rally_status(kq, "close")
    assert r["kind"] == "rally" and r["vol_blocked"] >= 1        # 가격 조건 충족해도 확정 금지
    kq2 = frame(KOSDAQ, 950)
    kq2["Volume"] = 0.0                                          # 거래량 전체 없음
    assert screener.rally_status(kq2, "close")["kind"] == "rally"
    md = screener.market_direction(kq2)
    assert not md["buy_ok"] and md["dist"] is None and "거래량" in md["state"]


def test_partial_bar_not_confirmed():
    kq = frame(KOSDAQ, 950).iloc[:-1]                            # 11-27(+8.1%)이 '오늘 장중'인 상황
    assert rs(kq, "close")["kind"] == "ftd"
    r = screener.rally_status(kq, "close", partial_last=True)
    assert r["kind"] == "rally" and r["pending"]                  # 장 마감 전에는 후보로만


def _after_ftd(extra):
    base = KOSDAQ[:-1]                                           # 11-27 팔로스루까지
    return frame(base + extra, 950)


def test_distribution_after_ftd_invalidates():
    rows, prev_v, px = [], 520300, 708.99
    for i in range(5):                                           # 하락 + 거래량 증가 5일 = 분배일 5일
        px *= 0.995 if i % 2 == 0 else 1.002
        prev_v = prev_v * (1.05 if i % 2 == 0 else 0.9)
        rows.append((px, px * 1.004, px * 0.996, px, prev_v))
    r = screener.rally_status(_after_ftd(rows), "close")
    assert r["kind"] == "ftd" and r["dist_after"] == 3           # 아직 3일 → 유지
    more = []
    for i in range(4):
        px *= 0.996 if i % 2 == 0 else 1.002
        prev_v = prev_v * (1.08 if i % 2 == 0 else 0.92)
        more.append((px, px * 1.004, px * 0.996, px, prev_v))
    r2 = screener.rally_status(_after_ftd(rows + more), "close")
    assert r2["kind"] == "failed" and r2["dist_after"] >= 5     # 5일 이상 → 무효
    md = screener.market_direction(_after_ftd(rows + more))
    assert not md["buy_ok"] and "무효" in md["state"]


def test_undercut_after_ftd_invalidates():
    crash = [(620.0, 625.0, 600.0, 605.0, 600000)]               # 반등 저점(종가 635.45, 장중 618.74) 아래로 마감
    for mode in ("close", "bottom_low", "day1_low"):
        r = screener.rally_status(_after_ftd(crash), mode)
        assert r is None or r["kind"] != "ftd", (mode, r)


def test_uptrend_invalidated_by_distribution():
    n = 260
    idx = pd.bdate_range(end="2026-11-30", periods=n)
    c = np.linspace(100, 160, n)
    v = np.full(n, 1e6)
    for j in range(n - 24, n, 4):                                # 최근 25일 중 6일 분배일
        c[j] = c[j - 1] * 0.99
        v[j] = v[j - 1] * 1.3
    df = pd.DataFrame({"Close": c, "Low": c * 0.99, "Volume": v}, index=idx)
    md = screener.market_direction(df)
    assert md["dist"] >= 6 and md["state"] != "상승 추세"
    df2 = pd.DataFrame({"Close": np.linspace(100, 160, n), "Low": np.linspace(99, 158, n), "Volume": 1e6}, index=idx)
    assert screener.market_direction(df2)["state"] == "상승 추세"
