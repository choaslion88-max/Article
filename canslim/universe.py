"""종목 유니버스(국장/미장) 로딩.

1순위: FinanceDataReader 로 실시간 상장종목 목록을 받아옴
2순위(실패 시): 아래 내장 목록 사용
"""
from __future__ import annotations

# ---------------------------------------------------------------- 국장 내장 목록
KR_FALLBACK = [
    # (코드, 이름, 시장)
    ("005930", "삼성전자", "KOSPI"), ("000660", "SK하이닉스", "KOSPI"),
    ("373220", "LG에너지솔루션", "KOSPI"), ("207940", "삼성바이오로직스", "KOSPI"),
    ("005380", "현대차", "KOSPI"), ("000270", "기아", "KOSPI"),
    ("068270", "셀트리온", "KOSPI"), ("105560", "KB금융", "KOSPI"),
    ("055550", "신한지주", "KOSPI"), ("035420", "NAVER", "KOSPI"),
    ("005490", "POSCO홀딩스", "KOSPI"), ("012330", "현대모비스", "KOSPI"),
    ("028260", "삼성물산", "KOSPI"), ("035720", "카카오", "KOSPI"),
    ("051910", "LG화학", "KOSPI"), ("006400", "삼성SDI", "KOSPI"),
    ("003670", "포스코퓨처엠", "KOSPI"), ("086790", "하나금융지주", "KOSPI"),
    ("032830", "삼성생명", "KOSPI"), ("012450", "한화에어로스페이스", "KOSPI"),
    ("329180", "HD현대중공업", "KOSPI"), ("009540", "HD한국조선해양", "KOSPI"),
    ("042660", "한화오션", "KOSPI"), ("034020", "두산에너빌리티", "KOSPI"),
    ("010130", "고려아연", "KOSPI"), ("015760", "한국전력", "KOSPI"),
    ("017670", "SK텔레콤", "KOSPI"), ("030200", "KT", "KOSPI"),
    ("066570", "LG전자", "KOSPI"), ("003550", "LG", "KOSPI"),
    ("034730", "SK", "KOSPI"), ("096770", "SK이노베이션", "KOSPI"),
    ("011200", "HMM", "KOSPI"), ("009150", "삼성전기", "KOSPI"),
    ("018260", "삼성에스디에스", "KOSPI"), ("010140", "삼성중공업", "KOSPI"),
    ("064350", "현대로템", "KOSPI"), ("047810", "한국항공우주", "KOSPI"),
    ("267260", "HD현대일렉트릭", "KOSPI"), ("298040", "효성중공업", "KOSPI"),
    ("010120", "LS ELECTRIC", "KOSPI"), ("000810", "삼성화재", "KOSPI"),
    ("316140", "우리금융지주", "KOSPI"), ("138040", "메리츠금융지주", "KOSPI"),
    ("259960", "크래프톤", "KOSPI"), ("352820", "하이브", "KOSPI"),
    ("323410", "카카오뱅크", "KOSPI"), ("000100", "유한양행", "KOSPI"),
    ("128940", "한미약품", "KOSPI"), ("090430", "아모레퍼시픽", "KOSPI"),
    ("271560", "오리온", "KOSPI"), ("097950", "CJ제일제당", "KOSPI"),
    ("004020", "현대제철", "KOSPI"), ("011170", "롯데케미칼", "KOSPI"),
    ("036570", "엔씨소프트", "KOSPI"), ("251270", "넷마블", "KOSPI"),
    ("402340", "SK스퀘어", "KOSPI"), ("006800", "미래에셋증권", "KOSPI"),
    ("024110", "기업은행", "KOSPI"), ("033780", "KT&G", "KOSPI"),
    ("003490", "대한항공", "KOSPI"), ("086280", "현대글로비스", "KOSPI"),
    ("000720", "현대건설", "KOSPI"), ("028050", "삼성E&A", "KOSPI"),
    ("272210", "한화시스템", "KOSPI"), ("079550", "LIG넥스원", "KOSPI"),
    ("278470", "에이피알", "KOSPI"), ("003230", "삼양식품", "KOSPI"),
    ("247540", "에코프로비엠", "KOSDAQ"), ("086520", "에코프로", "KOSDAQ"),
    ("196170", "알테오젠", "KOSDAQ"), ("028300", "HLB", "KOSDAQ"),
    ("403870", "HPSP", "KOSDAQ"), ("058470", "리노공업", "KOSDAQ"),
    ("357780", "솔브레인", "KOSDAQ"), ("039030", "이오테크닉스", "KOSDAQ"),
    ("141080", "리가켐바이오", "KOSDAQ"), ("145020", "휴젤", "KOSDAQ"),
    ("214150", "클래시스", "KOSDAQ"), ("277810", "레인보우로보틱스", "KOSDAQ"),
    ("240810", "원익IPS", "KOSDAQ"), ("036930", "주성엔지니어링", "KOSDAQ"),
    ("263750", "펄어비스", "KOSDAQ"), ("293490", "카카오게임즈", "KOSDAQ"),
    ("041510", "에스엠", "KOSDAQ"), ("035900", "JYP Ent.", "KOSDAQ"),
    ("122870", "와이지엔터테인먼트", "KOSDAQ"), ("112040", "위메이드", "KOSDAQ"),
    ("298380", "에이비엘바이오", "KOSDAQ"), ("087010", "펩트론", "KOSDAQ"),
    ("095340", "ISC", "KOSDAQ"), ("064760", "티씨케이", "KOSDAQ"),
    ("214450", "파마리서치", "KOSDAQ"), ("000250", "삼천당제약", "KOSDAQ"),
    ("237690", "에스티팜", "KOSDAQ"), ("348370", "엔켐", "KOSDAQ"),
]

# ---------------------------------------------------------------- 미장 내장 목록
US_FALLBACK = """
AAPL MSFT NVDA AMZN GOOGL META AVGO TSLA BRK-B LLY JPM V UNH XOM MA COST HD PG JNJ
NFLX WMT ABBV CRM BAC ORCL CVX MRK KO AMD PEP ADBE TMO LIN ACN MCD CSCO ABT WFC
GE DHR IBM PM TXN QCOM INTU CAT AMGN VZ ISRG NOW UBER GS SPGI AXP BKNG RTX NEE
PGR T LOW HON UNP MS ETN BLK SYK PLTR ANET PANW CRWD KLAC LRCX AMAT MU ADI SNPS
CDNS MRVL FTNT DASH APP VRT AXON TTD DDOG ZS NET SNOW SHOP MELI COIN HOOD RBLX
CEG VST GEV NRG TPL DECK LULU CMG ORLY AZO TJX SBUX NKE DE BA LMT NOC GD
SMCI DELL HPE ARM ASML TSM CELH ELF ONON DKNG ANF FICO MSTR SOFI AFRM
""".split()

NASDAQ100 = """
AAPL MSFT NVDA AMZN GOOGL GOOG META AVGO TSLA COST NFLX ASML AMD PEP TMUS ADBE
CSCO LIN QCOM INTU TXN ISRG AMGN AMAT CMCSA BKNG HON VRTX PANW ADP MU ADI LRCX
GILD SBUX KLAC MELI REGN MDLZ INTC CTAS SNPS CDNS PYPL CRWD MAR ORLY CEG ABNB
FTNT MRVL ROP DASH WDAY ADSK CSX PCAR CHTR NXPI MNST CPRT AEP PAYX ROST TTD FAST
KDP ODFL DDOG EA BKR VRSK KHC EXC CTSH XEL GEHC LULU IDXX CCEP FANG ZS TEAM ANSS
DXCM CSGP ON MCHP BIIB CDW TTWO WBD GFS ARM PLTR APP AXON MSTR SHOP AZN PDD
""".split()


_US_FIX = {"BRKB": "BRK-B", "BFB": "BF-B"}


def _clean_us(sym: str) -> str:
    s = str(sym).strip().upper().replace(".", "-")
    return _US_FIX.get(s, s)


def _cached(key, log, label):
    """하루 안에 받은 목록이 있으면 재사용. 내장 목록(네트워크 실패)은 저장하지 않으므로 여기 오지 않는다."""
    import time
    import datacache as dc
    got = dc.load("universe", key)
    if got is not None and time.time() < got[2] and got[0]:
        dc._count("universe", True)
        log(f"{label} 저장해 둔 목록 사용 ({len(got[0])}종목, 하루 단위로 새로 받음)")
        return got[0]
    return None


def _store(key, out):
    import time
    import datacache as dc
    dc._count("universe", False)
    dc.save("universe", key, out, time.time() + dc.UNIVERSE_TTL)


KR_CACHE_VER = "kr2"          # 시총이 빈 KRX 목록(가나다순)을 저장했던 예전 저장분은 쓰지 않음
MARCAP_MIN_VALID = 0.9        # 후보 종목의 90% 이상에 시가총액이 있어야 KRX 목록으로 순위를 매긴다


def _krx_ranked(df):
    """KRX 목록에 시가총액을 붙여 큰 순서로 정렬. 시가총액을 믿을 수 없으면 None.
    KRX 는 시간대에 따라 종가·시가총액을 비워서(NaN, '-') 주는데, 그대로 정렬하면 가나다순이 남는다."""
    import pandas as pd
    mc = pd.to_numeric(df["Marcap"], errors="coerce") if "Marcap" in df.columns else pd.Series(float("nan"), index=df.index)
    if "Close" in df.columns and "Stocks" in df.columns:
        calc = pd.to_numeric(df["Close"], errors="coerce") * pd.to_numeric(df["Stocks"], errors="coerce")
        mc = mc.where(mc > 0, calc)
    ok = mc > 0
    if len(df) == 0 or ok.mean() < MARCAP_MIN_VALID:
        return None
    return df.assign(_mc=mc).sort_values("_mc", ascending=False)


def load_kr(top_n: int = 300, log=print):
    """국장: 시가총액 상위 top_n 종목. 반환: [{ticker, code, name, market}]
    KRX 목록 → (시가총액이 비어 있으면) 네이버 시총순위 → 내장 목록 순. 시가총액으로 정렬한 목록만 저장한다."""
    key = f"{KR_CACHE_VER}_{top_n}"
    hit = _cached(key, log, "[국장]")
    if hit:
        return hit
    try:
        import FinanceDataReader as fdr
        df = fdr.StockListing("KRX")
        df = df[df["Market"].isin(["KOSPI", "KOSDAQ", "KOSDAQ GLOBAL"])]
        # 우선주/스팩/리츠 등 제외 (보통주 코드는 끝자리 0)
        df = df[df["Code"].astype(str).str.match(r"^\d{5}0$")]
        df = df[~df["Name"].astype(str).str.contains("스팩|리츠|ETN|우$|우B$", regex=True)]
        ranked = _krx_ranked(df)
        if ranked is None:
            log("[국장] KRX 목록에 시가총액이 비어 있음(장 시작 전후 등) → 네이버 시총순위 사용")
        else:
            out = []
            for _, r in ranked.head(top_n).iterrows():
                mk = "KOSPI" if r["Market"] == "KOSPI" else "KOSDAQ"
                suffix = ".KS" if mk == "KOSPI" else ".KQ"
                out.append({"ticker": f"{r['Code']}{suffix}", "code": str(r["Code"]),
                            "name": str(r["Name"]), "market": mk})
            if out:
                log(f"[국장] KRX 상장목록 로드: 시총 상위 {len(out)}종목 (1위 {out[0]['name']})")
                _store(key, out)
                return out
    except Exception as e:  # noqa: BLE001
        log(f"[국장] KRX 목록 로드 실패 → 네이버 시총순위로 재시도 ({e.__class__.__name__})")
    try:
        out = _load_kr_naver(top_n)
        if out:
            log(f"[국장] 네이버 증권 시총순위 로드: 상위 {len(out)}종목 (1위 {out[0]['name']})")
            _store(key, out)
            return out
    except Exception as e:  # noqa: BLE001
        log(f"[국장] 네이버 목록 로드 실패 → 내장 목록 사용 ({e.__class__.__name__})")
    out = []
    for code, name, mk in KR_FALLBACK[:top_n]:
        suffix = ".KS" if mk == "KOSPI" else ".KQ"
        out.append({"ticker": f"{code}{suffix}", "code": code, "name": name, "market": mk})
    log(f"[국장] 내장 목록 {len(out)}종목 (KRX·네이버 모두 실패 — 시총 순위가 오래됐을 수 있음)")
    return out


NAVER_MV_URL = "https://m.stock.naver.com/api/stocks/marketValue/{market}?page={page}&pageSize=100"


def _load_kr_naver(top_n: int):
    """네이버 증권(비공식 웹 API) 시가총액 순위. KOSPI·KOSDAQ 각각 받아 합친 뒤 시총순 정렬."""
    import requests
    rows = []
    for mk in ("KOSPI", "KOSDAQ"):
        for page in range(1, top_n // 100 + 2):
            r = requests.get(NAVER_MV_URL.format(market=mk, page=page), timeout=10,
                             headers={"User-Agent": "Mozilla/5.0"})
            r.raise_for_status()
            stocks = r.json().get("stocks") or []
            for s in stocks:
                code, name = str(s.get("itemCode", "")), str(s.get("stockName", ""))
                if s.get("stockEndType") != "stock" or not code.isdigit() or not code.endswith("0"):
                    continue
                if any(x in name for x in ("스팩", "리츠")):
                    continue
                mv = float(str(s.get("marketValue", "0")).replace(",", "") or 0)
                rows.append((mv, code, name, mk))
            if len(stocks) < 100:
                break
    rows.sort(reverse=True)
    return [{"ticker": f"{c}{'.KS' if mk == 'KOSPI' else '.KQ'}", "code": c, "name": n, "market": mk}
            for _, c, n, mk in rows[:top_n]]


def load_us(include_ndx: bool = True, log=print):
    """미장: S&P500 (+ 나스닥100). 반환: [{ticker, code, name, market}]"""
    syms: dict[str, str] = {}
    sp = _cached("sp500", log, "[미장] S&P500")
    try:
        if sp:
            syms.update(sp)
        else:
            import FinanceDataReader as fdr
            df = fdr.StockListing("S&P500")
            for _, r in df.iterrows():
                syms[_clean_us(r["Symbol"])] = str(r.get("Name", r["Symbol"]))
            log(f"[미장] S&P500 목록 로드: {len(syms)}종목")
            if len(syms) > 400:
                _store("sp500", dict(syms))
    except Exception as e:  # noqa: BLE001
        log(f"[미장] S&P500 목록 로드 실패 → 내장 목록 사용 ({e.__class__.__name__})")
        for s in US_FALLBACK:
            syms[s] = s
    if include_ndx:
        for s in NASDAQ100:
            syms.setdefault(s, s)
    return [{"ticker": t, "code": t, "name": n, "market": "US"} for t, n in syms.items()]


def load_us_ext(mid: bool = True, small: bool = False, log=print):
    """미장 중형주(S&P400)·소형주(S&P600) — 위키백과 구성종목 표. 실패하면 빈 목록."""
    import io
    import requests
    import pandas as pd
    out = []
    for flag, page, label in ((mid, "List_of_S%26P_400_companies", "S&P400"),
                              (small, "List_of_S%26P_600_companies", "S&P600")):
        if not flag:
            continue
        hit = _cached(f"ext_{label}", log, f"[미장] {label}")
        if hit:
            out += hit
            continue
        try:
            h = requests.get("https://en.wikipedia.org/wiki/" + page, headers={"User-Agent": "Mozilla/5.0"}, timeout=15).text
            t = pd.read_html(io.StringIO(h))[0]
            sym = "Symbol" if "Symbol" in t.columns else t.columns[0]
            name = "Security" if "Security" in t.columns else t.columns[1]
            part = []
            for _, r in t.iterrows():
                s = _clean_us(r[sym])
                if s and s != "NAN":
                    part.append({"ticker": s, "code": s, "name": str(r[name]), "market": "US"})
            out += part
            log(f"[미장] {label} 목록 로드: {len(part)}종목")
            if len(part) > 100:
                _store(f"ext_{label}", part)
        except Exception as e:  # noqa: BLE001
            log(f"[미장] {label} 목록 로드 실패 ({e.__class__.__name__})")
    return out


BENCHMARKS = {
    "KOSPI": "^KS11",
    "KOSDAQ": "^KQ11",
    "US": "^GSPC",
    "NASDAQ": "^IXIC",
}
