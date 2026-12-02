"""실적 모멘텀 스크리너 (실적 전망치 상향 전략) — Tkinter GUI."""
from __future__ import annotations

import datetime as dt
import os
import queue
import sys
import threading
import traceback
import webbrowser
import tkinter as tk
import tkinter.font as tkfont
from tkinter import ttk, messagebox, filedialog

import pandas as pd

import datacache
import autoscan
import earnmom as em
import health
import screener
import universe

APP_TITLE = "실적 모멘텀 스크리너 (실적 전망치 상향 전략 · 국장 · 미장)"
IS_WIN = sys.platform.startswith("win")
FONT = ("Malgun Gothic", 10) if IS_WIN else ("TkDefaultFont", 10)

VAL = [("pe_fwd", "선행PER", 70), ("pe_sector", "업종 선행PER", 95), ("pe_vs_sector", "업종 대비", 75),
       ("pe_trailing", "현재PER(직전 실적)", 125), ("pe_hist_med", "과거PER 중앙값", 105), ("pe_vs_hist", "선행/과거", 75)]
TIMING = [
    ("verdict", "매수 판단", 120), ("verdict_reason", "판단 사유", 330), ("method", "매수 방식", 130),
    ("zone_txt", "매수 구간", 150), ("bounce_txt", "50일선 지지·반등", 230), ("stop", "손절가", 90), ("stop_pct", "손절폭", 65),
    ("target1", "1차 매도가(+20%)", 115), ("rr", "손익비", 60), ("cautions", "주의", 220), ("priced_in_txt", "선반영", 75),
    ("ret10", "10일 수익률", 85), ("spike_txt", "실적발표 반응(추정)", 160), ("target_analyst", "애널리스트 목표가", 115),
    ("upside_analyst", "목표가 여력", 85), ("sell_watch", "보유 시 점검", 200),
]
NOW_COLS = [
    ("grade", "등급", 50), ("market", "시장", 65), ("code", "코드", 80), ("name", "종목명", 170), ("price", "현재가", 90),
    ("aaii_mark", "AAII", 60), ("score", "모멘텀 점수", 85), ("grade_reason", "등급 사유", 300),
    ("overlap_txt", "업종 중복·상관", 280), ("data_txt", "전망치 데이터 검증", 260),
    *TIMING, *VAL, ("fy1_rev30", "올해 전망 30일", 100), ("fy2_rev30", "내년 전망 30일", 100), ("updown", "30일 상향/하향", 105),
    ("rs", "RS", 45), ("peg", "PEG(예상)", 75), ("industry_txt", "업종", 180),
]
AAII_COLS = [
    ("market", "시장", 65), ("code", "코드", 80), ("name", "종목명", 170), ("price", "현재가", 90),
    ("grade", "등급", 50), ("score", "모멘텀 점수", 85), ("data_txt", "전망치 데이터 검증", 260), *TIMING,
    ("trend_txt", "주가 추세", 150), ("fy1_rev30", "올해 EPS 전망 30일 변화", 150), ("fy2_rev30", "내년 EPS 전망 30일 변화", 150),
    ("fy_txt", "회계연도 검증", 200), ("analysts_txt", "애널리스트(올해/내년)", 130), ("updown", "30일 상향/하향", 105),
    ("surprise_last", "최근 서프라이즈", 105), ("q_growth", "분기EPS%", 80), ("rs", "RS", 45), *VAL,
    ("peg", "PEG(예상)", 75), ("from_high", "52주 고점대비", 95), ("ret_1m", "1개월 수익률", 90),
    ("industry_txt", "업종", 180), ("data_date", "가격 기준일", 90),
]
RANK_COLS = [
    ("rank", "순위", 45), ("market", "시장", 65), ("code", "코드", 80), ("name", "종목명", 170),
    ("price", "현재가", 90), ("grade", "등급", 50), ("score", "모멘텀 점수", 85), *TIMING, ("score_detail", "점수 내역", 330),
    ("aaii_txt", "AAII 5% 조건", 220), ("data_txt", "전망치 데이터 검증", 260), ("trend_txt", "주가 추세", 150),
    ("fy1_rev30", "올해 전망 30일", 100), ("fy2_rev30", "내년 전망 30일", 100),
    ("analysts_txt", "애널리스트(올해/내년)", 130), ("updown", "30일 상향/하향", 105),
    ("surprise_last", "최근 서프라이즈", 105), ("surprise_beats", "4분기 상회", 75), ("q_growth", "분기EPS%", 80),
    ("q_growth_prev", "직전분기EPS%", 95), ("rs", "RS", 45), *VAL, ("peg", "PEG(예상)", 75),
    ("fcf_ok", "FCF흑자", 65), ("de_ratio", "부채비율", 75), ("industry_txt", "업종", 180),
]
ALL_COLS = [
    ("market", "시장", 65), ("code", "코드", 80), ("name", "종목명", 170), ("score", "모멘텀 점수", 85), ("grade", "등급", 50),
    ("chk_0", "올해 +5%", 70), ("chk_1", "내년 +5%", 70), ("chk_2", "하향 0건", 70), ("chk_3", "애널리스트", 75),
    ("chk_4", "상향 애널", 75), ("data_txt", "전망치 데이터 검증", 300), ("fy_txt", "회계연도 검증", 220),
    ("trend_txt", "주가 추세", 150), ("rs", "RS", 45), ("above_200", "200일선 위", 80),
    ("aaii_fail", "탈락 사유", 380), ("fy1_rev30", "올해 전망 30일", 100), ("fy2_rev30", "내년 전망 30일", 100),
    ("analysts_txt", "애널리스트(올해/내년)", 130), ("updown", "30일 상향/하향(원자료)", 140), ("error", "조회 오류", 200),
]
VAL_COLS = [
    ("시점", "검증 시점", 80), ("시장", "시장", 55), ("그룹", "그룹 (그 시점에 알 수 있던 정보로 분류)", 290),
    ("종목 수", "종목 수", 65), ("이후 평균 수익률", "이후 평균 수익률", 120), ("유니버스 평균", "같은 시장 평균", 110),
    ("초과수익", "초과수익", 85), ("승률(유니버스 평균 초과)", "평균 초과 비율", 110),
]
TRK_STRAT_COLS = [
    ("구분", "전략 / 등급", 200), ("스캔일 수", "스캔일 수", 70), ("선정 건수", "선정 건수", 70),
    ("평균 수익률", "평균 수익률(지금까지)", 135), ("평균 초과수익", "평균 초과수익", 105), ("지수 초과 비율", "지수 초과 비율", 105),
    ("스캔일 평균 초과", "스캔일 평균 초과", 115), (f"{em.HORIZON}일 경과 건수", f"{em.HORIZON}일 경과 건수", 105),
    (f"{em.HORIZON}일 평균 초과", f"{em.HORIZON}거래일 평균 초과", 130),
]
TRK_SUM_COLS = [
    ("선정일", "선정일", 95), ("목록", "목록", 190), ("종목수", "종목 수", 65), ("평균수익률", "평균 수익률", 95),
    ("같은기간지수", "같은 기간 지수", 110), ("평균초과수익", "평균 초과수익", 105), ("지수초과비율", "지수 초과 비율", 105),
]
TRK_DET_COLS = [
    ("선정일", "선정일", 95), ("목록", "목록", 190), ("등급", "등급", 50), ("market", "시장", 65), ("ticker", "티커", 90),
    ("name", "종목명", 170), ("선정가", "선정가", 90), ("현재가", "현재가", 90), ("수익률", "수익률", 80),
    ("같은기간 지수", "같은 기간 지수", 110), ("초과수익", "초과수익", 85), (f"{em.HORIZON}일 초과", f"{em.HORIZON}거래일 초과", 105),
    ("손절가", "손절가", 90), ("1차 매도가", "1차 매도가", 90), ("손절·매도 결과", "손절·매도 결과(선정 후 먼저 닿은 쪽)", 230),
]
PCT = {"ret10", "stop_pct", "upside_analyst", "fy1_rev30", "fy2_rev30", "surprise_last", "q_growth", "q_growth_prev", "from_high", "ret_1m",
       "이후 평균 수익률", "유니버스 평균", "초과수익", "승률(유니버스 평균 초과)", "평균수익률", "같은기간지수",
       "평균초과수익", "지수초과비율", "수익률", "같은 기간 지수", "같은기간 지수",
       "평균 수익률", "평균 초과수익", "지수 초과 비율", "스캔일 평균 초과", f"{em.HORIZON}일 평균 초과", f"{em.HORIZON}일 초과"}
RATIO = {"승률(유니버스 평균 초과)", "지수초과비율", "지수 초과 비율"}
DEC1 = {"fy1_rev30", "fy2_rev30", "surprise_last", "평균 수익률", "평균 초과수익", "스캔일 평균 초과",
        f"{em.HORIZON}일 평균 초과", f"{em.HORIZON}일 초과"}
GRADE_TAG = {"S": "gS", "A": "gA", "B": "gB", "C": "gC"}


def _nan(v):
    return v is None or (isinstance(v, float) and pd.isna(v))


def fmt(key, row):
    v = row.get(key)
    mk = row.get("market", "")
    if key in ("q_growth", "q_growth_prev") and _nan(v):
        note = row.get("q_eps_note") if key == "q_growth" else None
        return note if isinstance(note, str) else "-"
    if key.startswith("chk_"):
        return "?" if _nan(v) else ("✔" if v else "✘")
    if key in ("fy1_rev30", "fy2_rev30") and _nan(v):
        note = row.get(key.replace("rev30", "rev_note"))
        return ("? " + note.split(" — ")[0]) if isinstance(note, str) and note != "데이터 없음" else "-"
    if _nan(v):
        return "-"
    if key in PCT:
        dec = 1 if key in DEC1 else 0
        if key in RATIO:
            return f"{v * 100:.0f}%"
        return f"{v * 100:+.{dec}f}%"
    if key in ("pe_fwd", "pe_sector", "pe_trailing", "pe_hist_med"):
        return f"{v:.1f}"
    if key in ("pe_vs_sector", "pe_vs_hist"):
        return f"{v:.2f}배"
    if key in ("price", "선정가", "현재가", "stop", "target1", "target_analyst", "손절가", "1차 매도가"):
        return f"{v:,.0f}" if mk != "US" and v >= 1000 else f"{v:,.2f}"
    if key in ("peg", "fwd_pe_calc"):
        return f"{v:.2f}" if key == "peg" else f"{v:.1f}"
    if key == "rr":
        return f"{v:.1f} : 1"
    if key == "de_ratio":
        return f"{v:.0f}%"
    if key in ("rs", "rank", "surprise_beats", "종목수", "종목 수", "스캔일 수", "선정 건수", f"{em.HORIZON}일 경과 건수"):
        return f"{int(v)}"
    if key == "score":
        return f"{v:.0f}"
    if key in ("fcf_ok", "above_200"):
        return "O" if v else "X"
    return str(v)


def enrich(df: pd.DataFrame):
    if df.empty:
        return df
    df = df.copy()

    def an(r):
        a, b = r.get("fy1_analysts"), r.get("fy2_analysts")
        return f"{'-' if _nan(a) else int(a)}/{'-' if _nan(b) else int(b)}"

    def ud(r):
        u, d = r.get("up30"), r.get("down30")
        return f"↑{'-' if _nan(u) else int(u)} / ↓{'-' if _nan(d) else int(d)}"
    recs = df.to_dict("records")
    df["analysts_txt"] = [an(r) for r in recs]
    df["updown"] = [ud(r) for r in recs]
    df["aaii_txt"] = ["✅ 충족" if r.get("aaii_pass") else ("✘ " + str(r.get("aaii_fail") or "")) for r in recs]
    df["fcf_ok"] = [None if _nan(r.get("fcf")) else r.get("fcf") > 0 for r in recs]
    def zone(r):
        lo, hi = r.get("zone_lo"), r.get("zone_hi")
        if _nan(lo) or _nan(hi):
            return "-"
        f = (lambda v: f"{v:,.0f}") if (r.get("market") != "US" and lo >= 1000) else (lambda v: f"{v:,.2f}")
        return f"{f(lo)} ~ {f(hi)}"
    df["zone_txt"] = [zone(r) for r in recs]
    df["trend_txt"] = ["- (조건 꺼짐)" if not r.get("trend_on") else ("✔ 충족" if r.get("trend_ok")
                       else "✘ " + str(r.get("trend_fail") or "")) for r in recs]
    df["aaii_mark"] = ["✔ 충족" if r.get("aaii_pass") else "✘" for r in recs]

    def fy(r):
        t = r.get("fy_check")
        if not isinstance(t, str):
            return "-"
        e = r.get("fy1_end")
        return t + (f" (올해 = {str(e)[:7]} 결산)" if isinstance(e, str) and e else "")
    df["fy_txt"] = [fy(r) for r in recs]

    def ind(r):
        a, b = r.get("industry"), r.get("sector")
        a = a if isinstance(a, str) and a else None
        b = b if isinstance(b, str) and b else None
        return " / ".join(x for x in (b, a) if x) or "-"
    df["industry_txt"] = [ind(r) for r in recs]
    if "code" not in df:
        df["code"] = df["ticker"]
    return df


class App(tk.Tk):
    def __init__(self):
        super().__init__()
        self.cfg = em.load_settings()
        self.title(APP_TITLE)
        self.geometry("1420x860")
        self.option_add("*Font", FONT)
        style = ttk.Style(self)
        try:
            style.theme_use("vista" if IS_WIN else "clam")
        except tk.TclError:
            pass
        style.configure("Treeview", rowheight=24)
        self.q: queue.Queue = queue.Queue()
        self.res = pd.DataFrame()
        self.prices: dict = {}
        self.bench: dict = {}
        self.rowdata: dict = {}
        self.busy = False
        self._build()
        self.protocol("WM_DELETE_WINDOW", self._on_close)
        self.after(100, self._poll)
        self.after(600, lambda: autoscan.startup_notice("earnmom", self.log, self))

    # ------------------------------------------------------------------ UI
    def _build(self):
        c = self.cfg
        top = ttk.Frame(self, padding=(8, 8, 8, 2))
        top.pack(fill="x")
        self.var_kr = tk.BooleanVar(value=c["kr"])
        self.var_us = tk.BooleanVar(value=c["us"])
        ttk.Checkbutton(top, text="국장 시총 상위", variable=self.var_kr).pack(side="left")
        self.var_kr_n = tk.StringVar(value=c["kr_n"])
        ttk.Combobox(top, textvariable=self.var_kr_n, values=["100", "200", "300", "500"], width=5,
                     state="readonly").pack(side="left")
        ttk.Label(top, text="종목   ").pack(side="left")
        ttk.Checkbutton(top, text="미장 (S&P500", variable=self.var_us).pack(side="left")
        self.var_ndx = tk.BooleanVar(value=c["ndx"])
        ttk.Checkbutton(top, text="+ 나스닥100)", variable=self.var_ndx).pack(side="left")
        ttk.Label(top, text="    순위 표시").pack(side="left")
        self.var_top = tk.StringVar(value=c["top"])
        ttk.Combobox(top, textvariable=self.var_top, values=["20", "30", "50", "100"], width=5,
                     state="readonly").pack(side="left")
        self.btn = ttk.Button(top, text="▶ 스캔 시작", command=self.start)
        self.btn.pack(side="left", padx=12)
        ttk.Button(top, text="CSV 저장", command=self.save_csv).pack(side="left")
        ttk.Button(top, text="도움말", command=self.help).pack(side="left", padx=6)
        self.var_cache = datacache.tk_controls(top, c.get("use_cache", True), self.log)
        autoscan.tk_button(top, "earnmom", self.log, before_save=lambda: em.save_settings(self._collect()))

        row2 = ttk.Frame(self, padding=(8, 2))
        row2.pack(fill="x")
        ttk.Label(row2, text="AAII 조건:  올해·내년 EPS 전망 30일 상향률 ≥").pack(side="left")
        self.var_rev = tk.StringVar(value=str(int(round(c["min_rev"] * 100))))
        ttk.Combobox(row2, textvariable=self.var_rev, values=["3", "5", "7", "10"], width=4,
                     state="readonly").pack(side="left")
        ttk.Label(row2, text="%   애널리스트 ≥").pack(side="left")
        self.var_an = tk.StringVar(value=str(c["min_analysts"]))
        ttk.Combobox(row2, textvariable=self.var_an, values=["3", "5", "8", "10"], width=4,
                     state="readonly").pack(side="left")
        ttk.Label(row2, text="명   하향 0건 기준").pack(side="left")
        self.var_down = tk.StringVar(value="올해·내년 모두" if c["down_scope"] == "both" else "올해만")
        ttk.Combobox(row2, textvariable=self.var_down, values=["올해·내년 모두", "올해만"], width=12,
                     state="readonly").pack(side="left")
        ttk.Button(row2, text="조건 다시 적용(재조회 없이)", command=self.reapply).pack(side="left", padx=10)

        row3 = ttk.Frame(self, padding=(8, 2))
        row3.pack(fill="x")
        self.var_trend = tk.BooleanVar(value=c.get("trend_on", False))
        ttk.Checkbutton(row3, text="📈 주가 추세 조건 추가 (AAII 목록·점수 순위 모두 적용):",
                        variable=self.var_trend).pack(side="left")
        self.var_a200 = tk.BooleanVar(value=c.get("above_200", True))
        ttk.Checkbutton(row3, text="주가 > 200일선", variable=self.var_a200).pack(side="left", padx=(8, 0))
        ttk.Label(row3, text="   RS ≥").pack(side="left")
        self.var_rs = tk.StringVar(value=str(c.get("min_rs", 70)))
        ttk.Combobox(row3, textvariable=self.var_rs, values=["0", "50", "60", "70", "80", "90"], width=4,
                     state="readonly").pack(side="left")
        ttk.Label(row3, text="      눌림목 50일선 확인:").pack(side="left")
        self.bounce_labels = {v: k for k, v in em.BOUNCE_MODES.items()}
        self.var_bounce = tk.StringVar(value=em.BOUNCE_MODES.get(c.get("bounce_mode"), em.BOUNCE_MODES[em.BOUNCE_MODE]))
        ttk.Combobox(row3, textvariable=self.var_bounce, values=list(em.BOUNCE_MODES.values()), width=40,
                     state="readonly").pack(side="left")
        ttk.Label(row3, foreground="#777", text="  (다음 스캔부터 적용)").pack(side="left")

        prog = ttk.Frame(self, padding=(8, 2))
        prog.pack(fill="x")
        self.pbar = ttk.Progressbar(prog, mode="determinate")
        self.pbar.pack(side="left", fill="x", expand=True)
        self.plabel = ttk.Label(prog, text="대기 중", width=36)
        self.plabel.pack(side="left", padx=6)

        self.nb = ttk.Notebook(self)
        self.nb.pack(fill="both", expand=True, padx=8, pady=4)
        self.t_now = self._tree(self.nb, NOW_COLS)
        self.t_aaii = self._tree(self.nb, AAII_COLS)
        self.t_rank = self._tree(self.nb, RANK_COLS)
        self.t_all = self._tree(self.nb, ALL_COLS)
        self.nb.add(self.t_now.master, text="  🟢 즉시 매수 / ⏳ 대기  ")
        ttk.Label(self.t_now.master, foreground="#555", padding=(4, 2), text=(
            f"등급  S: AAII 충족+{em.GRADE_S}점↑+매수 구간 · A: AAII 충족+{em.GRADE_A}점↑+매수 구간 · B: AAII 미충족+{em.GRADE_B}점↑+매수 구간 · "
            "C: 매수 구간이지만 기준 미달·추가 검토(데이터 경고·밸류 부담) · 대기: 기술적 매수 조건 미충족   "
            "| 점수 기준은 백테스트용 초기 제안값 · 빨간 줄 = 같은 업종 분산 한도 초과")).grid(
            row=2, column=0, columnspan=2, sticky="w")
        self.nb.add(self.t_aaii.master, text="  ✅ AAII 5% 상향 (조건 충족)  ")
        self.nb.add(self.t_rank.master, text="  🏆 실적 모멘텀 점수 순위  ")
        self.nb.add(self.t_all.master, text="  🔍 전체 결과 (조건별 ✔/✘)  ")
        self.nb.add(self._val_tab(), text="  🧪 간이 검증  ")
        self.nb.add(self._trk_tab(), text="  📈 추적 (선정 종목 성과)  ")
        ttk.Label(self.t_rank.master, foreground="#555", padding=(4, 2), text=(
            "점수(100) = 전망상향 30 · 분기EPS 성장·가속 20 · 어닝서프라이즈 20 · 상대강도 15 · 밸류(PEG) 10 · 현금흐름·재무 5  "
            "| 애널리스트 기준 인원 이상 종목만 순위 · 초기 설계값(과거 데이터로 최적화한 값 아님)")).grid(
            row=2, column=0, columnspan=2, sticky="w")

        logf = ttk.Frame(self, padding=(8, 0, 8, 8))
        logf.pack(fill="x")
        self.log_txt = tk.Text(logf, height=6, state="disabled", bg="#f6f6f6")
        self.log_txt.pack(fill="x")
        self.log("종목 더블클릭 = 차트, 오른쪽 클릭 = 야후 애널리스트 페이지·네이버/Finviz.")
        self.log("※ 투자 참고용이며 투자 권유가 아닙니다. AAII 성과 수치는 미국 시장 기준이며 국내 재현은 보장되지 않습니다.")
        self.menu = tk.Menu(self, tearoff=0)
        self.menu.add_command(label="📈 차트 보기", command=lambda: self._chart(self._mt))
        self.menu.add_command(label="🔎 야후 애널리스트 전망 페이지", command=lambda: self._web(self._mt, "yahoo"))
        self.menu.add_command(label="🌐 네이버금융 / Finviz", command=lambda: self._web(self._mt, "home"))
        self._mt = None

    def _val_tab(self):
        f = ttk.Frame(self.nb)
        ttk.Label(f, foreground="#444", padding=6, justify="left", text=(
            "과거 시점별 전망치 데이터가 없어 장기 백테스트는 불가능합니다. 대신 Yahoo가 제공하는 '30·60·90일 전 컨센서스'로 "
            "그 시점에 알 수 있던 정보만 써서 그룹을 나누고, 그 뒤 실제 수익률을 비교합니다(룩어헤드 없음).\n"
            "· 60일 전 시점: 60일 전 vs 90일 전 컨센서스 변화 → 그 뒤 60일 수익률   · 30일 전 시점: 30일 전 vs 60일 전 변화 → 그 뒤 30일 수익률\n"
            "· 한 기간(1~2개월)만 보는 검증이라 시장 상황에 크게 좌우됩니다. 결론이 아니라 참고용입니다. "
            "스캔할 때마다 전망치 스냅샷을 저장하므로 쓸수록 제대로 된 검증 자료가 쌓입니다.")).pack(fill="x")
        self.t_val = self._tree(f, VAL_COLS)
        self.t_val.master.pack(fill="both", expand=True)
        return f

    def _trk_tab(self):
        f = ttk.Frame(self.nb)
        bar = ttk.Frame(f, padding=4)
        bar.pack(fill="x")
        ttk.Button(bar, text="↻ 추적 갱신 (현재가로 다시 계산)", command=self.refresh_tracking).pack(side="left")
        ttk.Label(bar, foreground="#555", text=(
            "  스캔할 때마다 다섯 전략의 선정 종목을 그날 가격으로 기록해(화면의 추세 옵션과 무관), 이후 성과를 같은 기간 지수와 비교합니다. "
            f"(기록 위치: {em.data_dir()})")).pack(side="left")
        ttk.Label(f, foreground="#555", padding=(4, 0), text=(
            "전략별 비교: ① AAII 원형 → ② +추세(200일선·RS70) → ③ +매수 타점 / ④ 복합 점수 상위 / ⑤ 최종 등급 S·A·B, 그리고 등급별. "
            f"'{em.HORIZON}거래일 평균 초과'는 선정 후 {em.HORIZON}거래일이 지난 건만 같은 기간으로 맞춘 값 — 전략끼리 비교할 때 이 칸을 보세요.")).pack(fill="x")
        pw = ttk.PanedWindow(f, orient="vertical")
        pw.pack(fill="both", expand=True)
        self.t_trg = self._tree(pw, TRK_STRAT_COLS, height=9)
        self.t_trs = self._tree(pw, TRK_SUM_COLS, height=6)
        self.t_trd = self._tree(pw, TRK_DET_COLS)
        pw.add(self.t_trg.master, weight=1)
        pw.add(self.t_trs.master, weight=1)
        pw.add(self.t_trd.master, weight=2)
        return f

    def _tree(self, parent, cols, height=None):
        frame = ttk.Frame(parent)
        tree = ttk.Treeview(frame, columns=[c[0] for c in cols], show="headings", **({"height": height} if height else {}))
        for key, title, w in cols:
            tree.heading(key, text=title, command=lambda k=key, t=tree: self._sort(t, k, False))
            anchor = "w" if key in ("name", "score_detail", "aaii_txt", "aaii_fail", "그룹", "sector", "error",
                                    "trend_txt", "sell_watch", "손절·매도 결과", "verdict_reason", "cautions",
                                    "zone_note", "spike_txt", "src", "grade_reason", "overlap_txt", "data_txt",
                                    "fy_txt", "bounce_txt", "industry_txt", "구분", "목록") else "center"
            tree.column(key, width=w, minwidth=40, anchor=anchor, stretch=False)
        ys = ttk.Scrollbar(frame, orient="vertical", command=tree.yview)
        xs = ttk.Scrollbar(frame, orient="horizontal", command=tree.xview)
        tree.configure(yscrollcommand=ys.set, xscrollcommand=xs.set)
        tree.grid(row=0, column=0, sticky="nsew")
        ys.grid(row=0, column=1, sticky="ns")
        xs.grid(row=1, column=0, sticky="ew")
        frame.rowconfigure(0, weight=1)
        frame.columnconfigure(0, weight=1)
        tree.tag_configure("pass", background="#c8f7c5", font=(FONT[0], 10, "bold"))
        tree.tag_configure("gS", background="#9fe6a0", font=(FONT[0], 10, "bold"))
        tree.tag_configure("gA", background="#c8f7c5", font=(FONT[0], 10, "bold"))
        tree.tag_configure("gB", background="#dff5d8")
        tree.tag_configure("gC", background="#fff3c4")
        tree.tag_configure("cut", background="#f5d5d5")
        tree.tag_configure("kr", background="#fff8f0")
        tree.tag_configure("us", background="#f0f6ff")
        tree.tag_configure("pos", foreground="#c0392b")
        tree.tag_configure("fail", background="#fdebd0")
        tree.tag_configure("neg", foreground="#2471a3")
        tree.bind("<Double-1>", lambda e, t=tree: self._chart(t))
        tree.bind("<Button-3>", lambda e, t=tree: self._popup(e, t))
        tree.cols = cols
        self.rowdata[tree] = {}
        return tree

    def _sort(self, tree, col, rev):
        def key(v):
            s = str(v).replace(",", "").replace("%", "").replace("+", "").split(" ")[0]
            try:
                return (0, float(s))
            except ValueError:
                return (1, str(v))
        items = [(tree.set(k, col), k) for k in tree.get_children("")]
        items.sort(key=lambda x: key(x[0]), reverse=rev)
        for i, (_, k) in enumerate(items):
            tree.move(k, "", i)
        tree.heading(col, command=lambda: self._sort(tree, col, not rev))

    def _fill(self, tree, df, rank=False, tagfn=None):
        tree.delete(*tree.get_children())
        self.rowdata[tree] = {}
        if df is None or df.empty:
            return
        df = df.reset_index(drop=True)
        if rank:
            df = df.assign(rank=range(1, len(df) + 1))
        for i, r in df.iterrows():
            row = r.to_dict()
            vals = [fmt(k, row) for k, _, _ in tree.cols]
            tag = tagfn(row) if tagfn else ("pass" if row.get("final_pass") else "fail" if row.get("fetch_failed") else
                                            "us" if row.get("market") == "US" else "kr")
            iid = f"r{i}"
            tree.insert("", "end", iid=iid, values=vals, tags=(tag,))
            self.rowdata[tree][iid] = row
        f = tkfont.Font(family=FONT[0], size=10, weight="bold")
        rows = [tree.item(k, "values") for k in tree.get_children("")]
        for j, (key, title, w) in enumerate(tree.cols):
            need = max(f.measure(str(t)) for t in [title] + [r[j] for r in rows]) + 24
            tree.column(key, width=max(w, min(need, 700)))

    # ------------------------------------------------------------------ 메뉴·차트
    def _popup(self, e, tree):
        iid = tree.identify_row(e.y)
        if not iid or iid not in self.rowdata.get(tree, {}):
            return
        tree.selection_set(iid)
        self._mt = tree
        self.menu.tk_popup(e.x_root, e.y_root)

    def _sel(self, tree):
        s = tree.selection() if tree else ()
        return self.rowdata.get(tree, {}).get(s[0]) if s else None

    def _web(self, tree, kind):
        r = self._sel(tree)
        if not r:
            return
        t = r.get("ticker")
        if kind == "yahoo":
            webbrowser.open(f"https://finance.yahoo.com/quote/{t}/analysis")
        elif r.get("market") == "US":
            webbrowser.open(f"https://finviz.com/quote.ashx?t={t}")
        else:
            webbrowser.open(f"https://finance.naver.com/item/main.naver?code={str(t)[:6]}")

    def _chart(self, tree):
        r = self._sel(tree)
        if not r:
            return
        t = r.get("ticker")
        df = self.prices.get(t)
        if df is None:
            self.log(f"{t}: 가격 데이터가 없습니다 (스캔 후 이용).")
            return
        try:
            import chart
            mk = r.get("market")
            title = (f"{r.get('name', t)} ({t}) — 모멘텀 {fmt('score', r)}점 · 올해 전망 {fmt('fy1_rev30', r)}"
                     f" · 내년 전망 {fmt('fy2_rev30', r)} (30일)")
            sp = r.get("stop_pct")
            info = {"title": title + f" — {r.get('verdict', '')} {r.get('method', '')}", "stop": r.get("stop"),
                    "target": r.get("target1"), "pivot": r.get("zone_lo") if str(r.get("method", "")).startswith("돌파") else None,
                    "entry_basis": "매수가",
                    "stop_label": None if _nan(sp) else f"{sp * 100:.0f}%"}
            chart.open_window(self, df, info, self.bench.get("US" if mk == "US" else mk))
        except Exception:  # noqa: BLE001
            messagebox.showerror("차트 오류", traceback.format_exc())

    # ------------------------------------------------------------------ 로그·큐
    def log(self, msg):
        self.log_txt.configure(state="normal")
        self.log_txt.insert("end", f"[{dt.datetime.now():%H:%M:%S}] {msg}\n")
        self.log_txt.see("end")
        self.log_txt.configure(state="disabled")

    def _poll(self):
        try:
            while True:
                kind, p = self.q.get_nowait()
                if kind == "log":
                    self.log(p)
                elif kind == "prog":
                    label, a, b = p
                    self.pbar["maximum"] = max(b, 1)
                    self.pbar["value"] = a
                    self.plabel.configure(text=f"{label} {a}/{b}")
                elif kind == "done":
                    self._show(*p)
                elif kind == "track":
                    self._show_tracking(*p)
                elif kind == "error":
                    self._idle("오류")
                    messagebox.showerror("오류", p)
        except queue.Empty:
            pass
        self.after(100, self._poll)

    def _idle(self, text):
        self.busy = False
        self.btn.configure(state="normal")
        self.plabel.configure(text=text)

    # ------------------------------------------------------------------ 스캔
    def _aaii_params(self):
        return {"min_rev": int(self.var_rev.get()) / 100, "min_analysts": int(self.var_an.get()),
                "down_scope": "both" if self.var_down.get().startswith("올해·") else "fy1"}

    def _trend_params(self):
        return {"trend_on": self.var_trend.get(), "above_200": self.var_a200.get(), "min_rs": int(self.var_rs.get())}

    def _bounce_mode(self):
        return self.bounce_labels.get(self.var_bounce.get(), em.BOUNCE_MODE)

    def start(self):
        if not (self.var_kr.get() or self.var_us.get()):
            messagebox.showwarning("알림", "국장 또는 미장을 하나 이상 선택하세요.")
            return
        if self.busy:
            return
        self.busy = True
        self.btn.configure(state="disabled")
        o = dict(kr=self.var_kr.get(), us=self.var_us.get(), kr_n=int(self.var_kr_n.get()), ndx=self.var_ndx.get(),
                 aaii=self._aaii_params(), trend=self._trend_params(), top=int(self.var_top.get()),
                 bounce=self._bounce_mode())
        threading.Thread(target=self._worker, args=(o,), daemon=True).start()

    def _worker(self, o):
        log = lambda m: self.q.put(("log", m))  # noqa: E731
        prog = lambda label, a, b: self.q.put(("prog", (label, a, b)))  # noqa: E731
        try:
            uni = []
            if o["kr"]:
                uni += universe.load_kr(o["kr_n"], log=log)
            if o["us"]:
                uni += universe.load_us(o["ndx"], log=log)
            for u in uni:
                u.setdefault("code", u["ticker"])
            log(f"총 {len(uni)}종목 — 종목당 애널리스트 데이터를 조회하므로 몇 분 걸립니다.")
            bidx = screener.download_prices(list(universe.BENCHMARKS.values()), log=log)
            self.bench = {k: bidx.get(v) for k, v in universe.BENCHMARKS.items()}
            res, prices = em.run_scan(uni, aaii=o["aaii"], trend=o["trend"], log=log, progress=prog, bench=self.bench,
                                      top_n=o["top"], bounce_mode=o["bounce"])
            self.prices = prices
            val = em.validate(res, prices, self.bench)
            self.health = health.check("earnmom", uni, prices, res, self.bench)
            for w in self.health:
                log("⚠ " + w)
            snap = em.save_snapshot(res)
            n = em.record_picks(res, top_n=o["top"])
            log(f"전망치 스냅샷 저장: {snap}")
            datacache.finish_log(log)
            log(f"추적 목록에 {n}건 기록 (① AAII 원형 ② +추세 ③ +매수 타점 ④ 점수 상위 {o['top']} ⑤ 등급 S·A·B)")
            self.q.put(("done", (res, val, o["top"])))
        except Exception:  # noqa: BLE001
            self.q.put(("error", traceback.format_exc()))

    def reapply(self):
        if self.res.empty:
            messagebox.showinfo("알림", "먼저 스캔하세요.")
            return
        p, t = self._aaii_params(), self._trend_params()
        res = em.apply_rules(self.res.to_dict("records"), p, t, int(self.var_top.get()))
        self._show(res, None, int(self.var_top.get()))
        tr = (f", 주가 추세 조건 {'200일선 위 · ' if t['above_200'] else ''}RS ≥ {t['min_rs']}" if t["trend_on"]
              else ", 주가 추세 조건 끔")
        self.log(f"조건 다시 적용: 상향률 {p['min_rev']:.0%}, 애널리스트 {p['min_analysts']}명, "
                 f"하향 0건 기준 {self.var_down.get()}{tr}")

    def _show(self, res, val, top):
        self.res = res
        df = enrich(res)
        passed = df[df["final_pass"]].sort_values("score", ascending=False) if not df.empty else df
        ranked = df[df["rank_ok"]].head(top) if not df.empty else df
        rec, warns = em.candidates(df, self.prices)

        def tag(r):
            if r.get("overlap_cut"):
                return "cut"
            return GRADE_TAG.get(r.get("grade"), "us" if r.get("market") == "US" else "kr")
        self._fill(self.t_now, rec, tagfn=tag)
        self._fill(self.t_aaii, passed)
        self._fill(self.t_rank, ranked, rank=True)
        self._fill(self.t_all, df)
        if val is not None:
            self._fill(self.t_val, val, tagfn=lambda r: "pos" if (r.get("초과수익") or 0) > 0 else "neg")
        n_aaii = int(df["aaii_pass"].sum()) if not df.empty else 0
        on = bool(df["trend_on"].any()) if not df.empty else False
        nf = int(df["fetch_failed"].sum()) if (not df.empty and "fetch_failed" in df) else 0
        gc = rec["grade"].value_counts() if not rec.empty else pd.Series(dtype=int)
        gtxt = " ".join(f"{g}{int(gc.get(g, 0))}" for g in ("S", "A", "B", "C", "대기"))
        hw = getattr(self, "health", [])
        self._idle(f"완료: AAII 충족 {n_aaii}" + (f" → 추세까지 {len(passed)}" if on else "")
                   + f" / 등급 {gtxt}" + (f" / ⚠ 조회 실패 {nf}" if nf else "") + (f" / ⚠ 데이터 경고 {len(hw)}" if hw else ""))
        self.nb.select(0)
        buy = rec[rec["grade"].isin(em.BUY_GRADES)] if not rec.empty else rec
        msg = ((health.text(hw) + "\n\n") if hw else "") + (f"후보 {len(rec)}종목 (AAII 충족 · {em.GRADE_C_MIN}점↑ · 점수 상위 {top})\n"
               f"등급: S {int(gc.get('S', 0))} · A {int(gc.get('A', 0))} · B {int(gc.get('B', 0))} · "
               f"C(추가 검토) {int(gc.get('C', 0))} · 대기 {int(gc.get('대기', 0))}")
        if len(buy):
            msg += "\n\n" + "\n".join(
                f"[{r['grade']}] [{r['market']}] {r['name']} ({r['code']})  {r.get('score', 0):.0f}점  {r.get('method')}  "
                f"손절 {fmt('stop', r)} ({fmt('stop_pct', r)})" + ("  ⚠ 업종 한도 초과" if r.get("overlap_cut") else "")
                for r in buy.head(12).to_dict("records"))
        if warns:
            msg += "\n\n⚠ 분산 점검\n" + "\n".join("• " + w for w in warns[:6])
        msg += "\n\n" + (f"AAII 5% 상향 조건 충족: {n_aaii}종목" + (f" → 주가 추세 조건까지 충족: {len(passed)}종목" if on else ""))
        if not df.empty and "data_ok" in df:
            bad = int((~df["data_ok"].astype(bool) & df["covered"].astype(bool)).sum())
            msg += f"\n전망치 데이터 검증 실패(판정 불가) {bad}종목 — '전체 결과' 탭의 '전망치 데이터 검증' 칸 참고"
        if nf:
            fails = ", ".join(str(x) for x in df[df["fetch_failed"]]["name"].head(10))
            msg += (f"\n\n⚠ Yahoo 요청 제한 등으로 전망치를 받지 못한 종목 {nf}개는 판정에서 빠졌습니다"
                    f" ({fails}{' …' if nf > 10 else ''}). 몇 분 뒤 다시 스캔하면 대부분 해결됩니다.")
        if on:
            msg += "\n\n📈 주가 추세 조건이 켜져 있어 200일선 아래·RS 미달 종목은 목록에서 빠집니다 (상단 체크 해제 시 표시)."
        msg += "\n\n※ 등급의 점수 기준은 백테스트를 위한 초기 제안값입니다. 📈 추적 탭에서 등급·전략별 실제 성과를 확인하세요."
        messagebox.showinfo("스캔 결과", msg)

    # ------------------------------------------------------------------ 추적
    def refresh_tracking(self):
        picks = em.load_picks()
        if picks.empty:
            messagebox.showinfo("알림", "아직 기록된 선정 종목이 없습니다. 스캔하면 자동으로 기록됩니다.")
            return
        if self.busy:
            return
        self.busy = True

        def work():
            try:
                need = [t for t in picks["ticker"].unique() if t not in self.prices]
                p = dict(self.prices)
                if need:
                    self.q.put(("log", f"추적 종목 가격 조회 {len(need)}종목..."))
                    p.update(screener.download_prices(need, log=lambda m: None))
                if not self.bench:
                    b = screener.download_prices(list(universe.BENCHMARKS.values()), log=lambda m: None)
                    self.bench = {k: b.get(v) for k, v in universe.BENCHMARKS.items()}
                summ, det = em.tracking(picks, p, self.bench)
                self.q.put(("track", (summ, det, em.strategy_summary(det))))
            except Exception:  # noqa: BLE001
                self.q.put(("error", traceback.format_exc()))
        threading.Thread(target=work, daemon=True).start()

    def _show_tracking(self, summ, det, strat=None):
        self.busy = False
        tg = lambda r: "pos" if (r.get("평균초과수익") or r.get("초과수익") or 0) > 0 else "neg"  # noqa: E731
        hk = f"{em.HORIZON}일 평균 초과"
        self._fill(self.t_trg, strat, tagfn=lambda r: "pos" if (r.get(hk) if not _nan(r.get(hk)) else
                                                                  r.get("평균 초과수익") or 0) > 0 else "neg")
        self._fill(self.t_trs, summ, tagfn=tg)
        self._fill(self.t_trd, det, tagfn=tg)
        self.nb.select(5)
        self.log(f"추적 갱신: 선정 기록 {len(det)}건")

    # ------------------------------------------------------------------ 저장·종료
    def _collect(self):
        p = {**self._aaii_params(), **self._trend_params()}
        self.cfg.update(kr=self.var_kr.get(), us=self.var_us.get(), kr_n=self.var_kr_n.get(), ndx=self.var_ndx.get(),
                        top=self.var_top.get(), bounce_mode=self._bounce_mode(), use_cache=self.var_cache.get(), **p)
        return self.cfg

    def _on_close(self):
        em.save_settings(self._collect())
        self.destroy()

    def save_csv(self):
        if self.res.empty:
            messagebox.showinfo("알림", "먼저 스캔하세요.")
            return
        d = filedialog.askdirectory(title="CSV 저장 폴더 선택")
        if not d:
            return
        stamp = dt.datetime.now().strftime("%Y%m%d_%H%M")
        df = enrich(self.res).drop(columns=["aaii_checks"], errors="ignore")
        df.to_csv(os.path.join(d, f"실적모멘텀_{stamp}.csv"), index=False, encoding="utf-8-sig")
        self.log(f"CSV 저장: {d}")

    def help(self):
        win = tk.Toplevel(self)
        win.title("도움말 — 실적 모멘텀 스크리너")
        t = tk.Text(win, width=110, height=44, wrap="word")
        t.insert("1.0", HELP)
        t.configure(state="disabled")
        t.pack(fill="both", expand=True, padx=8, pady=8)


HELP = """[✅ AAII 5% 상향 — 미국개인투자자협회(AAII) '실적 전망치 5% 상향' 전략]
 ① 올해(FY1)·내년(FY2) 컨센서스 EPS가 30일 전보다 각각 +5% 이상
 ② 최근 30일 동안 EPS 전망치를 내린 애널리스트 0명 (기본: 올해·내년 모두. '올해만'으로 바꿀 수 있음)
 ③ 올해 EPS를 전망하는 애널리스트 5명 이상
 ④ (데이터 검증) 올해·내년 모두 전망치를 올린 애널리스트가 1명 이상 — 컨센서스가 올라도 상향 0명이면 애널리스트 구성 변화일 수 있음
 → 조건 값은 상단에서 바꾸고 '조건 다시 적용'으로 재조회 없이 다시 거를 수 있음
 AAII가 발표한 이 전략의 추적 성과(연환산 22.2%, 1998~2026년 75%의 해에 S&P500 초과)는 미국 시장·AAII 방식 기준이며
 이 프로그램이 재현·검증한 수치가 아닙니다. (AAII는 매달 종목을 교체하는 가상 포트폴리오로 추적)

[🔎 전망치 데이터 검증 — '판정 불가'와 '조건 미달'을 구분]
 ✘(판정 불가, AAII 탈락·해당 점수 0점)
  · 회계연도 전환 직후: 최근 30일 안에 '올해'가 새 회계연도로 바뀌었고, 30일 전 값이 작년 실적에 더 가까움
    → 30일 전 값이 지난 회계연도 전망일 수 있어 비교 무효 (직전 결산 후 30일 이내인데 작년 실적이 없으면 역시 무효)
  · 흑자 전환 전망 / 적자 전망: 30일 전 전망이 0 이하라 비율 계산 불가
  · 기저 작음: 30일 전 EPS가 주가의 0.5% 미만(PER 200배↑) — 0에 가까운 값이라 상향률이 부풀려짐
  · 건수 자료 누락 의심: 전망치가 1% 넘게 움직였는데 상향·하향 모두 0건 → '하향 0건'으로 보지 않음
  · 한쪽(올해/내년) 하향 건수가 없으면 합계도 없음으로 처리 (예전에는 있는 쪽만 더해 '0건' 점수를 줄 수 있었음)
 △(값은 쓰되 등급 C·추가 검토)
  · 회계연도 전환 가능(검증 불가) · 추세 표와 컨센서스 표의 전망치가 2% 넘게 다름 · EPS와 주가 통화가 다름(PER 계산 제외)

[📈 주가 추세 조건 (선택)]
 켜면 'AAII 5% 상향' 목록과 '점수 순위' 모두에 추가로 적용: 주가 > 200일선(선택), RS 등급 ≥ 지정값(기본 70)
 '조건 다시 적용'으로 재조회 없이 켜고 끌 수 있음. 간이 검증 탭에 '그때 추세 조건까지 걸었다면'의 결과도 표시.

[🟢 매수 등급 — 'AAII 충족'과 '복합 점수'를 구분]
 S  AAII 충족 + 85점↑ + 매수 구간      A  AAII 충족 + 75점↑ + 매수 구간      B  AAII 미충족 + 80점↑ + 매수 구간
 C  매수 구간이지만 위 기준 미달이거나 추가 검토 사유(데이터 검증 경고·밸류 부담)가 있음
 대기  후보(AAII 충족 · 70점↑ · 점수 상위 N)지만 기술적 매수 조건 미충족
 ※ 점수 기준은 백테스트를 위한 초기 제안값입니다. 실제 수익률로 검증한 기준이 아닙니다 → 📈 추적 탭의 등급별 성과로 확인.
 매수 구간(기술적 조건) = 아래를 모두 만족
  ① 추세: 주가 > 50일선 > 200일선
  ② 단기 과열 아님: 최근 10거래일 +15% 미만, 20일선 대비 +10% 미만
  ③ 실적 발표(추정) 급등 직후 아님 / 거래량 동반 급락 직후 아님
  ④ 돌파형 = 베이스 피벗을 거래량 동반 돌파 후 피벗~+5%
     눌림목형 = 상승 추세 중 50일선 ~ +5% (50일선 상승 중) + 50일선 확인(아래)
 주의(등급을 바꾸지 않음): 선반영 큼, 변동성 큼(ATR 6%↑ → 수량 축소), PEG 2 초과, 시장 약세, 손절 -10% 제한

[📉 눌림목 50일선 확인 (상단에서 선택, 다음 스캔부터 적용)]
 지지 유지(기본): 최근 5거래일 동안 종가가 50일선보다 2% 넘게 아래로 마감한 날이 없고 지금 50일선 위
 지지+반등(또는): 위 + 5일 안에 저가가 50일선 +2% 이내로 터치 + 그 뒤 상승 마감한 날이 양봉 또는 거래량이 직전 5일 평균보다 많음
 지지+반등(그리고): 위와 같되 양봉 그리고 반등 거래량 모두
 백테스트(2022-12~2026-11, 미장 498 + 국장 279종목 중 RS 70↑ 종목) 결과:
  · '지지 실패'(50일선 -2% 이탈 마감 뒤 다시 구간 안) 매수는 승률 32%, 손절 63%로 가장 나빴음 → 기본값에서 제외
  · 지지 유지만 확인하면 손절 비율이 모든 연도에서 2~3%p 낮아졌고 평균 초과수익은 같았음
  · 양봉·반등 거래량까지 요구하면 오히려 지수 대비 -0.2%p 나빠짐(늦게, 더 비싸게 삼) → 선택 옵션으로만 둠

[💰 손절가·매도가] (매수 구간 기준)
 손절가 = 지지선(돌파형: 피벗, 눌림목형: 50일선) -3%, 단 매수가 대비 최대 -10%
 매수가 = 🟢는 현재가, ⏳는 매수 구간 상단(그 가격에 산다고 가정)
 (타점 계산이 불가하면 예전 방식: 현재가 − 2×ATR, -5%~-10%)
 1차 매도가 = 매수가 +20% (오닐식 익절: 20~25%에서 일부·전부 차익 실현)
 애널리스트 목표가 = 평균 목표주가(의견 3개 이상일 때), '목표가 여력' = 현재가 대비 남은 상승 폭 (참고용)
 손익비 = 1차 매도 수익(20%) ÷ 손절폭
 보유 시 점검 — 이 전략의 매도 신호: '올해/내년 전망 7일 하향'(전망치가 꺾이기 시작), '30일 하향 n건',
   '50일선 아래', '애널리스트 목표가 도달'. AAII 방식은 매달 조건을 다시 확인해 탈락 종목을 교체합니다.

[💵 밸류에이션 (표시 + 지나치면 등급 C)]
 선행PER = 주가 ÷ 앞으로 12개월 예상 EPS (올해·내년 전망을 남은 기간으로 가중. 회계연도 정보가 없으면 올해 전망)
 업종 선행PER = 같은 시장·같은 업종(5종목 이상) 선행PER 중앙값,  업종 대비 = 선행PER ÷ 업종 중앙값
 과거PER 중앙값 = 국장: 네이버 연간 PER(최근 3년) / 미장: 회계연도 말 종가 ÷ 그해 EPS(최근 4년), 흑자·200배 미만만
 현재PER(직전 실적) = 주가 ÷ 직전 회계연도 EPS,  선행/과거 = 선행PER ÷ 과거PER 중앙값
 밸류 부담(→ C): 업종 대비 2배 이상 또는 선행/과거 1.5배 이상
 ※ 미장 과거 PER은 회계(GAAP) EPS, 선행 PER은 컨센서스(대개 조정 EPS) 기준이라 '선행/과거'가 낮게 나오는 경향이 있습니다.

[⚖ 업종 중복·상관 경고]
 매수 가능 종목(S·A·B·C) 중 같은 업종(세부 업종, 없으면 섹터)이 2종목 이상이면 표시, 3번째부터는 '분산 한도 초과'(빨간 줄)
 업종이 달라도 최근 120거래일 일간 수익률 상관이 0.7 이상이면 '상관 높음'으로 표시
 예: APA·EOG·COP를 함께 사면 사실상 유가 한 가지에 거는 셈 → 등급·점수 높은 2종목까지만 권장

[📈 추적 — 전략별 성과 분리]
 스캔할 때마다 다섯 전략을 따로 기록합니다 (화면의 추세 옵션을 켜든 끄든 같은 기준):
  ① AAII 원형  ② AAII + 추세(200일선 위·RS 70↑)  ③ ② + 매수 타점(🟢)  ④ 복합 점수 상위 N  ⑤ 최종 등급 S·A·B
 '전략 / 등급' 표에서 조건을 하나씩 더할 때 실제로 성과가 좋아지는지, 등급 S·A·B·C·대기별 성과가 차이 나는지 확인하세요.
 전략끼리 비교할 때는 '20거래일 평균 초과'(같은 기간으로 맞춘 값)를 보세요. 선정 건수가 적을 때는 우연일 수 있습니다.

[🏆 실적 모멘텀 점수 (100점)]
 전망치 상향 30 : 올해·내년 전망 30일 변화율 각 10점(+5%에서 만점, 비례) + 하향 0건 5 + 상향 애널리스트 비율 5(50%에서 만점)
                  애널리스트 3명 미만이면 0점 (신뢰 불가)
 분기 EPS 성장·가속 20 : 전년동기 대비 +25%↑ 12 / +15%↑ 8 / 0% 초과 4, 가속 8
                  (가속 = 직전 분기 성장률보다 빠름. 직전 분기 비교가 안 되면 연간 성장률보다 빠른지로 판단)
                  EPS만 사용(순이익 대체 금지), 흑자전환은 증가율이 아니므로 0점
 어닝서프라이즈 20 : 최근 분기 실제 EPS가 예상보다 +10%↑ 12 / +5%↑ 9 / +2%↑ 6 / 0% 초과 3, 최근 4분기 상회 횟수 × 2
 상대강도 15 : RS 등급(같은 시장 내 12개월 수익률 백분위) 90↑ 15 / 80↑ 12 / 70↑ 9 / 60↑ 6 / 50↑ 3
 밸류에이션 10 : 예상 PEG = (주가 ÷ 올해 예상 EPS) ÷ 내년 예상 EPS 성장률(%)  ≤1 10 / ≤1.5 7 / ≤2 4 / ≤3 2 (예상PER 100 초과 0)
 현금흐름·재무 5 : 잉여현금흐름 흑자 3(없으면 영업현금흐름 흑자 2) + 부채비율 100% 미만 또는 순현금 2
 · 순위는 애널리스트 기준 인원 이상 종목만 대상
 · 배점은 학술 연구(전망치 수정 모멘텀·어닝서프라이즈 후 주가 표류·가격 모멘텀)를 근거로 한 초기 설계값입니다.
   과거 시점별 전망치 데이터(유료: IBES·FactSet 등)가 없어 백테스트로 최적화하지 않았습니다.

[🧪 간이 검증]
 Yahoo의 '30·60·90일 전 컨센서스'로, 그 시점에 알 수 있던 정보만으로 그룹을 나눠 그 뒤 수익률을 비교 (룩어헤드 없음).
 1~2개월 한 기간만 보는 검증이라 결론이 아니라 참고용입니다.

[💾 기록] 스캔 때마다 전체 전망치 스냅샷(검증 결과·등급 포함)도 저장되어, 시간이 지나면 제대로 된 백테스트·배점 최적화 자료가 됩니다.

데이터: Yahoo Finance(전망치·애널리스트·서프라이즈·밸류·재무·주가), 국장 실적은 네이버 증권.
국장은 애널리스트가 적은 중소형주는 전망치가 없어 대상에서 빠집니다.
※ 투자 참고용이며 투자 권유가 아닙니다."""


def selftest():
    try:
        import chart
        assert chart.open_window and em.score                      # 번들에 포함됐는지 확인
        os.environ.setdefault("APPDATA", os.getcwd())
        a = App()
        a.after(1500, a.destroy)
        a.mainloop()
        with open("selftest_em.log", "w", encoding="utf-8") as f:
            f.write("OK\n")
        os._exit(0)
    except Exception:  # noqa: BLE001
        with open("selftest_em.log", "w", encoding="utf-8") as f:
            f.write(traceback.format_exc())
        os._exit(1)


if __name__ == "__main__":
    if "--auto" in sys.argv or "--auto-selftest" in sys.argv:      # 매일 자동 스캔 (창 없이)
        import autoscan as _auto
        os._exit(_auto.main("earnmom", selftest="--auto-selftest" in sys.argv))
    if "--selftest" in sys.argv:
        selftest()
    App().mainloop()
