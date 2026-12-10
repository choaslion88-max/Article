"""Windows 작업 스케줄러에 '매일 자동 스캔' 등록·해제 (schtasks + 작업 XML).

XML 로 등록하는 이유: schtasks 명령 옵션만으로는 '놓친 실행은 켜진 뒤 바로 실행(StartWhenAvailable)',
'배터리여도 실행' 같은 설정을 줄 수 없다. 조회도 XML 로 해서 Windows 언어 설정과 관계없이 읽는다.
작업 이름: \\StockScreener\\{CANSLIM|Earnings|Leaders}_AutoScan  (현재 사용자 권한)
"""
from __future__ import annotations

import datetime as dt
import os
import re
import subprocess
import sys
import tempfile
from xml.sax.saxutils import escape

FOLDER = "StockScreener"
TASKS = {"canslim": "CANSLIM", "earnings": "Earnings", "leaders": "Leaders", "_selftest": "_SelfTest"}
LEGACY = ("EarningsMomentum", "EarningsInflection")     # 통합 전 두 프로그램의 작업 이름
WEEKDAYS = ("Monday", "Tuesday", "Wednesday", "Thursday", "Friday")
WEEKEND = ("Saturday", "Sunday")


def available() -> bool:
    return sys.platform.startswith("win")


def task_name(app: str) -> str:
    return f"\\{FOLDER}\\{TASKS[app]}_AutoScan"


def command_for(script: str | None = None):
    """(실행 파일, 인자, 작업 폴더). exe 로 실행 중이면 그 exe, 소스로 실행 중이면 pythonw + 스크립트."""
    if getattr(sys, "frozen", False):
        exe = sys.executable
        return exe, "--auto", os.path.dirname(exe)
    script = os.path.abspath(script or sys.argv[0])
    py = sys.executable
    pyw = os.path.join(os.path.dirname(py), "pythonw.exe")
    if os.path.exists(pyw):
        py = pyw                                   # 콘솔 창이 뜨지 않게
    return py, f'"{script}" --auto', os.path.dirname(script)


def build_xml(command: str, arguments: str, workdir: str, hhmm: str, weekdays_only: bool = True,
              start_date: dt.date | None = None, description: str = "주식 스크리너 매일 자동 스캔") -> str:
    h, m = (int(x) for x in hhmm.split(":"))
    if not (0 <= h < 24 and 0 <= m < 60):
        raise ValueError(hhmm)
    start = f"{(start_date or dt.date.today()).isoformat()}T{h:02d}:{m:02d}:00"
    days = "".join(f"<{d} />" for d in WEEKDAYS + (() if weekdays_only else WEEKEND))
    return f"""<?xml version="1.0" encoding="UTF-16"?>
<Task version="1.2" xmlns="http://schemas.microsoft.com/windows/2004/02/mit/task">
  <RegistrationInfo><Description>{escape(description)}</Description></RegistrationInfo>
  <Triggers>
    <CalendarTrigger>
      <StartBoundary>{start}</StartBoundary>
      <Enabled>true</Enabled>
      <ScheduleByWeek><DaysOfWeek>{days}</DaysOfWeek><WeeksInterval>1</WeeksInterval></ScheduleByWeek>
    </CalendarTrigger>
  </Triggers>
  <Principals>
    <Principal id="Author"><LogonType>InteractiveToken</LogonType><RunLevel>LeastPrivilege</RunLevel></Principal>
  </Principals>
  <Settings>
    <MultipleInstancesPolicy>IgnoreNew</MultipleInstancesPolicy>
    <DisallowStartIfOnBatteries>false</DisallowStartIfOnBatteries>
    <StopIfGoingOnBatteries>false</StopIfGoingOnBatteries>
    <AllowHardTerminate>true</AllowHardTerminate>
    <StartWhenAvailable>true</StartWhenAvailable>
    <RunOnlyIfNetworkAvailable>true</RunOnlyIfNetworkAvailable>
    <IdleSettings><StopOnIdleEnd>false</StopOnIdleEnd><RestartOnIdle>false</RestartOnIdle></IdleSettings>
    <AllowStartOnDemand>true</AllowStartOnDemand>
    <Enabled>true</Enabled>
    <Hidden>false</Hidden>
    <RunOnlyIfIdle>false</RunOnlyIfIdle>
    <WakeToRun>false</WakeToRun>
    <ExecutionTimeLimit>PT4H</ExecutionTimeLimit>
    <Priority>7</Priority>
  </Settings>
  <Actions Context="Author">
    <Exec>
      <Command>{escape(command)}</Command>
      <Arguments>{escape(arguments)}</Arguments>
      <WorkingDirectory>{escape(workdir)}</WorkingDirectory>
    </Exec>
  </Actions>
</Task>
"""


def parse_xml(xml: str):
    """등록된 작업 XML → {time: 'HH:MM', weekdays_only: bool, command, arguments}"""
    t = re.search(r"<StartBoundary>[^<]*T(\d{2}):(\d{2})", xml)
    days = re.search(r"<DaysOfWeek>(.*?)</DaysOfWeek>", xml, re.S)
    cmd = re.search(r"<Command>(.*?)</Command>", xml, re.S)
    args = re.search(r"<Arguments>(.*?)</Arguments>", xml, re.S)
    has_weekend = bool(days and re.search(r"<(Saturday|Sunday)\s*/?>", days.group(1)))
    return {"time": f"{t.group(1)}:{t.group(2)}" if t else None, "weekdays_only": not has_weekend,
            "command": cmd.group(1).strip() if cmd else None, "arguments": args.group(1).strip() if args else None}


def _run(args):
    kw = {"creationflags": 0x08000000} if available() else {}          # CREATE_NO_WINDOW
    p = subprocess.run(["schtasks", *args], capture_output=True, **kw)

    def dec(b):
        for enc in ("utf-8", "mbcs", "cp949"):
            try:
                return b.decode(enc)
            except (UnicodeDecodeError, LookupError):
                continue
        return b.decode("utf-8", "replace")
    return p.returncode, (dec(p.stdout) + dec(p.stderr)).strip()


def register(app: str, hhmm: str, weekdays_only: bool = True, script: str | None = None, command=None):
    """등록(이미 있으면 바꿈). command=(실행 파일, 인자, 작업 폴더)를 주면 그것으로 (자체 점검용)."""
    cmd, args, wd = command or command_for(script)
    xml = build_xml(cmd, args, wd, hhmm, weekdays_only)
    fd, path = tempfile.mkstemp(suffix=".xml")
    os.close(fd)
    try:
        with open(path, "w", encoding="utf-16") as f:
            f.write(xml)
        code, out = _run(["/Create", "/TN", task_name(app), "/XML", path, "/F"])
    finally:
        try:
            os.remove(path)
        except OSError:
            pass
    if code != 0:
        raise RuntimeError(f"작업 등록 실패: {out}")
    return out


def unregister(app: str):
    if query(app) is None:
        return "등록된 작업 없음"
    code, out = _run(["/Delete", "/TN", task_name(app), "/F"])
    if code != 0:
        raise RuntimeError(f"작업 삭제 실패: {out}")
    return out


def query(app: str):
    """등록돼 있으면 {time, weekdays_only, command, arguments}, 없으면 None."""
    code, out = _run(["/Query", "/TN", task_name(app), "/XML"])
    if code != 0 or "<Task" not in out:
        return None
    return parse_xml(out)


def unregister_legacy():
    """통합 전(실적 모멘텀·실적 변곡점 따로)의 자동 스캔 작업이 남아 있으면 지운다. 반환: 지운 작업 이름 목록."""
    gone = []
    for name in LEGACY:
        tn = f"\\{FOLDER}\\{name}_AutoScan"
        code, out = _run(["/Query", "/TN", tn, "/XML"])
        if code == 0 and "<Task" in out:
            code, _ = _run(["/Delete", "/TN", tn, "/F"])
            if code == 0:
                gone.append(name)
    return gone


def run_now(app: str):
    code, out = _run(["/Run", "/TN", task_name(app)])
    if code != 0:
        raise RuntimeError(f"실행 실패: {out}")
    return out


def selftest():
    """실제 Windows 에서 등록 → 조회 → 삭제가 되는지 (CI). 성공하면 'OK' 반환, 실패하면 예외."""
    if not available():
        raise RuntimeError("Windows 전용")
    sysroot = os.environ.get("SystemRoot", r"C:\Windows")
    register("_selftest", "06:45", weekdays_only=False,
             command=(os.path.join(sysroot, "System32", "cmd.exe"), "/c exit 0", sysroot))
    q = query("_selftest")
    assert q and q["time"] == "06:45" and q["weekdays_only"] is False and q["command"].lower().endswith("cmd.exe"), q
    register("_selftest", "07:05", weekdays_only=True,
             command=(os.path.join(sysroot, "System32", "cmd.exe"), "/c exit 0", sysroot))
    q = query("_selftest")
    assert q and q["time"] == "07:05" and q["weekdays_only"] is True, q
    unregister("_selftest")
    assert query("_selftest") is None
    return "OK"


if __name__ == "__main__":
    print(selftest())
