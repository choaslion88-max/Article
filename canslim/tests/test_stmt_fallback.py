"""Yahoo 가 EPS·매출 항목을 비워 보낼 때의 대체 계산 (2026-12 실데이터에서 확인한 응답 모양)."""
import os
import sys
import time
import types

import pandas as pd

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import datacache as dc  # noqa: E402
import quality as ql  # noqa: E402
import ydata  # noqa: E402

Q = pd.to_datetime(["2025-07-31", "2025-10-31", "2026-01-31", "2026-04-30", "2026-07-31"])
A = pd.to_datetime(["2023-01-31", "2024-01-31", "2025-01-31", "2026-01-31"])


def _q(**rows):
    return pd.DataFrame(rows, index=Q).T.rename(index=lambda k: k.replace("_", " "))


def _partial():
    """Okta 2026-12-11 응답 모양: 순이익·주식 수·영업이익은 있고 EPS·매출(Total Revenue)·평균 주식 수는 없다."""
    return _q(Net_Income_Common_Stockholders=(67e6, 43e6, 63e6, 74e6, 116e6), Net_Income=(67e6, 43e6, 63e6, 74e6, 116e6),
              Ordinary_Shares_Number=(176e6, 177e6, 177e6, 175e6, 175e6), Operating_Income=(41e6, 23e6, 50e6, 56e6, 107e6),
              Operating_Revenue=(700e6, 720e6, 740e6, 760e6, 770e6))


# ---------------------------------------------------------------- EPS
def test_reported_eps_is_used_when_it_covers_the_latest_quarter():
    q = _q(Diluted_EPS=(1.0, 1.1, 1.2, 1.3, 1.5), Net_Income=(100, 110, 120, 130, 150), Ordinary_Shares_Number=(90,) * 5)
    s, src = ydata.eps_series(q)
    assert src == ydata.EPS_REPORTED and list(s) == [1.0, 1.1, 1.2, 1.3, 1.5]
    assert ydata.yoy_pair(s) == (1.5, 1.0) and ydata.yoy_pair(s, 2) is None        # 6분기가 있어야 직전 분기의 전년비가 나온다


def test_missing_eps_row_is_derived_from_net_income_and_shares():
    s, src = ydata.eps_series(_partial())
    assert src == ydata.EPS_DERIVED and len(s) == 5
    new, old = ydata.yoy_pair(s)
    assert abs(new - 116e6 / 175e6) < 1e-12 and abs(old - 67e6 / 176e6) < 1e-12
    assert abs(new / old - 1 - 0.741) < 0.01                                        # 보고된 EPS(0.65 ÷ 0.37)의 +76% 와 가깝다
    assert ydata.eps_series(pd.DataFrame()) == (None, None) and ydata.eps_series(None) == (None, None)
    only_ni = _q(Net_Income=(1, 2, 3, 4, 5))
    assert ydata.eps_series(only_ni) == (None, None)                                # 주식 수가 없으면 만들지 않는다


def test_eps_lagging_one_quarter_behind_net_income_uses_derived_latest_quarter():
    """Apple 2026-12-02 저장분 모양: 순이익은 9월 분기까지, EPS 는 6월 분기까지 → 6월 분기로 판단하지 않는다."""
    q = _q(Diluted_EPS=(1.85, 2.84, 2.01, 2.02, None), Net_Income=(27.5e9, 42.1e9, 29.6e9, 29.8e9, 30.7e9),
           Ordinary_Shares_Number=(14.77e9, 14.70e9, 14.67e9, 14.69e9, 14.53e9))
    s, src = ydata.eps_series(q)
    assert src == ydata.EPS_DERIVED and s.index[-1] == Q[-1]
    new, old = ydata.yoy_pair(s)
    assert abs(new / old - 1 - 0.135) < 0.01                                        # 두 분기 모두 계산한 값끼리 비교
    # 거꾸로 EPS 가 더 최근(순이익이 한 분기 늦음)이면 보고된 EPS
    q2 = _q(Diluted_EPS=(1.3, 1.76, 2.39, 2.46, 2.70), Net_Income=(26e9, 32e9, 43e9, 58e9, None), Ordinary_Shares_Number=(24e9,) * 5)
    assert ydata.eps_series(q2)[1] == ydata.EPS_REPORTED


def test_share_row_preference_and_zero_shares():
    q = _q(Net_Income=(100, 110, 120, 130, 150), Diluted_Average_Shares=(100, 100, 100, 100, 100),
           Ordinary_Shares_Number=(90, 90, 90, 90, 90))
    assert list(ydata.eps_series(q)[0]) == [1.0, 1.1, 1.2, 1.3, 1.5]                # 희석 평균 주식 수가 먼저
    q = _q(Net_Income=(100, 110, 120, 130, 150), Diluted_Average_Shares=(100, 100, 100, 100, None),
           Ordinary_Shares_Number=(50, 50, 50, 50, 50))
    assert list(ydata.eps_series(q)[0]) == [2.0, 2.2, 2.4, 2.6, 3.0]                # 최근 분기까지 있는 쪽으로 통일
    q = _q(Net_Income=(100, 110, 120, 130, 150), Ordinary_Shares_Number=(0, 50, 50, 50, 50))
    assert len(ydata.eps_series(q)[0]) == 4                                         # 주식 수 0 은 버린다


def test_yoy_pair_matches_by_date_not_position():
    idx = pd.to_datetime(["2025-03-31", "2025-06-30", "2025-12-31", "2026-03-31", "2026-06-30"])     # 2025-09 분기가 빠짐
    s = pd.Series([1.0, 2.0, 4.0, 5.0, 6.0], index=idx)
    assert ydata.yoy_pair(s) == (6.0, 2.0)                                          # 4칸 앞(1.0)이 아니라 1년 전 분기(2.0)
    assert ydata.yoy_pair(s, 2) == (5.0, 1.0)
    wk = pd.Series([1.0, 9.0, 9.0, 9.0, 3.0], index=pd.to_datetime(["2025-08-31", "2025-11-23", "2026-02-15", "2026-05-10", "2026-08-30"]))
    assert ydata.yoy_pair(wk) == (3.0, 1.0)                                         # 52·53주 결산: 날짜가 며칠 달라도 같은 분기
    far = pd.Series([1.0, 2.0], index=pd.to_datetime(["2025-01-31", "2026-07-31"]))
    assert ydata.yoy_pair(far) is None and ydata.yoy_pair(None) is None
    pos = pd.Series([1.0, 2.0, 3.0, 4.0, 5.0])                                      # 날짜가 아니면 예전처럼 4칸 앞
    assert ydata.yoy_pair(pos) == (5.0, 1.0) and ydata.yoy_pair(pos.iloc[:4]) is None


# ---------------------------------------------------------------- 매출
def test_revenue_falls_back_to_operating_revenue():
    a = pd.DataFrame({"Operating Revenue": (2.0e9, 2.3e9, 2.6e9, 2.9e9), "Operating Income": (-0.5e9, -0.3e9, 0.0, 0.2e9)}, index=A).T
    f = ql.raw_fields({}, {}, {"q": _partial(), "a": a})
    assert abs(f["rk_rev_yoy"] - 0.1) < 1e-9 and abs(f["rk_rev_a_yoy"] - (2.9 / 2.6 - 1)) < 1e-9
    assert abs(f["rk_opm_ttm"] - (23 + 50 + 56 + 107) / (720 + 740 + 760 + 770)) < 1e-9 and f["rk_op_q"] == 107e6
    both = _partial().copy()
    both.loc["Total Revenue"] = (1000e6, 1000e6, 1000e6, 1000e6, 1500e6)            # 둘 다 있으면 Total Revenue
    assert abs(ql.raw_fields({}, {}, {"q": both, "a": a})["rk_rev_yoy"] - 0.5) < 1e-9
    assert list(ydata.revenue_row(_partial())) == [700e6, 720e6, 740e6, 760e6, 770e6]


# ---------------------------------------------------------------- 부분 응답 저장분
def test_partial_statement_is_refetched(monkeypatch):
    no_rev = _partial().drop(index="Operating Revenue")
    assert ydata.stmt_partial({"q": no_rev}) and not ydata.stmt_partial({"q": _partial()})
    assert not ydata.stmt_partial({"q": pd.DataFrame()}) and not ydata.stmt_partial({})
    full = {"q": _partial(), "a": pd.DataFrame(), "ver": ydata.STMT_VER, "alt": 1}
    calls = []
    monkeypatch.setattr(ydata, "_stmt_request", lambda lz: calls.append(lz.ticker) or full)
    monkeypatch.setitem(sys.modules, "yfinance", types.SimpleNamespace(Ticker=lambda t: types.SimpleNamespace()))
    # 대체 항목을 요청하기 전에 받아 둔 부분 응답(유효기한 30일 남음) → 바로 다시 받는다
    dc.save("yahoo_stmt", f"OLD@{ydata.STMT_VER}", {"q": no_rev, "a": pd.DataFrame(), "ver": ydata.STMT_VER}, time.time() + 30 * dc.DAY)
    assert "Operating Revenue" in ydata.statements("OLD")["q"].index and calls == ["OLD"]
    # 온전한 저장분은 그대로 쓴다
    dc.save("yahoo_stmt", f"GOOD@{ydata.STMT_VER}", {"q": _partial(), "a": pd.DataFrame(), "ver": ydata.STMT_VER}, time.time() + 30 * dc.DAY)
    ydata.statements("GOOD")
    assert calls == ["OLD"]
    # 대체 항목까지 요청했는데도 매출이 없던 응답은 하루만 저장한다
    assert ydata._stmt_ttl({"q": no_rev, "a": pd.DataFrame(), "alt": 1}) == ydata.STMT_PARTIAL_TTL
    fresh = {"q": no_rev, "a": pd.DataFrame(), "alt": 1}
    assert not ydata._stmt_stale(fresh, time.time()) and ydata._stmt_stale(fresh, time.time() - 2 * dc.DAY)


def test_memo_stale_hook():
    n = []
    get = lambda stale=None: dc.memo("ns", "k", lambda: n.append(1) or len(n), 3600, stale=stale)  # noqa: E731
    assert get() == 1 and get() == 1
    assert get(stale=lambda v, saved: v == 1) == 2 and get(stale=lambda v, saved: v == 1) == 2      # 불완전한 값만 다시 받는다


# ---------------------------------------------------------------- 조회 결과에 반영
def test_fetch_one_uses_derived_eps_and_marks_it(monkeypatch):
    import earnmom as em
    a = pd.DataFrame({"Net Income Common Stockholders": (-815e6, -355e6, 28e6, 230e6), "Ordinary Shares Number": (160e6, 166e6, 173e6, 177e6)},
                     index=A).T
    st = {"q": _partial(), "a": a}
    monkeypatch.setattr(em, "_yahoo_frames", lambda t: (object(), {}, None, {"sector": "Technology"}))
    monkeypatch.setattr(ydata, "q_income", lambda t, lz=None: st["q"])
    monkeypatch.setattr(ydata, "a_income", lambda t, lz=None: st["a"])
    monkeypatch.setattr(ydata, "statements", lambda t, lz=None: st)
    r = em.fetch_one("OKTA", "US")
    assert r["q_eps_src"] == "계산" and r["q_eps_end"] == "2026-07-31" and abs(r["q_growth"] - 0.741) < 0.01
    assert r["a_eps_src"] == "계산" and abs(r["eps_last_fy"] - 230e6 / 177e6) < 1e-9 and len(r["eps_years"]) == 4
    assert abs(r["rk_rev_yoy"] - 0.1) < 1e-9
    # CAN SLIM 의 C·A 도 같은 대체 계산을 쓴다
    import screener
    monkeypatch.setattr(ydata, "Lazy", lambda t: object())
    monkeypatch.setattr(ydata, "info", lambda t, lz=None: {})
    c = screener._fundamentals_yahoo("OKTA")
    assert abs(c["q_growth"] - 0.741) < 0.01 and c["eps_src"] == "계산" and c["a_eps_note"] is None and c["a_growth"] > 1
    assert abs(c["ni_q_growth"] - (116 / 67 - 1)) < 1e-9
