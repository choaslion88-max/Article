import os, sys, datetime as dt
import numpy as np, pandas as pd
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import session, buypoint
from test_buypoint import base_then

UTC = dt.timezone.utc


def test_kr_session():
    # 2026-11-30(월) 03:15 UTC = 12:15 KST → 장중 50% 경과
    now = dt.datetime(2026, 11, 30, 3, 15, tzinfo=UTC)
    assert abs(session.elapsed_fraction("KR", now) - 0.5) < 0.01
    assert abs(session.intraday_factor("KR", pd.Timestamp("2026-11-30"), now) - 0.52) < 0.01
    assert session.intraday_factor("KR", pd.Timestamp("2026-11-27"), now) is None   # 지난 봉
    assert session.elapsed_fraction("KR", dt.datetime(2026, 11, 30, 7, 0, tzinfo=UTC)) is None  # 16시 마감 후
    assert session.elapsed_fraction("KR", dt.datetime(2026, 11, 28, 3, 0, tzinfo=UTC)) is None  # 토요일


def test_us_session_dst():
    # 7월(서머타임): 14:30 UTC = 10:30 ET
    assert session.elapsed_fraction("US", dt.datetime(2026, 7, 15, 14, 30, tzinfo=UTC)) is not None
    # 12월(표준시): 14:00 UTC = 09:00 ET → 개장 전
    assert session.elapsed_fraction("US", dt.datetime(2026, 12, 1, 14, 0, tzinfo=UTC)) is None
    assert session.elapsed_fraction("US", dt.datetime(2026, 12, 1, 15, 0, tzinfo=UTC)) is not None


def test_intraday_volume_projection():
    # 돌파일=오늘, 장중 절반 시점 거래량 0.8배 → 하루 예상 0.8/0.52 ≈ 1.54배 → 매수 구간
    df = base_then([102], vol_mult=0.8)
    df.index = pd.bdate_range(end="2026-11-30", periods=len(df))
    now = dt.datetime(2026, 11, 30, 3, 15, tzinfo=UTC)
    assert buypoint.analyze(df, "KR", now_utc=now)["bp_status"] == "매수 구간"
    after = dt.datetime(2026, 11, 30, 8, 0, tzinfo=UTC)          # 마감 후엔 환산 안 함
    assert buypoint.analyze(df, "KR", now_utc=after)["bp_status"] == "돌파(거래량 부족)"


def test_rs_line():
    idx = pd.bdate_range(end="2026-11-27", periods=300)
    bench = pd.Series(np.linspace(100, 60, 300), index=idx)       # 지수 하락
    stock = pd.Series(np.r_[np.linspace(100, 120, 200), np.linspace(120, 105, 100)], index=idx)
    assert buypoint.rs_line_flag(stock, bench) == "선행★"        # 주가는 고점 아래, RS선은 신고가
    assert buypoint.rs_line_flag(stock, pd.Series(np.linspace(60, 100, 300), index=idx)) == ""
