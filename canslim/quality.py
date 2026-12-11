"""위험 점검 — '사면 안 되는 이유'를 찾는다 (실적 모멘텀·실적 변곡점 공통).

점수에 더하지 않고 세 가지로 나눠 보여 준다.
  ⛔ 매수 보류 : 하나라도 있으면 모멘텀 등급을 '추가 검토(C)'로 낮추고 '지금 매수 구간'에서 뺀다
  △ 주의      : 표시만 한다
  ✚ 긍정      : 표시만 한다

점검 항목
  1 실적 발표 임박      발표 직전에 사면 하루 만에 손절선을 건너뛰는 갭을 맞을 수 있다
  2 주식 수 증가(희석)   유상증자·전환사채 — 이익이 늘어도 주당 가치는 깎인다
  3 이익의 질          이익이 현금으로 들어오는지, 매출·마진이 같이 좋아지는지
  4 거래대금           사고팔 수 있는 종목인지
  5 시장 국면          지수가 하락 추세면 신규 매수 보류
  6 업종 강도          업종 전체가 약한데 혼자 강한 종목은 오래 못 가는 경우가 많다
  7 수급              국장 외국인·기관 순매수 / 미장 공매도 잔고
  8 전망치 신뢰도       애널리스트 전망이 크게 갈리는지, 한 명만 올린 상향인지
  9 경기순환주 함정     마진이 몇 년 만의 최고일 때 PER 이 낮아 '싸 보이는' 것

기준값은 초기 설계값이고 과거 데이터로 검증한 값이 아니다 (스냅샷에 risk_keys 를 남겨 나중에 검증).

실데이터로 확인한 것 (2026-12-02, 국장 300 + 미장 518)
  · Yahoo 의 주식 수는 이미 분할이 반영된 값이다 — 기간 중 분할 기록이 있는 28종목 중 22종목의 변화율이 ±5% 이내
    (KLA 10:1 → −0.9%, Netflix 10:1 → −3.1%). 그래서 분할 비율로 다시 나누지 않는다.
  · 국장의 주식 수는 우선주 포함 여부가 분기마다 달라 보이는 종목이 있다(삼성전자 +11.7%) → 국장은 주식 수만으로는
    매수 보류하지 않고, 유상증자 결정 공시(DART)가 있을 때만 매수 보류한다.
  · Yahoo 의 내부자 거래 요약은 스톡옵션 행사·주식 보상이 '매수'로 잡히고 비율의 분모가 불안정하다
    (Lumentum −3,561%) → 내부자 신호는 쓰지 않는다.
"""
from __future__ import annotations

import datetime as dt
import re

import numpy as np
import pandas as pd

from ydata import REV_ROWS, yoy_pair as _yoy     # 매출 대체 항목 · 1년 전 같은 분기 짝짓기(날짜 기준)

EARN_BLOCK_DAYS = 7           # 실적 발표가 7일 이내 → 매수 보류
EARN_WARN_DAYS = 14           # 8~14일 → 주의
SHARES_BLOCK = 0.10           # 주식 수가 1년 새 10% 이상 증가 → 미장: 매수 보류 / 국장: 주의(공시로 확인)
SHARES_WARN = 0.05            # 5~10% → 주의
SHARES_DOWN = -0.02           # 2% 이상 감소(자사주 소각 등) → 긍정
OCF_NI_WARN = 0.5             # 영업현금흐름이 순이익의 절반 미만 → 주의
MARGIN_DROP = 0.03            # 영업이익률이 직전 회계연도보다 3%p 이상 하락 → 주의
MARGIN_UP = 0.02
LIQ_MIN = {"US": 5e6, "KOSPI": 1e9, "KOSDAQ": 1e9}    # 50일 평균 거래대금 하한 ($ / 원) — CAN SLIM 과 같은 기준
LIQ_WARN_MULT = 2.0           # 하한의 2배 미만 → 주의
MARKET_BLOCK = 0.2            # 시장 방향 점수 0.2 이하(하락 추세·반등 시도·팔로스루 무효) → 매수 보류
MARKET_WARN = 0.5             # 0.5 이하(조정/혼조) → 주의
GROUP_MIN = 3                 # 업종 RS 는 같은 시장·업종 3종목 이상일 때만
GROUP_WEAK, GROUP_STRONG = 35, 75
SHORT_HIGH = 0.15             # 공매도 잔고가 유통주식의 15% 이상 → 주의
SHORT_RISE, SHORT_RISE_MIN = 0.20, 0.05      # 한 달 새 20% 넘게 늘고 유통주식의 5% 이상 → 주의
FLOW_WEAK, FLOW_STRONG = 0.3, 0.7            # 국장: 최근 일별 외국인+기관 순매수일 비율
DISP_HIGH = 0.5               # (최고 전망 − 최저 전망) ÷ |평균| 이 50% 이상 → 전망 편차 큼
THIN_REV, THIN_N = 0.05, 5    # 전망치가 5% 넘게 올랐는데 상향한 애널리스트가 1명 이하(전체 5명 이상) → 근거 얇음
CYC_RATIO = 1.5               # 경기순환 업종: 영업이익률이 과거 중앙값의 1.5배 이상이고 최근 몇 년 중 최고
NO_CASH_SECTORS = {"Financial Services"}     # 은행·보험·증권은 영업현금흐름으로 이익의 질을 볼 수 없다

CYCLICAL_SECTORS = {"Basic Materials", "Energy"}
CYCLICAL_INDUSTRIES = {
    "Semiconductors", "Semiconductor Equipment & Materials", "Steel", "Aluminum", "Copper", "Chemicals",
    "Other Industrial Metals & Mining", "Marine Shipping", "Auto Manufacturers", "Auto Parts", "Airlines",
    "Building Materials", "Residential Construction", "Paper & Paper Products", "Lumber & Wood Production",
    "Farm & Heavy Construction Machinery", "Electronic Components", "Computer Hardware", "Trucking", "Railroads"}

DART_DAYS = 450               # 주식 수 비교 구간(최근 분기 vs 1년 전 분기, 최대 15개월 전)을 덮도록
DIL_ISSUE = re.compile(r"유상증자\s*결정|유무상증자\s*결정")
DIL_BOND = re.compile(r"(전환사채권|신주인수권부사채권|교환사채권)\s*발행\s*결정")
BONUS = re.compile(r"무상증자\s*결정|유무상증자\s*결정|주식분할\s*결정")
NOT_SELF = re.compile(r"종속회사|자회사")          # '유상증자결정(종속회사의주요경영사항)' 은 자회사 일


def _m(x):
    return x is None or (isinstance(x, float) and np.isnan(x))


def _f(x):
    try:
        v = float(x)
        return None if np.isnan(v) else v
    except (TypeError, ValueError):
        return None


def _date(x):
    if _m(x) or x == "":
        return None
    if isinstance(x, dt.datetime):
        return x.date()
    if isinstance(x, dt.date):
        return x
    try:
        return pd.Timestamp(x).date()
    except Exception:  # noqa: BLE001
        return None


def _row(df, *names):
    """손익·현금흐름 표에서 한 항목을 날짜 오름차순 Series 로 (없으면 None)."""
    if df is None or getattr(df, "empty", True):
        return None
    for n in names:
        if n in df.index:
            s = pd.to_numeric(df.loc[n], errors="coerce").dropna()
            if len(s):
                return s.sort_index()
    return None


# ======================================================================
# 1) 원자료 → 점검용 값 (조회 단계에서 한 번)
# ======================================================================
def raw_fields(info: dict | None, tv: dict | None, stmt: dict | None) -> dict:
    """Yahoo 기업 정보·전망치 표·재무 표(분기 q / 연간 a)에서 위험 점검에 쓸 값을 뽑는다. 없는 값은 넣지 않는다."""
    info, tv, stmt = info or {}, tv or {}, stmt or {}
    out = {}
    # 실적 발표일
    ts = _f(info.get("_earn_ts"))
    if ts:
        out["rk_earn_date"] = dt.datetime.fromtimestamp(ts, dt.timezone.utc).strftime("%Y-%m-%d")
        out["rk_earn_est"] = bool(info.get("_earn_est"))
    # 공매도 (미장만 값이 있음)
    sp, ss, sprev = _f(info.get("shortPercentOfFloat")), _f(info.get("sharesShort")), _f(info.get("sharesShortPriorMonth"))
    if sp is not None:
        out["rk_short_pct"] = sp
    if ss and sprev:
        out["rk_short_chg"] = ss / sprev - 1
    # 전망치 편차·상향 근거
    ee, tr, rv = tv.get("ee"), tv.get("tr"), tv.get("rv")

    def cell(df, per, col):
        try:
            return _f(df.loc[per, col])
        except Exception:  # noqa: BLE001
            return None
    avg, lo, hi, n = (cell(ee, "0y", c) for c in ("avg", "low", "high", "numberOfAnalysts"))
    if avg and lo is not None and hi is not None and n and n >= 3:
        out["rk_disp"] = (hi - lo) / abs(avg)
    cur, ago, up = cell(tr, "0y", "current"), cell(tr, "0y", "30daysAgo"), cell(rv, "0y", "upLast30days")
    if cur is not None and ago and ago > 0 and up is not None and n:
        out["rk_rev30"], out["rk_up30"], out["rk_n"] = cur / ago - 1, up, n
    # 주식 수 (최근 분기 vs 1년 전 분기, 없으면 연간) — Yahoo 값은 이미 분할이 반영돼 있어 그대로 비교한다
    q, a = stmt.get("q"), stmt.get("a")
    sh = _row(q, "Ordinary Shares Number")
    pair = None
    if sh is not None and len(sh) >= 5:
        pair = (sh.index[-5], sh.iloc[-5], sh.index[-1], sh.iloc[-1])
    else:
        sa = _row(a, "Ordinary Shares Number")
        if sa is not None and len(sa) >= 2:
            pair = (sa.index[-2], sa.iloc[-2], sa.index[-1], sa.iloc[-1])
    if pair and pair[1] > 0:
        d0, v0, d1, v1 = pair
        out["rk_shares_yoy"] = float(v1 / v0 - 1)
        sd = _f(info.get("lastSplitDate"))                    # 기간 중 분할 기록은 참고로만 남긴다
        if sd and info.get("lastSplitFactor") and pd.Timestamp(d0) < pd.Timestamp(sd, unit="s") <= pd.Timestamp(d1):
            out["rk_split"] = str(info.get("lastSplitFactor"))
    # 매출 (최근 분기 vs 1년 전 분기)
    rev = _row(q, *REV_ROWS)                                  # Total Revenue 가 비어 오면 Operating Revenue
    pair = _yoy(rev)
    if pair and pair[1] > 0:
        out["rk_rev_yoy"] = float(pair[0] / pair[1] - 1)
    # 영업이익률: 최근 4개 분기 합 / 연간 추이
    op = _row(q, "Operating Income")
    if rev is not None and op is not None:
        both = pd.concat([rev, op], axis=1, keys=["r", "o"]).dropna().iloc[-4:]
        if len(both) == 4 and both["r"].sum() > 0:
            out["rk_opm_ttm"] = float(both["o"].sum() / both["r"].sum())
    if op is not None and len(op):
        out["rk_op_q"] = float(op.iloc[-1])                   # 최근 분기 영업손익 (부호를 본다)
    ra, oa = _row(a, *REV_ROWS), _row(a, "Operating Income")
    if ra is not None and len(ra) >= 2 and ra.iloc[-2] > 0:
        out["rk_rev_a_yoy"] = float(ra.iloc[-1] / ra.iloc[-2] - 1)    # 직전 회계연도 매출 (분기 자료가 없을 때 쓴다)
    if ra is not None and oa is not None:
        both = pd.concat([ra, oa], axis=1, keys=["r", "o"]).dropna()
        both = both[both["r"] > 0]
        if len(both):
            out["rk_opm_hist"] = [round(float(x), 4) for x in (both["o"] / both["r"])]      # 오래된 해 → 최근 해
    # 이익의 질: 영업현금흐름 ÷ 순이익 (최근 12개월, 없으면 직전 회계연도)
    ocf, ni = _f(info.get("operatingCashflow")), _f(info.get("netIncomeToCommon"))
    if ocf is None or ni is None:
        oc, n_ = _row(a, "Operating Cash Flow"), _row(a, "Net Income Common Stockholders", "Net Income")
        if oc is not None and n_ is not None:
            ocf, ni = float(oc.iloc[-1]), float(n_.iloc[-1])
            out["rk_cash_basis"] = "직전 회계연도"
    if ocf is not None and ni is not None:
        out["rk_ocf"], out["rk_ni"] = ocf, ni
    return out


# ======================================================================
# 2) 국장 후보 종목만 더 받는 값 — 희석 공시(DART), 외국인·기관 수급(네이버)
# ======================================================================
def dilution_filings(titles):
    """공시 목록 [{date, title}] → (유상증자 결정, 주식 관련 사채 발행 결정, 무상증자·분할 여부). 자회사 공시는 제외."""
    issue, bond, bonus = [], [], False
    for it in titles or []:
        t = re.sub(r"\s+", "", str(it.get("title", "")))
        if NOT_SELF.search(t):
            continue
        d = str(it.get("date", ""))[:10]
        if BONUS.search(t):
            bonus = True
        if DIL_ISSUE.search(t):
            issue.append(f"유상증자 결정({d})")
        m = DIL_BOND.search(t)
        if m:
            bond.append(f"{m.group(1)[:-1]} 발행 결정({d})")              # 전환사채권 → 전환사채
    return list(dict.fromkeys(issue)), list(dict.fromkeys(bond)), bonus


def stage2_kr(r: dict, today: dt.date | None = None) -> dict:
    """국장 후보 한 종목: 최근 15개월 희석 공시 + 최근 일별 외국인·기관 순매수. 실패한 부분은 비워 둔다."""
    out = {"rk_s2": True}
    name, code = r.get("name"), str(r.get("code") or r.get("ticker") or "")[:6]
    try:
        import catalyst as cat
        issue, bond, bonus = dilution_filings(cat.dart_list(name, DART_DAYS, today))
        out.update(rk_dil_issue="; ".join(issue[:2]), rk_dil_bond="; ".join(bond[:2]), rk_bonus=bonus)
    except Exception as e:  # noqa: BLE001
        out["rk_s2_err"] = f"공시 조회 실패: {e.__class__.__name__}"
    try:
        import krfin
        fl = krfin.flows(code)
        out.update(rk_flow_days=fl.get("flow_days"), rk_flow_net=fl.get("flow_net"))
    except Exception:  # noqa: BLE001
        pass
    return out


# ======================================================================
# 3) 업종 강도 — 같은 시장·업종 종목들의 RS 중앙값
# ======================================================================
def add_group_rs(rows: list[dict]):
    groups: dict = {}
    for r in rows:
        ind, rs = r.get("industry"), _f(r.get("rs"))
        if isinstance(ind, str) and ind and rs is not None:
            groups.setdefault(("US" if r.get("market") == "US" else "KR", ind), []).append(rs)
    for r in rows:
        vals = groups.get(("US" if r.get("market") == "US" else "KR", r.get("industry")), [])
        ok = len(vals) >= GROUP_MIN
        r["group_rs"] = float(np.median(vals)) if ok else None
        r["group_n"] = len(vals) if ok else None
    return rows


def avg_value(price_df, days: int = 50):
    """최근 50거래일 평균 거래대금 (종가 × 거래량). 거래량이 없으면 None."""
    if price_df is None or len(price_df) < 10 or "Volume" not in price_df or "Close" not in price_df:
        return None
    v = (price_df["Close"].astype(float) * price_df["Volume"].astype(float)).iloc[-days:].dropna()
    v = v[v > 0]
    return float(v.mean()) if len(v) >= 10 else None


def _money(v, market):
    if market == "US":
        return f"${v / 1e6:,.1f}M"
    return f"{v / 1e8:,.0f}억원" if v >= 1e8 else f"{v / 1e4:,.0f}만원"


# ======================================================================
# 4) 판정
# ======================================================================
def assess(r: dict, *, price_df=None, market: dict | None = None, today: dt.date | None = None) -> dict:
    """한 종목의 위험 점검. 반환 dict 를 그대로 행(r)에 update 한다."""
    today = _date(today) or dt.date.today()
    mk = r.get("market")
    block, warn, good, keys, miss = [], [], [], [], []
    out = {}

    # 1 실적 발표 임박
    d = _date(r.get("rk_earn_date"))
    n = (d - today).days if d else None
    if n is None or n < 0:
        miss.append("실적 발표일")
    else:
        est = "(추정)" if r.get("rk_earn_est") is True else ""
        out["days_to_earn"] = n
        if n <= EARN_BLOCK_DAYS:
            block.append(f"실적 발표 D-{n}{est} — 발표 뒤 매수 검토")
            keys.append("earn_soon")
        elif n <= EARN_WARN_DAYS:
            warn.append(f"실적 발표 D-{n}{est}")
            keys.append("earn_near")

    # 2 주식 수 증가(희석)
    yoy, s2 = _f(r.get("rk_shares_yoy")), r.get("rk_s2") is True
    issue, bond, bonus = r.get("rk_dil_issue"), r.get("rk_dil_bond"), r.get("rk_bonus") is True
    if isinstance(issue, str) and issue:
        block.append(f"{issue} — 주식 수 증가(희석)")
        keys.append("dil_issue")
    if isinstance(bond, str) and bond:
        warn.append(f"{bond} — 잠재 희석")
        keys.append("dil_bond")
    if yoy is None:
        miss.append("주식 수")
    elif yoy >= SHARES_BLOCK and not bonus:
        if mk == "US":
            block.append(f"주식 수 {yoy:+.0%}(1년) — 희석 확인(증자·전환·인수 대가)")
        else:                                              # 국장은 우선주 포함 여부 등으로 값이 흔들려 공시로만 확정한다
            warn.append(f"주식 수 {yoy:+.0%}(1년) — 유상증자 여부 공시로 확인" + ("" if s2 else "(공시 미조회)"))
        keys.append("shares_up")
    elif yoy >= SHARES_WARN and not bonus:
        warn.append(f"주식 수 {yoy:+.0%}(1년)")
        keys.append("shares_up_small")
    elif yoy <= SHARES_DOWN:
        good.append(f"주식 수 {yoy:+.0%}(자사주 소각 등)")

    # 3 이익의 질
    ocf, ni = _f(r.get("rk_ocf")), _f(r.get("rk_ni"))
    basis = f"({r.get('rk_cash_basis')})" if isinstance(r.get("rk_cash_basis"), str) else ""
    if r.get("sector") in NO_CASH_SECTORS:
        pass
    elif ocf is None or ni is None:
        miss.append("현금흐름")
    elif ni > 0 and ocf < 0:
        block.append(f"순이익 흑자인데 영업현금흐름 적자{basis} — 렌탈·리스형이 아니면 주의")
        keys.append("cash_neg")
    elif ni > 0 and ocf / ni < OCF_NI_WARN:
        warn.append(f"영업현금흐름이 순이익의 {ocf / ni:.0%}{basis}")
        keys.append("cash_low")
    rev, g = _f(r.get("rk_rev_yoy")), _f(r.get("q_growth"))
    if g is None:
        g = _f(r.get("ntm_growth"))
    if rev is not None and rev < 0 and g is not None and g >= 0.20:
        warn.append(f"매출 {rev:+.0%}인데 이익 증가 — 비용 절감·일회성 가능")
        keys.append("rev_down")
    hist = r.get("rk_opm_hist") if isinstance(r.get("rk_opm_hist"), (list, tuple)) else None
    ttm = _f(r.get("rk_opm_ttm"))
    last_fy = hist[-1] if hist else None
    if ttm is not None and last_fy is not None:
        if ttm - last_fy <= -MARGIN_DROP:
            warn.append(f"영업이익률 하락 {last_fy:.1%} → {ttm:.1%}")
            keys.append("margin_down")
        elif ttm - last_fy >= MARGIN_UP and rev is not None and rev > 0:
            good.append(f"매출·영업이익률 동반 개선({last_fy:.1%} → {ttm:.1%})")

    # 4 거래대금
    av = avg_value(price_df)
    out["avg_value"] = av
    lim = LIQ_MIN.get(mk if mk in LIQ_MIN else "KOSPI")
    if av is None:
        if price_df is not None:
            miss.append("거래대금")
    elif av < lim:
        block.append(f"거래대금 부족(50일 평균 {_money(av, mk)} < {_money(lim, mk)})")
        keys.append("illiquid")
    elif av < lim * LIQ_WARN_MULT:
        warn.append(f"거래대금 적음(50일 평균 {_money(av, mk)})")
        keys.append("thin_trade")

    # 5 시장 국면
    if market:
        sc, st = _f(market.get("score")), market.get("state")
        if sc is not None and st != "알수없음":
            out["market_state"] = st
            if sc <= MARKET_BLOCK:
                block.append(f"시장 {st} — 신규 매수 보류")
                keys.append("market_down")
            elif sc <= MARKET_WARN:
                keys.append("market_weak")               # 모든 종목에 같은 문구가 붙으면 읽기 어려워 기록만 한다
                out["market_note"] = f"시장 {st}"         # (스캔 결과 창·로그에 시장별로 한 번 보여 준다)

    # 6 업종 강도
    grs, gn = _f(r.get("group_rs")), _f(r.get("group_n"))
    if grs is not None:
        if grs <= GROUP_WEAK:
            warn.append(f"업종 약세(업종 RS {grs:.0f} · {gn:.0f}종목)")
            keys.append("group_weak")
        elif grs >= GROUP_STRONG:
            good.append(f"업종 강세(업종 RS {grs:.0f})")

    # 7 수급
    fd, fn = r.get("rk_flow_days"), _f(r.get("rk_flow_net"))
    m = re.match(r"^(\d+)/(\d+)$", str(fd or ""))
    if m and int(m.group(2)) >= 5 and fn is not None:
        k, tot = int(m.group(1)), int(m.group(2))
        if k / tot <= FLOW_WEAK and fn < 0:
            warn.append(f"외국인·기관 순매도(최근 {tot}일 중 {k}일만 순매수)")
            keys.append("flow_out")
        elif k / tot >= FLOW_STRONG and fn > 0:
            good.append(f"외국인·기관 순매수(최근 {tot}일 중 {k}일)")
    sp, sch = _f(r.get("rk_short_pct")), _f(r.get("rk_short_chg"))
    if sp is not None:
        if sp >= SHORT_HIGH:
            warn.append(f"공매도 잔고 {sp:.0%}(유통주식 대비)")
            keys.append("short_high")
        elif sch is not None and sch >= SHORT_RISE and sp >= SHORT_RISE_MIN:
            warn.append(f"공매도 한 달 새 {sch:+.0%}(잔고 {sp:.0%})")
            keys.append("short_rise")

    # 8 전망치 신뢰도
    disp = _f(r.get("rk_disp"))
    if disp is not None and disp >= DISP_HIGH:
        warn.append(f"전망 편차 큼(최고·최저 차이 = 평균의 {disp:.0%})")
        keys.append("est_wide")
    rv30, up, na = _f(r.get("rk_rev30")), _f(r.get("rk_up30")), _f(r.get("rk_n"))
    if rv30 is not None and up is not None and na is not None and rv30 >= THIN_REV and up <= 1 and na >= THIN_N:
        warn.append(f"상향 근거 얇음(전망 {rv30:+.0%}인데 상향 {up:.0f}명 / 애널리스트 {na:.0f}명)")
        keys.append("est_thin")

    # 9 경기순환주 함정
    cyc = r.get("sector") in CYCLICAL_SECTORS or r.get("industry") in CYCLICAL_INDUSTRIES
    now = ttm if ttm is not None else last_fy
    prev = [x for x in (hist[:-1] if ttm is None else hist)] if hist else []
    if cyc and now is not None and len(prev) >= 2 and now > 0:
        med = float(np.median(prev))
        if now >= max(prev) and med > 0 and now >= med * CYC_RATIO:
            warn.append(f"경기순환 업종 · 영업이익률 {now:.0%}로 최근 {len(prev) + 1}년 중 최고(과거 중앙값 {med:.0%}) — 이익 정점 가능")
            keys.append("cyclical_peak")

    parts = []
    if block:
        parts.append("⛔ " + " · ".join(block))
    if warn:
        parts.append("△ " + " · ".join(warn))
    if good:
        parts.append("✚ " + " · ".join(good))
    out.update(risk_block="; ".join(block), risk_warn="; ".join(warn), risk_good="; ".join(good),
               risk_keys=",".join(keys), risk_miss=", ".join(miss),
               risk_txt=" | ".join(parts) if parts else ("✔ 특이사항 없음" if len(miss) < 3 else "자료 부족(" + ", ".join(miss) + ")"))
    return out


def display(r: dict) -> dict:
    """표에 보여 줄 짧은 문구들 (다음 실적 발표 · 주식 수 1년 · 영업현금÷순이익 · 거래대금 · 업종 RS)."""
    d, n = r.get("rk_earn_date"), _f(r.get("days_to_earn"))
    earn = "-" if not isinstance(d, str) or not d else (
        d + (f" (D-{n:.0f})" if n is not None and n >= 0 else "") + ("·추정" if r.get("rk_earn_est") is True else ""))
    y = _f(r.get("rk_shares_yoy"))
    ocf, ni = _f(r.get("rk_ocf")), _f(r.get("rk_ni"))
    cash = "-" if ocf is None or ni is None else ("순이익 적자" if ni <= 0 else f"{ocf / ni:.0%}")
    av, g = _f(r.get("avg_value")), _f(r.get("group_rs"))
    return {"earn_txt": earn, "shares_txt": "-" if y is None else f"{y:+.0%}", "cash_txt": cash,
            "value_txt": "-" if av is None else _money(av, r.get("market")), "group_txt": "-" if g is None else f"{g:.0f}"}


def blocked(r) -> bool:
    """매수 보류 사유가 있는가 (DataFrame 을 거쳐 NaN 이 된 빈 값도 '없음')."""
    v = r.get("risk_block") if r is not None else None
    return isinstance(v, str) and bool(v)
