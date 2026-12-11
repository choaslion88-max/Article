"""주도주 스크리너의 규칙을 정한 검증 (재현용).      실행:  python leader_bt.py

무엇을 확인하나
  1. RS 구간별로 이후 수익이 달랐나                      (국장 · 미장)
  2. '그때 이미 발표돼 있던' 실적 성장이 더해 주는 게 있나   (미장: SEC 공시 분기 EPS / 국장: 직전 회계연도 EPS)
  3. 매달 갈아타는 포트폴리오로 굴렸을 때 연 수익률·낙폭
  4. 같은 종목을 사고 파는 규칙만 바꿨을 때 (-7%/+20%, 그냥 보유, RS 70 미만 매도 …)
  5. 비싼 종목(최근 회계연도 이익 기준 PER 이 그 달 대상 중앙값의 몇 배인가)을 빼면 나아졌나   (국장 · 미장)
  6. [사후 확인] 고른 뒤 1년 안에 실제로 이익이 꺾인 종목은 얼마나 부진했나   (국장 · 미장)
     — '내년 이익 감소 전망 → 매수 보류'의 근거. 과거 전망치는 구할 수 없어, 전망이 맞았을 때의 차이만 볼 수 있다.
  7. 경기순환 업종이라는 이유만으로 빼면 나았나   (미장 — 업종은 지금의 Yahoo 분류, 규칙에 맞았던 종목만 조회)
  8. 규칙에 맞는 종목 안에서 매출 증가율 · 영업이익률 · 주식 수 증가(희석) · 직전 3개월 상승 폭에 따라 달랐나   (국장 · 미장)
     — 국장 '매출 감소·영업적자 → 매수 보류', '매출 +15%↑ → 우선'의 근거. 미장은 타율이 오르지 않아 표시만 한다.
     미장: SEC 공시(같은 공시 안의 올해·전년 값, 공시일 기준) / 국장: Yahoo 연간 재무(결산 후 95일 뒤부터), 금융업은 지금의 Yahoo 분류

미래 정보를 쓰지 않으려고 한 것
  · 대상 종목: '지금' 상위 종목이 아니라 '그 시점' 상위 종목 — 미장은 그 시점 50일 평균 거래대금 상위 500,
    국장은 그 시점 추정 시가총액(지금 시가총액 × 그때 주가 ÷ 지금 주가) 상위 300 중 거래대금 10억원 이상
  · 실적: 미장은 공시일(filed) 기준, 국장은 결산 후 95일 지난 것만
남아 있는 편향: 지금 상장돼 있는 종목만 쓴다(상장폐지·S&P 1500 편출 종목 제외) → 실제보다 좋게 나온다.
처음 실행하면 가격 약 4,000종목(6분)·SEC 공시 1,500종목(12분)·규칙 종목의 SEC 매출·영업이익·주식 수(15분)를 받는다.
다시 실행하면 저장분을 쓴다.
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
    같은 공시 안의 값끼리 비교하므로 주식 분할이 있어도 같은 기준.
    반환 (분기·연간 성장 표, 10-K 연간 EPS 표 — PER 계산용, 분할 조정)."""
    cik = cat.cik_map(None)
    rows, ann = [], []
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
        yearly = []
        for (_, form, fd), fs in by.items():
            lo, hi = (80, 100) if form == "10-Q" else (350, 380)
            per = [x for x in fs if lo <= (x[1] - x[0]).days <= hi]
            if not per:
                continue
            cur = max(per, key=lambda x: x[1])
            if form == "10-K" and (fd - cur[1]).days <= 150:
                yearly.append((fd, {x[1]: x[2] for x in per}))
            prev = [x for x in per if 350 <= (cur[1] - x[1]).days <= 380]
            if prev and (fd - cur[1]).days <= 150:
                rows.append({"ticker": u["ticker"], "filed": pd.Timestamp(fd), "eps": cur[2], "eps_prev": prev[0][2]})
        ann += [{"ticker": u["ticker"], "filed": pd.Timestamp(fd), "eps_a": v} for fd, v in annual_adj(yearly)]
    return (pd.DataFrame(rows).sort_values(["ticker", "filed"]).reset_index(drop=True),
            pd.DataFrame(ann, columns=["ticker", "filed", "eps_a"]).sort_values(["ticker", "filed"]).reset_index(drop=True))


def annual_adj(filings):
    """10-K 들 [(공시일, {회계연도 말: EPS})] → [(공시일, 그해 EPS — 지금의 주식 수 기준)].
    주가는 분할 조정돼 있는데 공시 당시 EPS 는 분할 전 기준이라 그대로 나누면 PER 이 틀린다(예: NVDA 10:1 분할 전 EPS 11.93 → 1.19).
    다음 해 10-K 에 다시 적힌 '전년도 EPS' 와 견주어 그 사이의 분할 비율을 찾아 뒤에서부터 곱해 맞춘다."""
    filings = sorted(filings, key=lambda x: x[0])
    cur = [(fd, m[max(m)], max(m)) for fd, m in filings]                 # (공시일, 그해 EPS, 회계연도 말)
    out, k_adj = [], 1.0
    for k in range(len(filings) - 1, -1, -1):
        if k < len(filings) - 1:
            again = filings[k + 1][1].get(cur[k][2])                       # 다음 해 공시에 다시 적힌 같은 해 EPS
            r = cur[k][1] / again if again and cur[k][1] and again * cur[k][1] > 0 else 1.0
            if r >= 1.3 or r <= 0.77:                                      # 분할(또는 병합)로 볼 만큼 다를 때만
                k_adj *= r
        out.append((filings[k][0], cur[k][1] / k_adj))
    return out[::-1]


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


def kr_annual(tickers):
    """국장: 종목별 연간 EPS (Yahoo 연간 재무 — 최근 4년)."""
    eps = {}
    for t in sorted(tickers):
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
    return eps


def kr_growth(P, eps):
    """국장: 직전 회계연도 EPS 증가율 (결산 후 95일 지난 것만 사용)."""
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


LATER = ("계속 성장", "꺾임", "아직 모름")


def us_later(P, E):
    """[사후 확인 — 그 시점에는 알 수 없음] 9~15개월 뒤 처음 나온 공시에서 EPS 가 전년 같은 기간보다 줄었거나 적자였나."""
    by = {t: g for t, g in E.groupby("ticker")}
    out = []
    for t, d in zip(P["ticker"], P["date"]):
        e = by.get(t)
        f = None if e is None else e[(e["filed"] > d + pd.Timedelta(days=270)) & (e["filed"] <= d + pd.Timedelta(days=460))]
        if f is None or not len(f):
            out.append(LATER[2])
        else:
            cur, prev = f["eps"].iloc[0], f["eps_prev"].iloc[0]
            out.append(LATER[1] if cur < prev or cur <= 0 else LATER[0])
    return out


def kr_later(P, eps):
    """[사후 확인] 그 시점에 알려진 회계연도의 '다음' 회계연도 EPS 가 줄었거나 적자였나."""
    out = []
    for t, d in zip(P["ticker"], P["date"]):
        s = eps.get(t)
        av = None if s is None else s[s.index + pd.Timedelta(days=95) <= d]
        nx = None if av is None or not len(av) else s[s.index > av.index[-1]]
        if nx is None or not len(nx) or (d - av.index[-1]).days > 480:
            out.append(LATER[2])
        else:
            out.append(LATER[1] if nx.iloc[0] < av.iloc[-1] or nx.iloc[0] <= 0 else LATER[0])
    return out


def later_report(P, rule, name):
    """규칙에 맞는 종목을 '그 뒤 실제로 이익이 꺾였나'로 나눠 본다 (P 에 later 열). 미리 알 수 없는 정보다 —
    '내년 이익 감소 전망' 종목을 매수 보류로 두는 것이 전망이 맞았을 때 얼마나 의미가 있는지 보는 용도."""
    L = P[rule(P)]
    known = L[L["later"] != LATER[2]]
    print(f"\n== {name} — [사후 확인] 그 뒤 1년 안에 실제로 이익이 꺾였나   (꺾인 비율 {(known['later'] == LATER[1]).mean():.0%} · 확인된 관측 {len(known)})")
    for lab in LATER:
        s3, s6 = L[(L["later"] == lab) & L["xf3m"].notna()], L[(L["later"] == lab) & L["xf6m"].notna()]
        if len(s3) < 20:
            continue
        m = s3.groupby("date")["xf3m"].mean()
        print(f"  {lab:>6s}: 관측 {len(s3):5d} · 3개월 대상 평균 대비 {s3['xf3m'].mean():+6.2%} · 6개월 {s6['xf6m'].mean():+6.2%}"
              f" · 3개월 플러스 {(s3['f3m'] > 0).mean():.0%} · 이긴 달 {(m > 0).mean():.0%} · 3개월 -20%↓ {(s3['f3m'] < -0.2).mean():.0%}")
    print("  포트폴리오 (매달 갈아탐, 비용 반영)")
    sim(P, rule, "규칙 전부")
    sim(P, lambda g: rule(g) & (g["later"] != LATER[1]), "  └ [사후] 이익이 꺾인 종목 제외")
    sim(P, lambda g: rule(g) & (g["later"] == LATER[1]), "  └ [사후] 이익이 꺾인 종목만")


def cyclical_report(P, rule, name):
    """경기순환 업종(quality.CYCLICAL_*)이라는 이유만으로 빼면 나았나. 업종은 '지금'의 Yahoo 분류 — 규칙에 맞았던 종목만 조회."""
    import quality
    L = P[rule(P) & P["xf3m"].notna()]
    sec = {}
    for t in sorted(L["ticker"].unique()):
        try:
            i = ydata.info(t) or {}
        except Exception:  # noqa: BLE001
            i = {}
        if i.get("sector"):
            sec[t] = (i.get("sector"), i.get("industry"))
    L = L[L["ticker"].isin(sec)].copy()
    L["sector"] = [sec[t][0] for t in L["ticker"]]
    L["cyc"] = [sec[t][0] in quality.CYCLICAL_SECTORS or sec[t][1] in quality.CYCLICAL_INDUSTRIES for t in L["ticker"]]
    print(f"\n== {name} — 경기순환 업종 여부  [3개월 뒤]   (업종을 받은 종목 {len(sec)}개)")
    for lab, s in (("경기순환 업종", L[L["cyc"]]), ("그 밖", L[~L["cyc"]]), ("  에너지", L[L["sector"] == "Energy"]),
                   ("  소재", L[L["sector"] == "Basic Materials"]),
                   ("  그 밖의 경기순환 산업", L[L["cyc"] & ~L["sector"].isin(("Energy", "Basic Materials"))])):
        if len(s) >= 20:
            m = s.groupby("date")["xf3m"].mean()
            s6 = s[s["xf6m"].notna()]
            print(f"  {lab:>14s}: 관측 {len(s):5d} · 대상 평균 대비 {s['xf3m'].mean():+6.2%} · 6개월 {s6['xf6m'].mean():+6.2%}"
                  f" · 플러스 {(s['f3m'] > 0).mean():.0%} · 이긴 달 {(m > 0).mean():.0%} · -20%↓ {(s['f3m'] < -0.2).mean():.0%}")
    print("  연도별 (경기순환 / 그 밖): " + " · ".join(
        f"{y}: {x[x['cyc']]['xf3m'].mean():+.1%} / {x[~x['cyc']]['xf3m'].mean():+.1%}" for y, x in L.groupby(L["date"].dt.year)))


# ---------------------------------------------------------------- 8) 이익의 질: 매출·영업이익률·주식 수·직전 상승 폭
REVB = ("매출 감소", "0~15%", "15~30%", "30%↑", "자료 없음")
REV_TAGS = ("RevenueFromContractWithCustomerExcludingAssessedTax", "Revenues", "SalesRevenueNet",
            "RevenueFromContractWithCustomerIncludingAssessedTax")


def sec_pair(tickers, tags, unit):
    """미장: 공시마다 (이번 기간 값, 같은 공시 안의 전년 같은 기간 값). 여러 태그는 공시별로 먼저 나온 것을 쓴다."""
    cik, out = cat.cik_map(None), {}
    for t in tickers:
        c = cik.get(t.upper())
        if not c:
            continue
        for tag in tags:
            try:
                js = cat._sec_get(f"https://data.sec.gov/api/xbrl/companyconcept/CIK{c:010d}/us-gaap/{tag}.json", None, as_json=True)
            except Exception:  # noqa: BLE001
                js = None
            by = {}
            for f in ((js or {}).get("units") or {}).get(unit, []):
                if f.get("form") not in ("10-Q", "10-K") or not f.get("start") or not f.get("end") or not f.get("filed"):
                    continue
                try:
                    st, en, fd = (dt.date.fromisoformat(f[k]) for k in ("start", "end", "filed"))
                except ValueError:
                    continue
                if fd >= dt.date(2021, 6, 1):
                    by.setdefault((f["accn"], f["form"], fd), []).append((st, en, float(f["val"])))
            for (_, form, fd), fs in by.items():
                lo, hi = (80, 100) if form == "10-Q" else (350, 380)
                per = [x for x in fs if lo <= (x[1] - x[0]).days <= hi]
                if not per:
                    continue
                cur = max(per, key=lambda x: x[1])
                prev = [x for x in per if 350 <= (cur[1] - x[1]).days <= 380]
                if prev and (fd - cur[1]).days <= 150:
                    out.setdefault((t, pd.Timestamp(fd)), (cur[2], prev[0][2]))
    return out


def asof_filing(P, tab):
    """그 날짜에 공시돼 있던 가장 최근 (올해, 전년) 값 — 100일 이내 공시만."""
    by = {}
    for (t, fd), v in tab.items():
        by.setdefault(t, []).append((fd, v))
    for t in by:
        by[t].sort(key=lambda x: x[0])
    res = []
    for t, d in zip(P["ticker"], P["date"]):
        rows = [x for x in by.get(t, []) if x[0] <= d]
        res.append(rows[-1][1] if rows and (d - rows[-1][0]).days <= 100 else None)
    return res


def kr_statements(tickers):
    """국장: 종목별 연간 (매출, 영업이익, 주식 수) — Yahoo 연간 재무."""
    out = {}
    for t in sorted(tickers):
        try:
            a = ydata.statements(t)["a"]
        except Exception:  # noqa: BLE001
            continue
        if a is None or a.empty:
            continue

        def ser(*ks):
            for k in ks:
                if k in a.index:
                    v = pd.to_numeric(a.loc[k], errors="coerce").dropna().sort_index()
                    if len(v) >= 2:
                        return v
            return None
        out[t] = (ser("Total Revenue", "Operating Revenue"), ser("Operating Income"), ser("Diluted Average Shares", "Basic Average Shares"))
    return out


def kr_asof(P, st, k):
    """그 날짜에 알 수 있던 (직전 회계연도, 그 전 해) 값 — 결산 후 95일 지난 것만."""
    res = []
    for t, d in zip(P["ticker"], P["date"]):
        v = st.get(t, (None, None, None))[k]
        av = None if v is None else v[v.index + pd.Timedelta(days=95) <= d]
        res.append(None if av is None or len(av) < 2 or (d - av.index[-1]).days > 480 else (float(av.iloc[-1]), float(av.iloc[-2])))
    return res


def sector_of(tickers):
    """지금의 Yahoo 섹터 (받지 못하면 빠진다)."""
    sec = {}
    for t in sorted(tickers):
        try:
            i = ydata.info(t) or {}
        except Exception:  # noqa: BLE001
            i = {}
        if i.get("sector"):
            sec[t] = i["sector"]
    return sec


def quality_buckets(P, rev, op, sh, run):
    """P 에 매출 증가율(revb)·영업이익률 변화(opb)·주식 수 증가(shb)·직전 3개월 상승 폭(runb) 구간을 붙인다."""
    g = np.array([np.nan if r is None or r[1] <= 0 else r[0] / r[1] - 1 for r in rev])
    P["revb"] = np.where(np.isnan(g), "자료 없음", np.where(g < 0, "매출 감소", np.where(g < 0.15, "0~15%", np.where(g < 0.3, "15~30%", "30%↑"))))
    ob = []
    for r, o in zip(rev, op):
        if r is None or o is None or r[0] <= 0 or r[1] <= 0:
            ob.append("자료 없음")
        else:
            ob.append("영업적자" if o[0] < 0 else "상승" if o[0] / r[0] > o[1] / r[1] else "하락")
    P["opb"] = ob
    sg = np.array([np.nan if r is None or r[1] <= 0 or r[0] <= 0 else r[0] / r[1] - 1 for r in sh])
    P["shb"] = np.where(np.isnan(sg), "자료 없음", np.where(sg < 0, "감소(자사주)", np.where(sg < 0.05, "0~5%", np.where(sg < 0.10, "5~10%", "10%↑"))))
    run = np.asarray(run, dtype=float)
    P["runb"] = np.where(np.isnan(run), "자료 없음", np.where(run < 0.1, "+10% 미만", np.where(run < 0.3, "+10~30%", np.where(run < 0.6, "+30~60%", "+60%↑"))))
    return P


def qrow(s, lab, w=26):
    a, b = s[s["xf3m"].notna()], s[s["xf6m"].notna()]
    if len(a) < 20:
        print(f"  {lab:>{w}s}: 관측 {len(a)} (적어서 생략)")
        return
    m = a.groupby("date")["xf3m"].mean()
    print(f"  {lab:>{w}s}: 관측 {len(a):5d} · 3개월 대상 평균 대비 {a['xf3m'].mean():+6.2%} · 6개월 {b['xf6m'].mean():+6.2%}"
          f" · 3개월 플러스 {(a['f3m'] > 0).mean():.0%} · 이긴 달 {(m > 0).mean():.0%} · -20%↓ {(a['f3m'] < -0.2).mean():.0%}")


def quality_report(P, rule, name, kr=False, start=None):
    """규칙에 맞는 종목 안에서 매출·영업이익률·희석·직전 상승 폭에 따라 달랐나. kr=True 면 금융업(P['fin'])을 따로 본다."""
    L = P[rule(P)]
    nf = ~L["fin"] if kr else pd.Series(True, index=L.index)
    tag = " (금융업 제외)" if kr else ""
    print(f"\n######## {name} — 이익의 질·희석·직전 상승 폭  [규칙에 맞는 관측 {len(L)}]")
    print(f"== 매출 증가율{tag}")
    for b in REVB:
        qrow(L[nf & (L["revb"] == b)], b)
    qrow(L[nf & L["revb"].isin(["15~30%", "30%↑"])], "15%↑ (= '우선' 기준)")
    if kr:
        print("== 금융업 (은행·보험·증권·투자지주 — '매출'에 평가이익이 섞여 기준에서 뺀다)")
        qrow(L[~nf], "금융업 전체")
        qrow(L[~nf & L["revb"].isin(["15~30%", "30%↑"])], "금융업 · 매출 15%↑")
        qrow(L[L["revb"].isin(["15~30%", "30%↑"])], "금융업 포함 매출 15%↑")
    print(f"== 영업이익률 (전년 대비){tag}")
    for b in ("영업적자", "하락", "상승", "자료 없음"):
        qrow(L[nf & (L["opb"] == b)], b)
    print("== 주식 수 증가 (전년 대비)")
    for b in ("감소(자사주)", "0~5%", "5~10%", "10%↑", "자료 없음"):
        qrow(L[L["shb"] == b], b)
    print("== 직전 3개월 주가 상승 폭 — 덜 오른 종목이 나았나")
    for b in ("+10% 미만", "+10~30%", "+30~60%", "+60%↑"):
        qrow(L[L["runb"] == b], b)

    def hit(m):
        a = L[m & L["f3m"].notna()]
        return f"{(a['f3m'] > 0).mean():.0%} ({len(a)})" if len(a) else "-"
    hi15, bad = L["revb"].isin(["15~30%", "30%↑"]), (L["revb"] == "매출 감소") | (L["opb"] == "영업적자")
    print(f"== 3개월 뒤 플러스 비율(관측 수) — 규칙 전부 {hit(L['rs'] >= 0)} · 매출 15%↑{tag} {hit(nf & hi15)}"
          f" · 매출 15% 미만{tag} {hit(nf & L['revb'].isin(['0~15%']))} · 매출 감소·영업적자{tag} {hit(nf & bad)}"
          f" · 매출 감소·영업적자 제외 {hit(~(nf & bad))}")
    print("== 포트폴리오 (매달 갈아탐, 비용 반영)")
    no = (lambda g: ~g["fin"]) if kr else (lambda g: g["rs"] >= 0)                      # 금융업이 아닌 종목
    badm = lambda g: no(g) & ((g["revb"] == "매출 감소") | (g["opb"] == "영업적자"))      # noqa: E731
    prio = lambda g: no(g) & g["revb"].isin(["15~30%", "30%↑"]) & (g["opb"] != "영업적자")  # noqa: E731
    sim(P, rule, "규칙 전부", start)
    sim(P, lambda g: rule(g) & ~badm(g), "매출 감소·영업적자 제외" + ("  ← 프로그램의 🟢" if kr else ""), start)
    sim(P, lambda g: rule(g) & prio(g), "  └ 매출 15%↑" + (" (금융업 제외)  ← 프로그램의 '우선'" if kr else ""), start)
    sim(P, lambda g: rule(g) & ~badm(g) & ~prio(g), "  └ 그 밖 (매출 15% 미만·자료 없음" + ("·금융업)" if kr else ")"), start)
    sim(P, lambda g: rule(g) & badm(g), "매출 감소·영업적자만", start)
    if kr:
        sim(P, lambda g: rule(g) & ~badm(g) & (g["revb"] != "자료 없음"), "매출 감소·영업적자 제외 + 매출 자료 있는 것만", start)
        sim(P, lambda g: rule(g) & g["fin"], "금융업만 (참고)", start)
    sim(P, lambda g: rule(g) & ~g["shb"].isin(["5~10%", "10%↑"]), "주식 수 5%↑ 증가 제외", start)
    sim(P, lambda g: rule(g) & ~g["shb"].isin(["10%↑"]), "주식 수 10%↑ 증가 제외", start)
    sim(P, lambda g: rule(g) & g["runb"].isin(["+10% 미만", "+10~30%"]), "직전 3개월 +30% 미만(덜 오른 종목)만", start)
    sim(P, lambda g: rule(g) & g["runb"].isin(["+30~60%", "+60%↑"]), "직전 3개월 +30%↑(많이 오른 종목)만", start)


def us_per(P, A, close):
    """미장: 그 시점에 공시돼 있던 최근 회계연도 EPS(10-K, 400일 이내) 기준 PER. 적자·자료 없음은 NaN."""
    by = {t: g for t, g in A.groupby("ticker")}
    out = []
    for t, d in zip(P["ticker"], P["date"]):
        a = by.get(t)
        i = -1 if a is None else int(np.searchsorted(a["filed"].values, np.datetime64(d), side="right")) - 1
        if i < 0 or (d - a["filed"].iloc[i]).days > 400:
            out.append(np.nan)
            continue
        eps, px = a["eps_a"].iloc[i], close.at[d, t]
        out.append(px / eps if eps > 0 and px > 0 else np.nan)
    return out


def kr_per(P, capnow, close, lastpx):
    """국장: 그 시점 추정 시가총액 ÷ 직전 회계연도 순이익(결산 후 95일 지난 것). 시가총액은 억원 단위."""
    ni = {}
    for t in sorted(P["ticker"].unique()):
        try:
            a = ydata.statements(t)["a"]
        except Exception:  # noqa: BLE001
            continue
        if a is None or a.empty:
            continue
        for k in ("Net Income Common Stockholders", "Net Income"):
            if k in a.index:
                s = pd.to_numeric(a.loc[k], errors="coerce").dropna().sort_index()
                if len(s):
                    ni[t] = s
                    break
    out = []
    for t, d in zip(P["ticker"], P["date"]):
        s = ni.get(t)
        av = None if s is None else s[s.index + pd.Timedelta(days=95) <= d]
        if av is None or not len(av) or (d - av.index[-1]).days > 480:
            out.append(np.nan)
            continue
        e, cap = float(av.iloc[-1]), capnow[t] * 1e8 * close.at[d, t] / lastpx[t]
        out.append(cap / e if e > 0 and cap > 0 else np.nan)
    return out


VALB = (("싼 편 (0.8배 미만)", 0, 0.8), ("보통 (0.8~1.5배)", 0.8, 1.5), ("비싼 편 (1.5~2.5배)", 1.5, 2.5), ("매우 비쌈 (2.5배↑)", 2.5, 1e12))


def value_report(P, rule, name, hot=2.5):
    """규칙에 맞는 종목을 'PER ÷ 그 달 대상 전체의 PER 중앙값' 으로 나눠 이후 성과를 본다 (P 에 pe 열)."""
    P = P.assign(rel=P["pe"] / P.groupby("date")["pe"].transform("median"))
    D = P[P["xf3m"].notna()]
    L = D[rule(D)]

    def row(s, lab):
        if len(s) < 20:
            return
        m = s.groupby("date")["xf3m"].mean()
        print(f"  {lab:>18s}: 관측 {len(s):5d} · 대상 평균 대비 {s['xf3m'].mean():+6.2%} · 플러스 {(s['f3m'] > 0).mean():.0%}"
              f" · 이긴 달 {(m > 0).mean():.0%} · 3개월 -20%↓ {(s['f3m'] < -0.2).mean():.0%} · PER 중앙값 {s['pe'].median():.0f}")
    print(f"\n== {name} — 비싼 정도별  [3개월 뒤]   (PER 계산된 비율 {D['pe'].notna().mean():.0%} · 대상 전체 PER 중앙값 {D['pe'].median():.0f})")
    for lab, lo, hi in VALB:
        row(L[(L["rel"] >= lo) & (L["rel"] < hi)], lab)
    na = L[L["rel"].isna()]
    if len(na) >= 20:
        print(f"  {'PER 계산 불가(적자 등)':>18s}: 관측 {len(na):5d} · 대상 평균 대비 {na['xf3m'].mean():+6.2%} · 플러스 {(na['f3m'] > 0).mean():.0%}"
              f" · 3개월 -20%↓ {(na['f3m'] < -0.2).mean():.0%}")
    print(f"  연도별 — 매우 비쌈({hot}배↑) / 그 밖(PER 있는 것): " + " · ".join(
        f"{y}: {x[x['rel'] >= hot]['xf3m'].mean():+.1%} / {x[x['rel'] < hot]['xf3m'].mean():+.1%}"
        for y, x in L.groupby(L["date"].dt.year)))
    print("  포트폴리오 (매달 갈아탐, 비용 반영)")
    sim(P, rule, "규칙 전부")
    sim(P, lambda g: rule(g) & ~(g["rel"] >= hot), f"  └ 매우 비싼 종목({hot}배↑) 제외")
    for th in (2.0, 3.0):                                                  # 기준을 바꿔도 같은가
        sim(P, lambda g, th=th: rule(g) & ~(g["rel"] >= th), f"  └ {th}배↑ 제외")
    sim(P, lambda g: rule(g) & ~(g["rel"] >= 1.5), "  └ 비싼 종목(1.5배↑) 제외")
    sim(P, lambda g: rule(g) & (g["rel"] >= hot), f"  └ 매우 비싼 종목({hot}배↑)만")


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
    E, A = sec_eps(us)
    PU["cb"] = us_growth(PU, E)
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
    PU["pe"] = us_per(PU, A, fu[0])
    value_report(PU, lambda g: (g["rs"] >= 90) & g["c"], "미장 RS 90↑ + 실적 성장")
    PU["later"] = us_later(PU, E)
    later_report(PU, lambda g: (g["rs"] >= 90) & g["c"], "미장 RS 90↑ + 실적 성장")
    cyclical_report(PU, lambda g: (g["rs"] >= 90) & g["c"], "미장 RS 90↑ + 실적 성장")
    rule_u = lambda g: (g["rs"] >= 90) & g["c"]  # noqa: E731
    tk = sorted(PU[rule_u(PU)]["ticker"].unique())
    print(f"\n미장 규칙 종목 {len(tk)}개 — SEC 매출·영업이익·주식 수 받는 중 ({time.time() - t0:.0f}s)", flush=True)
    LU = PU[PU["ticker"].isin(tk)].copy()
    run_u = fu[0] / fu[0].shift(63) - 1
    quality_buckets(LU, asof_filing(LU, sec_pair(tk, REV_TAGS, "USD")), asof_filing(LU, sec_pair(tk, ("OperatingIncomeLoss",), "USD")),
                    asof_filing(LU, sec_pair(tk, ("WeightedAverageNumberOfDilutedSharesOutstanding",), "shares")),
                    [run_u.at[d, t] for t, d in zip(LU["ticker"], LU["date"])])
    QU = PU.merge(LU[["ticker", "date", "revb", "opb", "shb", "runb"]], on=["ticker", "date"], how="left")
    for c_ in ("revb", "opb", "shb", "runb"):
        QU[c_] = QU[c_].fillna("자료 없음")
    quality_report(QU, rule_u, "미장 RS 90↑ + 실적 성장")

    # ---- 국장: 그 시점 추정 시가총액 상위 300
    caps = kr_caps()
    krt = [t for t in prices if t in caps and caps[t][0] > 0 and len(prices[t]) > 300]
    fk = frames(prices, krt)
    capnow, lastpx = pd.Series({t: caps[t][0] for t in krt}), fk[0].ffill().iloc[-1]

    def pick_kr(i, raw, val):
        cap_t = capnow * fk[0].iloc[i] / lastpx
        return cap_t[raw.notna() & cap_t.notna() & (val >= KR_MIN_VALUE)].nlargest(KR_TOP).index
    PK, rsk = build(fk[0], fk[4], pick_kr, ok_of(lambda t: caps[t][1]))
    keps = kr_annual(PK["ticker"].unique())
    PK["ab"] = kr_growth(PK, keps)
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
    G = PK[PK["date"] >= start].copy()
    G["pe"] = kr_per(G, capnow, fk[0], lastpx)
    value_report(G, lambda g: (g["rs"] >= 80) & (g["rs"] < 95) & g["c"], "국장 RS 80~94 + 실적 성장")
    G["later"] = kr_later(G, keps)
    later_report(G, lambda g: (g["rs"] >= 80) & (g["rs"] < 95) & g["c"], "국장 RS 80~94 + 실적 성장")
    rule_k = lambda g: (g["rs"] >= 80) & (g["rs"] < 95) & g["c"]  # noqa: E731
    kst = kr_statements(G["ticker"].unique())
    run_k = fk[0] / fk[0].shift(63) - 1
    quality_buckets(G, kr_asof(G, kst, 0), kr_asof(G, kst, 1), kr_asof(G, kst, 2), [run_k.at[d, t] for t, d in zip(G["ticker"], G["date"])])
    sec = sector_of(G[rule_k(G)]["ticker"].unique())               # 금융업 여부 — 규칙에 맞았던 종목만 조회
    G["fin"] = [sec.get(t) == "Financial Services" for t in G["ticker"]]
    print(f"\n국장 규칙 종목 {G[rule_k(G)]['ticker'].nunique()}개 중 섹터를 받은 것 {len(sec)}개 · 금융업 {sum(v == 'Financial Services' for v in sec.values())}개")
    quality_report(G, rule_k, "국장 RS 80~94 + 실적 성장 (연간 재무 기준)", kr=True)
    print(f"\n끝 ({time.time() - t0:.0f}s)")


if __name__ == "__main__":
    main()
