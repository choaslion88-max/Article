import datetime as dt

import numpy as np
import pandas as pd

import catalyst as cat
import inflection as ei

TODAY = dt.date(2026, 5, 25)


# ---------------------------------------------------------------- 시점 추출
def test_months_ahead_dates_and_relative():
    m = cat.months_ahead("launch on November 19, 2026", TODAY, TODAY)
    assert 5.5 < m < 6.2
    m = cat.months_ahead("driven by the November 19th launch of the game", TODAY, TODAY)   # 연도 없는 날짜
    assert 5.5 < m < 6.2
    assert 9 < cat.months_ahead("We expect FDA approval in the first half of 2027", TODAY, TODAY) < 11
    assert 3 < cat.months_ahead("신공장 2027년 하반기 가동 예정", TODAY, TODAY) < 16
    assert 14 < cat.months_ahead("3Q27 양산 개시", TODAY, TODAY) < 16
    assert cat.months_ahead("The launch is ten days away", TODAY, TODAY) < 1
    assert cat.months_ahead("no time words here", TODAY, TODAY) is None
    # 회계연도: 3월 결산 회사의 FY2027 중간 = 2026년 9~10월
    assert 3 < cat.months_ahead("in fiscal 2027", TODAY, TODAY, fy_end_month=3) < 6


def test_timing_factor_prefers_1_to_12_months():
    assert cat.timing_factor(6) == 1.0
    assert cat.timing_factor(0.3) < 1.0          # 임박 → 선반영 가능성
    assert cat.timing_factor(-5) < cat.timing_factor(18) < 1.0
    assert cat.timing_factor(None) < 0.5


# ---------------------------------------------------------------- 문장 분류·추출
def test_classify_types():
    assert cat.classify("HBM4 양산 개시로 신규 고객 확보")[0] == "양산·신규 고객"
    assert cat.classify("FDA approval of our drug is expected")[0] == "신약 승인·상업화"
    assert cat.classify("미국 코스트코 입점 확대")[0] == "해외 유통·입점"
    assert cat.classify("단일판매ㆍ공급계약 체결")[0] == "수주·대형 계약"
    assert cat.classify("the weather was nice today") is None


def test_extract_filters_boilerplate_and_headers():
    text = ("All forward-looking statements are qualified by these cautionary statements.\n"
            "Label Product Platforms Release Date\n"
            "We believe fiscal 2027 will set new records driven by the November 19th launch of our biggest game.\n")
    ev, neg = cat.extract(text, source="공시", doc_date=TODAY, today=TODAY, fy_end_month=3)
    assert len(ev) == 1 and "November 19th launch" in ev[0]["text"]
    assert ev[0]["score"] > 0.9 and ev[0]["timing"].endswith("개월 뒤")


def test_extract_release_table_row():
    text = ("Take-Two's future lineup includes: Label Product Platforms Release Date\n"
            "Rockstar Games Grand Theft Auto VI PS5, Xbox Series X|S November 19, 2026\n"
            "Take-Two is providing its initial outlook for the fiscal year ending March 31, 2027\n")
    ev, _ = cat.extract(text, source="공시", doc_date=TODAY, today=TODAY)
    rows = [e["text"] for e in ev]
    assert any("Grand Theft Auto VI" in t for t in rows)
    assert not any("initial outlook" in t for t in rows)        # 가이던스 문장은 출시 일정으로 보지 않음


def test_negative_signal_reduces_points():
    ev, neg = cat.extract("기대를 모았던 대형 신작 출시가 2027년 상반기로 연기됐다.", source="리포트", doc_date=TODAY, today=TODAY)
    assert neg and ev and ev[0]["score"] < 0.7
    p_pos, *_ = cat.points([{"type": "신작·신제품 출시", "score": 1.0, "source": "공시", "timing": "6개월 뒤", "text": "x",
                             "date": "2026-05-01"}])
    p_neg, *_ = cat.points([{"type": "신작·신제품 출시", "score": 1.0, "source": "공시", "timing": "6개월 뒤", "text": "x",
                             "date": "2026-05-01"}], neg)
    assert p_pos == 20 and p_neg < p_pos


def test_points_breadth_and_second_type():
    ev = [{"type": "신작·신제품 출시", "score": 1.0, "source": "공시", "timing": "", "text": "a", "date": ""},
          {"type": "가이던스·실적 변곡", "score": 0.5, "source": "리포트", "timing": "", "text": "b", "date": ""}]
    p, summary, top, _ = cat.points(ev)
    assert p == 20 + 3 + 4 and top[0]["type"] == "신작·신제품 출시"
    assert cat.points([])[0] == 0


def test_parse_dart_contract_and_facility():
    t = ("한화오션/단일판매ㆍ공급계약체결 | 1. 판매ㆍ공급계약 구분 | 공사수주 | - 체결계약명 | VLCC 2척 | 2. 계약내역 | "
         "계약금액(원) | 364,200,000,000 | 최근매출액(원) | 12,783,500,000,000 | 매출액대비(%) | 2.8 | "
         "5. 계약기간 | 시작일 | 2026-11-18 | 종료일 | 2029-09-30 |")
    c = cat.parse_contract(t)
    assert c["name"] == "VLCC 2척" and c["amount"] == 364200000000 and c["pct"] == 2.8 and c["end"] == "2029-09-30"
    f = cat.parse_facility("투자대상 | 용인 Fab 건설 | 투자금액(원) | 35,224,600,000,000 | 자기자본대비(%) | 29.19 | "
                           "4. 투자기간 | 시작일 | 2026-08-07 | 종료일 | 2031-10-31 |")
    assert f["target"] == "용인 Fab 건설" and f["pct"] == 29.19 and f["end"] == "2031-10-31"


def test_manual_catalyst_and_parse_when():
    assert cat.parse_when("2027-03", TODAY) == dt.date(2027, 3, 15)
    assert cat.parse_when("2027Q2", TODAY).month == 5
    assert cat.parse_when("2027 상반기", TODAY).year == 2027
    items = [{"ticker": "TTWO", "event": "GTA6 출시", "when": "2026-11", "impact": "상"}]
    ev = cat.manual_evidence("TTWO", items, TODAY)
    assert ev[0]["score"] == 1.0 and ev[0]["source"] == "내 입력"
    assert cat.manual_evidence("EA", items, TODAY) == []


# ---------------------------------------------------------------- 정량 지표·점수
def _row(**kw):
    r = {"ticker": "X", "market": "US", "fy_end_ts": dt.datetime(2026, 3, 31).timestamp(), "fy1_analysts": 20,
         "fy2_analysts": 20}
    r.update(kw)
    return r


def test_ntm_blend_and_turnaround():
    # 3월 결산, 오늘 2026-11-30 → 올해 회계연도 약 67% 경과
    r = ei.add_metrics(_row(fy0_eps=-1.31, fy1_eps=2.91, fy2_eps=6.57, ttm_eps=-1.31), dt.date(2026, 11, 30))
    assert abs(r["ntm_eps"] - (2.91 * (1 - 0.667) + 6.57 * 0.667)) < 0.05
    assert r["turnaround"] and r["turn2"] and r["ntm_growth"] is None
    pts, notes = ei.quant_points(r)
    assert pts["미래이익"] == 25 and "흑자 전환" in notes[0]


def test_change_handles_losses():
    assert ei.change(-0.5, -1.0) == 0.5          # 적자 축소는 개선(+)
    assert ei.change(1.2, 1.0) == 0.19999999999999996 or abs(ei.change(1.2, 1.0) - 0.2) < 1e-9
    assert ei.change(1.0, 0) is None


def test_user_example_A_beats_B_on_priced_in():
    """사용자 예시: A(이익 +80%, 6개월 주가 +10%) vs B(이익 +40%, 주가 +70%) → A의 선반영 점수가 높아야"""
    a = ei.add_metrics(_row(fy0_eps=1.0, fy1_eps=1.0, fy2_eps=1.8, ttm_eps=1.0, ret_6m=0.10,
                            fy_end_ts=dt.datetime(2025, 12, 31).timestamp()), dt.date(2026, 12, 30))
    b = ei.add_metrics(_row(fy0_eps=1.0, fy1_eps=1.0, fy2_eps=1.4, ttm_eps=1.0, ret_6m=0.70,
                            fy_end_ts=dt.datetime(2025, 12, 31).timestamp()), dt.date(2026, 12, 30))
    assert abs(a["ntm_growth"] - 0.8) < 0.01 and abs(b["ntm_growth"] - 0.4) < 0.01
    assert a["gap"] > 0.5 and b["gap"] < 0
    pa, pb = ei.quant_points(a)[0], ei.quant_points(b)[0]
    assert pa["선반영"] > pb["선반영"]


def test_valuation_peer_pe_and_low_pe_anomaly():
    rows = []
    for i, pe in enumerate([10, 12, 14, 16, 18, 20]):
        rows.append({"ticker": f"P{i}", "market": "KOSPI", "industry": "Semis", "sector": "Tech", "price": pe * 10.0, "fy2_eps": 10.0})
    rows.append({"ticker": "LOW", "market": "KOSPI", "industry": "Semis", "sector": "Tech", "price": 20.0, "fy2_eps": 10.0})
    ei.apply_valuation(rows)
    low = rows[-1]
    assert low["fair_pe_basis"].startswith("업종") and low["pe_anomaly"]
    assert low["upside"] == ei.UPSIDE_CAP                 # 경기 정점 의심 → +100% 상한
    mid = rows[2]
    assert abs(mid["upside"]) < 0.2 and not mid["pe_anomaly"]


def _pe_rows(pes, market="US", industry="Semiconductors", sector="Technology", eps=10.0, prefix="P"):
    return [{"ticker": f"{prefix}{i}", "market": market, "industry": industry, "sector": sector,
             "price": pe * eps, "fy2_eps": eps} for i, pe in enumerate(pes)]


def _fair_pe_by_hand(rows, r, same):
    """r 을 뺀 나머지 중 same(다른 종목) 조건에 맞는 종목들의 PER 중앙값 — 구현과 다른 길로 계산해 견준다."""
    others = [o["price"] / o["fy2_eps"] for o in rows if o is not r and same(o)]
    others = [x for x in others if ei.PEER_PE_MIN <= x <= ei.PEER_PE_MAX]
    return len(others), min(max(float(np.median(others)), ei.PE_MIN), ei.PE_MAX)


def test_valuation_excludes_self_so_middle_stock_is_not_priced_at_zero():
    """홀수 개 표본의 한가운데 종목: 자기 PER 이 중앙값이 되어 적정가치 = 현재가(상승 여력 0%)로 나오면 안 된다.
    2026-12-02 실데이터의 TSM — 미장 반도체 17종목 중 PER 16.157 이 정확히 가운데, 나머지 16종목 중앙값은 16.42."""
    others = [9.8, 11.2, 12.5, 13.1, 14.0, 14.9, 15.3, 15.90, 16.94, 17.8, 19.5, 22.0, 24.6, 28.3, 33.0, 41.5]
    rows = _pe_rows(others)
    eps = 378.32 / 16.157
    tsm = {"ticker": "TSM", "market": "US", "industry": "Semiconductors", "sector": "Technology", "price": 378.32,
           "fy2_eps": eps}
    rows.insert(5, tsm)                                   # 목록에서의 위치는 상관없다
    assert sorted(r["price"] / r["fy2_eps"] for r in rows)[8] == tsm["price"] / tsm["fy2_eps"]   # 17개 중 한가운데
    ei.apply_valuation(rows)
    assert tsm["fair_pe_basis"] == "업종 중앙값(자신 제외 16개)"
    assert abs(tsm["fair_pe"] - 16.42) < 1e-9 and abs(tsm["fair_value"] - 384.48) < 0.01
    assert abs(tsm["upside"] - (16.42 / 16.157 - 1)) < 1e-9 and tsm["upside"] > 0.016      # +1.6% — 0% 가 아니다
    # 다른 조건이 모두 맞으면 '선반영 큼'이 아니라 후보
    cand = {**tsm, "fy1_eps": eps * 0.8, "gap": 0.3, "investigated": True, "pt_촉매": 20, "pt_미래이익": 20,
            "pt_선반영": 12, "score": 70}
    assert ei.verdict(cand)[0] == ei.BUY
    assert ei.verdict({**cand, "upside": 0.0})[0] == ei.PRICED                              # 고치기 전에는 이렇게 빠졌다
    # 모든 종목이 '자신을 뺀 나머지 16종목'의 중앙값을 쓴다 — 어느 종목도 자기 PER 을 적정 PER 로 돌려받지 않는다
    for r in rows:
        n, pe = _fair_pe_by_hand(rows, r, lambda o: True)
        assert n == 16 and abs(r["fair_pe"] - pe) < 1e-9
        assert r["fair_pe"] != r["pe_fy2"] and r["upside"] != 0
    # 같은 PER 이 여럿이면 하나만 뺀다: 14 가 셋 → 한 종목을 빼도 나머지의 가운데 두 값은 14, 14
    tie = _pe_rows([10, 12, 14, 14, 14, 16, 18])
    ei.apply_valuation(tie)
    assert tie[3]["fair_pe"] == 14 and tie[3]["upside"] == 0 and tie[3]["fair_pe_basis"].endswith("자신 제외 6개)")
    assert tie[0]["fair_pe"] == 14 and tie[6]["fair_pe"] == 14


def test_valuation_min_peers_counts_others_and_falls_back_to_sector_then_market():
    """표본 최소 개수(MIN_PEERS = 5)는 자기 자신을 뺀 비교 종목 수로 센다. 모자라면 섹터 → 시장 중앙값으로 넓힌다."""
    assert ei.MIN_PEERS == 5
    a = _pe_rows([10, 11, 12, 13, 14], industry="A", sector="S", prefix="A")       # 업종 5종목 → 서로에게 4개뿐
    b = _pe_rows([20, 21, 22], industry="B", sector="S", prefix="B")               # 같은 섹터의 다른 업종
    c = _pe_rows([30, 31], industry="C", sector="Z", prefix="C")                   # 업종도 섹터도 모자람 → 시장
    d = _pe_rows([15, 16, 17, 18, 19, 25], industry="D", sector="Q", prefix="D")   # 업종 6종목 → 자신 빼고 5개
    rows = a + b + c + d
    ei.apply_valuation(rows)
    for r in a + b:
        assert r["fair_pe_basis"] == "섹터 중앙값(자신 제외 7개)"
        assert abs(r["fair_pe"] - _fair_pe_by_hand(rows, r, lambda o: o["sector"] == "S")[1]) < 1e-9
    assert a[2]["fair_pe"] == 14 and a[2]["pe_fy2"] == 12                          # 10,11,13,14,20,21,22 의 중앙값
    for r in c:
        assert r["fair_pe_basis"] == "시장 중앙값(자신 제외 15개)"
        assert abs(r["fair_pe"] - _fair_pe_by_hand(rows, r, lambda o: True)[1]) < 1e-9
    for r in d:
        assert r["fair_pe_basis"] == "업종 중앙값(자신 제외 5개)"
        assert abs(r["fair_pe"] - _fair_pe_by_hand(rows, r, lambda o: o["industry"] == "D")[1]) < 1e-9
    # 업종·섹터 정보가 없으면 바로 시장 중앙값
    blank = {"ticker": "N", "market": "US", "industry": None, "sector": float("nan"), "price": 120.0, "fy2_eps": 10.0}
    ei.apply_valuation(rows + [blank])
    assert blank["fair_pe_basis"] == "시장 중앙값(자신 제외 16개)"
    # 시장 전체가 5종목뿐이면(서로에게 4개) 적정가치를 내지 않는다 — 6종목이 되면 낸다
    kr = _pe_rows([8, 9, 10, 11, 12], market="KOSPI", industry="K", sector="KS", prefix="K")
    ei.apply_valuation(kr)
    assert all(r["fair_value"] is None and r["upside"] is None and r["fair_pe_basis"] is None for r in kr)
    # PER 이 표본 범위(3~80배) 밖이라 표본에 안 들어간 종목은 뺄 자기 값이 없다 → 같은 5종목이 비교 종목 5개
    cheap = {"ticker": "CHEAP", "market": "KOSPI", "industry": "K", "sector": "KS", "price": 20.0, "fy2_eps": 10.0}
    ei.apply_valuation(kr + [cheap])
    assert cheap["fair_pe_basis"] == "업종 중앙값(자신 제외 5개)" and cheap["fair_pe"] == 10 and cheap["pe_anomaly"]
    assert all(r["fair_value"] is None for r in kr)                                # 나머지는 여전히 서로에게 4개
    # 미장·국장은 섞지 않는다
    ei.apply_valuation(rows + kr)
    assert all(r["fair_value"] is None for r in kr) and c[0]["fair_pe_basis"] == "시장 중앙값(자신 제외 15개)"


def test_run_scan_peers_lookup_excludes_the_looked_up_stock_itself():
    """종목 검색으로 한 종목만 조회(run_scan(..., peers=이미 스캔한 결과)): 그 종목 + 비교용 행에서도 자신은 뺀다."""
    idx = pd.bdate_range("2025-06-01", "2026-11-27")

    def px(v):
        c = np.full(len(idx), float(v))
        return pd.DataFrame({"Open": c, "High": c, "Low": c, "Close": c, "Volume": 1e6}, index=idx)

    def est(t, fy2):
        return {"ticker": t, "fy0_eps": 1.0, "fy1_eps": 2.0, "fy2_eps": fy2, "ttm_eps": 1.2, "fy2_eps_90d": 3.0,
                "fy1_eps_90d": 1.8, "fy1_analysts": 10, "fy2_analysts": 10, "industry": "X", "sector": "Y",
                "fy_end_ts": dt.datetime(2025, 12, 31).timestamp()}
    pes = [10, 12, 14, 18, 20, 22]                                                 # 이미 스캔한 6종목 (주가 100)
    uni = [{"ticker": f"T{i}", "code": f"T{i}", "name": f"T{i}", "market": "US"} for i in range(len(pes))]
    data = {u["ticker"]: est(u["ticker"], 100.0 / pe) for u, pe in zip(uni, pes)}
    prices = {u["ticker"]: px(100) for u in uni}
    kw = dict(log=lambda m: None, manual=[], today=dt.date(2026, 11, 30), top_n=3,
              collect_fn=lambda r, **k: {"cat_points": 25.0, "cat_summary": "[신제품] test", "evidence": [],
                                         "negatives": [], "cat_neg": "-"})
    before, _ = ei.run_scan(uni, prices=prices, fetch_fn=lambda items, progress=None: data, **kw)
    snapshot = before.copy()
    # 새 종목의 PER 15 는 7개(자신 + 6) 중 한가운데 → 자신을 넣으면 적정 PER 15, 상승 여력 0%
    new = {"ticker": "NEW", "code": "NEW", "name": "NEW", "market": "US"}
    one, _ = ei.run_scan([new], prices={"NEW": px(150)}, peers=before,
                         fetch_fn=lambda items, progress=None: {"NEW": est("NEW", 10.0)}, **kw)
    assert list(one["ticker"]) == ["NEW"] and before.equals(snapshot)              # 비교용 행은 결과에 없고, 바뀌지도 않는다
    r = one.iloc[0]
    assert r["fair_pe_basis"] == "업종 중앙값(자신 제외 6개)" and abs(r["pe_fy2"] - 15) < 1e-9
    assert abs(r["fair_pe"] - 16) < 1e-9 and abs(r["upside"] - (16 / 15 - 1)) < 1e-9   # (14 + 18) / 2 — 0% 가 아니다
    assert abs(r["fair_value"] - 160) < 1e-9
    # 비교할 종목이 모자라면(4개) 적정가치를 내지 않는다
    few, _ = ei.run_scan([new], prices={"NEW": px(150)}, peers=before.iloc[:4],
                         fetch_fn=lambda items, progress=None: {"NEW": est("NEW", 10.0)}, **kw)
    assert pd.isna(few.iloc[0]["fair_value"]) and pd.isna(few.iloc[0]["upside"])


def test_verdict_rules():
    base = _row(fy1_eps=1.0, fy2_eps=2.0, gap=0.5, upside=0.3, investigated=True)
    for k, v in {"pt_촉매": 20, "pt_미래이익": 20, "pt_선반영": 15, "score": 70}.items():
        base[k] = v
    assert ei.verdict(base)[0] == ei.BUY
    assert ei.verdict({**base, "pt_선반영": 4})[0] == ei.PRICED
    assert ei.verdict({**base, "pt_촉매": 5, "score": 55})[0] == ei.CHECK
    assert ei.verdict({**base, "pt_미래이익": 5, "score": 55})[0] == ei.IDEA
    assert ei.verdict({**base, "gap": None, "upside": None})[0] == ei.WATCH     # 주가 자료 없으면 판단 보류
    assert ei.verdict(_row(fy1_eps=None, fy2_eps=None))[0] == ei.NODATA
    # 현재가가 적정가치를 넘으면 다른 조건이 맞아도 '변곡점 후보'가 아님 (예: 티엘비 상승 여력 -3%, 괴리만으로 선반영 10점)
    v, why = ei.verdict({**base, "pt_선반영": 10, "upside": -0.03, "fair_value": 42308.6})
    assert v == ei.PRICED and "적정가치(42,309" in why and "-3%" in why
    assert ei.verdict({**base, "upside": 0.0})[0] == ei.PRICED
    v, why = ei.verdict({**base, "upside": None})                               # 적정가치를 못 구하면 기존 규칙(괴리로 판단)
    assert v == ei.BUY and "적정가치 계산 불가" in why and "적정가치 아래" not in why     # 다만 확인 못 했다고 밝힌다
    v, why = ei.verdict({**base, "upside": None, "fx_mismatch": True, "currency": "USD", "est_ccy": "EUR"})
    assert v == ei.BUY and "주가 USD · 전망치 EUR 통화 다름" in why
    assert "적정가치 아래" in ei.verdict(base)[1]

    # 전망치가 꺾이는 중이면 후보에서 뺌
    v, why = ei.verdict({**base, "ntm_chg30": -0.075})
    assert v == ei.DOWNREV and "-7.5%" in why
    v, why = ei.verdict({**base, "ntm_chg30": -0.005, "up30": 0, "down30": 32})       # HD현대일렉트릭형
    assert v == ei.DOWNREV and "하향 32건 vs 상향 0건" in why
    assert ei.verdict({**base, "ntm_chg30": 0.06, "up30": 1, "down30": 4})[0] == ei.BUY   # 내년 전망은 오름(산일전기형)
    assert ei.verdict({**base, "ntm_chg30": -0.01, "up30": 10, "down30": 9})[0] == ei.BUY  # 하향이 2배 미만
    assert ei.verdict({**base, "ntm_chg30": None, "up30": None, "down30": None})[0] == ei.BUY  # 건수 없는 네이버 보충


def test_ntm_change_30d():
    r = ei.add_metrics(_row(fy0_eps=1.0, fy1_eps=2.0, fy2_eps=3.0, fy1_eps_30d=2.2, fy2_eps_30d=3.3, ttm_eps=1.5),
                       dt.date(2026, 11, 30))
    assert abs(r["ntm_chg30"] - (-1 / 11)) < 1e-9                                # 두 해 모두 -9.1%
    r2 = ei.add_metrics(_row(fy0_eps=1.0, fy1_eps=2.0, fy2_eps=3.0, ttm_eps=1.5), dt.date(2026, 11, 30))
    assert r2["ntm_chg30"] is None


def test_run_scan_offline_two_stage():
    """네트워크 없이: 가짜 가격·전망치·촉매로 2단계 흐름(정량 상위만 촉매 조사)과 정렬 확인"""
    idx = pd.bdate_range("2025-06-01", "2026-11-27")
    prices = {}
    uni = []
    data = {}
    for i in range(8):
        t = f"T{i}"
        c = np.full(len(idx), 100.0)                     # 주가는 모두 같게 → 이익 증가율로만 순위
        prices[t] = pd.DataFrame({"Open": c, "High": c, "Low": c, "Close": c, "Volume": 1e6}, index=idx)
        uni.append({"ticker": t, "code": t, "name": t, "market": "US"})
        data[t] = {"ticker": t, "fy0_eps": 1.0, "fy1_eps": 1.0 + 0.1 * i, "fy2_eps": 1.2 + 0.3 * i, "ttm_eps": 1.0,
                   "fy2_eps_90d": 1.2, "fy1_eps_90d": 1.0, "industry": "X", "sector": "Y",
                   "fy_end_ts": dt.datetime(2025, 12, 31).timestamp(), "fy1_analysts": 10, "fy2_analysts": 10}
    called = []

    def fake_collect(r, **kw):
        called.append(r["ticker"])
        return {"cat_points": 25.0, "cat_summary": "[신작·신제품 출시] 6개월 뒤 — test", "evidence": [], "negatives": [],
                "cat_neg": "-"}
    res, _ = ei.run_scan(uni, log=lambda m: None, prices=prices, fetch_fn=lambda items, progress=None: data,
                         top_n=3, manual=[], collect_fn=fake_collect, today=dt.date(2026, 11, 30))
    assert len(called) == 3 and set(called) == {"T7", "T6", "T5"}       # 정량 상위 3개만 조사
    top = res.iloc[0]
    assert top["investigated"] and top["pt_촉매"] == 25.0
    assert (res["investigated"].iloc[:3]).all()


def test_ai_analyze_parses_structured_output(monkeypatch):
    """Claude 응답(JSON 스키마 출력)을 근거 목록으로 바꾸는지 — 가짜 클라이언트로 확인 (실제 호출 없음)"""
    import json
    import sys
    import types
    sent = {}
    payload = {"catalysts": [{"type": "신작·신제품 출시", "event": "GTA6 출시", "expected_timing": "2026년 11월",
                              "months_ahead": 6, "impact": "high", "confidence": "high",
                              "evidence": "launch of Grand Theft Auto VI on November 19th", "source": "SEC 8-K"}],
               "negatives": [], "summary": "6개월 뒤 초대형 신작 출시"}

    class Resp:
        stop_reason = "end_turn"
        content = [types.SimpleNamespace(type="text", text=json.dumps(payload))]

    class Client:
        def __init__(self, api_key=None):
            sent["key"] = api_key
            self.beta = types.SimpleNamespace(messages=types.SimpleNamespace(create=self._create))
            self.messages = types.SimpleNamespace(create=self._create)

        def _create(self, **kw):
            sent.update(kw)
            return Resp()
    monkeypatch.setitem(sys.modules, "anthropic", types.SimpleNamespace(Anthropic=Client))
    ev, neg, summ = cat.ai_analyze({"name": "Take-Two", "ticker": "TTWO", "market": "US"},
                                   [("SEC 8-K", "text")], [], api_key="k", today=TODAY)
    assert sent["model"] == cat.AI_MODEL_DEFAULT and sent["output_config"]["format"]["type"] == "json_schema"
    assert sent["fallbacks"] == "default"
    assert ev[0]["score"] == 1.0 and ev[0]["source"] == "AI" and summ.startswith("6개월")


def test_run_scan_respects_selected_markets(monkeypatch):
    """미장을 고르지 않으면 이벤트 탐색(SEC 공시)·내 촉매 입력의 미국 종목도 넣지 않는다."""
    idx = pd.bdate_range("2025-06-01", "2026-11-27")
    c = np.full(len(idx), 100.0)
    px = pd.DataFrame({"Open": c, "High": c, "Low": c, "Close": c, "Volume": 1e6}, index=idx)
    uni = [{"ticker": "005930.KS", "code": "005930", "name": "삼성전자", "market": "KOSPI"}]
    sec_called = []
    monkeypatch.setattr(ei.cat, "sec_discover", lambda *a, **k: sec_called.append(1) or {"TTWO": [("launch", "")]})
    monkeypatch.setattr(ei.cat, "naver_discover", lambda **k: {})
    monkeypatch.setattr(ei, "_kr_listing", lambda log=None: uni)
    seen = []

    def fetch(items, progress=None):
        seen.extend(u["ticker"] for u in items)
        return {u["ticker"]: {"ticker": u["ticker"], "fy1_eps": 1.0, "fy2_eps": 1.5, "fy0_eps": 1.0, "ttm_eps": 1.0}
                for u in items}
    manual = [{"ticker": "TTWO", "name": "Take-Two", "market": "US", "event": "GTA6"},
              {"ticker": "035420.KS", "name": "NAVER", "market": "KOSPI", "event": "x"}]
    logs = []
    res, _ = ei.run_scan(uni, log=logs.append, prices={"005930.KS": px, "035420.KS": px}, fetch_fn=fetch, top_n=3,
                         manual=manual, discover=True, collect_fn=lambda r, **k: {}, markets={"KR"},
                         today=dt.date(2026, 11, 30))
    assert not sec_called                                               # 미장 공시 검색 자체를 안 함
    assert set(seen) == {"005930.KS", "035420.KS"} and (res["market"] != "US").all()
    assert any("선택하지 않은 시장 1종목" in m for m in logs)



# ---------------- 변곡점 + 매수 타이밍 ----------------
def _trend_df(tail):
    c = list(np.linspace(50, 100, 260)) + list(tail)
    idx = pd.bdate_range(end="2026-11-27", periods=len(c))
    c = np.asarray(c, float)
    return pd.DataFrame({"Open": c * 1.002, "High": c * 1.005, "Low": c * 0.995, "Close": c, "Volume": 1e6}, index=idx)


def test_attach_timing_and_action(monkeypatch, tmp_path):
    import earnmom as em
    buy = {"ticker": "X", "market": "US", "verdict": ei.BUY, "fy2_eps": 6.0, "fy2_eps_90d": 5.5}
    r = ei.attach_timing(dict(buy), _trend_df(np.linspace(100, 98, 8)))        # 상승 추세 중 50일선 근처
    assert r["t_verdict"] == em.NOW_BUY and r["t_method"].startswith("눌림목형") and r["t_stop_pct"] < 0
    assert r["verdict"] == ei.BUY                                             # 변곡점 판정은 그대로
    assert ei.action_of(r) == ei.BUY_NOW_ACTION
    r2 = ei.attach_timing(dict(buy), _trend_df(np.linspace(100, 70, 40)))     # 무너지는 중
    assert r2["t_verdict"] == em.WAIT and ei.action_of(r2) == ei.BUY_WAIT_ACTION and r2["t_reason"]
    assert ei.action_of({**r, "verdict": ei.PRICED}) == "-"                  # 후보가 아니면 최종 판단 없음
    assert ei.attach_timing(dict(buy), None)["t_verdict"] == em.WAIT
    # 추적: '변곡점+매수 구간'은 따로, 손절은 차트 손절가
    monkeypatch.setenv("APPDATA", str(tmp_path))
    res = pd.DataFrame([{**r, "name": "X", "price": 98.0, "score": 70, "investigated": True, "review_line": 73.5,
                         "fair_value": 130.0, "action": ei.BUY_NOW_ACTION}])
    ei.record_picks(res, when=dt.datetime(2026, 12, 2))
    p = ei.load_picks()
    row = p[p["list"] == "🚀🟢 변곡점+매수 구간"].iloc[0]
    assert abs(row["stop"] - r["t_stop"]) < 1e-9 and row["target1"] == 130.0
    assert set(p["list"]) >= {ei.BUY, "🚀🟢 변곡점+매수 구간"}


def test_fy_fraction_uses_estimate_fiscal_year_end():
    today = dt.date(2026, 12, 2)
    # 9월 결산이 끝났는데 아직 발표 전: '올해' 전망이 끝난 회계연도(2026-09-30)를 가리킴 → 경과 100% → 향후 4분기 = 내년 전망
    r = ei.add_metrics({"ticker": "TDG", "market": "US", "fy1_end": "2026-09-30", "fy1_eps": 30.0, "fy2_eps": 40.0,
                        "ttm_eps": 28.0, "fy_end_ts": dt.datetime(2026, 9, 30).timestamp()}, today)
    assert r["ntm_eps"] == 40.0 and r["fy_end_month"] == 9
    # 결산일 정보가 없으면 예전 방식(직전 결산일부터 경과 비율)
    old = ei.add_metrics({"ticker": "X", "market": "US", "fy1_eps": 30.0, "fy2_eps": 40.0, "ttm_eps": 28.0,
                          "fy_end_ts": dt.datetime(2026, 9, 30).timestamp()}, today)
    assert 31.0 < old["ntm_eps"] < 32.5
    # 12월 결산, 한 달 남음 → 내년 전망 비중 약 92%
    dec = ei.add_metrics({"ticker": "Y", "market": "US", "fy1_end": "2026-12-31", "fy1_eps": 10.0, "fy2_eps": 20.0,
                          "ttm_eps": 9.0}, today)
    assert abs(dec["ntm_eps"] - (10 * (29 / 365.25) + 20 * (1 - 29 / 365.25))) < 1e-9 and dec["fy_end_month"] == 12


def test_fx_mismatch_uses_estimate_currency():
    """주가와 '전망치'의 통화가 다를 때만 PER·적정가치를 뺀다. 재무제표 통화만 다른 경우(전망치는 주가와 같은 통화)는 계산한다."""
    def m(**kw):
        return ei.add_metrics(_row(fy1_eps=1.0, fy2_eps=2.0, market="US", **kw))["fx_mismatch"]
    assert m(currency="USD", fin_currency="TWD", eps_ccy="USD") is False          # TSM: 재무제표 TWD, 전망치는 ADR 기준 USD
    assert m(currency="USD", fin_currency="EUR", eps_ccy="EUR") is True           # ASML: 전망치가 EUR
    assert m(currency="USD", fin_currency="CNY") is True                          # 전망치 통화를 모르면 재무제표 통화로
    assert m(currency="USD", fin_currency="USD") is False and m(currency="USD") is False
    assert m(currency="USD", fin_currency="TWD", eps_ccy=float("nan")) is True    # 저장된 결과의 빈 값(NaN)도 '모름'
    assert ei.add_metrics(_row(fy1_eps=1.0, fy2_eps=2.0, market="KOSPI", currency="KRW", eps_ccy="USD"))["fx_mismatch"] is False
