"""주도주 스크리너 (강한 주가 × 실적 성장 · 국장 · 미장) — Tkinter GUI.

  🟢 매수 판단   : 🟢 매수 = RS 기준(미장 90↑ / 국장 80~94) + 실적 성장(분기 EPS +25%↑·흑자 전환) · ⏸ 매수 보류 · 👀 관찰
                   종목마다 '할 일' 한 줄과 적정가·거품 판단을 함께 보여 준다
  🔍 전체 종목   : 모든 종목의 판단과 그 이유 (✖ 매수 아님 포함)
  💼 보유 종목   : RS 가 70 아래로 내려가면 매도 검토 (검증한 매도 기준)
  📈 추적        : 🟢 매수·⏸ 매수 보류로 뽑힌 종목의 이후 성과
  📊 검증 근거   : 이 규칙을 정한 근거 (leader_bt.py 결과 요약)
엔진은 leader.py.
"""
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

import autoscan
import datacache
import earnmom as em
import es_hold
import health
import holdings
import leader as ld
import quality
import stocksearch
import uitable

APP_TITLE = "주도주 스크리너 (강한 주가 × 실적 성장 · 국장 · 미장)"
APP_KEY = "leaders"
IS_WIN = sys.platform.startswith("win")
FONT = ("Malgun Gothic", 10) if IS_WIN else ("TkDefaultFont", 10)

CAND_COLS = [
    ("tier", "판단", 130), ("market", "시장", 65), ("code", "코드", 80), ("name", "종목명", 170), ("price", "현재가", 90),
    ("todo", "할 일", 400), ("fair_show", "적정가", 95), ("fv_gap", "적정가 대비 (+ 비쌈)", 125),
    ("val_txt", "거품 판단 (🔴 = 최근 연도 이익 기준 PER)", 350),
    ("rs", "RS", 45), ("q_txt", "분기 EPS(전년비)", 120), ("rev_txt", "매출(분기 전년비)", 130), ("a_txt", "직전 연도 EPS", 110),
    ("g_basis", "실적 기준", 85),
    ("risk_txt", "⚠ 위험 점검", 340), ("earn_txt", "다음 실적 발표", 135), ("notes", "참고", 230),
    ("est_txt", "애널 전망치 30일 (참고 — 미검증)", 250), ("why", "판단 사유", 440), ("pe_txt", "PER (내년 전망 · 최근 연도)", 190),
    ("chart_txt", "차트 (참고)", 210), ("value_txt", "거래대금(50일 평균)", 130), ("industry_txt", "업종", 190),
]
ALL_COLS = [
    ("market", "시장", 65), ("code", "코드", 80), ("name", "종목명", 170), ("price", "현재가", 90), ("tier", "판단", 130),
    ("todo", "할 일", 400), ("rs", "RS", 45), ("rs_mark", "RS 기준", 85), ("g_mark", "실적 성장", 85),
    ("q_txt", "분기 EPS(전년비)", 120), ("rev_txt", "매출(분기 전년비)", 130), ("a_txt", "직전 연도 EPS", 110), ("fair_show", "적정가", 95),
    ("fv_gap", "적정가 대비 (+ 비쌈)", 125), ("val_txt", "거품 판단 (🔴 = 최근 연도 이익 기준 PER)", 350), ("why", "판단 사유", 460),
    ("risk_txt", "⚠ 위험 점검", 340), ("est_txt", "애널 전망치 30일 (참고)", 240), ("earn_txt", "다음 실적 발표", 135),
    ("pe_txt", "PER (내년 전망 · 최근 연도)", 190), ("chart_txt", "차트 (참고)", 210), ("industry_txt", "업종", 190),
    ("error", "조회 오류", 220),
]
HOLD_COLS = [
    ("status", "상태", 105), ("market", "시장", 65), ("code", "코드", 80), ("name", "종목명", 170),
    ("buy_price", "매수가", 90), ("price", "현재가", 90), ("pnl", "수익률", 75), ("days", "보유일", 60), ("rs", "RS", 50),
    ("alerts", "점검 내용 (🔴 매도 검토 · 🟡 주의)", 600), ("tier", "지금 판단", 105), ("g_both", "실적 (분기 · 연간)", 200),
    ("earn_date", "다음 실적 발표", 110), ("buy_date", "매수일", 95), ("qty", "수량", 70), ("memo", "메모", 220),
]
HOLD_LEFT = {"status", "name", "alerts", "tier", "g_both", "memo"}
HOLD_INTRO = (
    f"산 종목을 넣어 두면 스캔할 때마다(⏰ 자동 스캔 포함) 점검합니다.   🔴 매도 검토 = RS 가 {ld.EXIT_RS} 아래로 내려감 (검증한 매도 기준) · 직접 정한 손절가 이탈   "
    f"🟡 주의 = 실적 성장 조건 이탈 · 매수가 대비 -{ld.LOSS_WARN:.0%} · 전망치 하향 · 국장 매출 감소/영업적자 · 위험 점검 사유\n"
    "수익이 많이 났다고 팔라고 하지 않습니다 — 검증에서 +20% 익절은 오르는 종목을 일찍 팔아 수익을 깎았습니다. "
    "손절가는 선택이고(검증에서 좁은 손절은 수익을 깎았습니다), 스캔 범위 밖의 보유 종목도 함께 조회합니다.")
_H = ld.TRACK_HORIZONS
TRK_SUM_COLS = ([("구분", "구분", 150), ("묶음", "묶음", 250), ("진입", "진입 건수", 70), ("집계", "수익률 잡힌 건수", 110),
                 ("평균 수익률", "지금까지 수익률", 105),
                 ("평균 초과", "지수 대비", 80), ("지수 이긴 비율", "지수 이긴 비율", 100)]
                + [c for h in _H for c in ((f"{h}일 건수", f"{h}일 지난 건수", 95), (f"{h}일 수익률", f"{h}일 수익률", 85),
                                           (f"{h}일 초과", f"{h}일 지수 대비", 95), (f"{h}일 플러스", f"{h}일 플러스 비율", 105))]
                + [("평균 최대 낙폭", "평균 최대 낙폭", 100), ("최악 낙폭", "가장 큰 낙폭", 90)])
TRK_DET_COLS = ([("선정일", "처음 뽑힌 날", 95), ("목록", "목록", 130), ("market", "시장", 65), ("ticker", "티커", 90),
                 ("name", "종목명", 160), ("보류 사유", "보류 사유", 200), ("거품 판단", "거품 판단", 95),
                 ("선정가", "선정가", 85), ("현재가", "현재가", 85), ("경과", "지난 거래일", 80), ("수익률", "수익률", 75),
                 ("같은기간 지수", "같은 기간 지수", 100), ("초과수익", "지수 대비", 80)]
                + [c for h in _H for c in ((f"{h}일", f"{h}일 수익률", 80), (f"{h}일 초과", f"{h}일 지수 대비", 95))]
                + [("최대 낙폭", "최대 낙폭", 80), ("지금 판단", "지금도 같은 판단?", 150), ("주의", "사기 전 확인", 260)])
LEFT = {"tier", "name", "risk_txt", "notes", "est_txt", "why", "chart_txt", "industry_txt", "error", "목록", "q_txt", "a_txt",
        "todo", "val_txt", "pe_txt", "rev_txt", "구분", "묶음", "보류 사유", "주의", "지금 판단"}
PRICE = {"price", "선정가", "현재가", "fair_show"}
PCT = ({"수익률", "같은기간 지수", "초과수익", "평균 수익률", "평균 초과", "평균 최대 낙폭", "최악 낙폭", "최대 낙폭"}
       | {f"{h}일{x}" for h in _H for x in ("", " 수익률", " 초과")})
RATE = {"지수 이긴 비율"} | {f"{h}일 플러스" for h in _H}
COUNT = {"rs", "진입", "집계", "경과"} | {f"{h}일 건수" for h in _H}
TAGS = {ld.CORE: "core", ld.RISK: "risk", ld.WATCH: "watch"}


def _nan(v):
    return v is None or (isinstance(v, float) and pd.isna(v))


def fmt(key, row):
    v = row.get(key)
    if _nan(v) or v == "":
        return "-"
    if key == "tier":
        return ld.tier_label(row)                       # 🟢 매수 · 우선 (국장 매출 +15%↑)
    if key in PRICE:
        return f"{v:,.0f}" if row.get("market") != "US" and v >= 1000 else f"{v:,.2f}"
    if key in PCT:
        return f"{v * 100:+.1f}%"
    if key in RATE:
        return f"{v * 100:.0f}%"
    if key in COUNT:
        return f"{v:.0f}"
    if key == "fv_gap":
        return f"{v * 100:+.0f}%"
    return str(v)


def enrich(df: pd.DataFrame):
    """표에 보여 줄 문구 칸을 붙인다."""
    if df is None or df.empty:
        return df
    df = df.copy()
    recs = df.to_dict("records")

    def chart(r):
        a, b = r.get("above_50"), r.get("above_200")
        t = "추세 -" if _nan(a) or _nan(b) else ("추세 ✔" if a and b else "추세 ✘")
        fh, r10 = r.get("from_high"), r.get("ret_10d")
        return (t + ("" if _nan(fh) else f" · 고점 대비 {fh * 100:+.0f}%") + ("" if _nan(r10) else f" · 10일 {r10 * 100:+.0f}%"))

    def ind(r):
        return " / ".join(x for x in (r.get("sector"), r.get("industry")) if isinstance(x, str) and x) or "-"

    def pe(r):
        a, b = r.get("pe_fy2"), r.get("pe_trailing")
        return f"{'-' if _nan(a) else f'{a:.1f}'} · {'-' if _nan(b) else f'{b:.1f}'}"
    disp = [quality.display(r) for r in recs]
    df["chart_txt"] = [chart(r) for r in recs]
    df["industry_txt"] = [ind(r) for r in recs]
    df["pe_txt"] = [pe(r) for r in recs]
    df["earn_txt"] = [d["earn_txt"] for d in disp]
    df["value_txt"] = [d["value_txt"] for d in disp]
    df["rs_mark"] = [{"in": "✔", "near": "조금 부족", "hot": "과열(95↑)", "out": "✘", "na": "-"}.get(r.get("rs_state"), "-") for r in recs]
    df["g_mark"] = ["자료 없음" if _nan(r.get("g_ok")) else ("✔" if r.get("g_ok") else "✘") for r in recs]
    if "code" not in df:
        df["code"] = df["ticker"]
    return df


class App(tk.Tk):
    def __init__(self):
        super().__init__()
        self.title(APP_TITLE)
        self.geometry("1560x920")
        self.option_add("*Font", FONT)
        style = ttk.Style(self)
        try:
            style.theme_use("vista" if IS_WIN else "clam")
        except tk.TclError:
            pass
        style.configure("Treeview", rowheight=24)
        self.q: queue.Queue = queue.Queue()
        self.cfg = ld.load_settings()
        self.out: dict | None = None
        self.prices: dict = {}
        self.bench: dict = {}
        self.busy = False
        self.rowdata: dict = {}
        self.trk: tuple = (pd.DataFrame(), pd.DataFrame())
        self._find_state = ("", 0)
        self._build()
        self.protocol("WM_DELETE_WINDOW", self._on_close)
        self.after(100, self._poll)
        self.after(600, lambda: autoscan.startup_notice(APP_KEY, self.log, self))

    # ------------------------------------------------------------------ UI
    def _build(self):
        c = self.cfg
        top = ttk.Frame(self, padding=(8, 8, 8, 2))
        top.pack(fill="x")
        self.var_kr = tk.BooleanVar(value=c["kr"])
        self.var_us = tk.BooleanVar(value=c["us"])
        ttk.Checkbutton(top, text="국장 시총 상위", variable=self.var_kr).pack(side="left")
        self.var_kr_n = tk.StringVar(value=c["kr_n"])
        ttk.Combobox(top, textvariable=self.var_kr_n, values=["100", "200", "300", "500", "800"], width=5,
                     state="readonly").pack(side="left")
        ttk.Label(top, text="종목   ").pack(side="left")
        ttk.Checkbutton(top, text="미장 S&P500", variable=self.var_us).pack(side="left")
        self.var_ndx = tk.BooleanVar(value=c["ndx"])
        self.var_mid = tk.BooleanVar(value=c["mid"])
        self.var_small = tk.BooleanVar(value=c["small"])
        ttk.Checkbutton(top, text="+나스닥100", variable=self.var_ndx).pack(side="left")
        ttk.Checkbutton(top, text="+중형주 S&P400", variable=self.var_mid).pack(side="left")
        ttk.Checkbutton(top, text="+소형주 S&P600", variable=self.var_small).pack(side="left")
        self.btn = ttk.Button(top, text="▶ 스캔 시작", command=self.start)
        self.btn.pack(side="left", padx=10)
        ttk.Button(top, text="CSV 저장", command=self.save_csv).pack(side="left")
        ttk.Button(top, text="도움말", command=self.help).pack(side="left", padx=4)
        self.var_cache = datacache.tk_controls(top, bool(c.get("use_cache", True)), self.log)
        autoscan.tk_button(top, APP_KEY, self.log, before_save=self.save_settings)

        prog = ttk.Frame(self, padding=(8, 2))
        prog.pack(fill="x")
        ttk.Label(prog, text="🔎 종목 찾기").pack(side="left")
        self.var_find = tk.StringVar()
        self.ent_find = ttk.Entry(prog, textvariable=self.var_find, width=18)
        self.ent_find.pack(side="left", padx=(6, 2))
        self.ent_find.bind("<Return>", lambda e: self.find())
        ttk.Button(prog, text="찾기", width=5, command=self.find).pack(side="left", padx=(0, 12))
        self.bind("<Control-f>", lambda e: (self.ent_find.focus_set(), self.ent_find.select_range(0, "end")))
        self.pbar = ttk.Progressbar(prog, mode="determinate")
        self.pbar.pack(side="left", fill="x", expand=True)
        self.plabel = ttk.Label(prog, text="대기 중", width=52)
        self.plabel.pack(side="left", padx=6)

        logf = ttk.Frame(self, padding=(8, 0, 8, 8))
        logf.pack(fill="x", side="bottom")
        self.log_txt = tk.Text(logf, height=6, state="disabled", bg="#f6f6f6")
        self.log_txt.pack(fill="x")

        self.nb = ttk.Notebook(self)
        self.nb.pack(fill="both", expand=True, padx=8, pady=4)
        self.t_cand = self._tree(self.nb, CAND_COLS)
        ttk.Label(self.t_cand.master, foreground="#444", padding=(4, 3), justify="left", wraplength=1440, text=(
            f"🟢 매수 = RS 기준(미장 {ld.US_RS_MIN}↑ / 국장 {ld.KR_RS_MIN}~{ld.KR_RS_MAX - 1}) + 실적 성장(분기 EPS 전년비 +{ld.GROWTH_MIN:.0%}↑·흑자 전환)을 지금 충족 — 여러 종목에 같은 금액씩 나눠 사는 방식을 검증했습니다.   "
            f"🟢 매수 · 우선 = 국장 🟢 가운데 매출도 +{ld.REV_PRIO:.0%}↑(분기 전년비) 늘어난 종목 — 검증에서 3개월 뒤 플러스 비율이 더 높았습니다(금융업 제외).\n"
            "⏸ 매수 보류 = 조건은 맞지만 실적 발표 7일 이내·희석·영업현금흐름 적자·거래대금 부족·내년 이익 감소 전망(❔ 이익 정점 의심), 국장은 🔴 거품 주의·매출 감소·영업적자도.   👀 관찰 = 아직 매수 아님('할 일' 칸에 무엇이 바뀌면 매수 대상인지).\n"
            "적정가 = 내년 EPS 전망 × 같은 업종 다른 종목들의 PER 중앙값 (참고 — 판단에는 안 씀). 내년 이익이 줄 것으로 전망되면 평년 이익 기준으로 낮춰 계산합니다.   "
            f"🔴 거품 주의 = 최근 연도 이익 기준 PER 이 같은 시장 중앙값의 {ld.PE_HOT}배↑ — 검증에서 국장은 뚜렷이 부진해 매수 보류, 미장은 뚜렷한 차이가 없어 표시만 합니다.   "
            f"파는 기준은 💼 보유 종목 탭(RS {ld.EXIT_RS} 미만). 승률이 높은 방식이 아닙니다 — 근거와 한계는 📊 검증 근거 탭.\n"
            "'할 일' 끝의 ⚠ 사기 전 확인 = 판단은 🟢 그대로이고, 전환사채·신주인수권부사채 발행 결정·주식 수 증가·애널리스트 전망 없음을 같이 적은 것.   "
            "분기 EPS 의 '·계산' = Yahoo 가 EPS 항목을 비워 보내 순이익 ÷ 주식 수로 계산한 값.")).grid(
            row=2, column=0, columnspan=2, sticky="w")
        self.nb.add(self.t_cand.master, text="  🟢 매수 판단  ")
        self.t_all = self._tree(self.nb, ALL_COLS)
        self.nb.add(self.t_all.master, text="  🔍 전체 종목 (판단 이유)  ")
        self.hold = es_hold.HoldingsPanel(
            self.nb, self, load=lambda: holdings.load(ld.holdings_path()),
            save=lambda items: holdings.save(items, ld.holdings_path()), evaluate=ld.evaluate_holdings,
            cols=HOLD_COLS, intro=HOLD_INTRO, left=HOLD_LEFT, stop_hint="손절가 (선택 — 비워 두면 RS 기준으로만 점검)", copy_app=COPY_APP,
            detail_label="🔎 전체 표에서 판단 사유 보기")
        self.nb.add(self.hold, text="  💼 보유 종목 (매도 점검)  ")
        self.nb.add(self._trk_tab(), text="  📈 추적 (매수 판단의 이후 성과)  ")
        ev = tk.Text(self.nb, wrap="none", padx=12, pady=10, bg="#fbfbfb")
        ev.insert("1.0", ld.EVIDENCE)
        ev.configure(state="disabled", font=(("Consolas", 10) if IS_WIN else ("TkFixedFont", 10)))
        self.nb.add(ev, text="  📊 검증 근거  ")

        self.menu = tk.Menu(self, tearoff=0)
        self.menu.add_command(label="📈 차트 보기", command=lambda: self._chart(self._mt))
        self.menu.add_command(label="💼 보유 종목에 추가", command=lambda: self._to_hold(self._mt))
        self.menu.add_separator()
        self.menu.add_command(label="🔎 야후 실적·전망 페이지", command=lambda: self._web(self._mt, "yahoo"))
        self.menu.add_command(label="🌐 네이버금융 / Finviz", command=lambda: self._web(self._mt, "home"))
        self.menu.add_separator()
        self.menu.add_command(label="📋 선택한 종목 복사 (Ctrl+C)", command=lambda: self._mt.copy_selection())
        self._mt = None
        self.log("RS(주가 강도)와 실적 성장이 함께 있는 종목에 🟢 매수 / ⏸ 매수 보류 / 👀 관찰 / ✖ 매수 아님 을 매깁니다. 종목 더블클릭 = 차트, 오른쪽 클릭 = 메뉴(보유 종목에 추가), Ctrl+F = 종목 찾기.")
        self.log("여러 종목을 고른 뒤(Ctrl+클릭·Shift+클릭, 전체는 Ctrl+A) Ctrl+C → Claude·ChatGPT 나 엑셀에 붙여 넣을 수 있게 복사됩니다.")
        self.log("※ 투자 참고용이며 투자 권유가 아닙니다. 과거 4년 검증 결과이고 앞으로도 통한다는 보장은 없습니다 — 📊 검증 근거 탭의 한계를 꼭 읽어 보세요.")

    def _trk_tab(self):
        f = ttk.Frame(self.nb)
        bar = ttk.Frame(f, padding=(6, 6, 6, 2))
        bar.pack(fill="x")
        ttk.Button(bar, text="🔄 추적 새로고침", command=self.refresh_tracking).pack(side="left")
        ttk.Label(bar, foreground="#555", justify="left", text=(
            "   스캔할 때마다 🟢 매수·⏸ 매수 보류 종목을 기록합니다. 같은 종목은 처음 뽑힌 날 한 번만 세고, 그날 가격 대비 "
            f"{'·'.join(str(h) for h in ld.TRACK_HORIZONS)}거래일 뒤 수익률과 최대 낙폭을 같은 기간 지수와 비교합니다.\n"
            "   위 표 = 묶음별 비교(매수 vs 보류 · 국장 우선 vs 우선 아님 · 보류 사유별 · 거품 경고별), 아래 표 = 종목별. "
            "기간이 아직 안 지난 칸은 비어 있습니다 (매도 규칙은 반영하지 않은 단순 보유 기준).")).pack(side="left")
        pw = ttk.PanedWindow(f, orient="vertical")
        pw.pack(fill="both", expand=True)
        self.t_trs = self._tree(pw, TRK_SUM_COLS, height=12)
        self.t_trd = self._tree(pw, TRK_DET_COLS)
        pw.add(self.t_trs.master, weight=1)
        pw.add(self.t_trd.master, weight=2)
        return f

    def _tree(self, parent, cols, height=None):
        frame = ttk.Frame(parent)
        tree = ttk.Treeview(frame, columns=[c[0] for c in cols], show="headings", **({"height": height} if height else {}))
        for key, title, w in cols:
            tree.heading(key, text=title, command=lambda k=key, t=tree: self._sort(t, k, False))
            tree.column(key, width=w, minwidth=40, anchor="w" if key in LEFT else "center", stretch=False)
        ys = ttk.Scrollbar(frame, orient="vertical", command=tree.yview)
        xs = ttk.Scrollbar(frame, orient="horizontal", command=tree.xview)
        tree.configure(yscrollcommand=ys.set, xscrollcommand=xs.set)
        tree.grid(row=0, column=0, sticky="nsew")
        ys.grid(row=0, column=1, sticky="ns")
        xs.grid(row=1, column=0, sticky="ew")
        frame.rowconfigure(0, weight=1)
        frame.columnconfigure(0, weight=1)
        tree.tag_configure("prio", background="#8fe08a", font=(FONT[0], 10, "bold"))
        tree.tag_configure("core", background="#c8f7c5", font=(FONT[0], 10, "bold"))
        tree.tag_configure("risk", background="#ffe08a", font=(FONT[0], 10, "bold"))
        tree.tag_configure("watch", background="#eef3ff")
        tree.tag_configure("fail", background="#fdebd0")
        tree.tag_configure("kr", background="#fff8f0")
        tree.tag_configure("us", background="#f0f6ff")
        tree.tag_configure("pos", foreground="#c0392b")
        tree.tag_configure("neg", foreground="#2471a3")
        tree.bind("<Double-1>", lambda e, t=tree: self._chart(t))
        tree.bind("<Button-3>", lambda e, t=tree: self._popup(e, t))
        tree.cols = cols
        self.rowdata[tree] = {}
        uitable.enable_copy(tree, COPY_APP, COPY_ABOUT, self.log)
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

    def _fill(self, tree, df, tagfn=None):
        tree.delete(*tree.get_children())
        self.rowdata[tree] = {}
        if df is None or df.empty:
            return
        keys = [k for k, _, _ in tree.cols]
        allvals = []
        for i, row in enumerate(df.to_dict("records")):
            vals = [fmt(k, row) for k in keys]
            tag = tagfn(row) if tagfn else ("prio" if row.get("tier") == ld.CORE and row.get("prio") is True else
                                            TAGS.get(row.get("tier")) or ("fail" if row.get("fetch_failed") is True else
                                                                          "us" if row.get("market") == "US" else "kr"))
            iid = f"r{i}"
            tree.insert("", "end", iid=iid, values=vals, tags=(tag,))
            self.rowdata[tree][iid] = row
            allvals.append(vals)
        if not hasattr(self, "_font"):
            self._font = tkfont.Font(family=FONT[0], size=10, weight="bold")
        uitable.autosize(tree, tree.cols, allvals, self._font, floor=lambda key, w: w if key in LEFT else 40,
                         cap=lambda key: 900 if key == "todo" else 620)      # '할 일'은 끝의 ⚠ 사기 전 확인까지 보이게

    # ------------------------------------------------------------------ 메뉴·차트·찾기
    def _popup(self, e, tree):
        iid = tree.identify_row(e.y)
        if not iid or iid not in self.rowdata.get(tree, {}) or tree in (self.t_trs, self.t_trd):
            return
        uitable.menu_row(tree, iid)
        self._mt = tree
        self.menu.tk_popup(e.x_root, e.y_root)

    def _sel(self, tree):
        return self.rowdata.get(tree, {}).get(uitable.pick(tree))

    def _web(self, tree, kind):
        r = self._sel(tree)
        if not r:
            return
        t = str(r.get("ticker"))
        if kind == "yahoo":
            webbrowser.open(f"https://finance.yahoo.com/quote/{t}/analysis")
        elif r.get("market") == "US":
            webbrowser.open(f"https://finviz.com/quote.ashx?t={t}")
        else:
            webbrowser.open(f"https://finance.naver.com/item/main.naver?code={t[:6]}")

    def _to_hold(self, tree):
        r = self._sel(tree)
        if r:
            self.nb.select(self.hold)
            self.hold.add({k: r.get(k) for k in ("ticker", "code", "name", "market")})

    def _chart(self, tree):
        r = self._sel(tree)
        if r and r.get("ticker"):
            self.chart_ticker(r["ticker"])

    def chart_ticker(self, ticker):
        df = self.prices.get(ticker)
        if df is None:
            self.log(f"{ticker}: 가격 데이터가 없습니다 (스캔 후 이용).")
            return
        r = self._row(ticker) or {"ticker": ticker, "name": ticker}
        try:
            import chart
            mk = r.get("market")
            tier = str(r.get("tier") or "-").split(" ", 1)[-1]            # 차트 글꼴에 없는 기호(🟢 등)는 뺀다
            info = {"title": f"{r.get('name', ticker)} ({ticker}) — {tier} · RS {fmt('rs', r)} · {r.get('g_short', '-')}",
                    "legend_note": "   이 프로그램은 돌파·손절선 없이 RS(주가 강도)와 실적 성장으로 판단합니다 · 아래 칸 = 지수 대비 강도(RS선)"}
            chart.open_window(self, df, info, self.bench.get("US" if mk == "US" else mk))
        except Exception:  # noqa: BLE001
            messagebox.showerror("차트 오류", traceback.format_exc())

    def _row(self, ticker):
        res = self.out["res"] if self.out else None
        if res is None or res.empty:
            return None
        m = res[res["ticker"] == ticker]
        return enrich(m).to_dict("records")[0] if len(m) else None

    def search_index(self):
        """보유 종목 추가 창에서 쓰는 종목 목록 (스캔 결과에 있는 종목)."""
        res = self.out["res"] if self.out else None
        if res is None or res.empty:
            return []
        cols = [c for c in ("ticker", "code", "name", "market", "yname") if c in res.columns]
        return res[cols].to_dict("records")

    def open_search(self, query):
        self.var_find.set(query)
        self.find()

    def find(self):
        """종목명·코드·티커·초성으로 찾아 '전체 종목' 표에서 그 줄을 고른다. 같은 검색어로 다시 누르면 다음 종목."""
        q = self.var_find.get().strip()
        if not q:
            return
        rows = [(iid, r) for iid, r in self.rowdata.get(self.t_all, {}).items()]
        if not rows:
            self.log("먼저 '▶ 스캔 시작'을 하세요.")
            return
        hits = stocksearch.find(q, [r for _, r in rows], limit=40)
        if not hits:
            self.log(f"'{q}': 스캔 결과에 없는 종목입니다 (스캔 범위 밖이거나 이름이 다름 — 미장은 티커·영문명).")
            self.plabel.configure(text=f"'{q}' 없음")
            return
        last, n = self._find_state
        n = (n + 1) % len(hits) if last == q else 0
        self._find_state = (q, n)
        r = hits[n]
        iid = next(i for i, x in rows if x.get("ticker") == r["ticker"])
        self.nb.select(self.t_all.master)
        self.t_all.selection_set(iid)
        self.t_all.focus(iid)
        self.t_all.see(iid)
        self.plabel.configure(text=f"'{q}' {n + 1}/{len(hits)}: {r.get('name')}")
        self.log(f"🔎 [{r.get('market')}] {r.get('name')} ({r.get('code')}) — {ld.tier_label(r)} · {r.get('todo')} | 사유: {r.get('why')}"
                 f" | 적정가 {fmt('fair_show', r)} · {r.get('val_txt') or '-'}" + (f" | 참고: {r.get('notes')}" if r.get("notes") else ""))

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
                    self._show(p)
                elif kind == "call":
                    p()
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

    # ------------------------------------------------------------------ 설정·스캔
    def save_settings(self):
        c = dict(self.cfg)
        c.update(kr=self.var_kr.get(), us=self.var_us.get(), kr_n=self.var_kr_n.get(), ndx=self.var_ndx.get(),
                 mid=self.var_mid.get(), small=self.var_small.get(), use_cache=self.var_cache.get())
        self.cfg = c
        ld.save_settings(c)
        return c

    def _on_close(self):
        try:
            self.save_settings()
        finally:
            self.destroy()

    def start(self):
        if not (self.var_kr.get() or self.var_us.get()):
            messagebox.showwarning("알림", "국장 또는 미장을 하나 이상 선택하세요.")
            return
        if self.busy:
            return
        self.busy = True
        self.btn.configure(state="disabled")
        cfg = self.save_settings()
        threading.Thread(target=self._worker, args=(dict(cfg),), daemon=True).start()

    def _worker(self, cfg):
        log = lambda m: self.q.put(("log", m))  # noqa: E731
        prog = lambda label, a, b: self.q.put(("prog", (label, a, b)))  # noqa: E731
        try:
            out = ld.scan_all(cfg, log=log, progress=prog)
            datacache.finish_log(log)
            self.q.put(("done", out))
        except Exception:  # noqa: BLE001
            self.q.put(("error", traceback.format_exc()))

    def _refresh_tables(self):
        out = self.out
        self.prices, self.bench = out["prices"], out.get("bench") or {}
        df = enrich(out["res"])
        cand = df[df["tier"].isin([ld.CORE, ld.RISK, ld.WATCH])] if df is not None and not df.empty else df
        self._fill(self.t_cand, cand)
        self._fill(self.t_all, df)
        self._find_state = ("", 0)
        return self.hold.show(out)

    def _show(self, out):
        self.out = out
        hdf = self._refresh_tables()
        res = out["res"]
        hw = out.get("warnings") or []

        def part(tier):
            s = res[res["tier"] == tier] if not res.empty else res
            return s, int((s["market"] != "US").sum()) if len(s) else 0, int((s["market"] == "US").sum()) if len(s) else 0
        core, ck, cu = part(ld.CORE)
        risk, rk, ru = part(ld.RISK)
        watch, _, _ = part(ld.WATCH)
        npr = int(core["prio"].eq(True).sum()) if len(core) and "prio" in core else 0
        self.log(f"결과 — {ld.CORE} {len(core)} (국장 {ck} · 미장 {cu} · 국장 우선 {npr}) | {ld.RISK} {len(risk)} | {ld.WATCH} {len(watch)}")
        self._idle(f"완료: 🟢 매수 {len(core)} · ⏸ 보류 {len(risk)} · 👀 관찰 {len(watch)}" + (f" · ⚠ 데이터 경고 {len(hw)}" if hw else ""))
        self.nb.select(0)
        msg = (health.text(hw) + "\n\n") if hw else ""
        if hdf is not None and not hdf.empty:
            msg += holdings.summary(hdf) + "\n"
            alert = hdf[hdf["status"].isin([holdings.SELL, holdings.WATCH])].head(8).to_dict("records")
            msg += "".join(f"  {r['status']} {r['name']}: {str(r['alerts'])[:150]}\n" for r in alert) + "\n"
        ml = ld.market_line(out.get("markets"))
        if ml:
            msg += f"시장 국면(참고) — {ml}\n\n"
        msg += f"{ld.CORE} {len(core)}종목 (국장 {ck} · 미장 {cu})   {ld.RISK} {len(risk)}종목 (국장 {rk} · 미장 {ru})   {ld.WATCH} {len(watch)}종목"

        def val(r):
            v = str(r.get("val_txt") or "").split(" · ")[0]
            return f" · {v}" if v and not v.startswith("계산 불가") else ""
        def rev(r):                                              # 국장만: 매출 증가율 (우선 여부의 근거)
            v = str(r.get("rev_txt") or "-")
            return "" if r.get("market") == "US" or v == "-" else f" · 매출 {v}"
        for label, sub in (("국장", core[core["market"] != "US"] if len(core) else core),
                           ("미장", core[core["market"] == "US"] if len(core) else core)):
            if len(sub):
                head = f"\n\n🟢 매수 — {label}" + (f"  (★ = 우선: 매출 +{ld.REV_PRIO:.0%}↑ 동반, {npr}종목)" if label == "국장" else "") + "\n"
                msg += head + "\n".join(
                    f"  {'★ ' if r.get('prio') is True else ''}{r['name']} ({r.get('code', r['ticker'])})  RS {r['rs']:.0f} · "
                    f"{r.get('g_short', '-')}{rev(r)}{val(r)}"
                    for r in sub.head(12).to_dict("records")) + (f"\n  … 외 {len(sub) - 12}종목" if len(sub) > 12 else "")
        if len(risk):
            msg += "\n\n⏸ 매수 보류\n" + "\n".join(
                f"  {r['name']}: {str(r.get('todo') or '')[:70]}" for r in risk.head(8).to_dict("records"))
        nf = int(res["fetch_failed"].sum()) if not res.empty and "fetch_failed" in res else 0
        if nf:
            msg += f"\n\n⚠ 실적·전망치를 받지 못한 종목 {nf}개는 판단에서 빠졌습니다. 몇 분 뒤 다시 스캔하면 이어서 받습니다."
        msg += ("\n\n※ 🟢 매수 = 과거에 통했던 조건을 지금 충족한다는 뜻이고, 오른다는 보장이 아닙니다(3개월 뒤 플러스 비율 57%)."
                "\n   검증한 방식은 🟢 종목 여러 개에 같은 금액씩 나눠 사는 것입니다. ★ 우선도 '더 자주 올랐다'는 뜻이지 보장이 아닙니다."
                f"\n   파는 기준은 RS {ld.EXIT_RS} 미만(💼 보유 종목 탭). 적정가·거품 판단은 표의 '적정가'·'거품 판단' 칸.")
        messagebox.showinfo("스캔 결과", msg)

    # ------------------------------------------------------------------ 스캔에 없는 종목 조회 (보유 종목용)
    def lookup(self, stock, done=None):
        if self.out is None:
            messagebox.showinfo("알림", "먼저 '▶ 스캔 시작'을 한 번 하세요.\n\nRS 는 다른 종목과 비교해 정하므로 비교할 스캔 결과가 있어야 합니다.")
            return False
        if self.busy:
            messagebox.showinfo("알림", "스캔(또는 다른 종목 조회)이 진행 중입니다. 끝난 뒤 다시 눌러 주세요.")
            return False
        self.busy = True
        self.btn.configure(state="disabled")
        out = self.out
        label = stock.get("name") or stock["ticker"]
        self.plabel.configure(text=f"{label} 조회 중…")
        self.log(f"🔎 {label} ({stock['ticker']}) — 이 종목만 조회합니다.")

        def work():
            log = lambda m: self.q.put(("log", m))  # noqa: E731
            try:
                patch, msg = ld.lookup(stock, out, log=log)
            except Exception:  # noqa: BLE001
                patch, msg = None, "조회 중 오류가 났습니다.\n" + traceback.format_exc()
            self.q.put(("call", lambda: self._lookup_done(out, patch, msg, done)))
        threading.Thread(target=work, daemon=True).start()
        return True

    def _lookup_done(self, out, patch, msg, done):
        if patch and out is self.out:
            self.out.update(patch)
            self._refresh_tables()
        self._idle(msg.split(" — ")[0] if patch else "조회 실패")
        self.log(msg)
        if done:
            done(patch is not None, msg)

    # ------------------------------------------------------------------ 추적
    def refresh_tracking(self):
        picks = ld.load_picks()
        if picks.empty:
            messagebox.showinfo("알림", "아직 기록된 매수 판단이 없습니다. 스캔하면 자동으로 기록됩니다.")
            return
        if self.busy:
            return
        self.busy = True
        self.btn.configure(state="disabled")
        self.plabel.configure(text="추적 계산 중…")

        def work():
            log = lambda m: self.q.put(("log", m))  # noqa: E731
            try:
                import earnscan
                import screener
                prices = dict(self.prices)
                need = [t for t in picks["ticker"].unique() if t not in prices]
                if need:
                    prices.update(screener.download_prices(need, period=em.PRICE_PERIOD, log=log))
                bench = self.bench or earnscan.load_bench(log)
                summ, det = ld.track(picks, prices, bench)
                self.q.put(("call", lambda: self._show_tracking(summ, det)))
            except Exception:  # noqa: BLE001
                self.q.put(("error", traceback.format_exc()))
        threading.Thread(target=work, daemon=True).start()

    def _show_tracking(self, summ, det):
        self.trk = (summ, det)

        def sign(r):
            v = r.get("평균 초과") if "평균 초과" in r else r.get("초과수익")
            return "na" if _nan(v) else ("pos" if v > 0 else "neg")
        self._fill(self.t_trs, summ, tagfn=sign)
        self._fill(self.t_trd, det, tagfn=sign)
        self._idle(f"추적: 진입 {len(det)}건 (같은 종목은 처음 뽑힌 날 한 번만 셉니다)")

    # ------------------------------------------------------------------ 저장·도움말
    def save_csv(self):
        if self.out is None:
            messagebox.showinfo("알림", "먼저 스캔하세요.")
            return
        d = filedialog.askdirectory(title="CSV 저장 폴더 선택")
        if not d:
            return
        stamp = dt.datetime.now().strftime("%Y%m%d_%H%M")
        df = enrich(self.out["res"])
        drop = [c for c in df.columns if df[c].map(lambda v: isinstance(v, (list, dict))).any()]
        df = df.drop(columns=drop)
        df[df["tier"].isin([ld.CORE, ld.RISK, ld.WATCH])].to_csv(os.path.join(d, f"주도주_매수판단_{stamp}.csv"), index=False,
                                                                    encoding="utf-8-sig")
        df.to_csv(os.path.join(d, f"주도주_전체_{stamp}.csv"), index=False, encoding="utf-8-sig")
        self.hold.save_csv(d, stamp)
        for name, t in (("추적요약", self.trk[0]), ("추적상세", self.trk[1])):
            if t is not None and not t.empty:
                t.to_csv(os.path.join(d, f"주도주_{name}_{stamp}.csv"), index=False, encoding="utf-8-sig")
        self.log(f"CSV 저장: {d}")

    def help(self):
        win = tk.Toplevel(self)
        win.title("도움말 — 주도주 스크리너")
        t = tk.Text(win, width=124, height=46, wrap="word")
        t.insert("1.0", HELP)
        t.configure(state="disabled")
        t.pack(fill="both", expand=True, padx=8, pady=8)


COPY_APP = "주도주 스크리너"
COPY_ABOUT = ("내용: 주가 강도(RS)와 실적 성장 조건으로 종목마다 매긴 매수 판단. 🟢 매수 = 미장 RS 90↑ / 국장 RS 80~94 이면서 분기 EPS 전년비 +25%↑(또는 흑자 전환) · ⏸ 매수 보류 = 조건은 맞지만 확인할 것이 있음 · RS = 같은 시장 종목 중 최근 12개월 수익률 순위(1~99) · 적정가 = 내년 EPS 전망 × 같은 업종 PER 중앙값(검증되지 않은 참고값). 이 표는 스크리너의 조건 충족 여부를 정리한 것이고 매수 추천이 아닙니다. 수치는 스캔한 시점 기준입니다.")

HELP = f"""[이 프로그램] 주가가 강하면서(RS) 실적이 실제로 크게 늘고 있는 종목에 '매수 / 매수 보류 / 관찰 / 매수 아님'을 매깁니다.
 CAN SLIM 스크리너·실적 스크리너와 따로 돌아가는 세 번째 프로그램이고, 과거 데이터로 확인한 규칙만 판단에 씁니다.

[판단 — 종목마다 '할 일' 칸에 무엇을 하면 되는지 한 줄로 적습니다]
 🟢 매수       아래 두 조건을 모두 충족하고, 매수 보류 사유가 없음
                ① RS 기준   미장: RS {ld.US_RS_MIN} 이상 / 국장: RS {ld.KR_RS_MIN} 이상 {ld.KR_RS_MAX} 미만
                             RS = 같은 시장 종목 중 최근 12개월(최근 3개월 2배 가중) 수익률 백분위 (1~99)
                ② 실적 성장 최근 분기 EPS 가 전년 같은 분기보다 +{ld.GROWTH_MIN:.0%} 이상 늘었거나 흑자 전환
                             분기 자료가 없으면 직전 회계연도 EPS. 국장은 직전 회계연도만 충족해도 인정합니다(국장은 연간 기준으로 검증).
                             '·계산' = Yahoo 가 EPS 항목을 비워 보내 순이익 ÷ 주식 수로 계산한 값 (아래 [자료])
 🟢 매수 · 우선  국장 🟢 매수 가운데 매출도 +{ld.REV_PRIO:.0%} 이상(최근 분기, 전년 같은 분기 대비) 늘어난 종목 — 표 맨 위, 진한 초록
                (금융업은 '매출'에 평가이익이 섞여 제외. 미장은 검증에서 차이가 없어 우선 표시를 하지 않습니다 — 아래 [매출])
 ⏸ 매수 보류   두 조건은 맞지만 지금 사기 전에 확인할 것이 있음
                · 실적 발표 7일 이내 → 발표 뒤에도 조건이 유지되면 매수
                · 희석(미장 주식 수 +10%↑ / 국장 유상증자 공시) · 순이익 흑자인데 영업현금흐름 적자 · 거래대금 부족
                · 내년 이익 감소 전망 — 애널리스트의 내년 EPS 전망이 올해보다 {ld.PEAK_DROP:.0%} 넘게 낮음 (❔ 이익 정점 의심, 아래)
                · 국장만: 🔴 거품 주의 (아래) · 매출 감소(최근 분기 전년비) · 영업적자(최근 분기) — 아래 [매출]
 👀 관찰       아직 매수 아님 — RS 가 기준에 5 이내로 모자람 · 국장 RS {ld.KR_RS_MAX}↑(과열: 최상위는 오히려 부진했음) ·
                실적 자료 없음 · 국장에서 직전 연도는 성장했지만 최근 분기는 감익. '할 일' 칸에 무엇이 바뀌면 매수 대상인지 적습니다.
 ✖ 매수 아님   RS 가 낮거나 실적 성장이 없음

[적정가 · 거품 판단]
 적정가        내년 EPS 전망 × 같은 업종(없으면 섹터·시장) 다른 종목들의 '내년 EPS 기준 PER' 중앙값.
                "업종 평균만큼만 평가받는다면 이 가격"이라는 뜻입니다. 성장이 빠른 종목은 대개 이보다 비싸게 거래됩니다.
 적정가 대비   현재가가 적정가보다 몇 % 높은지(+ 비쌈 / - 쌈).
 거품 판단     🟢 쌈(적정가보다 {1 - ld.VAL_CHEAP:.0%}↑ 낮음) · ⚪ 적정가 근처 · 🟠 비쌈(적정가의 {ld.VAL_RICH}배↑)
                🔴 거품 주의 = 최근 회계연도 이익 기준 PER 이 같은 시장 중앙값의 {ld.PE_HOT}배 이상 (적정가와 별개로, 이미 번 이익 기준)
                ❔ 이익 정점 의심 = 애널리스트의 내년 EPS 전망이 올해보다 {ld.PEAK_DROP:.0%} 넘게 낮음 (예: 올해 이익이 폭증한 정유주).
                   내년 전망대로 계산하면 싸 보이므로 '쌈'이라고 하지 않고, 적정가를 평년 이익 기준으로 다시 계산해 보여 줍니다.
                   평년 이익 = 최근 4년 실제 EPS 와 올해·내년 전망의 중앙값 (내년 전망보다 높게는 안 잡음). 과거 EPS 가 부족하면 적정가는 비웁니다.
                ❔ 적정가 보류 · ❔ 판단 보류 = 적정가를 믿기 어려워 비워 둠 (위험 신호가 아니고, 판단도 그대로) —
                   자기 PER 이 업종의 40% 미만이라 업종 PER 을 곱하기 어려움(지주사·일회성 이익·이익 정점) ·
                   경기순환 업종의 이익률이 최근 몇 년 중 최고인데 싸 보임 · 내년 전망을 낸 애널리스트가 너무 적거나 올해의 절반 미만
 판단에 쓰는 것은 🔴 거품 주의(국장)와 ❔ 이익 정점 의심(내년 이익 감소 전망)입니다.
  · 내년 이익 감소 전망 → ⏸ 매수 보류 (국장·미장). 과거 전망치가 없어 이 기준 자체는 검증하지 못했습니다.
    확인한 것: 🟢 조건에 맞았던 종목 4개 중 1개는 1년 안에 실제로 이익이 꺾였고, 그런 종목은 부진했습니다
    (미장 3개월 뒤 대상 평균 대비 +1.4% vs 계속 성장 +9.7% · 국장 6개월 뒤 +4.0% vs +27.7%). 전망이 틀리면 좋은 종목을 놓칩니다.
    경기순환 업종이라는 이유만으로는 보류하지 않습니다 — 검증에서 업종만으로 빼면 오히려 손해였습니다(반도체 등).
  · 국장: 검증에서 '매우 비쌈' 종목은 3년 모두 부진했습니다(3개월 뒤 대상 평균 대비 +0.9%, 그 밖은 +9~20% · -20%↓ 급락 26%) → ⏸ 매수 보류
  · 미장: 뚜렷한 차이가 없었습니다(매우 비싼 종목만 따로 사도 연 +40%, 뺀 나머지도 +40% · 3개월 뒤 대상 평균 대비는 +5.0%, 그 밖 +9%)
          → 🟢 매수는 그대로 두고 표시만. 3개월 안에 -20% 넘게 빠진 비율은 17%(그 밖 10~13%)로 높았으니 비중을 줄이는 근거로 쓰세요.
 적정가·쌈·비쌈은 과거 전망치가 없어 검증하지 못한 참고 표시입니다. 검증 가능한 범위에서는 싸다고 더 좋지도 않았습니다.

[매출 — 국장만 판단에 씁니다]
 매출 칸     최근 분기 매출이 전년 같은 분기보다 얼마나 늘었나 (분기 자료가 없으면 직전 회계연도 매출).
 국장        · 매출 감소 또는 최근 분기 영업적자 → ⏸ 매수 보류.
               검증: 매출이 줄었는데 EPS 만 늘어난 종목은 3개월 뒤 플러스가 35%뿐이었고, 35%가 -20% 넘게 빠졌습니다(31건).
               영업적자는 표본이 11건뿐이라 검증하지 못했고, '순이익은 흑자인데 본업은 적자'라는 이유로 넣었습니다.
             · 매출 +{ld.REV_PRIO:.0%}↑ → 🟢 매수 가운데 '우선'. 검증: 3개월 뒤 플러스 비율 57% → 63%, 대상 평균 대비 +15.3% (매출 0~15% 는 +9.5%).
               우선 종목만 산 포트폴리오는 연 +73%(조건 전부 +42%)였지만 평균 9종목이라 변동이 큽니다(최대 낙폭 -53%).
             · 금융업(은행·보험·증권·투자지주)은 '매출'에 평가이익이 섞여 보류·우선 어느 쪽에도 쓰지 않습니다.
             · 매출 자료가 없으면 보류하지 않고 '매출 자료 없음(직접 확인)'이라고만 적습니다.
 미장        표시만 합니다. 검증에서 매출 15%↑ 종목의 플러스 비율은 55%로 전체(57%)보다 낮았고, 매출 감소 종목이 오히려 좋았습니다.
 검증은 직전 회계연도 매출 기준 2년 반치이고, 프로그램은 더 최신인 분기 매출을 씁니다. 자세한 표는 📊 검증 근거 탭.

[사기 전 확인 — 🟢 매수의 '할 일' 칸 끝에 붙는 ⚠]
 판단은 🟢 그대로 두고, 확인할 것을 같이 적습니다: 전환사채(CB)·신주인수권부사채(BW) 발행 결정 · 주식 수 증가(1년 +{quality.SHARES_WARN:.0%}↑) ·
 애널리스트 전망 없음(이익 정점·적정가를 점검하지 못한 종목).
 보류로 내리지 않는 이유: 국장은 CB·BW·주식 수 증가가 이후 수익에 미친 영향을 검증할 과거 공시 자료가 없고,
 미장은 검증에서 주식 수 +5~10% 종목이 오히려 좋았습니다. 추적 탭이 이 표시가 붙은 종목을 따로 묶어 기록합니다.

[자료 — Yahoo 가 EPS·매출 항목을 비워 보낼 때]
 2026년 12월 10일 무렵부터 Yahoo 가 새로 받는 재무 자료에서 EPS·매출 항목을 비워 보냅니다(순이익·영업이익·주식 수는 옵니다).
 · EPS 가 없으면 순이익 ÷ 주식 수로 계산합니다('·계산' 표시). 비교하는 두 분기 모두 같은 방식으로 계산합니다.
   확인: 보고된 EPS 가 있는 미장 418종목에서 이렇게 계산한 증가율이 +25% 기준 판정을 바꾼 것은 1종목(차이 중앙 0.5%p).
 · EPS 가 최근 분기만 빠져 있을 때도(순이익은 최근 분기까지 있음) 계산한 값으로 최근 분기를 봅니다 — 한 분기 전 실적으로 판단하지 않게.
 · 매출이 없으면 Yahoo 의 다른 매출 항목(Operating Revenue)을 씁니다. 확인: 국장 34종목 전부·미장 40종목 중 34종목에서 같은 값.

[판단에 쓰지 않고 표시만 하는 것]
 · 시장 국면 — 검증에서 시장 약세 달에 현금으로 있으면 수익이 낮아졌습니다 (미장 연 +36% → +27%, 국장 +13% → +3.5%).
 · 애널리스트 전망치 상향/하향 — 과거 자료가 없어 검증하지 못했습니다. 기록을 쌓아 나중에 확인합니다.
 · 차트(추세·고점 대비·10일 수익률) — 돌파를 기다리는 것은 수익을 높이지 못했습니다.

[사는 방식 — 검증한 그대로]
 · 🟢 매수 종목 여러 개에 같은 금액씩 나눠 삽니다(검증에서는 평균 20여 종목). 한두 종목에 몰아 사면 이 방식은 성립하지 않습니다.
   (조건에 맞는 종목도 3개월 뒤 플러스인 비율은 57%였고, 수익은 소수의 큰 상승에서 나왔습니다.)
 · 🟢 종목 사이의 순서는 국장의 '우선'(매출 +{ld.REV_PRIO:.0%}↑)만 가립니다. 그 밖에는 어느 종목이 더 오를지 검증에서 가리지 못했습니다
   (적정가 대비 싼 정도·덜 오른 정도로 고르면 오히려 나빴습니다).
 · 돌파를 기다리지 않습니다. 다만 실적 발표 7일 이내 종목은 발표를 보고 삽니다(⏸ 매수 보류).

[💼 파는 기준 — 보유 종목 탭]
 🔴 매도 검토 : RS 가 {ld.EXIT_RS} 아래로 내려감 (검증: 이 기준으로 팔 때 거래당 평균 미장 +34.0% · 국장 +25.9%, 101~135일 보유) · 직접 정한 손절가 이탈
 🟡 주의      : 실적 성장 조건 이탈 · 매수가 대비 -{ld.LOSS_WARN:.0%} · 전망치 하향 · 내년 이익 감소 전망 · 국장 매출 감소/영업적자 ·
                희석/현금흐름 등 위험 점검 사유 · 실적 발표 임박
 · +20% 올랐다고 팔지 않습니다. 검증(미장)에서 3개월 그냥 보유는 거래당 +7.7%였고, +20% 익절만 넣으면 +4.7%, -7% 손절까지 넣으면 +2.1%로 낮아졌습니다.
 · 손절가는 선택입니다. 큰 손실이 걱정되면 직접 넣으세요(넣으면 이탈 시 🔴).

[🔍 전체 종목 탭] 모든 종목의 판단과 그 이유(✖ 매수 아님 포함)를 보여 줍니다. Ctrl+F 로 종목을 찾으면 이 표에서 그 줄로 갑니다
 (종목명·코드·티커·초성, 같은 검색어로 다시 Enter = 다음 종목).

[📋 복사 — AI 에게 물어보거나 엑셀로 옮길 때]
 · 표에서 종목을 고른 뒤 Ctrl+C. 여러 개는 Ctrl+클릭(하나씩 추가)·Shift+클릭(사이 전부), 전체는 Ctrl+A. 오른쪽 클릭 메뉴의 '📋 선택한 종목 복사'도 같습니다.
 · 복사되는 글: 맨 위 줄 = 어느 프로그램·어느 탭의 몇 종목인지, 둘째 줄 = 무슨 내용인지와 용어 풀이, 셋째 줄 = 열 제목, 그 아래 종목마다 한 줄.
   칸 사이는 탭이라 Claude·ChatGPT 대화창에 붙여 넣어도 읽히고, 엑셀에 붙이면 칸대로 들어갑니다. 화면에서 잘려 보이는 긴 글도 전부 들어갑니다.
 · 순서는 화면에 보이는 순서(정렬한 그대로)입니다. 💼 보유 종목·📈 추적 표에서도 됩니다.
 · AI 의 답은 이 표의 숫자를 다시 읽은 것입니다. 최신 공시·뉴스·주가는 직접 확인하세요.

[📈 추적] 스캔할 때마다 🟢 매수·⏸ 매수 보류 종목을 기록하고, 이후 성과를 같은 기간 지수와 비교합니다.
 · 같은 종목이 며칠째 매수(또는 보류)로 이어지면 처음 뽑힌 날 한 번만 셉니다. 빠졌다가 다시 들어오거나 매수 ↔ 보류가 바뀌면 새로 셉니다.
 · {'·'.join(str(h) for h in ld.TRACK_HORIZONS)}거래일 뒤 수익률·지수 대비·플러스 비율, 그리고 뽑힌 뒤 가장 많이 빠졌던 폭(최대 낙폭, 선정가 대비 종가 기준)을 보여 줍니다.
 · 위 표의 묶음: 🟢 매수 vs ⏸ 보류 · 국장 vs 미장 · 국장 우선 vs 우선 아님 · 보류 사유별 · 🔴 거품 경고 유무 · '사기 전 확인' 표시 유무.
   (우선 ↔ 우선 아님이 바뀌면 그 묶음에서는 새로 세지만, '🟢 매수 전체'에서는 한 번만 셉니다.
    '우선' 표시가 생기기 전에만 기록된 종목은 우선인지 알 수 없어 우선 여부 비교에서 뺍니다.)
 · '진입 건수' = 그 묶음에 뽑힌 건수, '수익률 잡힌 건수' = 그 가운데 뽑힌 뒤 종가가 하루라도 있어 '지금까지 수익률' 평균에 들어간 건수.
   보류한 종목이 🟢 보다 실제로 못했는지가 여기서 나옵니다 — 손실을 못 막은 보류 사유는 뺄 근거가 됩니다.
 · 기간이 아직 지나지 않은 칸은 비어 있습니다(20거래일 ≈ 한 달, 60거래일 ≈ 석 달). 건수가 적을 때의 평균은 우연일 수 있습니다.
 · 보류 사유·거품 판단은 이 버전부터 기록합니다. 그 전에 뽑힌 종목은 이후 첫 기록으로 채우고, 끝내 없으면 '기록 없음'입니다.
 이 프로그램의 판단이 실제로 맞는지는 이 기록이 쌓여야 알 수 있습니다. ⏰ 자동 스캔을 켜 두면 매일 기록됩니다.

[한계 — 꼭 읽어 주세요]
 · 🟢 매수는 '과거에 통했던 조건을 지금 충족한다'는 뜻이지 오른다는 보장이 아닙니다.
 · 검증은 2023~2026년 한 구간이고 미장은 강세장이었습니다. 📊 검증 근거 탭의 연 수익률은 기대 수익이 아닙니다.
 · 지금 상장된 종목만 써서 실제보다 좋게 나왔습니다. 낙폭도 큽니다(미장 -37%, 국장 -48%). 2026년 미장은 +1%로 시장 평균보다 못했습니다.
 · 국장 실적은 연간 기준 2년 반치로만 검증했습니다. 국장 거품 기준도 같은 2년 반 자료로 한 번 더 걸러 본 것이라 우연일 수 있습니다.
 · '내년 이익 감소 전망 → 매수 보류'와 평년 이익 기준 적정가는 과거 전망치가 없어 검증하지 못했습니다. 애널리스트 전망이 틀릴 수 있습니다.
 · 국장 '매출 감소 → 보류'(31건)와 '매출 +{ld.REV_PRIO:.0%}↑ → 우선'도 같은 2년 반 자료로 한 번 더 걸러 본 것입니다. 실제 효과는 더 작을 수 있습니다.
   '우선'도 3개월 뒤 플러스 비율이 63%였다는 뜻이지 오른다는 보장이 아닙니다.
 · RS 와 PER 중앙값은 스캔한 종목들 안에서의 순위·값이라, 종목 범위를 바꾸면 달라집니다. 검증한 범위는 국장 시총 상위 300 · 미장 S&P500 급입니다.

※ 투자 참고용이며 투자 권유가 아닙니다."""


def selftest():
    """빌드된 exe 가 실제 Windows 에서 뜨고, 가짜 데이터로 표·보유 종목·찾기가 동작하는지 확인."""
    import numpy as np
    try:
        os.environ.setdefault("APPDATA", os.getcwd())
        a = App()

        def fill():
            idx = pd.bdate_range(end="2026-12-09", periods=300)
            uni = [{"ticker": f"T{k:02d}", "code": f"T{k:02d}", "name": f"테스트{k:02d}", "market": "US"} for k in range(40)]
            uni += [{"ticker": f"K{k:02d}", "code": f"K{k:02d}", "name": f"국장{k:02d}", "market": "KOSPI"} for k in range(40)]
            px = {}
            for u in uni:
                k = int(u["ticker"][1:])
                c = np.linspace(50, 60 + 3 * k, 300)
                px[u["ticker"]] = pd.DataFrame({"Open": c, "High": c * 1.01, "Low": c * 0.99, "Close": c, "Volume": 1e7}, index=idx)
            fetch = lambda items, progress=None: {u["ticker"]: {  # noqa: E731
                "ticker": u["ticker"], "fy1_eps": 5.5, "fy1_eps_30d": 5.0, "fy2_eps": 6.6, "fy2_eps_30d": 6.0, "fy1_analysts": 10,
                "fy2_analysts": 10, "q_growth": 0.5 if int(u["ticker"][1:]) % 2 == 0 else 0.05, "sector": "Tech",
                # 국장: 4의 배수 = 매출 +50%(우선) · 그 밖의 짝수 = 매출 -10%(매수 보류)
                **({"rk_rev_yoy": 0.5 if int(u["ticker"][1:]) % 4 == 0 else -0.1, "rk_op_q": 10.0} if u["ticker"][0] == "K" else {}),
                **({"fy2_eps": 4.4, "eps_years": [2.0, 3.0, 2.5, 3.0]} if u["ticker"] == "T36" else {}),   # T36: 내년 감익 전망
                # T38: EPS 를 순이익 ÷ 주식 수로 계산한 종목 · K36: 전환사채 발행 결정(주의)이 있는 우선 종목
                **({"q_eps_src": "계산"} if u["ticker"] == "T38" else {}),
                **({"rk_dil_bond": "전환사채 발행 결정(2026-11-26)"} if u["ticker"] == "K36" else {})} for u in items}
            res, prices = ld.run(uni, bench={}, prices=px, fetch_fn=fetch, annual_fn=lambda t: [1.0, 1.2], log=lambda m: None,
                                 stage2_fn=lambda r, today=None: {}, today=dt.date(2026, 12, 10))
            a.out = {"res": res, "prices": prices, "bench": {}, "universe": uni, "warnings": [], "markets": {}}
            items = [{"ticker": "T38", "code": "T38", "name": "테스트38", "market": "US", "buy_price": 100.0, "buy_date": "2026-11-02"},
                     {"ticker": "T00", "code": "T00", "name": "테스트00", "market": "US", "buy_price": 50.0, "buy_date": "2026-11-02"}]
            a.hold.load_items = lambda: items                          # 저장 파일은 건드리지 않는다
            hdf = a._refresh_tables()
            n_core = int((res["tier"] == ld.CORE).sum())
            assert n_core > 0 and len(a.t_all.get_children()) == 80 and len(a.t_cand.get_children()) >= n_core
            keys = [k for k, _, _ in a.t_cand.cols]
            top = a.t_cand.get_children()[0]
            first = a.rowdata[a.t_cand][top]                           # 맨 위 = 국장 '우선'(매출 +50%)
            assert first["tier"] == ld.CORE and first["prio"] is True and first["todo"].startswith("우선 매수 대상"), first
            assert a.t_cand.item(top, "values")[keys.index("tier")] == ld.PRIO_LIST and a.t_cand.item(top, "tags") == ("prio",)
            assert a.t_cand.item(top, "values")[keys.index("rev_txt")] == "+50%"
            us_core = res[(res["tier"] == ld.CORE) & (res["market"] == "US")]
            assert len(us_core) and not us_core["prio"].any() and (us_core["todo"].str.startswith("매수 대상")).all()
            kr_hold = res[(res["tier"] == ld.RISK) & (res["market"] != "US")]
            assert len(kr_hold) and kr_hold["why"].str.contains("매출 감소").all() and kr_hold["todo"].str.contains("매출이 줄었는데").all()
            peak = res.set_index("ticker").loc["T36"]
            assert peak["tier"] == ld.RISK and "이익 정점" in peak["todo"] and "평년 이익 기준" in peak["val_txt"], dict(peak)
            cells = [a.t_cand.item(i, "values") for i in a.t_cand.get_children()]
            assert any(c[keys.index("fair_show")] != "-" and c[keys.index("fv_gap")].endswith("%") for c in cells), cells[:2]
            assert all(c[keys.index("val_txt")] not in ("", "-") for c in cells), cells[:2]
            assert list(hdf["status"]) == [holdings.SELL, holdings.HOLD] and "RS" in hdf.loc[0, "alerts"], hdf
            by = res.set_index("ticker")
            assert by.loc["T38", "q_txt"] == "+50% ·계산" and by.loc["T38", "tier"] == ld.CORE, dict(by.loc["T38"])
            k36 = by.loc["K36"]
            assert k36["tier"] == ld.CORE and k36["prio"] and "⚠ 사기 전 확인: 전환사채 발행 결정(2026-11-26)" in k36["todo"], dict(k36)
            # 추적 탭: 이틀 치 기록 → 종목마다 한 번만 세고, 묶음별 요약이 채워진다
            picked = res[res["tier"].isin([ld.CORE, ld.RISK])]
            old = pd.DataFrame({"ticker": picked["ticker"], "name": picked["name"], "market": picked["market"],
                                "price": [float(prices[t]["Close"].iloc[-31]) for t in picked["ticker"]], "list": picked["pick_list"],
                                "reason": picked["hold_cats"], "val": picked["val_state"], "caution": picked["caution"]})
            picks = pd.concat([old.assign(date=str(idx[-31].date())), old.assign(date=str(idx[-30].date()))])
            summ, det = ld.track(picks, prices, {})
            a._show_tracking(summ, det)
            assert len(det) == len(picked) and len(a.t_trd.get_children()) == len(picked), (len(det), len(picked))
            skeys = [k for k, _, _ in a.t_trs.cols]
            srow = {a.t_trs.item(i, "values")[skeys.index("묶음")]: a.t_trs.item(i, "values") for i in a.t_trs.get_children()}
            assert ld.RISK in srow and "🟢 매수 전체" in srow and "매출 감소(국장)" in srow, list(srow)
            top = srow["🟢 매수 전체"]
            assert top[skeys.index("20일 건수")] not in ("0", "-") and top[skeys.index("20일 수익률")].endswith("%")
            assert top[skeys.index("60일 수익률")] == "-" and top[skeys.index("평균 최대 낙폭")].endswith("%"), top
            a.var_find.set("ㅌㅅㅌ38")
            a.find()
            assert a.rowdata[a.t_all][a.t_all.selection()[0]]["ticker"] == "T38"
            # 복사: 여러 종목을 고르고 Ctrl+C → 맨 위 '무슨 표인지' + 열 제목 + 종목마다 한 줄(칸 사이 탭)
            logtxt = lambda: a.log_txt.get("1.0", "end")  # noqa: E731
            notes.append(uitable.selftest_copy(a.t_cand, COPY_APP, logtxt))
            head = uitable.selection_text(a.t_cand, COPY_APP, COPY_ABOUT)[0].splitlines()
            assert "🟢 매수 판단" in head[0] and head[1].startswith("내용:") and head[2].split("\t")[0] == CAND_COLS[0][1], head[:3]
            a.t_all.selection_set(a.t_all.get_children()[:3])          # 우클릭: 고른 여러 행 안이면 선택을 지우지 않는다
            third = a.t_all.get_children()[2]
            uitable.menu_row(a.t_all, third)
            assert len(a.t_all.selection()) == 3 and a._sel(a.t_all) is a.rowdata[a.t_all][third]
            uitable.menu_row(a.t_all, a.t_all.get_children()[5])
            assert len(a.t_all.selection()) == 1
            notes.append(uitable.selftest_copy(a.hold.tree, COPY_APP, logtxt))
            a.chart_ticker("T38")
            for i in range(5):
                a.nb.select(i)
        errs, notes = [], []

        def safe():
            try:
                fill()
            except Exception:  # noqa: BLE001
                errs.append(traceback.format_exc())
            finally:
                a.after(600, a.destroy)     # 점검이 끝난 뒤에 닫는다 (미리 걸어 둔 시간에 닫으면 느린 PC 에서 점검 도중 창이 닫힌다)
        a.after(400, safe)
        a.mainloop()
        if errs:
            raise RuntimeError(errs[0])
        with open("selftest_ld.log", "w", encoding="utf-8") as f:
            f.write("OK\n" + "".join(n + "\n" for n in notes))
        os._exit(0)
    except Exception:  # noqa: BLE001
        with open("selftest_ld.log", "w", encoding="utf-8") as f:
            f.write(traceback.format_exc())
        os._exit(1)


def main():
    if "--auto" in sys.argv or "--auto-selftest" in sys.argv:      # 매일 자동 스캔 (창 없이)
        os._exit(autoscan.main(APP_KEY, selftest="--auto-selftest" in sys.argv))
    if "--selftest" in sys.argv:
        selftest()
    App().mainloop()


if __name__ == "__main__":
    main()
