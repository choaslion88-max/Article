"""주도주 스크리너의 규칙을 정한 검증 (재현용).      실행:  python leader_bt.py

무엇을 확인하나
  1. RS 구간별로 이후 수익이 달랐나                      (국장 · 미장)
  2. '그때 이미 발표돼 있던' 실적 성장이 더해 주는 게 있나   (미장: SEC 공시 분기 EPS / 국장: 직전 회계연도 EPS)
  3. 매달 갈아타는 포트폴리오로 굴렸을 때 연 수익률·낙폭
  4. 같은 종목을 사고 파는 규칙만 바꿨을 때 (-7%/+20%, 그냥 보유, RS 70 미만 매도 …)

미래 정보를 쓰지 않으려고 한 것
  · 대상 종목: '지금' 상위 종목이 아니라 '그 시점' 상위 종목 — 미장은 그 시점 50일 평균 거래대금 상위 500,
    국장은 그 시점 추정 시가총액(지금 시가총액 × 그때 주가 ÷ 지금 주가) 상위 300 중 거래대금 10억원 이상
  · 실적: 미장은 공시일(filed) 기준, 국장은 결산 후 95일 지난 것만
남아 있는 편향: 지금 상장돼 있는 종목만 쓴다(상장폐지·S&P 1500 편출 종목 제외) → 실제보다 좋게 나온다.
처음 실행하면 가격 약 4,000종목(6분)·SEC 공시 1,500종목(12분)을 받는다. 다시 실행하면 저장분을 쓴다.
"""
from __future__ import annotations

import datetime as dt
import time

import numpy as np
import pandas as pd

import backtest
import catalyst as cat
import screener
import universe
import ydata

US_TOP, KR_TOP = 500, 300
KR_MIN_VALUE = 1e9
COST = 0.005                      # 갈아탄 비중 × 왕복 0.5%
SPLIT = "2024-12-01"              # 앞 절반 / 최근 2년
US_GOOD = ("25~50%", "50~100%", "100%↑", "흑자 전환")
KR_GOOD = ("25~100%", "100%↑", "흑자 전환")
RSB = (("RS 1~49", 0, 50), ("RS 50~69", 50, 70), ("RS 70~79", 70, 80), ("RS 80~89", 80, 90), ("RS 90~94", 90, 95),
       ("RS 95~99", 95, 100))
q = lambda m: None  # noqa: E731


# ---------------------------------------------------------------- 자료
def candidates():
    kr = universe.load_kr(5000, log=q)
    us = universe.load_us(True, log=q)
    seen = {u["ticker"] for u in us}
    us += [u for u in universe.load_us_ext(True, True, log=q) if u["ticker"] not in seen]
    return kr, us


def kr_caps():
    """지금 시가총액 (네이버 시총 순위)."""
    import requests
    caps = {}
    for mk in ("KOSPI", "KOSDAQ"):
        for page in range(1, 40):
            r = requests.get(universe.NAVER_MV_URL.format(market=mk, page=page), timeout=10, headers={"User-Agent": "Mozilla/5.0"})
            r.raise_for_status()
            st = r.json().get("stocks") or []
            for s in st:
                code = str(s.get("itemCode", ""))
                if s.get("stockEndType") == "stock" and code.isdigit() and code.endswith("0"):
                    caps[f"{code}{'.KS' if mk == 'KOSPI' else '.KQ'}"] = (float(str(s.get("marketValue", "0")).replace(",", "") or 0), mk)
            if len(st) < 100:
                break
    return caps


def frames(prices, tickers):
    close = pd.DataFrame({t: prices[t]["Close"].astype(float) for t in tickers}).sort_index()
    close = close[close.notna().sum(axis=1) > len(tickers) * 0.3].ffill(limit=5)
    get = lambda k: pd.DataFrame({t: prices[t][k].astype(float) for t in tickers}).reindex(close.index)  # noqa: E731
    return close, get("Open"), get("High"), get("Low"), get("Volume")


def build(close, vol, pick, market_ok):
    """매달 말 대상 종목과 RS, 이후 수익. pick(i) → 그 날의 대상 티커. 반환 (관측 DataFrame, {날짜: RS Series})"""
    raw = (0.4 * (close / close.shift(63)) + 0.2 * (close / close.shift(126)) + 0.2 * (close / close.shift(189))
           + 0.2 * (close / close.shift(252)) - 1)
    val50 = (close * vol).rolling(50).mean()
    rows, rsp = [], {}
    for d in close.groupby([close.index.year, close.index.month]).tail(1).index:
        i = close.index.get_loc(d)
        if i < 260:
            continue
        uni = pick(i, raw.iloc[i], val50.iloc[i])
        rs = (raw.iloc[i][uni].rank(pct=True) * 99).clip(1, 99)
        df = pd.DataFrame({"rs": rs})
        for h, lab in ((21, "f1m"), (63, "f3m"), (126, "f6m")):
            df[lab] = (close.iloc[i + h][uni] / close.iloc[i][uni] - 1) if i + h < len(close) else np.nan
            df["x" + lab] = df[lab] - df[lab].mean()                 # 같은 날 대상 평균 대비
        df["date"], df["i"] = d, i
        df["mok"] = [market_ok(t, d) for t in df.index]
        rsp[d] = rs
        rows.append(df.reset_index(names="ticker"))
    return pd.concat(rows, ignore_index=True), rsp


def sec_eps(us):
    """미장: 공시(10-Q·10-K)마다 '이번 기간 EPS'와 같은 공시 안의 '전년 같은 기간 EPS' — 공시일 기준이라 미래 정보 없음,
    같은 공시 안의 값끼리 비교하므로 주식 분할이 있어도 같은 기준."""
    cik = cat.cik_map(None)
    rows = []
    for u in us:
        c = cik.get(u["ticker"].upper())
        if not c:
            continue
        facts = []
        for tag in ("EarningsPerShareDiluted", "EarningsPerShareBasic"):
            try:
                js = cat._sec_get(f"https://data.sec.gov/api/xbrl/companyconcept/CIK{c:010d}/us-gaap/{tag}.json", None, as_json=True)
            except Exception:  # noqa: BLE001
                js = None
            facts = ((js or {}).get("units") or {}).get("USD/shares", [])
            if facts:
                break
        by = {}
        for f in facts:
            if f.get("form") not in ("10-Q", "10-K") or not f.get("start") or not f.get("end") or not f.get("filed"):
                continue
            try:
                s, e, fd = (dt.date.fromisoformat(f[k]) for k in ("start", "end", "filed"))
            except ValueError:
                continue
            if fd >= dt.date(2021, 6, 1):
                by.setdefault((f["accn"], f["form"], fd), []).append((s, e, float(f["val"])))
        for (_, form, fd), fs in by.items():
            lo, hi = (80, 100) if form == "10-Q" else (350, 380)
            per = [x for x in fs if lo <= (x[1] - x[0]).days <= hi]
            if not per:
                continue
            cur = max(per, key=lambda x: x[1])
            prev = [x for x in per if 350 <= (cur[1] - x[1]).days <= 380]
            if prev and (fd - cur[1]).days <= 150:
                rows.append({"ticker": u["ticker"], "filed": pd.Timestamp(fd), "eps": cur[2], "eps_prev": prev[0][2]})
    return pd.DataFrame(rows).sort_values(["ticker", "filed"]).reset_index(drop=True)


def us_growth(P, E):
    by = {t: g for t, g in E.groupby("ticker")}

    def bucket(t, d):
        e = by.get(t)
        if e is None:
            return "자료 없음"
        i = int(np.searchsorted(e["filed"].values, np.datetime64(d), side="right")) - 1
        if i < 0 or (d - e["filed"].iloc[i]).days > 100:
            return "자료 없음"
        cur, prev = e["eps"].iloc[i], e["eps_prev"].iloc[i]
        if prev > 0 and cur > 0:
            g = cur / prev - 1
            return "감소" if g < 0 else "0~25%" if g < 0.25 else "25~50%" if g < 0.5 else "50~100%" if g < 1 else "100%↑"
        return "흑자 전환" if prev <= 0 < cur else "적자" if cur <= 0 else "자료 없음"
    return [bucket(t, d) for t, d in zip(P["ticker"], P["date"])]


def kr_growth(P):
    """국장: 직전 회계연도 EPS 증가율 (Yahoo 연간 재무, 결산 후 95일 지난 것만 사용)."""
    eps = {}
    for t in sorted(P["ticker"].unique()):
        try:
            a = ydata.statements(t)["a"]
        except Exception:  # noqa: BLE001
            continue
        if a is None or a.empty:
            continue
        for k in ("Diluted EPS", "Basic EPS", "Net Income Common Stockholders", "Net Income"):
            if k in a.index:
                s = pd.to_numeric(a.loc[k], errors="coerce").dropna().sort_index()
                if len(s) >= 2:
                    eps[t] = s
                    break

    def bucket(t, d):
        s = eps.get(t)
        if s is None:
            return "자료 없음"
        av = s[s.index + pd.Timedelta(days=95) <= d]
        if len(av) < 2 or (d - av.index[-1]).days > 480:
            return "자료 없음"
        cur, prev = av.iloc[-1], av.iloc[-2]
        if prev > 0 and cur > 0:
            g = cur / prev - 1
            return "감소" if g < 0 else "0~25%" if g < 0.25 else "25~100%" if g < 1 else "100%↑"
        return "흑자 전환" if prev <= 0 < cur else "적자"
    return [bucket(t, d) for t, d in zip(P["ticker"], P["date"])]


# ---------------------------------------------------------------- 표
def line(s, col="xf3m"):
    m = s.groupby("date")[col].mean()
    r = s[col[1:]]
    return (f"관측 {len(s):6d} · 대상 평균 대비 {s[col].mean():+6.2%} · 절대 {r.mean():+6.2%} · 플러스 {(r > 0).mean():.0%}"
            f" · 평균보다 나은 종목 {(s[col] > 0).mean():.0%} · 이긴 달 {(m > 0).mean():.0%}")


def table(P, title, key=None, order=None, col="xf3m"):
    D = P[P[col].notna()]
    print(f"\n== {title}  [{col[2:]} 뒤]")
    if key is None:
        for lab, lo, hi in RSB:
            s = D[(D["rs"] >= lo) & (D["rs"] < hi)]
            if len(s):
                print(f"  {lab:>9s}: {line(s, col)}")
    else:
        for b in order:
            s = D[D[key] == b]
            if len(s) >= 30:
                print(f"  {b:>10s}: {line(s, col)}")


def sim(P, mask, name, start=None, cash=None):
    """매달 말 조건에 맞는 종목을 같은 금액씩 → 한 달 뒤 다시 고름."""
    D = P[P["f1m"].notna()]
    if start is not None:
        D = D[D["date"] >= start]
    rets, prev, nh = [], set(), []
    for d, g in D.groupby("date"):
        s = g[mask(g)]
        if len(s) < 3 or (cash is not None and cash(g)):
            rets.append((d, 0.0))
            prev = set()
            continue
        held = set(s["ticker"])
        rets.append((d, s["f1m"].mean() - (1 - len(held & prev) / len(held)) * COST))
        prev = held
        nh.append(len(held))
    r = pd.Series(dict(rets)).sort_index()
    eq = (1 + r).cumprod()
    by = r.groupby(r.index.year).apply(lambda x: (1 + x).prod() - 1)
    print(f"  {name:40s} 연 {eq.iloc[-1] ** (12 / len(r)) - 1:+6.1%} · 최대 낙폭 {(eq / eq.cummax() - 1).min():6.1%}"
          f" · 플러스인 달 {(r > 0).mean():.0%} · 평균 {np.mean(nh) if nh else 0:.0f}종목 | " + " ".join(f"{y}:{v:+.0%}" for y, v in by.items()))


def exits(P, rsp, fr, bench_of, title, lo=90, hi=100):
    """같은 종목(매달 말 RS lo~hi)을 다음날 시가에 사서, 파는 규칙만 다르게."""
    close, opn, high, low, _ = fr
    dates = sorted(rsp)

    def fixed(o, h, l, c, i, stop, target, hold):
        entry = o[i]
        last = min(i + hold, len(c) - 1)
        for j in range(i, last + 1):
            if not np.isfinite(c[j]):
                continue
            if j > i:
                if stop is not None and o[j] <= entry * (1 - stop):
                    return o[j] / entry - 1, j - i
                if target is not None and o[j] >= entry * (1 + target):
                    return o[j] / entry - 1, j - i
            if stop is not None and l[j] <= entry * (1 - stop):
                return -stop, j - i
            if target is not None and h[j] >= entry * (1 + target):
                return target, j - i
        k = last
        while k > i and not np.isfinite(c[k]):
            k -= 1
        return c[k] / entry - 1, k - i
    rules = (("그냥 3개월 보유", None, None, 63), ("손절 -7% / 익절 +20% / 60일 (CAN SLIM)", 0.07, 0.20, 60),
             ("손절 -7% 만 / 3개월", 0.07, None, 63), ("익절 +20% 만 / 3개월", None, 0.20, 63),
             ("손절 -15% 만 / 3개월", 0.15, None, 63), ("그냥 6개월 보유", None, None, 126))
    out = []
    sel = P[(P["rs"] >= lo) & (P["rs"] < hi)]
    for t, d, i in zip(sel["ticker"], sel["date"], sel["i"]):
        o, h, l, c = opn[t].values, high[t].values, low[t].values, close[t].values
        if i + 1 >= len(c) or not np.isfinite(o[i + 1]) or o[i + 1] <= 0:
            continue
        b = bench_of(t)

        def bret(j):
            try:
                return b["Close"].asof(close.index[j]) / b["Close"].asof(close.index[i + 1]) - 1
            except Exception:  # noqa: BLE001
                return np.nan
        for name, stop, tgt, hold in rules:
            if i + 1 + hold < len(c):
                r, days = fixed(o, h, l, c, i + 1, stop, tgt, hold)
                out.append({"rule": name, "date": d, "ret": r, "days": days, "bench": bret(i + 1 + days)})
        if i + 1 + 252 < len(c):                               # 매달 말 RS 70 미만(또는 대상에서 빠짐)이면 다음날 시가 매도
            j_exit = i + 1 + 252
            for d2 in dates:
                if d2 <= d:
                    continue
                j2 = close.index.get_loc(d2)
                if j2 >= i + 1 + 252:
                    break
                r2 = rsp[d2].get(t)
                if r2 is None or r2 < 70:
                    j_exit = j2 + 1
                    break
            px = o[j_exit] if np.isfinite(o[j_exit]) else c[j_exit]
            out.append({"rule": "매달 말 RS 70 미만이면 매도 (최대 12개월)", "date": d, "ret": px / o[i + 1] - 1,
                        "days": j_exit - i - 1, "bench": bret(j_exit)})
    R = pd.DataFrame(out)
    R["ex"] = R["ret"] - R["bench"]
    R["half"] = np.where(R["date"] < SPLIT, "앞 절반", "최근 2년")
    print(f"\n== {title} — 매달 말 다음날 시가에 매수, 파는 규칙만 다르게 (거래당, 비용 미반영)")
    for name, g in R.groupby("rule", sort=False):
        s = (f"  {name:36s} 거래 {len(g):5d} · 승률 {(g['ret'] > 0).mean():.0%} · 평균 {g['ret'].mean():+6.2%} · 중앙값 {g['ret'].median():+6.2%}"
             f" · 지수 대비 {g['ex'].mean():+6.2%} · 보유 {g['days'].mean():3.0f}일")
        for hn, hg in g.groupby("half"):
            s += f" | {hn}: 승률 {(hg['ret'] > 0).mean():.0%} 평균 {hg['ret'].mean():+.2%}"
        print(s)
    h3 = R[R["rule"] == "그냥 3개월 보유"]["ret"].sort_values(ascending=False)
    n = len(h3) // 10
    print(f"  3개월 보유 분포: +20%↑ {(h3 > 0.2).mean():.0%} · -7%↓ {(h3 < -0.07).mean():.0%} · -20%↓ {(h3 < -0.2).mean():.0%}"
          f" · 상위 10% 거래가 수익 합의 {h3.head(n).sum() / h3.sum():.0%} · 상위 10% 를 빼면 평균 {h3.iloc[n:].mean():+.2%}")


# ---------------------------------------------------------------- 실행
def main():
    t0 = time.time()
    kr, us = candidates()
    meta = {u["ticker"]: u for u in kr + us}
    print(f"후보: 국장 {len(kr)} · 미장 {len(us)} — 가격 받는 중...", flush=True)
    prices = screener.download_prices(list(meta), period="5y", log=q)
    bidx = screener.download_prices(list(universe.BENCHMARKS.values()), period="5y", log=q)
    bench = {k: bidx.get(v) for k, v in universe.BENCHMARKS.items()}
    mok = {k: backtest._market_ok_series(bench.get(k)) for k in ("KOSPI", "KOSDAQ", "US")}
    print(f"가격 {len(prices)}종목 ({time.time() - t0:.0f}s)", flush=True)

    def ok_of(mk):
        return lambda t, d: bool(mok[mk(t)].asof(d)) if len(mok[mk(t)]) else None

    # ---- 미장: 그 시점 거래대금 상위 500
    ust = [t for t in prices if meta[t]["market"] == "US" and len(prices[t]) > 300]
    fu = frames(prices, ust)
    PU, rsu = build(fu[0], fu[4], lambda i, raw, val: val[raw.notna() & val.notna()].nlargest(US_TOP).index, ok_of(lambda t: "US"))
    print("미장 SEC 공시 실적 받는 중...", flush=True)
    PU["cb"] = us_growth(PU, sec_eps(us))
    PU["c"] = PU["cb"].isin(US_GOOD)
    half = PU["date"] < SPLIT
    print(f"\n################ 미장 — 그 시점 거래대금 상위 {US_TOP} · {PU['date'].min().date()} ~ {PU['date'].max().date()}")
    table(PU, "RS 구간별")
    table(PU[half], "RS 구간별 — 앞 절반")
    table(PU[~half], "RS 구간별 — 최근 2년")
    table(PU, "공시된 EPS 전년 대비 증가율별", "cb", ("감소", "0~25%", "25~50%", "50~100%", "100%↑", "흑자 전환", "적자", "자료 없음"))
    for lo, hi, lab in ((90, 100, "RS 90↑"), (80, 90, "RS 80~89"), (0, 80, "RS 80 미만")):
        table(PU[(PU["rs"] >= lo) & (PU["rs"] < hi)].assign(k=lambda x: np.where(x["c"], "실적 성장", "성장 아님")),
              f"{lab} 안에서 실적 성장 여부", "k", ("실적 성장", "성장 아님"))
    print("\n== 미장 포트폴리오 (매달 갈아탐, 비용 반영)")
    sim(PU, lambda g: g["rs"] >= 0, "대상 전체")
    sim(PU, lambda g: g["rs"] >= 90, "RS 90↑ 만")
    sim(PU, lambda g: g["c"], "실적 성장만 (EPS +25%↑·흑자 전환)")
    sim(PU, lambda g: (g["rs"] >= 90) & g["c"], "RS 90↑ + 실적 성장  ← 프로그램의 규칙")
    sim(PU, lambda g: (g["rs"] >= 80) & g["c"], "RS 80↑ + 실적 성장")
    sim(PU, lambda g: (g["rs"] >= 90) & ~g["c"], "RS 90↑ 인데 실적 성장 없음")
    sim(PU, lambda g: (g["rs"] >= 90) & g["c"], "RS 90↑ + 실적 성장, 시장 약세 달은 현금", cash=lambda g: g["mok"].mean() < 0.5)
    exits(PU, rsu, fu, lambda t: bench.get("US"), "미장 RS 90↑")

    # ---- 국장: 그 시점 추정 시가총액 상위 300
    caps = kr_caps()
    krt = [t for t in prices if t in caps and caps[t][0] > 0 and len(prices[t]) > 300]
    fk = frames(prices, krt)
    capnow, lastpx = pd.Series({t: caps[t][0] for t in krt}), fk[0].ffill().iloc[-1]

    def pick_kr(i, raw, val):
        cap_t = capnow * fk[0].iloc[i] / lastpx
        return cap_t[raw.notna() & cap_t.notna() & (val >= KR_MIN_VALUE)].nlargest(KR_TOP).index
    PK, rsk = build(fk[0], fk[4], pick_kr, ok_of(lambda t: caps[t][1]))
    PK["ab"] = kr_growth(PK)
    PK["c"] = PK["ab"].isin(KR_GOOD)
    start = PK[PK["ab"] != "자료 없음"]["date"].min()
    print(f"\n################ 국장 — 그 시점 추정 시가총액 상위 {KR_TOP} · {PK['date'].min().date()} ~ {PK['date'].max().date()}")
    table(PK, "RS 구간별")
    table(PK, "RS 구간별", col="xf6m")
    G = PK[PK["date"] >= start]
    table(G, f"직전 회계연도 EPS 증가율별 ({start.date()} 이후)", "ab", ("감소", "0~25%", "25~100%", "100%↑", "흑자 전환", "적자"))
    for lo, hi, lab in ((90, 100, "RS 90↑"), (80, 95, "RS 80~94"), (0, 80, "RS 80 미만")):
        table(G[(G["rs"] >= lo) & (G["rs"] < hi)].assign(k=lambda x: np.where(x["c"], "실적 성장", "성장 아님")),
              f"{lab} 안에서 실적 성장 여부", "k", ("실적 성장", "성장 아님"))
    print("\n== 국장 포트폴리오 — RS 만 (전체 기간)")
    sim(PK, lambda g: g["rs"] >= 0, "대상 전체")
    sim(PK, lambda g: g["rs"] >= 95, "RS 95↑")
    sim(PK, lambda g: (g["rs"] >= 80) & (g["rs"] < 95), "RS 80~94")
    sim(PK, lambda g: (g["rs"] >= 80) & (g["rs"] < 95), "RS 80~94, 시장 약세 달은 현금", cash=lambda g: g["mok"].mean() < 0.5)
    print(f"\n== 국장 포트폴리오 — 실적 포함 ({start.date()} 이후)")
    sim(PK, lambda g: g["rs"] >= 0, "대상 전체", start)
    sim(PK, lambda g: (g["rs"] >= 80) & (g["rs"] < 95), "RS 80~94 만", start)
    sim(PK, lambda g: g["c"], "실적 성장만", start)
    sim(PK, lambda g: (g["rs"] >= 80) & (g["rs"] < 95) & g["c"], "RS 80~94 + 실적 성장  ← 프로그램의 규칙", start)
    sim(PK, lambda g: (g["rs"] >= 90) & g["c"], "RS 90↑ + 실적 성장", start)
    sim(PK, lambda g: (g["rs"] >= 80) & ~g["c"], "RS 80↑ 인데 실적 성장 없음", start)
    exits(PK, rsk, fk, lambda t: bench.get(caps[t][1]), "국장 RS 80~94", 80, 95)
    print(f"\n끝 ({time.time() - t0:.0f}s)")


if __name__ == "__main__":
    main()
