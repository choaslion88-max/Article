import os
import sys
import time

import pandas as pd

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import autoscan  # noqa: E402
import wintask  # noqa: E402


def test_main_selftest_writes_log_and_last(monkeypatch):
    stdout = sys.stdout
    assert autoscan.main("earnings", selftest=True) == 0
    assert sys.stdout is stdout                                               # 표준 출력 원래대로
    rec = autoscan.last_result("earnings")
    assert rec["ok"] and rec["summary"] == {"selftest": True} and not rec["seen"] and os.path.exists(rec["log"])
    logs = []
    autoscan.startup_notice("earnings", logs.append)                          # 앱을 열 때 한 번 알림
    assert any("지난 자동 스캔" in m for m in logs) and autoscan.last_result("earnings")["seen"]
    logs.clear()
    autoscan.startup_notice("earnings", logs.append)
    assert logs == []                                                         # 이미 확인한 결과는 다시 안 알림


def test_main_failure_and_warnings(monkeypatch):
    def boom(log):
        raise RuntimeError("Yahoo 다운")
    monkeypatch.setitem(autoscan.RUNNERS, "earnings", boom)
    assert autoscan.main("earnings") == 1
    rec = autoscan.last_result("earnings")
    assert not rec["ok"] and "Yahoo 다운" in open(rec["log"], encoding="utf-8").read()
    monkeypatch.setitem(autoscan.RUNNERS, "earnings", lambda log: ({"변곡점 후보": 3}, ["국장 목록에 삼성전자가 없음"]))
    assert autoscan.main("earnings") == 0
    rec = autoscan.last_result("earnings")
    assert rec["warnings"] == ["국장 목록에 삼성전자가 없음"]
    assert "변곡점 후보 3" in autoscan.describe(rec) and "데이터 경고 1건" in autoscan.describe(rec)


def test_lock_waits_and_ignores_stale(monkeypatch):
    p = os.path.join(autoscan.auto_dir(), "running.lock")
    open(p, "w").write("123")
    try:
        autoscan._lock(lambda m: None, wait=0, poll=0)
        raise AssertionError("should skip")
    except RuntimeError as e:
        assert "건너뜀" in str(e)
    old = time.time() - autoscan.LOCK_STALE - 60
    os.utime(p, (old, old))
    got = autoscan._lock(lambda m: None, wait=0, poll=0)                     # 오래된 잠금은 무시
    assert got == p
    autoscan._unlock(got)
    assert not os.path.exists(p)


def test_run_earnings_uses_saved_settings_for_both_strategies(monkeypatch):
    import earnmom as em
    import earnscan
    import inflection as ei
    import screener
    import universe
    seen = {}
    monkeypatch.setattr(em, "load_settings", lambda: {"top": "20", "min_rev": 0.07, "min_analysts": 8, "down_scope": "fy1",
                                                      "trend_on": True, "above_200": True, "min_rs": 80,
                                                      "bounce_mode": "and", "use_cache": True})
    monkeypatch.setattr(ei, "load_settings", lambda: {"kr": True, "us": False, "kr_n": "100", "top_n": "15",
                                                      "discover": True, "use_cache": True, "ai_on": False})
    kr = [{"ticker": "005930.KS", "code": "005930", "name": "삼성전자", "market": "KOSPI"}]
    monkeypatch.setattr(universe, "load_kr", lambda n, log=print: seen.setdefault("kr_n", n) and kr)
    monkeypatch.setattr(universe, "load_us", lambda *a, **k: (_ for _ in ()).throw(AssertionError("US off")))
    monkeypatch.setattr(screener, "download_prices", lambda *a, **k: {})

    def fake_run(uni, **kw):
        seen.update(kw)
        e = pd.DataFrame([{"ticker": "005930.KS", "name": "삼성전자", "market": "KOSPI", "aaii_pass": True, "grade": "대기",
                           "score": 80, "covered": True, "fetch_failed": False, "verdict": em.WAIT, "price": 1.0}])
        i = pd.DataFrame([{"ticker": "005930.KS", "name": "삼성전자", "market": "KOSPI", "verdict": ei.BUY, "score": 70,
                           "action": ei.BUY_WAIT_ACTION, "investigated": True, "price": 1.0, "review_line": 0.75,
                           "fair_value": 2.0}])
        return e, i, {}, earnscan.combine(e, i)
    monkeypatch.setattr(earnscan, "run", fake_run)
    monkeypatch.setattr(em, "validate", lambda *a, **k: pd.DataFrame())
    monkeypatch.setattr(em, "save_snapshot", lambda res: "em.csv")
    monkeypatch.setattr(ei, "save_snapshot", lambda res: "ei.csv")
    monkeypatch.setattr(em, "record_picks", lambda res, top_n=30: 3)
    monkeypatch.setattr(ei, "record_picks", lambda res: 2)
    summary, warns = autoscan.run_earnings(lambda m: None)
    assert seen["kr_n"] == 100 and seen["top"] == 20 and seen["top_n"] == 15 and seen["discover"] is True
    assert seen["aaii"] == {"min_rev": 0.07, "min_analysts": 8, "down_scope": "fy1"} and seen["trend"]["min_rs"] == 80
    assert seen["bounce_mode"] == "and" and seen["markets"] == {"KR"}
    assert summary["둘 다 충족"] == 1 and summary["변곡점 후보"] == 1 and summary["AAII 충족"] == 1
    assert ei.load_picks()["list"].tolist() == [earnscan.COMBO_LIST]              # '둘 다 충족'은 따로 기록


def test_wintask_xml_roundtrip_and_command(monkeypatch):
    xml = wintask.build_xml(r"C:\Program Files\A&B\EarningsMomentum_Screener.exe", "--auto", r"C:\Program Files\A&B",
                            "07:30", weekdays_only=True)
    assert "<StartWhenAvailable>true</StartWhenAvailable>" in xml and "A&amp;B" in xml and "<Saturday" not in xml
    q = wintask.parse_xml(xml)
    assert q["time"] == "07:30" and q["weekdays_only"] and q["command"].endswith("Screener.exe") and q["arguments"] == "--auto"
    q2 = wintask.parse_xml(wintask.build_xml("x.exe", "--auto", "C:\\", "18:05", weekdays_only=False))
    assert q2["time"] == "18:05" and q2["weekdays_only"] is False
    try:
        wintask.build_xml("x", "", "", "25:00")
        raise AssertionError("bad time accepted")
    except ValueError:
        pass
    monkeypatch.setattr(sys, "frozen", True, raising=False)
    monkeypatch.setattr(sys, "executable", r"C:\Apps\CANSLIM_Screener.exe")
    cmd, args, wd = wintask.command_for()
    assert cmd.endswith("CANSLIM_Screener.exe") and args == "--auto"
    assert wintask.task_name("earnings") == "\\StockScreener\\Earnings_AutoScan"
    assert wintask.task_name("leaders") == "\\StockScreener\\Leaders_AutoScan"
    assert set(autoscan.RUNNERS) == {"canslim", "earnings", "leaders"} == set(autoscan.APPS) == set(autoscan.DEFAULT_TIME)
