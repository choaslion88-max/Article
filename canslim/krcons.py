"""국장 컨센서스 보충 — Yahoo 에 전망치가 없는 국장 종목을 WiseReport(네이버 증권 '종목분석' 화면의 출처)로 채운다.

받는 것 (종목당 요청 4번, 6시간 저장):
  - 연간 실적·추정치 표 (c1050001_data flag 2)  : 작년 실적, 올해·내년 EPS·매출 추정치
  - 회계연도별 컨센서스 추이 (flag 4)          : 오늘 / 1주 전 / 1개월 전 / 3개월 전 / 1년 전 값 → 30·90일 상향률
  - 기업현황 '투자의견 컨센서스' (c1010001)     : 추정기관수(애널리스트 수)
Yahoo 와 다른 점: 컨센서스는 '최근 3개월간 증권사 추정치의 평균'이고, 상향·하향 건수는 제공되지 않는다.
"""
from __future__ import annotations

import datetime as dt
import re
import threading
import time

import requests

import datacache as dc

BASE = "https://navercomp.wisereport.co.kr"
HEADERS = {"User-Agent": "Mozilla/5.0", "Referer": "https://finance.naver.com/"}
SOURCE = "네이버 컨센서스(WiseReport)"
_lock = threading.Lock()
_last = [0.0]
MIN_GAP = 0.2                  # 초 — 한꺼번에 몰아서 요청하지 않게


def _num(s):
    if s is None:
        return None
    try:
        v = float(str(s).replace(",", "").strip())
        return v
    except (TypeError, ValueError):
        return None


def _wait():
    with _lock:
        gap = MIN_GAP - (time.time() - _last[0])
        if gap > 0:
            time.sleep(gap)
        _last[0] = time.time()


def _today():
    return (dt.datetime.now(dt.timezone.utc) + dt.timedelta(hours=9)).strftime("%Y%m%d")


def _data(code, flag, **extra):
    params = {"flag": flag, "cmp_cd": code, "finGubun": "MAIN", "frq": "0", "sDT": _today(), "chartType": "svg", **extra}

    def fetch():
        _wait()
        r = requests.get(f"{BASE}/company/ajax/c1050001_data.aspx", params=params, headers=HEADERS, timeout=15)
        r.raise_for_status()
        return r.json()
    key = f"{code}_f{flag}_{extra.get('yymm', '')}"
    return dc.memo("wise", key, fetch, dc.ESTIMATE_TTL, keep=lambda js: isinstance(js, dict) and "JsonData" in js)


def _company_html(code):
    def fetch():
        _wait()
        r = requests.get(f"{BASE}/v2/company/c1010001.aspx", params={"cmp_cd": code}, headers=HEADERS, timeout=20)
        r.raise_for_status()
        return r.text
    return dc.memo("wise", f"{code}_c1010001", fetch, dc.ESTIMATE_TTL, keep=lambda t: isinstance(t, str) and len(t) > 5000)


def parse_annual(js):
    """flag 2 → [(YYYYMM, 실적/추정 'A'|'E', {EPS, SALES})] (오래된 → 최신)"""
    out = []
    for row in (js or {}).get("JsonData") or []:
        m = re.match(r"(\d{4})\.(\d{2})\((A|E)\)", str(row.get("YYMM", "")))
        if not m:
            continue
        out.append((f"{m.group(1)}{m.group(2)}", m.group(3), {"EPS": _num(row.get("EPS")), "SALES": _num(row.get("SALES"))}))
    return sorted(out)


def parse_trend(js):
    """flag 4 → {항목명: [오늘, 1주 전, 1개월 전, 3개월 전, 1년 전]}"""
    out = {}
    for row in (js or {}).get("JsonData") or []:
        out[str(row.get("ACC_NM", ""))] = [_num(row.get(f"VAL{k}")) for k in range(1, 6)]
    return out


def parse_analysts(html):
    """기업현황 '투자의견 컨센서스' 표에서 '추정기관수' 칸의 값 (머리글 이름으로 칸을 찾는다). 없으면 None."""
    i = (html or "").find('id="cTB15"')
    if i < 0:
        return None
    seg = html[i:html.find("</table>", i) if html.find("</table>", i) > 0 else i + 4000]
    rows = re.findall(r"<tr[^>]*>(.*?)</tr>", seg, re.S)
    for k, row in enumerate(rows[:-1]):
        heads = [re.sub(r"<[^>]+>|\s+", "", h) for h in re.findall(r"<th[^>]*>(.*?)</th>", row, re.S)]
        if "추정기관수" not in heads:
            continue
        cells = [re.sub(r"<[^>]+>|\s+", "", c) for c in re.findall(r"<td[^>]*>(.*?)</td>", rows[k + 1], re.S)]
        j = heads.index("추정기관수")
        if len(cells) == len(heads) and j < len(cells):
            n = _num(cells[j])
            return n if n is not None and n >= 0 and float(n).is_integer() else None
        return None
    return None


def _month_end(yyyymm):
    y, m = int(yyyymm[:4]), int(yyyymm[4:])
    nxt = dt.date(y + (m == 12), m % 12 + 1, 1)
    return (nxt - dt.timedelta(days=1)).isoformat()


def consensus(code: str):
    """국장 종목의 컨센서스. 추정치가 없으면 {}.
    반환 키: fy0_eps, fy0_sales, fy1/fy2 의 eps·eps_7d·eps_30d·eps_90d·end·sales, analysts, est_src"""
    code = str(code)[:6]
    ann = parse_annual(_data(code, "2"))
    est = [x for x in ann if x[1] == "E"]
    act = [x for x in ann if x[1] == "A"]
    if not est or est[0][2].get("EPS") is None:
        return {}
    out = {"est_src": SOURCE}
    if act:
        out["fy0_eps"], out["fy0_sales"], out["fy0_end"] = act[-1][2]["EPS"], act[-1][2]["SALES"], _month_end(act[-1][0])
    for tag, item in zip(("fy1", "fy2"), est[:2]):
        yymm, _, vals = item
        out[f"{tag}_end"], out[f"{tag}_sales"] = _month_end(yymm), vals.get("SALES")
        out[f"{tag}_eps"] = vals.get("EPS")
        try:
            tr = parse_trend(_data(code, "4", yymm=yymm)).get("EPS(원)")
        except Exception:  # noqa: BLE001
            tr = None
        if tr and tr[0] is not None:
            out[f"{tag}_eps"] = tr[0]
            out[f"{tag}_eps_7d"], out[f"{tag}_eps_30d"], out[f"{tag}_eps_90d"] = tr[1], tr[2], tr[3]
    try:
        out["analysts"] = parse_analysts(_company_html(code))
    except Exception:  # noqa: BLE001
        out["analysts"] = None
    return out


def safe_consensus(code: str):
    """네트워크 오류 등은 조용히 {} (보충 실패해도 Yahoo 결과는 그대로)."""
    try:
        return consensus(code)
    except Exception:  # noqa: BLE001
        return {}
