"""DART 오픈API: 실적 공시일과 과거 분기 재무(매출액·영업이익).

인증키는 환경변수 DART_API_KEY 또는 실행 폴더의 dart_key.txt에서 읽는다. 저장소에는 넣지 않는다.
"""
import json
import os
import re
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import date, timedelta

import pandas as pd
import requests

from . import paths
from .paths import CACHE, KEY_FILE

API = "https://opendart.fss.or.kr/api/"
DIR = CACHE / "dart"
REPORTS = {"11013": "03", "11012": "06", "11014": "09", "11011": "12"}  # 보고서 코드 -> 분기 말 월


def api_key() -> str | None:
    k = os.environ.get("DART_API_KEY", "").strip()
    if not k and KEY_FILE.exists():
        k = KEY_FILE.read_text().strip()
    return k or None


def _get(endpoint: str, **params) -> dict:
    for i in range(4):
        try:
            j = requests.get(API + endpoint, params={"crtfc_key": api_key(), **params}, timeout=(10, 60)).json()
            if j.get("status") in ("000", "013"):  # 013: 데이터 없음
                return j
            if j.get("status") in ("010", "011", "012", "020", "901"):
                raise RuntimeError(f"DART 오류 {j.get('status')}: {j.get('message')}")
        except (requests.RequestException, ValueError):
            pass
        time.sleep(2 * (i + 1))
    raise RuntimeError(f"DART 요청 실패: {endpoint}")


def _load(path):
    return json.loads(path.read_text()) if path.exists() else None


def _save(path, val):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(val, ensure_ascii=False))


def _list(bgn: date, end: date, **params) -> list[dict]:
    """공시 목록(최대 3개월 구간). 지난 구간은 영구 캐시, 오늘이 포함된 구간은 당일 캐시."""
    tag = "_".join(f"{k}{v}" for k, v in sorted(params.items()))
    stamp = "" if end < date.today() else f"_{date.today():%Y%m%d}"
    path = DIR / f"list_{tag}_{bgn:%Y%m%d}_{end:%Y%m%d}{stamp}.json"
    rows = _load(path)
    if rows is not None:
        return rows
    rows, page = [], 1
    while True:
        j = _get("list.json", bgn_de=f"{bgn:%Y%m%d}", end_de=f"{end:%Y%m%d}",
                 page_count=100, page_no=page, **params)
        rows += [{"corp": x["corp_code"], "code": x["stock_code"], "name": re.sub(r"\s+", "", x["report_nm"]),
                  "date": x["rcept_dt"]} for x in j.get("list", []) if x.get("stock_code")]
        if page >= int(j.get("total_page", 1)):
            break
        page += 1
    _save(path, rows)
    return rows


def _month_windows(start: date, end: date):
    cur = start.replace(day=1)
    while cur <= end:
        nxt = (cur.replace(day=28) + timedelta(days=4)).replace(day=1)
        yield max(cur, start), min(nxt - timedelta(days=1), end)
        cur = nxt


def provisional_dates(start: date) -> tuple[dict[str, list[str]], dict[str, str]]:
    """종목별 영업(잠정)실적 공시일 목록(YYYYMMDD, 정정 공시 제외)과 종목코드->고유번호."""
    wins = list(_month_windows(start, date.today()))
    with ThreadPoolExecutor(4) as ex:
        chunks = list(ex.map(lambda w: _list(w[0], w[1], pblntf_detail_ty="I002"), wins))
    out, corp = {}, {}
    for x in (r for ch in chunks for r in ch):
        corp[x["code"]] = x["corp"]
        if "영업(잠정)실적" in x["name"] and "정정" not in x["name"] and "자회사" not in x["name"]:
            out.setdefault(x["code"], set()).add(x["date"])
    return {k: sorted(v) for k, v in out.items()}, corp


def corp_codes(extra: dict[str, str]) -> dict[str, str]:
    """종목코드 -> DART 고유번호. 올해(없으면 작년) 사업보고서 제출 목록에서 만든다."""
    m = dict(extra)
    for y in (date.today().year, date.today().year - 1):
        for cls in ("Y", "K"):
            for x in _list(date(y, 3, 1), min(date(y, 4, 30), date.today()), pblntf_detail_ty="A001", corp_cls=cls) \
                    if date(y, 3, 1) <= date.today() else []:
                m.setdefault(x["code"], x["corp"])
    return m


def _num(s):
    try:
        return float(str(s).replace(",", ""))
    except ValueError:
        return None


def _parse_accounts(rows: list[dict]) -> dict[str, dict]:
    got = {}
    for x in rows:
        if x.get("sj_div") != "IS" or x.get("account_nm") not in ("매출액", "영업이익"):
            continue
        g = got.setdefault(x["corp_code"], {})
        if g.get("fs") == "CFS" and x["fs_div"] != "CFS":
            continue  # 연결 우선
        if x["fs_div"] == "CFS" and g.get("fs") != "CFS":
            g.clear()
        k = "sales" if x["account_nm"] == "매출액" else "op"
        g.update({"fs": x["fs_div"], "filed": x["rcept_no"][:8], "period_end": (x.get("thstrm_dt") or "")[-10:-3],
                  k: _num(x.get("thstrm_amount")), k + "_prev": _num(x.get("frmtrm_amount")),
                  k + "_cum": _num(x.get("thstrm_add_amount")), k + "_cum_prev": _num(x.get("frmtrm_add_amount"))})
    return got


def accounts(periods: list[tuple[int, str]], corps: list[str], batch: int = 50, workers: int = 8) -> dict:
    """(연도, 보고서)별 종목 재무. 종목 단위로 캐시하고 없는 종목만 여러 기간을 한꺼번에 병렬로 받는다."""
    today = f"{date.today():%Y%m%d}"
    stores, tasks = {}, []
    for y, r in periods:
        store = _load(DIR / f"fin_{y}_{r}.json") or {}
        stores[(y, r)] = store
        qend = date(y, int(REPORTS[r]), 28)
        if qend > date.today():
            continue
        settled = date.today() > qend + timedelta(days=120)  # 제출 기한이 충분히 지난 분기
        need = [c for c in corps if c not in store
                or (store[c].get("op") is None and not settled and store[c].get("asof") != today)]
        tasks += [(y, r, need[i:i + batch]) for i in range(0, len(need), batch)]
    if tasks:
        paths.say(f"DART 재무 수집: 요청 {len(tasks)}건 (처음 한 번만 오래 걸립니다)")

    def fetch(t):
        y, r, b = t
        rows = _get("fnlttMultiAcnt.json", corp_code=",".join(b), bsns_year=str(y), reprt_code=r).get("list", [])
        return t, _parse_accounts(rows)

    with ThreadPoolExecutor(workers) as ex:
        for n, ((y, r, b), got) in enumerate(ex.map(fetch, tasks), 1):
            for c in b:
                stores[(y, r)][c] = {**got.get(c, {}), "asof": today}
            if n % 10 == 0 or n == len(tasks):
                paths.say(f"DART 재무 수집 {n}/{len(tasks)}")
    for (y, r) in {(t[0], t[1]) for t in tasks}:
        _save(DIR / f"fin_{y}_{r}.json", stores[(y, r)])
    return stores


def quarterly(corps: dict[str, str], start_year: int) -> dict[str, list[dict]]:
    """종목별 분기 실적: quarter(YYYYMM), filed, op, op_prev, sales, sales_prev (단일 분기 금액)."""
    ids = sorted(set(corps.values()))
    out = {code: [] for code in corps}
    years = range(start_year, date.today().year + 1)
    stores = accounts([(y, r) for y in years for r in REPORTS], ids)
    for y in years:
        acc = {r: stores[(y, r)] for r in REPORTS}
        for code, corp in corps.items():
            q3 = acc["11014"].get(corp, {})
            for r, mm in REPORTS.items():
                a = acc[r].get(corp, {})
                if a.get("op") is None or a.get("period_end") != f"{y}.{mm}":
                    continue  # 자료 없음 또는 12월 결산이 아님
                row = {"quarter": f"{y}{mm}", "filed": a["filed"]}
                for k in ("op", "sales"):
                    cur, prev = a.get(k), a.get(k + "_prev")
                    if r == "11011":  # 4분기 = 연간 - 3분기 누적
                        c3, p3 = q3.get(k + "_cum"), q3.get(k + "_cum_prev")
                        cur = cur - c3 if None not in (cur, c3) else None
                        prev = prev - p3 if None not in (prev, p3) else None
                    row[k], row[k + "_prev"] = cur, prev
                if row["op"] is not None:
                    out[code].append(row)
    return out


def quarter_end(q: str) -> date:
    y, m = int(q[:4]), int(q[4:])
    return (date(y + (m == 12), m % 12 + 1, 1)) - timedelta(days=1)


def expected_quarter(d: date) -> str:
    """공시일 기준으로 해당 공시가 다루는 분기(직전 분기 말)."""
    m = (d.month - 1) // 3 * 3
    return f"{d.year - 1}12" if m == 0 else f"{d.year}{m:02d}"


def build_events(quarters: list[dict], prov: list[str]) -> list[dict]:
    """분기별 실적 공개일 = 잠정실적 공시일(있으면) 또는 정기보고서 제출일."""
    pd_ = [pd.Timestamp(p) for p in prov]
    ev, used = [], set()
    for q in quarters:
        qe, filed = pd.Timestamp(quarter_end(q["quarter"])), pd.Timestamp(q["filed"])
        cand = [p for p in pd_ if qe < p <= filed]
        used.update(cand)
        ev.append({**q, "date": min(cand) if cand else filed, "provisional": bool(cand)})
    last_q = max((e["quarter"] for e in ev), default="")
    for p in pd_:  # 정기보고서가 아직 안 나온 최근 잠정실적: 재무 수치는 비워 둔다
        q = expected_quarter(p.date())
        if p not in used and q > last_q:
            ev.append({"quarter": q, "date": p, "provisional": True, "op": None})
            last_q = q
    return sorted(ev, key=lambda e: e["date"])


def earnings_events(codes: list[str], start: date) -> dict[str, list[dict]]:
    prov, corp_extra = provisional_dates(start)
    cmap = corp_codes(corp_extra)
    corps = {c: cmap[c] for c in codes if c in cmap}
    q = quarterly(corps, start.year)
    return {c: build_events(q.get(c, []), prov.get(c, [])) for c in codes}
