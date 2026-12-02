import os
import sys
import types

import pandas as pd

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import krcons  # noqa: E402

ANNUAL = {"JsonData": [
    {"YYMM": "2024.12(A)", "EPS": "4,950", "SALES": "3,008,709.0"},
    {"YYMM": "2025.12(A)", "EPS": "6,564", "SALES": "3,336,059.4"},
    {"YYMM": "2026.12(E)", "EPS": "45,515", "SALES": "7,208,003.5"},
    {"YYMM": "2027.12(E)", "EPS": "73,908", "SALES": "10,110,656.6"},
]}


def _trend(cur, wk, m1, m3, y1):
    return {"JsonData": [{"ACC_NM": "투자의견(점수)", "VAL1": 4.0, "VAL2": 4.0, "VAL3": 4.0, "VAL4": 4.0, "VAL5": 4.0},
                         {"ACC_NM": "EPS(원)", "VAL1": cur, "VAL2": wk, "VAL3": m1, "VAL4": m3, "VAL5": y1}], "YYMM": "x"}


HTML_22 = ('<table id="cTB15"><tr><td rowspan="2">4.00</td><th>투자의견</th><th>목표주가<span>(원)</span></th>'
           '<th>EPS<span>(원)</span></th><th>PER<span>(배)</span></th><th>추정기관수</th></tr>'
           '<tr><td>4.00</td><td>458,182</td><td>45,515</td><td>4.24</td><td>22</td></tr></table>' + " " * 6000)
HTML_BLANK = HTML_22.replace("<td>4.00</td><td>458,182</td><td>45,515</td><td>4.24</td><td>22</td>",
                             "<td> <b>&nbsp;</b> </td><td></td><td>2,052</td><td>29.87</td><td></td>")


def test_parsers():
    a = krcons.parse_annual(ANNUAL)
    assert [x[0] for x in a] == ["202412", "202512", "202612", "202712"] and a[2][1] == "E" and a[3][2]["EPS"] == 73908
    t = krcons.parse_trend(_trend(73907.5, 73907.5, 70000, 68400.8, 11543))
    assert t["EPS(원)"] == [73907.5, 73907.5, 70000, 68400.8, 11543]          # 오늘·1주·1개월·3개월·1년 전
    assert krcons.parse_analysts(HTML_22) == 22
    assert krcons.parse_analysts(HTML_BLANK) is None                          # 빈 칸을 PER(29.87)로 읽지 않음
    assert krcons.parse_analysts("<html>no table</html>") is None


def test_consensus_assembles_same_fiscal_year(monkeypatch):
    def data(code, flag, **kw):
        if flag == "2":
            return ANNUAL
        return _trend(45515, 45515, 44000, 48058, 10911) if kw.get("yymm") == "202612" else \
            _trend(73908, 73908, 70000, 68401, 11543)
    monkeypatch.setattr(krcons, "_data", data)
    monkeypatch.setattr(krcons, "_company_html", lambda code: HTML_22)
    c = krcons.consensus("005930")
    assert c["fy0_eps"] == 6564 and c["fy1_eps"] == 45515 and c["fy1_eps_30d"] == 44000 and c["fy1_eps_90d"] == 48058
    assert c["fy2_eps"] == 73908 and c["fy2_eps_30d"] == 70000 and c["fy1_end"] == "2026-12-31"
    assert c["fy2_end"] == "2027-12-31" and c["analysts"] == 22 and c["fy0_sales"] == 3336059.4
    monkeypatch.setattr(krcons, "_data", lambda code, flag, **kw: {"JsonData": ANNUAL["JsonData"][:2]})
    assert krcons.consensus("000000") == {}                                    # 추정치가 없으면 빈 값


def _no_trend_yahoo(monkeypatch, mod):
    import ydata
    e = pd.DataFrame()
    monkeypatch.setattr(ydata, "estimates", lambda t, retries=4: (
        types.SimpleNamespace(), {"tr": e, "rv": e, "ee": e, "re": e, "ends": {}, "fetched": True},
        {"currency": "KRW", "shortName": t}, None))
    monkeypatch.setattr(ydata, "q_income", lambda *a, **k: e)
    monkeypatch.setattr(ydata, "a_income", lambda *a, **k: e)


FILL = {"est_src": krcons.SOURCE, "fy0_eps": 1000.0, "fy0_sales": 100.0, "fy0_end": "2025-12-31",
        "fy1_eps": 1500.0, "fy1_eps_7d": 1500.0, "fy1_eps_30d": 1400.0, "fy1_eps_90d": 1300.0, "fy1_end": "2026-12-31",
        "fy1_sales": 130.0, "fy2_eps": 2000.0, "fy2_eps_7d": 2000.0, "fy2_eps_30d": 1800.0, "fy2_eps_90d": 1700.0,
        "fy2_end": "2027-12-31", "fy2_sales": 160.0, "analysts": 6.0}


def test_earnmom_fills_korean_stock_without_yahoo_estimates(monkeypatch):
    import earnmom as em
    import krfin
    _no_trend_yahoo(monkeypatch, em)
    monkeypatch.setattr(krcons, "safe_consensus", lambda code: FILL)
    monkeypatch.setattr(krfin, "fundamentals_kr", lambda code, flows=True: {})
    r = em.fetch_one("012345.KS", "KOSPI")
    assert r["fy1_eps"] == 1500 and r["fy2_eps_30d"] == 1800 and r["fy1_analysts"] == 6 and r["est_src"] == krcons.SOURCE
    assert r["fy1_down30"] is None and r["fy1_end"] == "2026-12-31" and r["eps_ccy"] == "KRW"
    r.update(price=30000.0, data_date="2026-12-01")
    em.add_metrics(r)
    assert abs(r["fy1_rev30"] - (1500 / 1400 - 1)) < 1e-12 and "네이버 컨센서스" in r["data_soft"]
    ok, _, fails = em.aaii_check(r)
    assert not ok and any("하향 건수 자료 없음" in f for f in fails)          # 건수가 없으니 AAII 는 판정 불가
    # 미장 종목은 보충하지 않음
    called = []
    monkeypatch.setattr(krcons, "safe_consensus", lambda code: called.append(code) or FILL)
    em.fetch_one("AAPL", "US")
    assert not called


def test_inflection_fills_and_flags_low_coverage(monkeypatch):
    import inflection as ei
    import ydata
    e = pd.DataFrame()
    monkeypatch.setattr(ydata, "estimates", lambda t, retries=4: (
        types.SimpleNamespace(), {"tr": e, "rv": e, "ee": e, "re": e, "ends": {}, "fetched": True},
        {"currency": "KRW", "trailingEps": 900.0, "shortName": t}, None))
    monkeypatch.setattr(ei, "_naver_kr", lambda code: {})
    monkeypatch.setattr(krcons, "safe_consensus", lambda code: {**FILL, "analysts": None})
    r = ei.fetch_one("012345.KS", "KOSPI")
    assert r["fy1_eps"] == 1500 and r["fy2_eps"] == 2000 and r["fy0_eps"] == 1000 and r["rev1"] == 130.0
    r.update(price=20000.0, ret_6m=0.0)
    ei.add_metrics(r, today=__import__("datetime").date(2026, 12, 1))
    pts, notes = ei.quant_points(r)
    assert any("추정기관 수 미상" in n for n in notes) and any("네이버 컨센서스" in n for n in notes)
    assert ei.verdict({**r, "pt_촉매": 0, "pt_미래이익": pts["미래이익"], "pt_선반영": 10, "score": 30})[0] != ei.NODATA
