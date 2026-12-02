"""공개 데이터 수집: 종목·시총·재무는 네이버 모바일 증권, 일봉은 야후 파이낸스. 디스크 캐시 사용."""
import io
import json
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import date
from pathlib import Path

import pandas as pd
import requests

from .paths import CACHE
H = {"User-Agent": "Mozilla/5.0"}
INDEX = {"KOSPI": "^KS11", "KOSDAQ": "^KQ11"}
SUFFIX = {"KOSPI": ".KS", "KOSDAQ": ".KQ"}


def _get(url: str, tries: int = 4):
    for i in range(tries):
        try:
            r = requests.get(url, headers=H, timeout=20)
            if r.status_code == 200:
                return r.json()
            if r.status_code == 404:
                return None
        except (requests.RequestException, ValueError):
            pass
        time.sleep(1.5 * (i + 1))
    return None


def _cached(name: str, fetch):
    """당일 캐시가 있으면 읽고, 없으면 fetch() 결과를 저장한다."""
    p = CACHE / date.today().isoformat() / name
    if p.exists():
        return json.loads(p.read_text())
    val = fetch()
    if val is not None:
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(json.dumps(val, ensure_ascii=False))
    return val


def is_excluded_name(code: str, name: str) -> bool:
    """스팩·우선주 제외. 보통주 코드는 0으로 끝난다."""
    return "스팩" in name or not code.endswith("0")


def universe(min_mktcap: float) -> pd.DataFrame:
    """시총 하한 이상 보통주. 거래정지·ETF·ETN·스팩·우선주 제외."""
    def fetch():
        rows = []
        for mkt in INDEX:
            page = 1
            while True:
                j = _get(f"https://m.stock.naver.com/api/stocks/marketValue/{mkt}?page={page}&pageSize=100")
                if j is None:
                    raise RuntimeError(f"{mkt} 종목 목록을 받지 못했습니다")
                stocks = j["stocks"]
                for s in stocks:
                    rows.append({
                        "code": s["itemCode"], "name": s["stockName"], "market": mkt,
                        "mktcap": int(s["marketValueRaw"]), "close": float(s["closePriceRaw"]),
                        "type": s["stockEndType"], "halted": s["tradeStopType"]["name"] != "TRADING",
                    })
                if not stocks or int(stocks[-1]["marketValueRaw"]) < min_mktcap:
                    break
                page += 1
        return rows
    df = pd.DataFrame(_cached(f"universe_{int(min_mktcap)}.json", fetch))
    keep = (
        (df["type"] == "stock") & ~df["halted"] & (df["mktcap"] >= min_mktcap)
        & ~df.apply(lambda r: is_excluded_name(r["code"], r["name"]), axis=1)
    )
    return df[keep].drop(columns=["type", "halted"]).reset_index(drop=True)


def ohlcv(symbol: str, years: int = 5) -> pd.DataFrame | None:
    """야후 일봉. symbol 예: 005930.KS, ^KS11"""
    def fetch():
        j = _get(f"https://query1.finance.yahoo.com/v8/finance/chart/{requests.utils.quote(symbol)}"
                 f"?range={years}y&interval=1d")
        try:
            r = j["chart"]["result"][0]
            q = r["indicators"]["quote"][0]
            return {"t": r["timestamp"], **{k: q[k] for k in ("open", "high", "low", "close", "volume")}}
        except (TypeError, KeyError, IndexError):
            return None
    j = _cached(f"px_{years}y_{symbol.replace('^', 'IDX_')}.json", fetch)
    if j is None:
        return None
    df = pd.DataFrame(j)
    df.index = (pd.to_datetime(df.pop("t"), unit="s") + pd.Timedelta(hours=9)).dt.normalize()
    df.index.name = "date"
    df = df.dropna(subset=["close"])
    df = df[~df.index.duplicated(keep="last")]
    return df.astype(float)


def ohlcv_many(symbols: list[str], years: int = 5, workers: int = 4) -> dict[str, pd.DataFrame]:
    with ThreadPoolExecutor(workers) as ex:
        res = list(ex.map(lambda s: ohlcv(s, years), symbols))
    return {s: d for s, d in zip(symbols, res) if d is not None and len(d)}


def _num(x):
    try:
        return float(str(x).replace(",", ""))
    except ValueError:
        return None


def parse_fundamentals(j: dict) -> dict:
    """네이버 분기 재무 응답에서 실적 확정 분기만 뽑아 요약한다."""
    info = j["financeInfo"]
    keys = sorted(t["key"] for t in info["trTitleList"] if t["isConsensus"] == "N")
    rows = {r["title"]: r["columns"] for r in info["rowList"]}

    def series(title):
        return [_num(rows.get(title, {}).get(k, {}).get("value")) for k in keys]

    op, debt, bps, sales = series("영업이익"), series("부채비율"), series("BPS"), series("매출액")
    out = {"quarter": keys[-1] if keys else None, "op_latest": None, "op_yoy": None, "op_prev": None,
           "sales_yoy": None, "op_ttm": None, "debt_ratio": None, "bps": None}
    if not keys:
        return out
    out["op_latest"] = op[-1]
    out["debt_ratio"] = debt[-1]
    out["bps"] = bps[-1]
    if len(op) >= 4 and all(v is not None for v in op[-4:]):
        out["op_ttm"] = sum(op[-4:])
    prev = str(int(keys[-1]) - 100)  # 전년 동기
    if prev in keys:
        base, sbase = op[keys.index(prev)], sales[keys.index(prev)]
        out["op_prev"] = base
        if base and base > 0 and op[-1] is not None:
            out["op_yoy"] = op[-1] / base - 1
        if sbase and sbase > 0 and sales[-1] is not None:
            out["sales_yoy"] = sales[-1] / sbase - 1
    return out


def fundamentals(code: str) -> dict | None:
    j = _cached(f"fin_{code}.json", lambda: _get(f"https://m.stock.naver.com/api/stock/{code}/finance/quarter"))
    try:
        return parse_fundamentals(j)
    except (TypeError, KeyError):
        return None


def fundamentals_many(codes: list[str], workers: int = 4) -> pd.DataFrame:
    with ThreadPoolExecutor(workers) as ex:
        res = list(ex.map(fundamentals, codes))
    return pd.DataFrame([{"code": c, **(r or {})} for c, r in zip(codes, res)]).set_index("code")
