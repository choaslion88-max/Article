"""50일선 눌림목 매수: 지지·반등 확인 조건이 성과를 높이는지 검증 (가격 데이터만).

비교하는 그룹 (모두 라이브 timing() 과 같은 눌림목 조건을 먼저 만족)
  A. 구간만 (예전 규칙)   : 상승 추세(주가>50일선>200일선) · 50일선 상승 중 · 주가가 50일선 ~ +5% · 단기 과열 아님 · RS 70↑
  D. 지지 유지만          : A + 최근 5일 50일선 -2% 이탈 마감 없음 (bounce_at mode='support', 현재 기본값)
  E. 지지 + 반등(또는)    : D + 50일선 터치 후 상승 마감 + (양봉 또는 반등 거래량)   (mode='or')
  B. 지지 + 반등(그리고)  : D + 50일선 터치 후 상승 마감 + 양봉 + 반등 거래량        (mode='and')
  C. A 중 B 아님 / F. A 중 D 아님(지지 실패)

매매: 신호일 종가 매수 → 손절(지지선 50일선 -3%, 단 매수가 -10% 이내) / 익절 +20% / 최대 20거래일 보유.
같은 날 손절·익절 모두 닿으면 손절, 갭은 시가 체결. 비용(backtest.COSTS) 반영. 그룹마다 독립 매매(보유 중 새 신호 무시).

한계: 현재 상장 종목만(생존 편향), 전망치 이력이 없어 '추천 종목' 대신 RS 70↑ 종목으로 대신함.

실행: python em_timing_bt.py [--kr 300] [--no-us] [--period 5y]
"""
from __future__ import annotations

import argparse

import numpy as np
import pandas as pd

import backtest
import earnmom as em
import screener

HOLD = 20


def _signals(df: pd.DataFrame, rs: pd.Series | None):
    """날짜별 (구간 여부, 반등 확인 여부) — 라이브 timing() 의 눌림목 조건과 같은 계산."""
    c = df["Close"].astype(float)
    ma20, ma50, ma200 = c.rolling(20).mean(), c.rolling(50).mean(), c.rolling(200).mean()
    ma50_prev = c.rolling(50).mean().shift(10)                       # = c.iloc[-60:-10].mean()
    ret10 = c / c.shift(10) - 1
    ext20 = c / ma20 - 1
    zone = ((c > ma50) & (ma50 > ma200) & (ma50 > ma50_prev) & (c / ma50 - 1 >= 0) & (c / ma50 - 1 <= em.PULLBACK_BAND)
            & (ret10 < em.OVERHEAT_10D) & (ext20 < em.OVERHEAT_MA20))
    if rs is not None:
        zone &= rs.reindex(c.index).fillna(0) >= 70
    a = em.bounce_arrays(df)
    zone_arr = zone.to_numpy() & (np.arange(len(c)) >= 220)
    zi = np.flatnonzero(zone_arr)
    ok = {m: np.zeros(len(c), bool) for m in ("support", "or", "and")}
    why = np.full(len(c), "", dtype=object)
    for i in zi:
        for m in ok:
            ok[m][i], txt = em.bounce_at(a, int(i), mode=m)
            if m == "and":
                why[i] = "반등 확인" if ok[m][i] else _reason(txt)
    return zone_arr, ok, ma50.to_numpy(), why


def _reason(txt: str):
    for key, lab in (("눌리지 않음", "50일선 터치 전(아직 +2% 위)"), ("지지 실패", "최근 50일선 -2% 이탈 마감(지지 실패)"),
                     ("50일선 아래", "현재 50일선 아래"), ("반등 실패", "반등일 저가 이탈"),
                     ("반등 미확인", "터치했지만 양봉·거래량 반등 없음")):
        if key in txt:
            return lab
    return "기타"


def _trade(df, i, stop_px, cost):
    o, h, lo, c = (df[k].astype(float).to_numpy() for k in ("Open", "High", "Low", "Close"))
    entry = c[i]
    tgt = entry * 1.20
    last = min(i + HOLD, len(c) - 1)
    if last <= i:
        return None
    for j in range(i + 1, last + 1):
        if lo[j] <= stop_px:
            px, why = (o[j] if o[j] < stop_px else stop_px), "손절"
            break
        if h[j] >= tgt:
            px, why = (o[j] if o[j] > tgt else tgt), "익절"
            break
    else:
        j, px, why = last, c[last], "기간 만료"
    ret = (px * (1 - cost["sell"] - cost["slip"])) / (entry * (1 + cost["buy"] + cost["slip"])) - 1
    return j, ret, why


def run(prices: dict, meta: dict, bench: dict, log=print):
    rows = []
    for region in ("US", "KR"):
        tick = [t for t in prices if (meta[t]["market"] == "US") == (region == "US")]
        if not tick:
            continue
        rs = backtest._rs_rank_panel(prices, tick)
        for n, t in enumerate(tick, 1):
            df = prices[t]
            if len(df) < 260 or not {"Open", "High", "Low", "Volume"} <= set(df.columns):
                continue
            mk = meta[t]["market"]
            b = bench.get("US" if mk == "US" else mk)
            bc = None if b is None else b["Close"].astype(float)
            zone, ok, ma50, reason = _signals(df, rs[t] if t in rs else None)
            cost = backtest.COSTS[region]
            c = df["Close"].astype(float).to_numpy()
            for grp, mask in (("A. 구간만(예전 규칙)", zone),
                              ("D. 지지 유지만", zone & ok["support"]),
                              ("E. 지지+반등(양봉 또는 거래량)", zone & ok["or"]),
                              ("B. 지지+반등(양봉 그리고 거래량)", zone & ok["and"]),
                              ("C. 구간이지만 B 미확인", zone & ~ok["and"]),
                              ("F. 지지 실패만(D 의 반대)", zone & ~ok["support"])):
                free = 0
                for i in np.flatnonzero(mask):
                    if i < free:
                        continue
                    stop_px = max(ma50[i] * (1 - em.STRUCT_BUF), c[i] * (1 - em.MAX_LOSS))
                    res = _trade(df, int(i), stop_px, cost)
                    if res is None:
                        continue
                    j, ret, why = res
                    free = j + 1
                    bret = None
                    if bc is not None:
                        b0, b1 = bc.asof(df.index[i]), bc.asof(df.index[j])
                        bret = float(b1 / b0 - 1) if b0 and not np.isnan(b0) else None
                    rows.append({"그룹": grp, "사유": reason[i], "지역": region, "ticker": t, "date": df.index[i],
                                 "연도": df.index[i].year,
                                 "수익률": ret, "지수": bret, "초과": None if bret is None else ret - bret, "청산": why,
                                 "보유일": j - i})
            if n % 100 == 0:
                log(f"  {region} {n}/{len(tick)}")
    return pd.DataFrame(rows)


def summarize(tr: pd.DataFrame, by=("그룹",)):
    if tr.empty:
        return tr
    g = tr.groupby(list(by))
    return pd.DataFrame({
        "거래": g.size(), "승률": g["수익률"].apply(lambda s: (s > 0).mean()),
        "평균": g["수익률"].mean(), "중앙값": g["수익률"].median(), "지수 대비": g["초과"].mean(),
        "손절 비율": g["청산"].apply(lambda s: (s == "손절").mean()), "평균 보유일": g["보유일"].mean(),
    })


def main():
    import universe
    ap = argparse.ArgumentParser()
    ap.add_argument("--kr", type=int, default=300)
    ap.add_argument("--no-us", action="store_true")
    ap.add_argument("--period", default="5y")
    ap.add_argument("--out", default=None)
    ap.add_argument("--cache", default=None, help="가격 데이터 pickle 경로 (있으면 재사용, 없으면 저장)")
    a = ap.parse_args()
    import os
    import pickle
    if a.cache and os.path.exists(a.cache):
        with open(a.cache, "rb") as f:
            meta, prices, bench = pickle.load(f)
    else:
        uni = ([] if a.no_us else universe.load_us(True)) + (universe.load_kr(a.kr) if a.kr else [])
        meta = {u["ticker"]: u for u in uni}
        print(f"가격 다운로드 {len(meta)}종목 ({a.period})")
        prices = screener.download_prices(list(meta), period=a.period)
        bidx = screener.download_prices(list(universe.BENCHMARKS.values()), period=a.period)
        bench = {k: bidx.get(v) for k, v in universe.BENCHMARKS.items()}
        if a.cache:
            with open(a.cache, "wb") as f:
                pickle.dump((meta, prices, bench), f)
    tr = run(prices, meta, bench)
    pd.set_option("display.width", 200)
    fmt = {"승률": "{:.0%}", "평균": "{:+.2%}", "중앙값": "{:+.2%}", "지수 대비": "{:+.2%}", "손절 비율": "{:.0%}",
           "평균 보유일": "{:.1f}"}

    def show(df):
        print(df.to_string(formatters={k: v.format for k, v in fmt.items() if k in df}))
    print("\n== 전체 ==")
    show(summarize(tr))
    print("\n== 지역별 ==")
    show(summarize(tr, ("지역", "그룹")))
    print("\n== C 그룹(B 미확인) 사유별 ==")
    show(summarize(tr[tr["그룹"].str.startswith("C")], ("사유",)))
    print("\n== A 그룹을 사유별로 (같은 날 새 규칙이라면) ==")
    show(summarize(tr[tr["그룹"].str.startswith("A")], ("사유",)))
    print("\n== 연도별 지수 대비 ==")
    print(tr.pivot_table(index="연도", columns="그룹", values="초과", aggfunc="mean").map(lambda x: f"{x:+.2%}"))
    if a.out:
        tr.to_csv(a.out, index=False, encoding="utf-8-sig")


if __name__ == "__main__":
    main()
