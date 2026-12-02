import os
import sys
import time

import pandas as pd

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import autoscan  # noqa: E402
import wintask  # noqa: E402


def test_main_selftest_writes_log_and_last(monkeypatch):
    stdout = sys.stdout
    assert autoscan.main("earnmom", selftest=True) == 0
    assert sys.stdout is stdout                                               # 표준 출력 원래대로
    rec = autoscan.last_result("earnmom")
    assert rec["ok"] and rec["summary"] == {"selftest": True} and not rec["seen"] and os.path.exists(rec["log"])
    logs = []
    autoscan.startup_notice("earnmom", logs.append)                           # 앱을 열 때 한 번 알림
    assert any("지난 자동 스캔" in m for m in logs) and autoscan.last_result("earnmom")["seen"]
    logs.clear()
    autoscan.startup_notice("earnmom", logs.append)
    assert logs == []                                                         # 이미 확인한 결과는 다시 안 알림


def test_main_failure_and_warnings(monkeypatch):
    def boom(log):
        raise RuntimeError("Yahoo 다운")
    monkeypatch.setitem(autoscan.RUNNERS, "inflection", boom)
    assert autoscan.main("inflection") == 1
    rec = autoscan.last_result("inflection")
    assert not rec["ok"] and "Yahoo 다운" in open(rec["log"], encoding="utf-8").read()
    monkeypatch.setitem(autoscan.RUNNERS, "inflection", lambda log: ({"변곡점 후보": 3}, ["국장 목록에 삼성전자가 없음"]))
    assert autoscan.main("inflection") == 0
    rec = autoscan.last_result("inflection")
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


def test_run_earnmom_uses_saved_settings(monkeypatch):
    import earnmom as em
    import screener
    import universe
    seen = {}
    monkeypatch.setattr(em, "load_settings", lambda: {"kr": True, "us": False, "kr_n": "100", "top": "20",
                                                      "min_rev": 0.07, "min_analysts": 8, "down_scope": "fy1",
                                                      "trend_on": True, "above_200": True, "min_rs": 80,
                                                      "bounce_mode": "and", "use_cache": True})
    monkeypatch.setattr(universe, "load_kr", lambda n, log=print: seen.setdefault("kr_n", n) and
                        [{"ticker": "005930.KS", "code": "005930", "name": "삼성전자", "market": "KOSPI"}])
    monkeypatch.setattr(universe, "load_us", lambda *a, **k: (_ for _ in ()).throw(AssertionError("US off")))
    monkeypatch.setattr(screener, "download_prices", lambda *a, **k: {})

    def fake_scan(uni, **kw):
        seen.update(kw)
        return pd.DataFrame([{"ticker": "005930.KS", "market": "KOSPI", "aaii_pass": True}]), {}
    monkeypatch.setattr(em, "run_scan", fake_scan)
    monkeypatch.setattr(em, "save_snapshot", lambda res: "x")
    monkeypatch.setattr(em, "record_picks", lambda res, top_n=30: seen.setdefault("picks_top", top_n) and 5)
    monkeypatch.setattr(em, "candidates", lambda res, prices: (pd.DataFrame({"grade": ["S", "C"]}), []))
    summary, warns = autoscan.run_earnmom(lambda m: None)
    assert seen["kr_n"] == 100 and seen["top_n"] == 20 and seen["bounce_mode"] == "and"
    assert seen["aaii"] == {"min_rev": 0.07, "min_analysts": 8, "down_scope": "fy1"} and seen["trend"]["min_rs"] == 80
    assert summary["AAII 충족"] == 1 and summary["등급"].startswith("S1") and summary["추적 기록"] == 5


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
    assert wintask.task_name("earnmom") == "\\StockScreener\\EarningsMomentum_AutoScan"
