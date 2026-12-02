"""촉매(실적을 바꿀 사건) 탐지.

앞으로 6~12개월 안에 이익을 크게 바꿀 '구체적인 사업 이벤트'를 공시·리포트·뉴스에서 찾는다.
  미장: SEC 8-K/6-K 공시의 보도자료(EX-99: 실적 발표문·주주서한·신제품·계약 발표)
        + XBRL 수주잔고(RPO)·계약부채(선수금·예약판매)
  국장: DART 공시(단일판매·공급계약 — 계약금액·매출액 대비 %, 신규시설투자, 투자판단 주요경영사항)
        + 네이버 증권 리포트(제목·요약) + 뉴스 제목
  공통: 사용자가 직접 입력한 촉매, (선택) Claude AI 분석

규칙 기반 추출: 문장마다 '이벤트 유형'(신작 출시, 양산·신규 고객, 수주, 신약 승인, 해외 입점, 공장 가동,
구조조정, 상업 운전, 가이던스 상향) 키워드와 '시점'(날짜·분기·반기·회계연도·내년 등)을 찾아
  점수 = 유형 가중치 × 시점 가중치(1~12개월 뒤 1.0) × 규모 표현 가중치 × 출처 가중치
로 매기고, 근거 문장을 그대로 보여 준다. 키워드 방식이라 오탐이 있을 수 있으므로 근거 문장을 꼭 확인할 것.
"""
from __future__ import annotations

import datetime as dt
import html as _html
import json
import os
import re
import threading
import time

import requests

SEC_UA_DEFAULT = "EarningsInflectionScanner research-contact@example.com"
NAVER_H = {"User-Agent": "Mozilla/5.0"}

# ======================================================================
# 이벤트 유형 (사용자 설계표 기준) — (이름, 가중치, 한글 패턴, 영문 패턴)
# ======================================================================
TYPES = [
    ("신작·신제품 출시", 1.0,
     r"신작|신제품|출시\s*(예정|일정|확정|임박)|글로벌\s*출시|론칭|사전\s*예약|사전\s*판매|개봉\s*예정",
     r"\blaunch(?:es|ing)?\b|\brelease date\b|\bpre-?orders?\b|\bunveil|\broll(?:ing)?[ -]?out\b|"
     r"\bnew (?:product|platform|model|game|title|franchise)s?\b|\bupcoming (?:release|launch|title|game)s?\b"),
    ("양산·신규 고객", 1.0,
     r"양산|퀄\s*(테스트|통과)?|품질\s*(인증|테스트)|신규\s*고객|고객사\s*(확보|추가|다변화)|공급\s*(개시|시작)|납품\s*개시|HBM",
     r"\b(?:volume|mass|high-volume) production\b|\bramp(?:s|ed|ing)?(?: up)?\b|\b(?:customer|product) qualification\b|"
     r"\bqualified (?:by|with|at) (?:a |the |our )?(?:major |key |leading )?customers?\b|"
     r"\bdesign wins?\b|\bnew customers?\b|\btape-?out\b|\bfirst shipments?\b|\bbegin(?:s|ning)? shipping\b"),
    ("수주·대형 계약", 1.0,
     r"수주|수주\s*잔고|공급\s*계약|단일판매|납품\s*계약|수출\s*계약|매출\s*인식|인도\s*예정|대규모\s*계약",
     r"\bbacklog\b|\bremaining performance obligations?\b|\bRPO\b|\bawarded\b|\bcontract (?:award|win)s?\b|"
     r"\bmulti-year (?:contract|agreement|deal)\b|\brecord (?:orders|bookings)\b|"
     r"\b(?:contract|order|agreement)s? (?:worth|valued at|totaling)\b"),
    ("신약 승인·상업화", 1.0,
     r"품목\s*허가|FDA\s*(승인|허가)|허가\s*(신청|획득)|임상\s*3상|기술\s*(이전|수출)|상업화|판매\s*승인|PDUFA",
     r"\bFDA approv|\bapproved by the\b|\bPDUFA\b|\b(?:s?NDA|BLA|MAA)\b|\bphase 3\b|\btopline\b|"
     r"\bcommerciali[sz]|\blabel expansion\b|\bmarketing authori[sz]ation\b"),
    ("해외 유통·입점", 1.0,
     r"입점|해외\s*유통|(미국|북미|유럽|일본|중국|중동|동남아)\s*(진출|수출\s*확대|매출\s*확대)|아마존|코스트코|월마트|세포라|얼타|수출\s*(호조|급증|확대)",
     r"\bexpan(?:d|sion) into\b|\bdistribution (?:agreement|deal|partnership)\b|\bretail (?:expansion|partners?)\b|"
     r"\bshelf space\b|\bnow available (?:at|in)\b|\bnew markets?\b"),
    ("공장·설비 가동", 1.0,
     r"신규\s*공장|공장\s*(가동|준공|완공)|증설|생산\s*능력|CAPA|캐파|가동\s*(개시|시작|예정)|라인\s*(가동|증설)",
     r"\bnew (?:plant|factory|facility|fab|production line)\b|\bcapacity (?:expansion|increase|addition)s?\b|"
     r"\bcommence(?:d|s)? (?:production|operations)\b|\bcome online\b|\bstart-?up of\b"),
    ("구조조정·비용 절감", 0.8,
     r"구조\s*조정|적자\s*(사업|부문)\s*(철수|정리|매각)|비용\s*절감|효율화|흑자\s*전환|적자\s*축소|턴어라운드",
     r"\brestructuring\b|\bcost (?:savings|reduction|cutting)\b|\bdivest|\bmargin expansion\b|\bturnaround\b|"
     r"\breturn(?:ed)? to profitability\b|\bbreakeven\b"),
    ("상업 운전·준공", 1.0,
     r"상업\s*운전|발전\s*개시|준공",
     r"\bcommercial operations?\b|\bCOD\b|\bplaced in service\b|\bin-service\b|\bfirst power\b|\benergi[sz]ed\b"),
    ("가이던스·실적 변곡", 0.7,
     r"가이던스\s*(상향|제시)|실적\s*(변곡|레벨\s*업)|변곡점|사상\s*최대|역대\s*최대|최대\s*실적|본격\s*(성장|회복)|이익\s*(급증|레벨\s*업)",
     r"\brais(?:e|es|ed|ing) (?:its |our |the )?(?:full[- ]year |fiscal(?: year)? |annual |\d{4} )?(?:outlook|guidance)\b|"
     r"\brecord (?:revenue|results|year|quarter)\b|\bhistoric year\b|\binflection\b|\bunprecedented\b"),
]
_TYPES_C = [(n, w, re.compile(k), re.compile(e, re.I)) for n, w, k, e in TYPES]
TYPE_NAMES = [t[0] for t in TYPES]

NEG_KO = re.compile(r"연기|지연|취소|해지|실패|중단|철회|하향|부진|감익|원점|무산|불발|백지화|좌초|적자\s*확대|리콜")
NEG_EN = re.compile(r"\bdelay(?:ed|s)?\b|\bpostpone|\bterminat|\bwithdr[ae]w|\bfail(?:ed|ure)\b|\bhalt(?:ed)?\b|"
                    r"\bsuspend|\b(?:lower|cut|reduc)(?:ed|s|ing)? (?:its |our |the )?(?:full[- ]year )?(?:guidance|outlook)\b|"
                    r"\bcomplete response letter\b|\bCRL\b|\brecall\b", re.I)
MAG = re.compile(r"\$\s?\d[\d,.]*\s?(?:billion|million|bn|mn|B|M)\b|\d[\d,.]*\s?(?:억|조)\s?원|\d[\d,.]*\s?%|"
                 r"record|largest|unprecedented|historic|사상\s*최대|역대\s*최대|최대\s*규모", re.I)
BOILER = re.compile(r"forward[- ]looking statements?|safe harbor|cautionary statement|Securities Litigation Reform|"
                    r"non-GAAP|reconciliation|investor relations website|conference call|webcast|"
                    r"무단\s*전재|투자\s*판단의\s*최종", re.I)
RELEASE_TABLE = re.compile(r"release date|launch date|launch timing|출시일|출시\s*일정", re.I)
PAST_EN = re.compile(r"\b(?:launched|was released|were released|completed|received approval|was approved|began)\b", re.I)

SRC_W = {"공시": 1.0, "DART": 1.0, "리포트": 0.9, "뉴스": 0.7, "내 입력": 1.0, "AI": 1.0}


# ======================================================================
# 시점 추출
# ======================================================================
_MON = {m: i for i, m in enumerate(["jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"], 1)}
_ORD = {"first": 1, "second": 2, "third": 3, "fourth": 4}
_R_DATE = re.compile(r"\b(Jan(?:uary)?|Feb(?:ruary)?|Mar(?:ch)?|Apr(?:il)?|May|June?|July?|Aug(?:ust)?|"
                     r"Sep(?:t(?:ember)?)?|Oct(?:ober)?|Nov(?:ember)?|Dec(?:ember)?)\.?\s+(?:(\d{1,2}),?\s+)?(20\d\d)\b", re.I)
_R_MD = re.compile(r"\b(Jan(?:uary)?|Feb(?:ruary)?|Mar(?:ch)?|Apr(?:il)?|May|June?|July?|Aug(?:ust)?|"
                   r"Sep(?:t(?:ember)?)?|Oct(?:ober)?|Nov(?:ember)?|Dec(?:ember)?)\.?\s+(\d{1,2})\s?(?:st|nd|rd|th)?\b(?!,?\s*\d)", re.I)
_R_Q = re.compile(r"\b(?:Q([1-4])|([1-4])Q|(first|second|third|fourth) quarter)(?: of)?(?: (fiscal|calendar)(?: year)?)?"
                  r"\s*'?(20\d\d|\d\d)\b", re.I)
_R_H = re.compile(r"\b(?:(first|second) half|H([12])|([12])H)(?: of)?(?: (fiscal|calendar)(?: year)?)?\s*'?(20\d\d|\d\d)\b", re.I)
_R_FY = re.compile(r"\b(?:fiscal(?: year)?|FY)\s?'?(20\d\d|\d\d)\b", re.I)
_R_YR = re.compile(r"\b(?:in|by|during|through|for|beginning|starting|until|before)\s+(?:(early|mid|late|the end of)[- ]?)?(20\d\d)\b", re.I)
_R_KO_YM = re.compile(r"(20\d\d|\d\d)\s*년\s*(\d{1,2})\s*월")
_R_KO_P = re.compile(r"(20\d\d|\d\d)\s*년\s*(상반기|하반기|1\s*분기|2\s*분기|3\s*분기|4\s*분기|초|중반|말|연말)")
_R_KO_Q = re.compile(r"\b([1-4])Q\s?(\d\d)\b")
_R_KO_HQ = re.compile(r"\b(\d\d)\s?(?:년\s?)?([1-4])Q\b")
_REL = [
    (re.compile(r"later this year|by (?:the )?end of (?:the |this )?year|by year[- ]end|연내|올해\s*(?:안|중|말)|연말", re.I), "ye"),
    (re.compile(r"\bnext year\b|내년", re.I), "ny"),
    (re.compile(r"\bcoming (?:months|quarters)\b|\bnear[- ]term\b|하반기|향후\s*수\s*개월", re.I), "+4"),
    (re.compile(r"\bnext quarter\b|다음\s*분기|차기\s*분기", re.I), "+3"),
]
_NUMW = {"one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7, "eight": 8, "nine": 9, "ten": 10,
         "eleven": 11, "twelve": 12, "a few": 3, "few": 3}
_R_AWAY = re.compile(r"\b(\d{1,2}|one|two|three|four|five|six|seven|eight|nine|ten|eleven|twelve|a few|few)\s+"
                     r"(day|week|month)s?\s+(?:away|from now)\b", re.I)


def _yr(s):
    y = int(s)
    return y + 2000 if y < 100 else y


def _end_of_month(y, m):
    m = max(1, min(12, m))
    return dt.date(y + (m == 12), m % 12 + 1, 1) - dt.timedelta(days=1)


def _mid(y, m_from, m_to):
    a, b = dt.date(y, m_from, 1), _end_of_month(y, m_to)
    return a + (b - a) / 2


def event_dates(text: str, ref: dt.date, fy_end_month: int = 12):
    """문장 안의 시점 표현 → 날짜 목록. ref = 문서 작성일(상대 표현 기준)."""
    out = []
    for m in _R_DATE.finditer(text):
        mon = _MON[m.group(1)[:3].lower()]
        day = int(m.group(2)) if m.group(2) else 15
        try:
            out.append(dt.date(int(m.group(3)), mon, min(day, 28)))
        except ValueError:
            pass
    for m in _R_MD.finditer(text):          # 연도 없는 날짜(November 19th) → 문서일 이후 가장 가까운 그 날짜
        try:
            d = dt.date(ref.year, _MON[m.group(1)[:3].lower()], min(int(m.group(2)), 28))
        except ValueError:
            continue
        out.append(d if d >= ref - dt.timedelta(days=7) else dt.date(ref.year + 1, d.month, d.day))
    for m in _R_Q.finditer(text):
        q = int(m.group(1) or m.group(2) or _ORD[m.group(3).lower()])
        y = _yr(m.group(5))
        if (m.group(4) or "").lower() == "fiscal" and fy_end_month != 12:
            end = _end_of_month(y, fy_end_month)
            d = end - dt.timedelta(days=int((4 - q) * 91.3 + 45))
        else:
            d = _mid(y, 3 * q - 2, 3 * q)
        out.append(d)
    for m in _R_H.finditer(text):
        h = 1 if (m.group(1) or "").lower() == "first" or m.group(2) == "1" or m.group(3) == "1" else 2
        y = _yr(m.group(5))
        if (m.group(4) or "").lower() == "fiscal" and fy_end_month != 12:
            end = _end_of_month(y, fy_end_month)
            d = end - dt.timedelta(days=274 if h == 1 else 91)
        else:
            d = _mid(y, 1, 6) if h == 1 else _mid(y, 7, 12)
        out.append(d)
    for m in _R_FY.finditer(text):
        y = _yr(m.group(1))
        out.append(_end_of_month(y, fy_end_month) - dt.timedelta(days=182))
    for m in _R_YR.finditer(text):
        y = int(m.group(2))
        part = (m.group(1) or "").lower()
        out.append(dt.date(y, 3, 15) if part == "early" else dt.date(y, 11, 15) if part in ("late", "the end of")
                   else dt.date(y, 6, 30))
    for m in _R_KO_YM.finditer(text):
        try:
            out.append(dt.date(_yr(m.group(1)), int(m.group(2)), 15))
        except ValueError:
            pass
    for m in _R_KO_P.finditer(text):
        y, p = _yr(m.group(1)), re.sub(r"\s", "", m.group(2))
        out.append({"상반기": _mid(y, 1, 6), "하반기": _mid(y, 7, 12), "1분기": _mid(y, 1, 3), "2분기": _mid(y, 4, 6),
                    "3분기": _mid(y, 7, 9), "4분기": _mid(y, 10, 12), "초": dt.date(y, 2, 15), "중반": dt.date(y, 6, 30),
                    "말": dt.date(y, 11, 30), "연말": dt.date(y, 11, 30)}[p])
    for m in _R_KO_Q.finditer(text):
        q, y = int(m.group(1)), _yr(m.group(2))
        out.append(_mid(y, 3 * q - 2, 3 * q))
    for m in _R_KO_HQ.finditer(text):
        y, q = _yr(m.group(1)), int(m.group(2))
        out.append(_mid(y, 3 * q - 2, 3 * q))
    for m in _R_AWAY.finditer(text):
        n = m.group(1).lower()
        n = int(n) if n.isdigit() else _NUMW.get(n, 3)
        out.append(ref + dt.timedelta(days=n * {"day": 1, "week": 7, "month": 30}[m.group(2).lower()]))
    for rx, kind in _REL:
        if rx.search(text):
            if kind == "ye":
                out.append(dt.date(ref.year, 11, 30) if ref.month < 11 else ref + dt.timedelta(days=30))
            elif kind == "ny":
                out.append(dt.date(ref.year + 1, 6, 30))
            else:
                out.append(ref + dt.timedelta(days=int(kind[1:]) * 30))
    return [d for d in out if 2000 < d.year < 2100]


def months_ahead(text: str, ref: dt.date, today: dt.date, fy_end_month: int = 12):
    """가장 가까운 '미래' 시점까지 개월 수 (오늘 기준). 미래가 없으면 가장 최근 과거(음수). 시점 표현이 없으면 None."""
    ds = event_dates(text, ref, fy_end_month)
    if not ds:
        return None
    ms = [(d - today).days / 30.44 for d in ds]
    fut = [m for m in ms if m >= -0.5]
    return min(fut) if fut else max(ms)


def timing_factor(m):
    """시점 가중치: 1~12개월 뒤가 가장 좋음(아직 실적에 안 잡혔고 선반영도 덜 됐을 가능성)."""
    if m is None:
        return 0.45
    if m < -1:
        return 0.35      # 이미 지나간 사건 (실적 반영 진행 중일 수 있음)
    if m < 1:
        return 0.7       # 임박 — 대부분 알려져 선반영됐을 가능성
    if m <= 12:
        return 1.0
    if m <= 24:
        return 0.6
    return 0.3


def timing_label(m):
    if m is None:
        return "시점 불명"
    if m < -1:
        return f"{-m:.0f}개월 전"
    if m < 1:
        return "임박(1개월 안)"
    return f"{m:.0f}개월 뒤"


# ======================================================================
# 텍스트 → 근거 문장
# ======================================================================
_SPLIT = re.compile(r"(?<=[.!?。])\s+(?=[A-Z가-힣\"“(])|\s*[•▪■□◆◇▶►●]\s*|\n+|(?<=다\.)\s*")


def html_to_text(h: str) -> str:
    t = re.sub(r"<(script|style)[^>]*>.*?</\1>", " ", h, flags=re.S | re.I)
    t = re.sub(r"<br\s*/?>|</p>|</div>|</tr>|</li>|</h\d>", "\n", t, flags=re.I)
    t = re.sub(r"<[^>]+>", " ", t)
    t = _html.unescape(t).replace("\xa0", " ")
    t = re.sub(r"[ \t\r\f\v]+", " ", t)
    return re.sub(r"\n\s*", "\n", t).strip()


def sentences(text: str):
    for s in _SPLIT.split(text or ""):
        s = s.strip(" |-–—\t")
        if 18 <= len(s):
            yield s[:420]


def classify(sent: str):
    """반환 (유형, 가중치) — 여러 유형이 걸리면 가중치가 큰 첫 유형."""
    best = None
    for name, w, ko, en in _TYPES_C:
        if ko.search(sent) or en.search(sent):
            if best is None or w > best[1]:
                best = (name, w)
    return best


def _is_header(s: str) -> bool:
    """표 제목·머리글(대문자 단어 나열)은 문장이 아님"""
    w = re.findall(r"[A-Za-z]+", s)
    if len(w) < 4 or re.search(r"[가-힣\d]", s):      # 숫자(날짜)가 있으면 일정표의 한 줄일 수 있음
        return False
    caps = sum(x[0].isupper() for x in w)
    return caps / len(w) > 0.7 and len(w) < 14 and not re.search(r"\b(?:is|are|will|was|expects?|plans?)\b", s)


def extract(text: str, *, source: str, doc_date: dt.date, today: dt.date | None = None, url: str = "",
            fy_end_month: int = 12, max_items: int = 40):
    """문서 → (근거 목록, 부정 신호 목록). 근거: dict(type, text, months, timing, score, source, date, url)
    부정 표현(연기·취소·하향 등)이 섞인 문장은 부정 신호로 따로 모으고, 긍정 근거로는 0.6배만 인정한다."""
    today = today or dt.date.today()
    ev, neg, seen = [], [], set()
    release_doc = bool(RELEASE_TABLE.search(text or ""))
    for s in sentences(text):
        key = s[:80]
        if key in seen or BOILER.search(s) or _is_header(s):
            continue
        seen.add(key)
        c = classify(s)
        m = months_ahead(s, doc_date, today, fy_end_month)
        if (not c and release_doc and m is not None and -1 <= m <= 18 and len(s) < 220
                and not re.search(r"outlook|guidance|fiscal|quarter|ending|ended|dividend|conference", s, re.I)):
            c = ("신작·신제품 출시", 0.85)          # 출시 일정표의 한 줄 (제품명 + 출시일)
        is_neg = bool(NEG_KO.search(s) or NEG_EN.search(s))
        if is_neg and c:
            neg.append({"type": c[0], "text": s, "source": source, "date": doc_date.isoformat(), "url": url,
                        "score": round(c[1] * SRC_W.get(source, 0.8), 2)})
        if not c:
            continue
        if m is None and PAST_EN.search(s):
            m = -3.0
        f = timing_factor(m)
        mag = 1.15 if MAG.search(s) else 1.0
        sc = min(1.0, c[1] * f * mag * SRC_W.get(source, 0.8) * (0.6 if is_neg else 1.0))
        ev.append({"type": c[0], "text": s, "months": None if m is None else round(m, 1), "timing": timing_label(m),
                   "score": round(sc, 3), "source": source, "date": doc_date.isoformat(), "url": url})
    ev.sort(key=lambda e: -e["score"])
    return ev[:max_items], neg[:10]


def points(evidence: list[dict], negatives: list[dict] | None = None):
    """근거 → 촉매 점수(30) 와 요약.
    가장 강한 촉매 20 + 다른 유형의 두 번째 촉매 6 + 서로 다른 출처 2곳 이상에서 확인 4, 부정 신호(연기·취소 등) -6."""
    negatives = negatives or []
    best = {}
    for e in evidence:
        if e["type"] not in best or e["score"] > best[e["type"]]["score"]:
            best[e["type"]] = e
    top = sorted(best.values(), key=lambda e: -e["score"])
    p = 0.0
    if top:
        p += 20 * top[0]["score"]
    if len(top) > 1:
        p += 6 * top[1]["score"]
    srcs = {("공시" if e["source"] in ("공시", "DART") else e["source"]) for e in evidence if e["score"] >= 0.35}
    if len(srcs) >= 2:
        p += 4
    neg_hit = sorted([n for n in negatives if n["score"] >= 0.4], key=lambda n: n["date"], reverse=True)
    p -= min(6, 3 * len(neg_hit))
    p = max(0.0, min(30.0, p))
    summary = "-"
    if top:
        e = top[0]
        summary = f"[{e['type']}] {e['timing']} — {e['text'][:120]}"
    return round(p, 1), summary, top, neg_hit


# ======================================================================
# HTTP 공통
# ======================================================================
_sec_lock = threading.Lock()
_sec_last = [0.0]


def _sec_ttl(url):
    """SEC 자료 재사용 기간: 제출된 공시 문서는 바뀌지 않으므로 180일, 목록·검색은 12시간, XBRL 수치는 하루."""
    import datacache as dc
    if "/Archives/edgar/data/" in url:
        return 180 * dc.DAY
    if "companyconcept" in url:
        return dc.DAY
    return 12 * dc.HOUR


def _sec_get(url, ua, timeout=25, as_json=False):
    """SEC 요청 (저장해 둔 것이 유효하면 재사용)."""
    import datacache as dc
    return dc.memo("sec", f"{int(as_json)}:{url}", lambda: _sec_get_raw(url, ua, timeout, as_json), _sec_ttl(url),
                   keep=lambda v: v is not None and v != "")


def _sec_get_raw(url, ua, timeout=25, as_json=False):
    """SEC 공정 접근 정책: 초당 10회 이하 + 연락처가 담긴 User-Agent."""
    for k in range(4):
        with _sec_lock:
            wait = 0.13 - (time.time() - _sec_last[0])
            if wait > 0:
                time.sleep(wait)
            _sec_last[0] = time.time()
        r = requests.get(url, headers={"User-Agent": ua or SEC_UA_DEFAULT, "Accept-Encoding": "gzip, deflate"},
                         timeout=timeout)
        if r.status_code in (429, 503):
            time.sleep(2 + 3 * k)
            continue
        r.raise_for_status()
        return r.json() if as_json else r.text
    r.raise_for_status()
    return None


def cache_dir():
    base = os.environ.get("APPDATA") or os.path.join(os.path.expanduser("~"), ".config")
    d = os.path.join(base, "EarningsInflection", "cache")
    os.makedirs(d, exist_ok=True)
    return d


_cik_map = {}


def cik_map(ua=None):
    """티커 → CIK (SEC company_tickers.json, 7일 캐시)."""
    if _cik_map:
        return _cik_map
    path = os.path.join(cache_dir(), "sec_tickers.json")
    js = None
    if os.path.exists(path) and time.time() - os.path.getmtime(path) < 7 * 86400:
        try:
            with open(path, encoding="utf-8") as f:
                js = json.load(f)
        except (OSError, ValueError):
            js = None
    if js is None:
        js = _sec_get("https://www.sec.gov/files/company_tickers.json", ua, as_json=True)
        try:
            with open(path, "w", encoding="utf-8") as f:
                json.dump(js, f)
        except OSError:
            pass
    for v in js.values():
        _cik_map[str(v["ticker"]).upper().replace(".", "-")] = int(v["cik_str"])
    return _cik_map


# ======================================================================
# 미장: SEC 공시
# ======================================================================
SEC_ITEMS = ("2.02", "7.01", "8.01", "1.01")   # 실적 발표 · 공정공시(IR 자료·보도자료) · 기타 주요 사건 · 중요 계약


def sec_documents(ticker, ua=None, days=150, max_docs=4, today=None, max_chars=60000):
    """최근 8-K(6-K) 보도자료 본문. 반환 [{date, form, items, url, text}]"""
    today = today or dt.date.today()
    cik = cik_map(ua).get(ticker.upper())
    if not cik:
        return []
    sub = _sec_get(f"https://data.sec.gov/submissions/CIK{cik:010d}.json", ua, as_json=True)
    r = sub["filings"]["recent"]
    out = []
    for i in range(len(r["form"])):
        form, fdate = r["form"][i], r["filingDate"][i]
        if form not in ("8-K", "6-K"):
            continue
        d = dt.date.fromisoformat(fdate)
        if d > today:
            continue
        if (today - d).days > days:
            break
        items = r["items"][i] or ""
        if form == "8-K" and not any(x in items for x in SEC_ITEMS):
            continue
        acc = r["accessionNumber"][i]
        base = f"https://www.sec.gov/Archives/edgar/data/{cik}/{acc.replace('-', '')}"
        try:
            idx = _sec_get(f"{base}/{acc}-index.html", ua)
        except Exception:  # noqa: BLE001
            continue
        docs = []
        for row in re.findall(r"<tr[^>]*>(.*?)</tr>", idx, re.S):
            cells = [re.sub(r"<[^>]+>", "", c).strip() for c in re.findall(r"<td[^>]*>(.*?)</td>", row, re.S)]
            href = re.search(r'href="([^"]+)"', row)
            if len(cells) >= 4 and href and re.match(r"EX-99", cells[3] or "", re.I) and \
                    href.group(1).lower().endswith((".htm", ".html", ".txt")):
                docs.append(href.group(1))
        for h in docs[:2]:
            url = "https://www.sec.gov" + h if h.startswith("/") else f"{base}/{h}"
            try:
                text = html_to_text(_sec_get(url, ua))
            except Exception:  # noqa: BLE001
                continue
            out.append({"date": d, "form": form, "items": items, "url": url, "text": text[:max_chars]})
        if len(out) >= max_docs:
            break
    return out


BACKLOG_TAGS = {
    "rpo": ["RevenueRemainingPerformanceObligation"],
    "cl": ["ContractWithCustomerLiabilityCurrent", "DeferredRevenueCurrent"],
}


def _concept_series(cik, tag, ua):
    try:
        js = _sec_get(f"https://data.sec.gov/api/xbrl/companyconcept/CIK{cik:010d}/us-gaap/{tag}.json", ua, as_json=True)
    except Exception:  # noqa: BLE001
        return []
    vals = {}
    for u in (js.get("units") or {}).get("USD", []):
        if u.get("form") in ("10-Q", "10-K", "20-F", "40-F") and u.get("end"):
            vals[u["end"]] = u["val"]
    return sorted((dt.date.fromisoformat(k), float(v)) for k, v in vals.items())


def _yoy(series):
    if not series:
        return None, None, None
    d, v = series[-1]
    prev = [x for x in series if abs((d - x[0]).days - 365) <= 45]
    if not prev or prev[-1][1] <= 0:
        return v, None, d
    return v, v / prev[-1][1] - 1, d


def sec_backlog(ticker, ua=None):
    """수주잔고(RPO)·계약부채(선수금·예약판매) 최신값과 전년 대비 증가율."""
    cik = cik_map(ua).get(ticker.upper())
    out = {}
    if not cik:
        return out
    for key, tags in BACKLOG_TAGS.items():
        for tag in tags:
            s = _concept_series(cik, tag, ua)
            if s and (dt.date.today() - s[-1][0]).days < 270:
                v, g, d = _yoy(s)
                out.update({key: v, f"{key}_yoy": g, f"{key}_date": d.isoformat()})
                break
    return out


DISCOVER_US = ['"commercial launch"', '"mass production"', '"volume production"', '"record backlog"',
               '"raises full-year guidance"', '"raised its full-year"', '"FDA approval of"', '"commercial operation"',
               '"pre-orders"', '"largest contract"']


def sec_discover(ua=None, days=45, queries=None, today=None, log=print):
    """이벤트 먼저 찾기 — 최근 공시 전문 검색으로 촉매 문구가 나온 회사. 반환 {ticker: [(문구, 날짜)]}"""
    today = today or dt.date.today()
    start = (today - dt.timedelta(days=days)).isoformat()
    hits = {}
    for q in queries or DISCOVER_US:
        url = ("https://efts.sec.gov/LATEST/search-index?q=" + requests.utils.quote(q) +
               f"&forms=8-K,6-K&dateRange=custom&startdt={start}&enddt={today.isoformat()}")
        try:
            js = _sec_get(url, ua, as_json=True)
        except Exception as e:  # noqa: BLE001
            log(f"  공시 검색 실패 {q}: {e}")
            continue
        for h in (js.get("hits") or {}).get("hits", []):
            s = h.get("_source", {})
            for nm in s.get("display_names", []):
                m = re.search(r"\(([A-Z][A-Z0-9.\-]{0,6})(?:,\s*[A-Z0-9.\-]+)*\)", nm)
                if m:
                    hits.setdefault(m.group(1).replace(".", "-"), []).append((q.strip('"'), s.get("file_date", "")))
    return hits


# ======================================================================
# 국장: DART · 네이버
# ======================================================================
def dart_list(name, days=180, today=None):
    """DART 공시 검색(키 불필요) — 회사명 정확히 일치하는 공시만. 반환 [{date, title, rcpNo}]. 12시간 재사용."""
    import datacache as dc
    today = today or dt.date.today()
    return dc.memo("dart", f"list:{name}:{days}:{today}", lambda: _dart_list_raw(name, days, today), 12 * dc.HOUR)


def _dart_list_raw(name, days, today):
    data = {"currentPage": 1, "maxResults": 100, "maxLinks": 10, "sort": "date", "series": "desc",
            "textCrpNm": name, "startDate": (today - dt.timedelta(days=days)).strftime("%Y%m%d"),
            "endDate": today.strftime("%Y%m%d")}
    r = requests.post("https://dart.fss.or.kr/dsab007/detailSearch.ax", data=data, timeout=15,
                      headers={**NAVER_H, "X-Requested-With": "XMLHttpRequest"})
    r.raise_for_status()
    out = []
    for row in re.findall(r"<tr>(.*?)</tr>", r.text, re.S):
        a = re.search(r'rcpNo=(\d+)"[^>]*>\s*(.*?)\s*</a>', row, re.S)
        corp = re.search(r"openCorpInfoNew\([^)]*\)[^>]*>\s*(.*?)\s*</a>", row, re.S)
        d = re.search(r"<td>(\d{4}\.\d{2}\.\d{2})</td>", row)
        if not (a and d):
            continue
        cname = re.sub(r"\s+", "", corp.group(1)) if corp else ""
        if cname and cname != re.sub(r"\s+", "", name):
            continue
        title = re.sub(r"\s+", " ", re.sub(r"<[^>]+>", "", a.group(2))).strip()
        out.append({"date": dt.date(*map(int, d.group(1).split("."))), "title": title, "rcpNo": a.group(1)})
    return out


def dart_text(rcp_no):
    """공시 본문 — 제출된 공시는 바뀌지 않으므로 180일 재사용."""
    import datacache as dc
    return dc.memo("dart", f"text:{rcp_no}", lambda: _dart_text_raw(rcp_no), 180 * dc.DAY, keep=lambda v: bool(v))


def _dart_text_raw(rcp_no):
    m = requests.get(f"https://dart.fss.or.kr/dsaf001/main.do?rcpNo={rcp_no}", headers=NAVER_H, timeout=15).text
    v = re.search(r'viewDoc\("(\d+)",\s*"(\d+)",\s*"(\d+)",\s*"(\d+)",\s*"(\d+)",\s*"(\w+)"', m)
    if not v:
        return ""
    u = ("https://dart.fss.or.kr/report/viewer.do?rcpNo={}&dcmNo={}&eleId={}&offset={}&length={}&dtd={}"
         .format(*v.groups()))
    t = requests.get(u, headers=NAVER_H, timeout=15).text
    return re.sub(r"\s+", " ", html_to_text(t).replace("\n", " | "))


def _num(s):
    try:
        return float(str(s).replace(",", "").strip())
    except (TypeError, ValueError):
        return None


def parse_contract(text):
    """단일판매·공급계약 공시 본문 → {name, amount, pct, start, end}"""
    def grab(rx):
        m = re.search(rx, text)
        return m.group(1).strip() if m else None
    out = {"name": grab(r"체결계약명\s*\|\s*([^|]+)"),
           "amount": _num(grab(r"계약금액(?:\s*총액)?\s*\(원\)\s*\|\s*([\d,]+)")),
           "pct": _num(grab(r"매출액\s*대비\s*\(%\)\s*\|\s*([\d.,]+)")),
           "start": grab(r"시작일\s*\|\s*(\d{4}-\d{2}-\d{2})"),
           "end": grab(r"종료일\s*\|\s*(\d{4}-\d{2}-\d{2})")}
    return out


def parse_facility(text):
    """신규시설투자 공시 본문 → {target, amount, pct, start, end}"""
    def grab(rx):
        m = re.search(rx, text)
        return m.group(1).strip() if m else None
    return {"target": grab(r"투자대상\s*\|\s*([^|]+)"),
            "amount": _num(grab(r"투자금액\s*\(원\)\s*\|\s*([\d,]+)")),
            "pct": _num(grab(r"자기자본\s*대비\s*\(%\)\s*\|\s*([\d.,]+)")),
            "start": grab(r"시작일\s*\|\s*(\d{4}-\d{2}-\d{2})"),
            "end": grab(r"종료일\s*\|\s*(\d{4}-\d{2}-\d{2})")}


def dart_evidence(name, today=None, max_contracts=6, log=None):
    """DART 공시 → 근거 목록, 부정 신호, 최근 180일 계약 합계(매출액 대비 %)."""
    today = today or dt.date.today()
    ev, neg, pct_sum = [], [], 0.0
    lst = dart_list(name, 180, today)
    n_con = n_inv = 0
    for it in lst:
        t = it["title"]
        url = f"https://dart.fss.or.kr/dsaf001/main.do?rcpNo={it['rcpNo']}"
        if "단일판매" in t and "공급계약" in t and "해지" not in t and n_con < max_contracts:
            n_con += 1
            try:
                c = parse_contract(dart_text(it["rcpNo"]))
            except Exception:  # noqa: BLE001
                continue
            pct = c.get("pct") or 0.0
            pct_sum += pct
            m = None
            try:
                s, e = dt.date.fromisoformat(c["start"]), dt.date.fromisoformat(c["end"])
                mid = s + (e - s) / 2
                m = (mid - today).days / 30.44
            except (TypeError, ValueError):
                pass
            # 매출 인식은 계약기간에 걸쳐 일어남 — 계약 규모(매출 대비 %)가 핵심
            size = 0.5 + min(pct, 30.0) / 60.0
            f = 1.0 if m is not None and -6 <= m <= 24 else timing_factor(m)
            amt = f"{c['amount'] / 1e8:,.0f}억원" if c.get("amount") else "금액 미기재"
            ev.append({"type": "수주·대형 계약", "score": round(min(1.0, size * f), 3), "months": None if m is None else round(m, 1),
                       "timing": f"계약기간 {c.get('start') or '?'} ~ {c.get('end') or '?'}",
                       "text": f"단일판매·공급계약: {c.get('name') or '-'} {amt} (매출액 대비 {pct:.1f}%)",
                       "source": "DART", "date": it["date"].isoformat(), "url": url, "pct": pct})
        elif "해지" in t and "공급계약" in t:
            neg.append({"type": "수주·대형 계약", "text": t, "source": "DART", "date": it["date"].isoformat(),
                        "url": url, "score": 0.8})
        elif "신규시설투자" in t and n_inv < 3:
            n_inv += 1
            try:
                c = parse_facility(dart_text(it["rcpNo"]))
            except Exception:  # noqa: BLE001
                continue
            pct = c.get("pct") or 0.0
            m = None
            try:
                m = (dt.date.fromisoformat(c["end"]) - today).days / 30.44      # 설비 완공(가동) 예정 시점
            except (TypeError, ValueError):
                pass
            size = 0.5 + min(pct, 30.0) / 60.0
            amt = f"{c['amount'] / 1e8:,.0f}억원" if c.get("amount") else "금액 미기재"
            ev.append({"type": "공장·설비 가동", "score": round(min(1.0, size * timing_factor(m)), 3),
                       "months": None if m is None else round(m, 1),
                       "timing": f"완공 예정 {c.get('end') or '?'} ({timing_label(m)})",
                       "text": f"신규시설투자: {c.get('target') or '-'} {amt} (자기자본 대비 {pct:.1f}%)",
                       "source": "DART", "date": it["date"].isoformat(), "url": url})
        elif "투자판단관련주요경영사항" in t.replace(" ", "") and n_inv < 3:
            n_inv += 1
            try:
                txt = dart_text(it["rcpNo"])
            except Exception:  # noqa: BLE001
                continue
            e2, n2 = extract(txt, source="DART", doc_date=it["date"], today=today, url=url, max_items=3)
            ev += e2
            neg += n2
    return ev, neg, pct_sum


def naver_research(code, days=150, today=None):
    import datacache as dc
    today = today or dt.date.today()
    js = dc.memo("research", f"{code}", lambda: requests.get(
        f"https://m.stock.naver.com/api/research/stock/{code}?pageSize=20", headers=NAVER_H, timeout=10).json(),
        12 * dc.HOUR, keep=lambda v: v is not None)
    out = []
    for x in js or []:
        try:
            d = dt.date.fromisoformat(x["writeDate"])
        except (KeyError, ValueError):
            continue
        if (today - d).days > days:
            continue
        prev = _html.unescape(re.sub(r"<[^>]+>", " ", x.get("previewContent") or "")).replace("\xa0", " ")
        out.append({"date": d, "title": x.get("title", ""), "broker": x.get("brokerName", ""), "text": prev,
                    "url": f"https://m.stock.naver.com/research/company/{x.get('researchId')}"})
    return out


def naver_news(code, pages=2):
    out = []
    for p in range(1, pages + 1):
        js = requests.get(f"https://m.stock.naver.com/api/news/stock/{code}?pageSize=20&page={p}",
                          headers=NAVER_H, timeout=10).json()
        for grp in js or []:
            for it in grp.get("items", []):
                try:
                    d = dt.datetime.strptime(it["datetime"][:8], "%Y%m%d").date()
                except (KeyError, ValueError):
                    continue
                out.append({"date": d, "title": _html.unescape(it.get("titleFull") or it.get("title") or ""),
                            "url": it.get("mobileNewsUrl", "")})
    return out


KR_DISCOVER = re.compile(r"변곡|턴어라운드|흑자\s*전환|레벨\s*업|본격|신작|양산|수주|신공장|증설|허가|승인|출시|입점|수출")


def naver_discover(days=45, today=None, max_pages=25):
    """이벤트 먼저 찾기 — 최근 증권사 리포트 중 제목에 변곡·수주·신작·양산 등이 들어간 종목. 반환 {종목코드: [제목]}"""
    today = today or dt.date.today()
    hits = {}
    for p in range(1, max_pages + 1):
        js = requests.get(f"https://m.stock.naver.com/api/research/company?pageSize=100&page={p}",
                          headers=NAVER_H, timeout=10).json()
        if not js:
            break
        old = False
        for x in js:
            try:
                d = dt.date.fromisoformat(x["writeDate"])
            except (KeyError, ValueError):
                continue
            if (today - d).days > days:
                old = True
                continue
            if KR_DISCOVER.search(x.get("title", "")):
                hits.setdefault(str(x.get("itemCode")), []).append(f"{x['writeDate']} {x.get('title')}")
        if old:
            break
    return hits


# ======================================================================
# 사용자 촉매 (직접 입력)
# ======================================================================
IMPACT_W = {"상": 1.0, "중": 0.75, "하": 0.5}


def manual_path():
    d = os.path.dirname(cache_dir())
    return os.path.join(d, "my_catalysts.json")


def load_manual():
    try:
        with open(manual_path(), encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return []


def save_manual(items):
    with open(manual_path(), "w", encoding="utf-8") as f:
        json.dump(items, f, ensure_ascii=False, indent=1)


def parse_when(s, today=None):
    """'2027-03', '2027-03-15', '2027 상반기', '27년 하반기', '2027Q2' → 날짜"""
    today = today or dt.date.today()
    s = str(s or "").strip()
    s = re.sub(r"^(20\d\d|\d\d)\s+(?=상반기|하반기|[1-4]\s*분기|초|중반|말|연말)", r"\1년 ", s)
    m = re.match(r"(20\d\d)[-./](\d{1,2})(?:[-./](\d{1,2}))?$", s)
    if m:
        return dt.date(int(m.group(1)), int(m.group(2)), int(m.group(3) or 15))
    m = re.match(r"(20\d\d)\s*Q([1-4])$", s, re.I)
    if m:
        q = int(m.group(2))
        return _mid(int(m.group(1)), 3 * q - 2, 3 * q)
    ds = event_dates(s if "년" in s or not re.match(r"^20\d\d$", s) else f"in {s}", today)
    if re.match(r"^20\d\d$", s):
        return dt.date(int(s), 6, 30)
    return ds[0] if ds else None


def manual_evidence(ticker, items, today=None):
    today = today or dt.date.today()
    ev = []
    for it in items:
        if str(it.get("ticker", "")).upper() != ticker.upper():
            continue
        d = parse_when(it.get("when"), today)
        m = None if d is None else (d - today).days / 30.44
        sc = IMPACT_W.get(it.get("impact", "중"), 0.75) * timing_factor(m)
        ev.append({"type": it.get("type") or "신작·신제품 출시", "score": round(min(1.0, sc), 3),
                   "months": None if m is None else round(m, 1), "timing": timing_label(m),
                   "text": f"(내 입력) {it.get('event', '')}" + (f" — {it['note']}" if it.get("note") else ""),
                   "source": "내 입력", "date": it.get("added", today.isoformat()), "url": ""})
    return ev


# ======================================================================
# 종목별 촉매 수집 (규칙 기반)
# ======================================================================
def collect(row: dict, *, ua=None, today=None, manual=None, fy_end_month=12, log=None):
    """한 종목의 촉매 근거를 모은다. 반환 dict(cat_points, cat_summary, cat_top, cat_neg, evidence, docs_text, backlog…)"""
    today = today or dt.date.today()
    t, mk = row["ticker"], row.get("market")
    ev, neg, docs_for_ai, extra, errs = [], [], [], {}, []
    if mk == "US":
        try:
            for d in sec_documents(t, ua, today=today):
                e, n = extract(d["text"], source="공시", doc_date=d["date"], today=today, url=d["url"],
                               fy_end_month=fy_end_month)
                ev += e
                neg += n
                docs_for_ai.append((f"SEC {d['form']} {d['items']} ({d['date']})", d["text"]))
        except Exception as e:  # noqa: BLE001
            errs.append(f"SEC 공시: {str(e)[:60]}")
        try:
            extra.update(sec_backlog(t, ua))
        except Exception as e:  # noqa: BLE001
            errs.append(f"SEC 수주잔고: {str(e)[:60]}")
    else:
        code, name = str(row.get("code") or t[:6]), str(row.get("name") or "")
        try:
            e, n, pct = dart_evidence(name, today)
            ev += e
            neg += n
            extra["contract_pct_180d"] = pct
            docs_for_ai += [(f"DART {x['date']}", x["text"]) for x in e]
        except Exception as e:  # noqa: BLE001
            errs.append(f"DART: {str(e)[:60]}")
        try:
            for r in naver_research(code, today=today):
                txt = f"{r['title']}. {r['text']}"
                e, n = extract(txt, source="리포트", doc_date=r["date"], today=today, url=r["url"], max_items=4)
                for x in e:
                    x["text"] = f"[{r['broker']}] " + x["text"]
                ev += e
                neg += n
                docs_for_ai.append((f"리포트 {r['date']} {r['broker']}", txt))
        except Exception as e:  # noqa: BLE001
            errs.append(f"리포트: {str(e)[:60]}")
        try:
            news = naver_news(code)
            short = re.sub(r"\s|\(주\)|주식회사", "", name)
            news = [r for r in news if short and short[:4] in re.sub(r"\s", "", r["title"])]   # 그 회사 이름이 들어간 기사만
            for r in news[:40]:
                e, n = extract(r["title"] + ".", source="뉴스", doc_date=r["date"], today=today, url=r["url"], max_items=1)
                ev += e
                neg += n
            docs_for_ai.append(("뉴스 제목", "\n".join(f"{r['date']} {r['title']}" for r in news[:40])))
        except Exception as e:  # noqa: BLE001
            errs.append(f"뉴스: {str(e)[:60]}")
    ev += manual_evidence(t, manual if manual is not None else load_manual(), today)
    ev.sort(key=lambda e: -e["score"])
    p, summary, top, neg_hit = points(ev, neg)
    return {"cat_points": p, "cat_summary": summary, "cat_types": ", ".join(e["type"] for e in top[:3]) or "-",
            "cat_when": top[0]["timing"] if top else "-", "cat_neg": " / ".join(n["text"][:60] for n in neg_hit[:2]) or "-",
            "evidence": ev[:25], "negatives": neg[:8], "docs_for_ai": docs_for_ai, "cat_errors": "; ".join(errs) or "",
            **extra}


# ======================================================================
# (선택) Claude AI 분석 — 사용자 API 키가 있을 때만
# ======================================================================
AI_MODEL_DEFAULT = "claude-opus-5-5"
AI_SCHEMA = {
    "type": "object",
    "properties": {
        "catalysts": {"type": "array", "items": {
            "type": "object",
            "properties": {
                "type": {"type": "string", "enum": TYPE_NAMES + ["기타"]},
                "event": {"type": "string"},
                "expected_timing": {"type": "string"},
                "months_ahead": {"type": "integer"},
                "impact": {"type": "string", "enum": ["high", "medium", "low"]},
                "confidence": {"type": "string", "enum": ["high", "medium", "low"]},
                "evidence": {"type": "string"},
                "source": {"type": "string"},
            },
            "required": ["type", "event", "expected_timing", "months_ahead", "impact", "confidence", "evidence", "source"],
            "additionalProperties": False}},
        "negatives": {"type": "array", "items": {
            "type": "object",
            "properties": {"event": {"type": "string"}, "evidence": {"type": "string"}},
            "required": ["event", "evidence"], "additionalProperties": False}},
        "summary": {"type": "string"},
    },
    "required": ["catalysts", "negatives", "summary"],
    "additionalProperties": False,
}
AI_SYSTEM = (
    "너는 '실적 변곡점·촉매 투자' 애널리스트다. 주어진 공시·리포트·뉴스 발췌만 근거로, 앞으로 이 회사의 이익을 크게 늘릴 "
    "구체적인 사업 이벤트(신작·신제품 출시, 양산 개시·신규 고객, 대형 수주의 매출 인식, 신약 승인·상업화, 해외 대형 유통 입점, "
    "신규 공장 가동, 적자 사업 철수·비용 절감, 발전소 상업 운전, 대규모 계약 매출 인식 등)를 찾는다.\n"
    "- 이미 끝나서 실적에 반영된 일, 막연한 기대, 회사와 무관한 일반론은 넣지 않는다.\n"
    "- months_ahead: 오늘 날짜 기준 그 사건이 실적에 반영되기 시작하는 시점까지 개월 수(정수). 알 수 없으면 -99.\n"
    "- impact: 회사 전체 이익에 미칠 크기(high=이익 30%↑ 증가 가능, medium=10~30%, low=10% 미만).\n"
    "- confidence: 발췌에 날짜·규모가 명시돼 있으면 high, 회사가 계획만 밝혔으면 medium, 추정이면 low.\n"
    "- evidence: 발췌 원문에서 그대로 인용(200자 이내). 원문에 없는 내용을 지어내지 말 것.\n"
    "- negatives: 연기·취소·하향 등 촉매를 약하게 만드는 내용.\n"
    "- summary: 한국어 1~2문장. 6~12개월 안에 이익을 바꿀 구체적 계기가 있는지, 그리고 그것이 얼마나 알려졌는지.\n"
    "event·expected_timing·summary는 한국어로 쓴다."
)
_AI_IMPACT = {"high": 1.0, "medium": 0.7, "low": 0.4}
_AI_CONF = {"high": 1.0, "medium": 0.8, "low": 0.6}


def _ai_context(row, docs, evidence, limit=24000):
    parts = []
    used = 0
    best = sorted(evidence, key=lambda e: -e["score"])[:40]
    if best:
        s = "\n".join(f"- ({e['source']} {e['date']}) {e['text']}" for e in best)
        parts.append("[규칙 기반으로 먼저 고른 문장]\n" + s)
        used += len(s)
    for title, text in docs:
        if used >= limit:
            break
        chunk = text[: max(0, min(8000, limit - used))]
        parts.append(f"[{title}]\n{chunk}")
        used += len(chunk)
    return "\n\n".join(parts)


def ai_analyze(row, docs, evidence, *, api_key=None, model=None, today=None):
    """Claude 로 촉매를 구조화해 추출. 반환 (근거 목록, 부정 신호 목록, 요약). 실패하면 예외.
    같은 날 같은 자료·같은 모델이면 저장해 둔 분석을 재사용한다 (API 비용·시간 절약)."""
    import hashlib
    import datacache as dc
    today = today or dt.date.today()
    user = (f"오늘 날짜: {today.isoformat()}\n회사: {row.get('name')} ({row.get('ticker')}, {row.get('market')})\n"
            f"업종: {row.get('sector') or '-'} / {row.get('industry') or '-'}\n\n" + _ai_context(row, docs, evidence))
    m = model or AI_MODEL_DEFAULT
    key = hashlib.sha256(f"{m}\n{AI_SYSTEM}\n{user}".encode("utf-8")).hexdigest()
    return dc.memo("ai", f"{row.get('ticker')}_{key[:24]}", lambda: _ai_call(user, api_key, model, today), dc.DAY)


def _ai_call(user, api_key, model, today):
    import anthropic
    client = anthropic.Anthropic(api_key=api_key) if api_key else anthropic.Anthropic()
    kw = dict(model=model or AI_MODEL_DEFAULT, max_tokens=16000, system=AI_SYSTEM,
              messages=[{"role": "user", "content": user}],
              output_config={"effort": "medium", "format": {"type": "json_schema", "schema": AI_SCHEMA}})
    if (model or AI_MODEL_DEFAULT).startswith(("claude-opus-5", "claude-fable-5", "claude-sonnet-5-5")):
        resp = client.beta.messages.create(betas=["server-side-fallback-2026-07-01"], fallbacks="default", **kw)
    else:
        resp = client.messages.create(**kw)
    if resp.stop_reason == "refusal":
        raise RuntimeError("AI가 분석을 거절했습니다")
    if resp.stop_reason == "max_tokens":
        raise RuntimeError("AI 응답이 길이 제한에 걸렸습니다")
    text = next((b.text for b in resp.content if b.type == "text"), "")
    data = json.loads(text)
    ev = []
    for c in data.get("catalysts", []):
        m = c.get("months_ahead")
        m = None if m is None or m <= -90 else float(m)
        sc = _AI_IMPACT.get(c.get("impact"), 0.5) * _AI_CONF.get(c.get("confidence"), 0.7) * timing_factor(m)
        ev.append({"type": c.get("type") if c.get("type") in TYPE_NAMES else "가이던스·실적 변곡",
                   "score": round(min(1.0, sc), 3), "months": m, "timing": c.get("expected_timing") or timing_label(m),
                   "text": f"(AI) {c.get('event')} — 근거: “{c.get('evidence', '')[:160]}”",
                   "source": "AI", "date": today.isoformat(), "url": "", "impact": c.get("impact"),
                   "confidence": c.get("confidence")})
    neg = [{"type": "-", "text": f"(AI) {n.get('event')} — “{n.get('evidence', '')[:120]}”", "source": "AI",
            "date": today.isoformat(), "url": "", "score": 0.6} for n in data.get("negatives", [])]
    return ev, neg, data.get("summary", "")
