"""매일 자동 스캔 — 창 없이 스캔하고 스냅샷·추적 기록·데이터 점검 결과를 남긴 뒤 끝낸다 (CAN SLIM · 실적 스크리너 공통).

exe(또는 파이썬 스크립트)를 '--auto' 로 실행하면 main(app) 이 돈다. app = 'canslim' | 'earnings'(실적 모멘텀+변곡점 통합).
  - 설정: 각 프로그램에서 마지막으로 저장한 값 (화면에서 바꾸고 닫으면 저장됨)
  - 기록: 저장소(datacache.root())/auto 폴더 — {app}_YYYYMMDD.log, {app}_last.json
  - 두 프로그램의 자동 스캔이 겹치면 Yahoo 요청 제한에 더 잘 걸리므로, 앞의 것이 끝날 때까지 기다린다(잠금 파일)
등록·해제는 wintask.py (Windows 작업 스케줄러), 화면은 tk_button / startup_notice.
"""
from __future__ import annotations

import datetime as dt
import json
import os
import sys
import time
import traceback

import pandas as pd

import datacache
import health

APPS = {"canslim": "CAN SLIM", "earnings": "실적 스크리너(모멘텀+변곡점)", "leaders": "주도주 스크리너(RS × 실적 성장)"}
DEFAULT_TIME = {"canslim": "07:10", "earnings": "07:30", "leaders": "07:50"}   # 미장 마감 뒤 · 국장 개장 전
LOCK_WAIT = 3 * 3600           # 다른 자동 스캔을 최대 3시간까지 기다림
LOCK_STALE = 4 * 3600          # 4시간 넘은 잠금은 비정상 종료로 보고 무시


def auto_dir():
    d = os.path.join(datacache.root(), "auto")
    os.makedirs(d, exist_ok=True)
    return d


# ======================================================================
# 잠금 — 자동 스캔은 한 번에 하나만
# ======================================================================
def _lock(log, wait=LOCK_WAIT, poll=30):
    path = os.path.join(auto_dir(), "running.lock")
    t0 = time.time()
    told = False
    while True:
        try:
            fd = os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
            with os.fdopen(fd, "w") as f:
                f.write(f"{os.getpid()} {dt.datetime.now().isoformat(timespec='seconds')}")
            return path
        except FileExistsError:
            try:
                age = time.time() - os.path.getmtime(path)
            except OSError:
                continue
            if age > LOCK_STALE:
                log("이전 자동 스캔의 잠금이 오래돼 무시합니다 (비정상 종료로 봄)")
                try:
                    os.remove(path)
                except OSError:
                    pass
                continue
            if time.time() - t0 > wait:
                raise RuntimeError("다른 자동 스캔이 끝나지 않아 이번 실행을 건너뜀")
            if not told:
                log("다른 스크리너의 자동 스캔이 진행 중 — 끝날 때까지 기다립니다")
                told = True
            time.sleep(poll)


def _unlock(path):
    try:
        if path:
            os.remove(path)
    except OSError:
        pass


# ======================================================================
# 스크리너별 실행
# ======================================================================
def _bench(log):
    import screener
    import universe
    b = screener.download_prices(list(universe.BENCHMARKS.values()), log=log)
    return {k: b.get(v) for k, v in universe.BENCHMARKS.items()}


def canslim_snapshot_dir():
    base = os.environ.get("APPDATA") or os.path.join(os.path.expanduser("~"), ".config")
    d = os.path.join(base, "CANSLIM_Screener", "snapshots")
    os.makedirs(d, exist_ok=True)
    return d


def save_canslim_snapshot(ldf, tdf, bdf, when=None, rs90=None):
    """CAN SLIM 스캔 결과(주도주·추세 전환·매수 시점·RS 90↑)를 날짜별 CSV 로 — 나중에 '그때의 판정'으로 검증하는 자료."""
    when = when or dt.datetime.now()
    out = []
    for kind, df in (("leaders", ldf), ("turns", tdf), ("buy", bdf), ("rs90", rs90)):
        if df is None or df.empty:
            continue
        df = df.drop(columns=[c for c in df.columns if df[c].map(lambda v: isinstance(v, (list, dict))).any()])
        p = os.path.join(canslim_snapshot_dir(), f"{when:%Y%m%d_%H%M}_{kind}.csv")
        df.assign(scan_time=when.isoformat(timespec="minutes")).to_csv(p, index=False, encoding="utf-8-sig")
        out.append(p)
    return out


def run_canslim(log):
    import buypoint
    import screener
    import settings
    import universe
    cfg = settings.load()
    datacache.ENABLED = bool(cfg.get("use_cache", True))
    screener.RALLY_MODE = cfg.get("rally_mode", screener.RALLY_MODE)
    bench = _bench(log)
    groups = []
    if cfg.get("kr"):
        groups.append(("국장", universe.load_kr(int(cfg.get("kr_n") or 500), log=log)))
    if cfg.get("us"):
        groups.append(("미장", universe.load_us(bool(cfg.get("ndx", True)), log=log)))
    prices, leaders, turns, pool = {}, [], [], []
    for label, uni in groups:
        log(f"===== {label} 스캔 ({len(uni)}종목) =====")
        lt, tt = screener.run_scan(uni, bench, top_n=int(cfg.get("top") or 30), log=log, store=prices, rs90=pool)
        leaders.append(lt)
        turns.append(tt)
    cat = (lambda xs: pd.concat([x for x in xs if x is not None and not x.empty], ignore_index=True)
           if any(x is not None and not x.empty for x in xs) else pd.DataFrame())
    ldf, tdf = cat(leaders), cat(turns)
    bdf = buypoint.buy_table(ldf, tdf)
    rdf = buypoint.rs90_table(pool)
    save_canslim_snapshot(ldf, tdf, bdf, rs90=rdf)
    warns = health.check("canslim", [u for _, g in groups for u in g], prices, None, bench)
    n_now = int((bdf["action"] == buypoint.BUY_NOW).sum()) if not bdf.empty and "action" in bdf else 0
    hit = rdf[rdf["rs90_order"] == 0] if not rdf.empty else rdf
    return {"주도주": len(ldf), "추세전환": len(tdf), "지금 매수": n_now,
            f"RS {buypoint.RS90}↑ 기술적 매수 조건": f"{len(hit)}종목" + (f" ({', '.join(hit['name'].head(6))})" if len(hit) else "")}, warns


def run_earnings(log):
    """실적 스크리너 통합 스캔 (실적 모멘텀 + 실적 변곡점) — 화면과 같은 엔진(earnscan.scan_all)."""
    import earnmom as em
    import earnscan
    import inflection as ei
    ce, ci = em.load_settings(), ei.load_settings()
    datacache.ENABLED = bool(ci.get("use_cache", True)) and bool(ce.get("use_cache", True))
    out = earnscan.scan_all(ce, ci, log=log)
    return earnscan.summary(out), out["warnings"]


def run_leaders(log):
    """주도주 스크리너 — 화면과 같은 엔진(leader.scan_all). 보유 종목 점검 결과도 요약에 담긴다."""
    import leader
    cfg = leader.load_settings()
    datacache.ENABLED = bool(cfg.get("use_cache", True))
    out = leader.scan_all(cfg, log=log)
    return leader.summary(out), out["warnings"]


RUNNERS = {"canslim": run_canslim, "earnings": run_earnings, "leaders": run_leaders}


# ======================================================================
# 진입점
# ======================================================================
def last_path(app):
    return os.path.join(auto_dir(), f"{app}_last.json")


def last_result(app):
    try:
        with open(last_path(app), encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return None


def main(app: str, selftest: bool = False) -> int:
    """자동 스캔 한 번. 반환 종료 코드(0 성공, 1 실패). selftest=True 면 스캔 없이 기록 경로만 확인."""
    start = dt.datetime.now()
    path = os.path.join(auto_dir(), f"{app}_{start:%Y%m%d}.log")
    f = open(path, "a", encoding="utf-8")
    old = sys.stdout, sys.stderr
    sys.stdout = sys.stderr = f                   # 창 없는 exe 는 표준 출력이 없으므로 로그 파일로

    def log(m):
        f.write(f"[{dt.datetime.now():%H:%M:%S}] {m}\n")
        f.flush()
    log(f"===== {APPS.get(app, app)} 자동 스캔 시작 ({start:%Y-%m-%d %H:%M}) =====")
    ok, summary, warns, lock = False, {}, [], None
    try:
        lock = _lock(log)
        if selftest:
            summary = {"selftest": True}
        else:
            summary, warns = RUNNERS[app](log)
        ok = True
        for w in warns:
            log("⚠ " + w)
    except Exception:  # noqa: BLE001
        log("오류:\n" + traceback.format_exc())
    finally:
        _unlock(lock)
        try:
            datacache.finish_log(log)
        except Exception:  # noqa: BLE001
            pass
    end = dt.datetime.now()
    rec = {"app": app, "started": start.isoformat(timespec="seconds"), "finished": end.isoformat(timespec="seconds"),
           "minutes": round((end - start).total_seconds() / 60, 1), "ok": ok, "summary": summary,
           "warnings": warns, "log": path, "seen": False}
    try:
        with open(last_path(app), "w", encoding="utf-8") as g:
            json.dump(rec, g, ensure_ascii=False, indent=1)
    except OSError:
        pass
    log(f"===== {'완료' if ok else '실패'} ({rec['minutes']}분) {summary} =====")
    sys.stdout, sys.stderr = old
    f.close()
    return 0 if ok else 1


def describe(rec):
    if not rec:
        return "아직 자동 스캔 기록이 없습니다."
    s = ", ".join(f"{k} {v}" for k, v in (rec.get("summary") or {}).items())
    head = (f"{rec['started'][5:16].replace('T', ' ')} {'완료' if rec.get('ok') else '실패'}"
            f" ({rec.get('minutes')}분){' · ' + s if s else ''}")
    w = rec.get("warnings") or []
    return head + (f" · ⚠ 데이터 경고 {len(w)}건" if w else "")


# ======================================================================
# 화면 (세 프로그램 공통)
# ======================================================================
def startup_notice(app, log, parent=None):
    """앱을 열 때: 아직 확인하지 않은 자동 스캔 결과를 로그에, 실패·경고가 있으면 창으로 알린다."""
    rec = last_result(app)
    if not rec or rec.get("seen"):
        return
    log("지난 자동 스캔: " + describe(rec) + f" (기록: {rec.get('log')})")
    problems = ([] if rec.get("ok") else ["자동 스캔이 실패했습니다 — 기록 파일을 확인하세요."]) + list(rec.get("warnings") or [])
    if problems and parent is not None:
        from tkinter import messagebox
        parent.after(800, lambda: messagebox.showwarning(
            "지난 자동 스캔 확인", describe(rec) + "\n\n" + "\n".join("• " + p for p in problems) + f"\n\n기록: {rec.get('log')}"))
    rec["seen"] = True
    try:
        with open(last_path(app), "w", encoding="utf-8") as g:
            json.dump(rec, g, ensure_ascii=False, indent=1)
    except OSError:
        pass


def tk_button(parent, app, log, before_save=None):
    """상단 줄에 '⏰ 자동 스캔' 버튼. before_save: 등록 전에 현재 화면 설정을 저장하는 함수(자동 스캔이 그 설정을 씀)."""
    from tkinter import ttk
    b = ttk.Button(parent, text="⏰ 자동 스캔", command=lambda: open_dialog(parent.winfo_toplevel(), app, log, before_save))
    b.pack(side="left", padx=(6, 0))
    return b


def open_dialog(root, app, log, before_save=None):
    import tkinter as tk
    from tkinter import ttk, messagebox
    import wintask
    win = tk.Toplevel(root)
    win.title(f"매일 자동 스캔 — {APPS[app]}")
    win.resizable(False, False)
    frm = ttk.Frame(win, padding=12)
    frm.pack(fill="both", expand=True)
    if not wintask.available():
        ttk.Label(frm, text="Windows에서만 사용할 수 있습니다 (작업 스케줄러).").pack()
        return
    cur = None
    try:
        cur = wintask.query(app)
    except Exception as e:  # noqa: BLE001
        log(f"작업 스케줄러 조회 실패: {e}")
    var_on = tk.BooleanVar(value=cur is not None)
    var_time = tk.StringVar(value=(cur or {}).get("time") or DEFAULT_TIME[app])
    var_days = tk.StringVar(value="평일(월~금)" if (cur or {}).get("weekdays_only", True) else "매일")
    ttk.Checkbutton(frm, text="매일 자동으로 스캔 (PC가 켜져 있어야 함, 놓치면 켜진 뒤 바로 실행)", variable=var_on).grid(
        row=0, column=0, columnspan=3, sticky="w")
    ttk.Label(frm, text="실행 시각 (HH:MM)").grid(row=1, column=0, sticky="w", pady=(8, 0))
    ttk.Entry(frm, textvariable=var_time, width=8).grid(row=1, column=1, sticky="w", pady=(8, 0))
    ttk.Combobox(frm, textvariable=var_days, values=["평일(월~금)", "매일"], width=12, state="readonly").grid(
        row=1, column=2, sticky="w", pady=(8, 0))
    ttk.Label(frm, foreground="#555", justify="left", text=(
        "· 화면에서 마지막으로 저장한 설정(시장·종목 수·조건)으로 스캔합니다. 등록할 때 지금 화면 설정을 저장합니다.\n"
        "· 결과: 스냅샷·추적 기록·데이터 점검. 다음에 프로그램을 열면 지난 자동 스캔 결과를 알려줍니다.\n"
        "· 기본 시각은 미장 마감 뒤·국장 개장 전입니다. 두 프로그램을 같은 시각에 걸어도 하나씩 차례로 돕니다.\n"
        f"· 마지막 자동 스캔: {describe(last_result(app))}\n"
        f"· 기록 폴더: {auto_dir()}")).grid(row=2, column=0, columnspan=3, sticky="w", pady=(10, 6))

    def save():
        try:
            if var_on.get():
                hhmm = var_time.get().strip()
                dt.datetime.strptime(hhmm, "%H:%M")
                if before_save:
                    before_save()
                wintask.register(app, hhmm, weekdays_only=var_days.get().startswith("평일"))
                log(f"자동 스캔 등록: {var_days.get()} {hhmm} ({wintask.task_name(app)})")
                if app == "earnings":                 # 통합 전 두 프로그램의 자동 스캔이 남아 있으면 겹치지 않게 지운다
                    gone = wintask.unregister_legacy()
                    if gone:
                        log("예전 자동 스캔 작업 삭제: " + ", ".join(gone) + " (통합 프로그램 하나로 대체)")
            else:
                wintask.unregister(app)
                log("자동 스캔 해제")
            win.destroy()
        except ValueError:
            messagebox.showerror("시각 형식", "실행 시각은 07:30 처럼 HH:MM 으로 입력하세요.", parent=win)
        except Exception as e:  # noqa: BLE001
            messagebox.showerror("작업 스케줄러 오류", str(e)[:500], parent=win)

    def run_now():
        try:
            if before_save:
                before_save()
            if wintask.query(app) is None:
                messagebox.showinfo("알림", "먼저 '저장'으로 자동 스캔을 등록하세요.", parent=win)
                return
            wintask.run_now(app)
            log("자동 스캔을 지금 한 번 실행했습니다 (창 없이 진행 — 끝나면 기록 폴더에 결과)")
        except Exception as e:  # noqa: BLE001
            messagebox.showerror("작업 스케줄러 오류", str(e)[:500], parent=win)
    bar = ttk.Frame(frm)
    bar.grid(row=3, column=0, columnspan=3, sticky="e")
    ttk.Button(bar, text="지금 한 번 실행", command=run_now).pack(side="left", padx=4)
    ttk.Button(bar, text="기록 폴더 열기", command=lambda: os.startfile(auto_dir())).pack(side="left", padx=4)
    ttk.Button(bar, text="저장", command=save).pack(side="left", padx=4)
