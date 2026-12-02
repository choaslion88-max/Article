"""일봉(open/high/low/close/volume) 한 종목에 대한 지표 계산."""
import numpy as np
import pandas as pd


def wilder(s: pd.Series, n: int) -> pd.Series:
    return s.ewm(alpha=1 / n, adjust=False, min_periods=n).mean()


def atr(df: pd.DataFrame, n: int = 14) -> pd.Series:
    pc = df["close"].shift(1)
    tr = pd.concat(
        [df["high"] - df["low"], (df["high"] - pc).abs(), (df["low"] - pc).abs()], axis=1
    ).max(axis=1)
    tr[pc.isna()] = np.nan
    return wilder(tr, n)


def rsi(close: pd.Series, n: int = 14) -> pd.Series:
    d = close.diff()
    up = wilder(d.clip(lower=0), n)
    dn = wilder((-d).clip(lower=0), n)
    out = 100 - 100 / (1 + up / dn)
    return out.where(dn > 0, 100.0).where(up.notna())


def add_indicators(df: pd.DataFrame) -> pd.DataFrame:
    df = df.copy()
    c, v = df["close"], df["volume"]
    df["adv20"] = (c * v).rolling(20).mean()
    df["atr_pct"] = atr(df) / c
    df["ret5"] = c.pct_change(5)
    df["ret20"] = c.pct_change(20)
    df["ma20"] = c.rolling(20).mean()
    df["ma120"] = c.rolling(120).mean()
    df["disparity20"] = c / df["ma20"] * 100
    df["vol_ratio"] = v.rolling(5).mean() / v.rolling(60).mean()
    df["rsi14"] = rsi(c)
    df["age"] = np.arange(1, len(df) + 1)  # 보유한 시세 이력 길이(거래일)
    return df


def market_uptrend(index_close: pd.Series) -> pd.Series:
    """지수 종가 > 20일선, 20일선 > 60일선."""
    ma20 = index_close.rolling(20).mean()
    ma60 = index_close.rolling(60).mean()
    return (index_close > ma20) & (ma20 > ma60)
