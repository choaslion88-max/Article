"""장 운영시간 / 장중 거래량 환산.

장중에 받은 일봉의 당일 거래량은 '지금까지' 누적분이라 돌파 거래량(평균 대비 배수)이 과소평가된다.
경과 시간 비율로 하루 전체 거래량을 추정한다. 거래량은 장 시작·마감에 몰리는 U자형이라
선형 비례 대신 아래의 누적 거래량 곡선(경과시간 비율 → 누적 거래량 비율)을 사용한다.
"""
from __future__ import annotations

import datetime as dt

import numpy as np

# (경과시간 비율, 누적 거래량 비율) — 일반적인 U자형 장중 거래량 분포 근사
_PROFILE_T = [0.0, 0.05, 0.15, 0.30, 0.50, 0.70, 0.85, 0.95, 1.0]
_PROFILE_V = [0.0, 0.10, 0.22, 0.36, 0.52, 0.67, 0.80, 0.90, 1.0]

SESSIONS = {  # (시작, 종료) 현지 시각
    "KR": (dt.time(9, 0), dt.time(15, 30)),
    "US": (dt.time(9, 30), dt.time(16, 0)),
}


def _us_dst(d: dt.date) -> bool:
    """미국 서머타임: 3월 둘째 일요일 ~ 11월 첫째 일요일."""
    def nth_sunday(year, month, n):
        first = dt.date(year, month, 1)
        return first + dt.timedelta(days=(6 - first.weekday()) % 7 + 7 * (n - 1))
    return nth_sunday(d.year, 3, 2) <= d < nth_sunday(d.year, 11, 1)


def local_now(region: str, now_utc: dt.datetime | None = None) -> dt.datetime:
    now_utc = now_utc or dt.datetime.now(dt.timezone.utc)
    if region == "KR":
        return (now_utc + dt.timedelta(hours=9)).replace(tzinfo=None)
    et = now_utc - dt.timedelta(hours=5)
    if _us_dst(et.date()):
        et = now_utc - dt.timedelta(hours=4)
    return et.replace(tzinfo=None)


def region_of(market: str) -> str:
    return "US" if market == "US" else "KR"


def elapsed_fraction(region: str, now_utc: dt.datetime | None = None) -> float | None:
    """장중이면 경과 비율(0~1), 장 시작 전/마감 후/주말이면 None."""
    now = local_now(region, now_utc)
    if now.weekday() >= 5:
        return None
    start, end = SESSIONS[region]
    s = dt.datetime.combine(now.date(), start)
    e = dt.datetime.combine(now.date(), end)
    if not (s <= now < e):
        return None
    return (now - s).total_seconds() / (e - s).total_seconds()


def volume_fraction(time_frac: float) -> float:
    return float(np.interp(time_frac, _PROFILE_T, _PROFILE_V))


def intraday_factor(region: str, last_bar_date, now_utc: dt.datetime | None = None) -> float | None:
    """마지막 일봉이 '오늘 장중' 데이터면 누적 거래량 비율(예: 0.52)을 반환, 아니면 None."""
    frac = elapsed_fraction(region, now_utc)
    if frac is None:
        return None
    today = local_now(region, now_utc).date()
    try:
        d = last_bar_date.date() if hasattr(last_bar_date, "date") else last_bar_date
    except Exception:  # noqa: BLE001
        return None
    if d != today:
        return None
    return max(volume_fraction(frac), 0.05)


def market_status_text(now_utc: dt.datetime | None = None) -> str:
    parts = []
    for region, label in (("KR", "국장"), ("US", "미장")):
        f = elapsed_fraction(region, now_utc)
        parts.append(f"{label} {'장중 ' + format(f, '.0%') + ' 경과' if f is not None else '장 마감/휴장'}")
    return " · ".join(parts)


def data_stamp(region: str, last_bar_date, fetched_at=None) -> str:
    """데이터 기준 시각 표시: '11-30 장중 · 14:05 조회' / '11-27 종가 · 09:10 조회'"""
    fetched_at = fetched_at or dt.datetime.now()
    try:
        d = last_bar_date.date() if hasattr(last_bar_date, "date") else last_bar_date
        partial = intraday_factor(region, last_bar_date) is not None
        return f"{d:%m-%d} {'장중' if partial else '종가'} · {fetched_at:%H:%M} 조회"
    except Exception:  # noqa: BLE001
        return f"{fetched_at:%H:%M} 조회"
