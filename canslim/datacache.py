"""받은 데이터 저장(캐시) — 세 스크리너(CAN SLIM · 실적 모멘텀 · 실적 변곡점)가 함께 쓴다.

데이터마다 바뀌는 주기가 달라서 '얼마나 오래 재사용해도 되는지'를 따로 정한다.
  - 일봉 가격        : 장 마감 뒤에 받은 것이면 다음 장이 열릴 때까지 재사용. 장중이면 10분
  - 애널리스트 전망치 : 6시간 (매일 바뀌므로 같은 날 다시 스캔할 때만 재사용)
  - 분기·연간 재무·실적 발표 이력·기업 정보 : 다음 분기 실적이 나올 수 있는 날(최근 분기 말 + 96일)까지.
                       그 뒤로는 새 분기가 들어올 때까지 12시간마다 다시 확인. 어떤 경우든 최대 30일
  - 종목 목록        : 하루
  - 공시 원문        : 한 번 나온 공시는 바뀌지 않으므로 180일. 공시 목록은 12시간
비어 있거나 실패한 응답(요청 제한 등)은 저장하지 않는다 — 그래야 '데이터 없음'이 며칠씩 남지 않는다.

저장 위치: %APPDATA%\\StockScreenerCache (macOS·리눅스: ~/.config/StockScreenerCache)
"""
from __future__ import annotations

import datetime as dt
import hashlib
import os
import pickle
import shutil
import threading
import time

ENABLED = True                 # 화면의 '저장 데이터 재사용' 체크와 연결
MIN = 60
HOUR = 3600
DAY = 86400
PRICE_OPEN_TTL = 10 * MIN      # 장중 가격 재사용 시간
CLOSE_SETTLE = 20 * MIN        # 장 마감 뒤 Yahoo 일봉이 확정될 때까지 여유
ESTIMATE_TTL = 6 * HOUR
REPORT_DUE_DAYS = 96           # 분기 말 → 다음 분기 말(약 91일) + 최소 발표 지연(5일)
DUE_RECHECK = 12 * HOUR        # 발표 예정 구간에서 다시 확인하는 간격
SLOW_MAX = 30 * DAY
UNIVERSE_TTL = DAY

_lock = threading.Lock()
stats: dict = {}               # {namespace: [저장분 사용, 새로 받음]}


def root():
    base = os.environ.get("APPDATA") or os.path.join(os.path.expanduser("~"), ".config")
    d = os.path.join(base, "StockScreenerCache")
    os.makedirs(d, exist_ok=True)
    return d


def _path(ns: str, key: str):
    h = hashlib.sha1(str(key).encode("utf-8")).hexdigest()[:20]
    safe = "".join(ch if ch.isalnum() or ch in "-_." else "_" for ch in str(key))[:40]
    d = os.path.join(root(), ns)
    os.makedirs(d, exist_ok=True)
    return os.path.join(d, f"{safe}_{h}.pkl")


def _count(ns, hit):
    with _lock:
        s = stats.setdefault(ns, [0, 0])
        s[0 if hit else 1] += 1


def load(ns: str, key: str):
    """반환 (값, 저장 시각 epoch, 유효기한 epoch) 또는 None."""
    if not ENABLED:
        return None
    try:
        with open(_path(ns, key), "rb") as f:
            rec = pickle.load(f)
        return rec["value"], rec["saved"], rec["until"]
    except Exception:  # noqa: BLE001  (없음·깨짐·버전 차이 → 새로 받는다)
        return None


def save(ns: str, key: str, value, until: float):
    """until(epoch)까지 유효. 원자적으로 저장(쓰는 도중 다른 스레드·프로그램이 읽어도 깨지지 않게)."""
    if not ENABLED:
        return
    p = _path(ns, key)
    tmp = f"{p}.{os.getpid()}.{threading.get_ident()}.tmp"
    try:
        with open(tmp, "wb") as f:
            pickle.dump({"value": value, "saved": time.time(), "until": until}, f, protocol=pickle.HIGHEST_PROTOCOL)
        os.replace(tmp, p)
    except OSError:
        try:
            os.remove(tmp)
        except OSError:
            pass


def forget(ns: str, key: str):
    """저장분 하나를 지운다 (잘못 저장된 빈 응답을 버릴 때)."""
    if _session is not None:
        _session.pop((ns, str(key)), None)
    try:
        os.remove(_path(ns, key))
    except OSError:
        pass


# 스캔 한 번 동안의 메모리 저장 — 같은 스캔 안에서 두 전략(실적 모멘텀·변곡점)이 같은 종목 데이터를 두 번 받지 않게 한다.
# '저장 데이터 재사용'을 꺼도 동작한다(같은 스캔 안에서 받은 값은 어차피 방금 받은 새 데이터).
_session: dict | None = None


class session:
    """with datacache.session(): ... — 블록 안에서 memo() 로 받은 값은 블록이 끝날 때까지 메모리에서 재사용."""

    def __enter__(self):
        global _session
        self._outer = _session
        if _session is None:
            _session = {}
        return self

    def __exit__(self, *exc):
        global _session
        _session = self._outer
        return False


def memo(ns: str, key: str, fetch, ttl, *, keep=None, stale=None):
    """저장분이 유효하면 그것을, 아니면 fetch() 결과를 저장하고 반환.
    ttl: 초(숫자) 또는 ttl(값) → 초 를 돌려주는 함수. keep(값) 이 False 면 저장하지 않음(빈 응답 등).
    stale(값, 저장 시각) 이 True 면 유효기한이 남았어도 다시 받는다 (불완전하게 저장된 값 교체용)."""
    sess = _session
    sk = (ns, str(key))
    if sess is not None and sk in sess:
        _count(ns, True)
        return sess[sk]
    got = load(ns, key)
    if got is not None and time.time() < got[2] and not (stale is not None and stale(got[0], got[1])):
        _count(ns, True)
        if sess is not None:
            sess[sk] = got[0]
        return got[0]
    value = fetch()
    _count(ns, False)
    if keep is None or keep(value):
        sec = ttl(value) if callable(ttl) else ttl
        if sec and sec > 0:
            save(ns, key, value, time.time() + sec)
            if sess is not None:
                sess[sk] = value
    return value


def clear():
    """저장된 데이터를 모두 지운다."""
    d = root()
    for name in os.listdir(d):
        p = os.path.join(d, name)
        if os.path.isdir(p):
            shutil.rmtree(p, ignore_errors=True)
    with _lock:
        stats.clear()


def size_text():
    total = n = 0
    for base, _, files in os.walk(root()):
        for f in files:
            try:
                total += os.path.getsize(os.path.join(base, f))
                n += 1
            except OSError:
                pass
    return f"{n:,}개 · {total / 1e6:,.0f}MB"


def prune(max_age_days=200):
    """유효기한이 오래 지난 파일 정리 (스캔 끝날 때 가끔 호출)."""
    cut = time.time() - max_age_days * DAY
    for base, _, files in os.walk(root()):
        for f in files:
            p = os.path.join(base, f)
            try:
                if os.path.getmtime(p) < cut or f.endswith(".tmp") and os.path.getmtime(p) < time.time() - DAY:
                    os.remove(p)
            except OSError:
                pass


def stats_text(reset=True):
    with _lock:
        items = [(k, v) for k, v in stats.items() if sum(v)]
        if reset:
            stats.clear()
    if not items:
        return ""
    names = {"price": "가격", "yahoo_trend": "전망치", "yahoo_info": "기업 정보", "yahoo_hist": "실적 발표 이력",
             "yahoo_qstmt": "분기 재무", "yahoo_astmt": "연간 재무", "yahoo_stmt": "손익계산서", "yahoo_bundle": "Yahoo 묶음", "naver": "네이버", "universe": "종목 목록",
             "sec": "SEC 공시", "dart": "DART", "research": "리포트", "ai": "AI 분석", "wise": "네이버 컨센서스"}
    return "저장 데이터 재사용 — " + ", ".join(f"{names.get(k, k)} {v[0]:,}/{v[0] + v[1]:,}" for k, v in sorted(items))


# ======================================================================
# 유효기간 규칙
# ======================================================================
def due_ttl(last_period_end, now: float | None = None, period_days: int = 91):
    """분기(또는 연간) 실적이 들어 있는 자료의 유효기간.
    최근 기간 말 + (기간 + 5일) 이전에는 새 실적이 나올 수 없으므로 그때까지(최대 30일) 재사용,
    그 뒤로는 새 기간이 들어올 때까지 12시간마다 다시 확인."""
    now = now or time.time()
    if last_period_end is None:
        return DUE_RECHECK
    try:
        end = dt.datetime.combine(_as_date(last_period_end), dt.time())
    except (TypeError, ValueError):
        return DUE_RECHECK
    due = (end + dt.timedelta(days=period_days + 5)).timestamp()
    if due <= now:
        return DUE_RECHECK
    return min(due - now, SLOW_MAX)


def _as_date(x):
    if isinstance(x, dt.datetime):
        return x.date()
    if isinstance(x, dt.date):
        return x
    if hasattr(x, "to_pydatetime"):
        return x.to_pydatetime().date()
    s = str(x).strip()
    if len(s) == 6 and s.isdigit():                 # 네이버 '202509' → 그 달 말일
        y, m = int(s[:4]), int(s[4:])
        nxt = dt.date(y + (m == 12), m % 12 + 1, 1)
        return nxt - dt.timedelta(days=1)
    return dt.date.fromisoformat(s[:10])


def last_close_utc(region: str, now_utc: dt.datetime | None = None):
    """region(KR/US)의 가장 최근 장 마감 시각(UTC). 장중이면 None.
    공휴일은 모르므로 평일로만 계산한다(휴일에는 한 번 더 받을 뿐 틀린 값을 쓰지는 않는다)."""
    import session
    now_utc = now_utc or dt.datetime.now(dt.timezone.utc)
    if session.elapsed_fraction(region, now_utc) is not None:
        return None
    local = session.local_now(region, now_utc)
    offset = now_utc.replace(tzinfo=None) - local          # UTC - 현지
    start, end = session.SESSIONS[region]
    d = local.date()
    if local.weekday() >= 5 or local.time() < start:
        d -= dt.timedelta(days=1)
    while d.weekday() >= 5:
        d -= dt.timedelta(days=1)
    return (dt.datetime.combine(d, end) + offset).replace(tzinfo=dt.timezone.utc)


def next_open_utc(region: str, now_utc: dt.datetime | None = None):
    """다음 장 시작 시각(UTC). 공휴일은 모르므로 평일 기준."""
    import session
    now_utc = now_utc or dt.datetime.now(dt.timezone.utc)
    local = session.local_now(region, now_utc)
    offset = now_utc.replace(tzinfo=None) - local
    start, _ = session.SESSIONS[region]
    d = local.date()
    if local.weekday() >= 5 or local.time() >= start:
        d += dt.timedelta(days=1)
    while d.weekday() >= 5:
        d += dt.timedelta(days=1)
    return (dt.datetime.combine(d, start) + offset).replace(tzinfo=dt.timezone.utc)


def price_ttl(region: str, now_utc: dt.datetime | None = None):
    """지금 받은 가격(또는 장중에 바뀌는 수급 자료)을 몇 초 동안 재사용할지.
    장중이거나 마감 직후(일봉 확정 전 20분)면 10분, 그 밖에는 다음 장이 열릴 때까지."""
    now_utc = now_utc or dt.datetime.now(dt.timezone.utc)
    close = last_close_utc(region, now_utc)
    if close is None or now_utc < close + dt.timedelta(seconds=CLOSE_SETTLE):
        return PRICE_OPEN_TTL
    return max((next_open_utc(region, now_utc) - now_utc).total_seconds(), PRICE_OPEN_TTL)


def region_of_ticker(t: str):
    return "KR" if str(t).endswith((".KS", ".KQ")) or str(t).startswith("^K") else "US"


# ======================================================================
# 화면 (세 프로그램 공통): '저장 데이터 재사용' 체크 + '비우기' 버튼
# ======================================================================
def tk_controls(parent, enabled: bool, log):
    """상단 줄에 붙인다. 반환 BooleanVar (설정 저장용)."""
    import tkinter as tk
    from tkinter import ttk, messagebox
    global ENABLED
    ENABLED = bool(enabled)
    var = tk.BooleanVar(value=ENABLED)

    def toggle():
        global ENABLED
        ENABLED = bool(var.get())
        log("저장 데이터 재사용 " + ("켬 — 바뀌지 않은 데이터는 다시 받지 않음" if ENABLED else "끔 — 모든 데이터를 새로 받음"))

    def wipe():
        if messagebox.askyesno("저장 데이터 비우기",
                               f"저장해 둔 가격·재무·전망치 데이터({size_text()})를 모두 지울까요?\n"
                               "다음 스캔은 전부 새로 받으므로 느려집니다.\n(세 스크리너가 함께 쓰는 저장소입니다)"):
            clear()
            log(f"저장 데이터를 비웠습니다 ({root()})")
    ttk.Checkbutton(parent, text="저장 데이터 재사용", variable=var, command=toggle).pack(side="left", padx=(12, 0))
    ttk.Button(parent, text="🗑 비우기", width=8, command=wipe).pack(side="left", padx=(2, 0))
    return var


def finish_log(log):
    """스캔이 끝날 때: 재사용 통계를 로그에 남기고 오래된 파일을 정리한다."""
    t = stats_text()
    if t:
        log(t)
    try:
        prune()
    except Exception:  # noqa: BLE001
        pass
