"""미래 실적 변곡점 스크리너 (실적 변곡점 + 촉매 투자) — Tkinter GUI."""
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

import catalyst as cat
import autoscan
import datacache
import health
import inflection as ei
import screener
import universe

APP_TITLE = "미래 실적 변곡점 스크리너 (실적 변곡점 + 촉매 투자 · 국장 · 미장)"
IS_WIN = sys.platform.startswith("win")
FONT = ("Malgun Gothic", 10) if IS_WIN else ("TkDefaultFont", 10)

CAND_COLS = [
    ("rank", "순위", 45), ("market", "시장", 65), ("code", "코드", 80), ("name", "종목명", 170), ("price", "현재가", 90),
    ("action", "최종 판단", 215), ("verdict", "판정", 165), ("score", "총점", 55),
    ("t_reason", "매수 타이밍 사유", 330), ("t_method", "매수 방식", 130), ("t_zone_txt", "매수 구간", 150),
    ("t_stop", "손절가(차트)", 95), ("t_stop_pct", "손절폭", 65), ("t_cautions", "타이밍 주의", 220),
    ("t_bounce", "50일선 지지·반등", 220), ("score_detail", "점수 내역", 330),
    ("cat_summary", "핵심 촉매 (유형·시점·근거)", 460), ("cat_when", "촉매 시점", 150), ("cat_types", "촉매 유형", 220),
    ("ntm_txt", "향후 4분기 EPS", 110), ("cum2_txt", "작년→내년 EPS", 110), ("ret_6m", "6개월 주가", 85),
    ("gap", "괴리(이익-주가)", 110), ("fair_value", "적정가치", 95), ("upside", "상승 여력", 80),
    ("bear_value", "약세 시나리오", 100), ("downside", "하락 위험", 80), ("fair_pe_basis", "적정 PER 기준", 140),
    ("pe_fy2", "내년 PER", 75), ("fy2_rev90", "내년 전망 90일", 105), ("fy1_rev90", "올해 전망 90일", 105),
    ("backlog_txt", "수주잔고·계약", 200), ("rev_txt", "매출 성장(올해/내년)", 140), ("notes", "메모", 260),
    ("cat_neg", "부정 신호", 260), ("hold_check", "보유 시 점검", 200), ("verdict_reason", "판정 사유", 380),
    ("ai_summary", "AI 요약", 400), ("discovered_by", "이벤트 탐색", 200), ("analysts", "애널리스트", 75),
    ("trend_txt", "주가 추세(참고)", 160), ("review_line", "재검토선(-25%)", 110), ("sector", "섹터", 140),
    ("industry", "업종", 180),
]
EV_COLS = [
    ("market", "시장", 65), ("name", "종목명", 160), ("ticker", "티커", 90), ("type", "촉매 유형", 140),
    ("timing", "시점", 160), ("score", "점수", 55), ("source", "출처", 60), ("date", "날짜", 90),
    ("text", "근거 (더블클릭 = 원문 열기)", 900),
]
QUANT_COLS = [
    ("rank", "순위", 45), ("market", "시장", 65), ("code", "코드", 80), ("name", "종목명", 170),
    ("quant", "정량 점수(66)", 100), ("pt_미래이익", "미래이익(25)", 90), ("pt_선반영", "선반영(25)", 85),
    ("pt_전망변화", "전망변화(10)", 90), ("inv_txt", "촉매 조사", 75), ("verdict", "판정", 165),
    ("ntm_txt", "향후 4분기 EPS", 110), ("cum2_txt", "작년→내년 EPS", 110), ("ret_6m", "6개월 주가", 85),
    ("gap", "괴리(이익-주가)", 110), ("upside", "상승 여력", 80), ("fy2_rev90", "내년 전망 90일", 105),
    ("analysts", "애널리스트", 75), ("sector", "섹터", 140), ("error", "조회 오류", 220),
]
MY_COLS = [("ticker", "티커", 90), ("name", "종목명", 150), ("market", "시장", 70), ("event", "이벤트", 330),
           ("when", "예상 시점", 100), ("type", "유형", 150), ("impact", "영향", 50), ("note", "메모", 300),
           ("added", "입력일", 95)]
TRK_SUM_COLS = [
    ("선정일", "선정일", 95), ("목록", "목록", 170), ("종목수", "종목 수", 65), ("평균수익률", "평균 수익률", 95),
    ("같은기간지수", "같은 기간 지수", 110), ("평균초과수익", "평균 초과수익", 105), ("지수초과비율", "지수 초과 비율", 105),
]
TRK_DET_COLS = [
    ("선정일", "선정일", 95), ("목록", "목록", 170), ("market", "시장", 65), ("ticker", "티커", 90),
    ("name", "종목명", 170), ("선정가", "선정가", 90), ("현재가", "현재가", 90), ("수익률", "수익률", 80),
    ("같은기간 지수", "같은 기간 지수", 110), ("초과수익", "초과수익", 85), ("손절가", "재검토선", 90),
    ("1차 매도가", "적정가치", 90), ("손절·매도 결과", "결과 (선정 후 먼저 닿은 쪽)", 230),
]
PCT = {"ret_6m", "gap", "upside", "downside", "fy2_rev90", "fy1_rev90", "t_stop_pct", "수익률", "같은 기간 지수", "초과수익",
       "평균수익률", "같은기간지수", "평균초과수익", "지수초과비율"}
PRICE = {"price", "fair_value", "bear_value", "review_line", "t_stop", "선정가", "현재가", "손절가", "1차 매도가"}
WRAP = {"name", "score_detail", "cat_summary", "cat_types", "backlog_txt", "notes", "cat_neg", "hold_check",
        "verdict_reason", "ai_summary", "discovered_by", "sector", "industry", "text", "event", "note", "error",
        "목록", "손절·매도 결과", "fair_pe_basis", "trend_txt", "cat_when", "timing", "verdict", "action",
        "t_reason", "t_cautions", "t_bounce", "t_method"}


def _nan(v):
    return v is None or (isinstance(v, float) and pd.isna(v))


def fmt(key, row):
    v = row.get(key)
    mk = row.get("market", "")
    if _nan(v):
        return "-"
    if key == "downside" and v >= 0:
        return f"없음 ({v * 100:+.0f}%)"
    if key in PCT:
        if key in ("지수초과비율",):
            return f"{v * 100:.0f}%"
        return f"{v * 100:+.0f}%"
    if key in PRICE:
        return f"{v:,.0f}" if mk != "US" and v >= 1000 else f"{v:,.2f}"
    if key in ("score", "quant") or key.startswith("pt_"):
        return f"{v:.0f}"
    if key == "pe_fy2":
        return f"{v:.1f}"
    if key in ("rank", "analysts", "종목수"):
        return f"{int(v)}"
    return str(v)


def enrich(df: pd.DataFrame):
    if df is None or df.empty:
        return df
    df = df.copy()
    recs = df.to_dict("records")

    def zone(r):
        lo, hi = r.get("t_zone_lo"), r.get("t_zone_hi")
        if _nan(lo) or _nan(hi):
            return "-"
        f = (lambda v: f"{v:,.0f}") if (r.get("market") != "US" and lo >= 1000) else (lambda v: f"{v:,.2f}")
        return f"{f(lo)} ~ {f(hi)}"
    df["t_zone_txt"] = [zone(r) for r in recs]

    def ntm(r):
        if r.get("turnaround"):
            return "흑자 전환"
        g = r.get("ntm_growth")
        return "-" if _nan(g) else f"{g * 100:+.0f}%"

    def cum2(r):
        if r.get("turn2"):
            return "흑자 전환"
        g = r.get("cum2")
        if _nan(g):
            g2 = r.get("fy2_growth")
            return "적자 축소" if r.get("loss_narrow") else ("-" if _nan(g2) else f"내년 {g2 * 100:+.0f}%")
        return f"{g * 100:+.0f}%"

    def rev(r):
        a, b = r.get("rev_g1"), r.get("rev_g2")
        return f"{'-' if _nan(a) else f'{a * 100:+.0f}%'} / {'-' if _nan(b) else f'{b * 100:+.0f}%'}"
    df["ntm_txt"] = [ntm(r) for r in recs]
    df["cum2_txt"] = [cum2(r) for r in recs]
    df["rev_txt"] = [rev(r) for r in recs]
    df["inv_txt"] = ["조사함" if r.get("investigated") else "-" for r in recs]
    if "code" not in df:
        df["code"] = df["ticker"]
    return df


class App(tk.Tk):
    def __init__(self):
        super().__init__()
        self.cfg = ei.load_settings()
        self.title(APP_TITLE)
        self.geometry("1440x880")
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
        self._refresh_my()
        self.protocol("WM_DELETE_WINDOW", self._on_close)
        self.after(100, self._poll)
        self.after(600, lambda: autoscan.startup_notice("inflection", self.log, self))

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
        ttk.Label(top, text="   촉매 조사: 시장별 정량 상위").pack(side="left")
        self.var_topn = tk.StringVar(value=c["top_n"])
        ttk.Combobox(top, textvariable=self.var_topn, values=["20", "40", "60", "100"], width=4,
                     state="readonly").pack(side="left")
        self.btn = ttk.Button(top, text="▶ 스캔 시작", command=self.start)
        self.btn.pack(side="left", padx=10)
        ttk.Button(top, text="CSV 저장", command=self.save_csv).pack(side="left")
        ttk.Button(top, text="⚙ 설정", command=self.settings).pack(side="left", padx=4)
        ttk.Button(top, text="도움말", command=self.help).pack(side="left")

        row2 = ttk.Frame(self, padding=(8, 2))
        row2.pack(fill="x")
        self.var_disc = tk.BooleanVar(value=c["discover"])
        ttk.Checkbutton(row2, text="📡 이벤트 먼저 찾기 — 최근 공시(SEC 전문 검색)·증권사 리포트 제목에서 촉매 문구가 나온 종목도 조사 (유니버스 밖 포함, 선택한 시장만)",
                        variable=self.var_disc).pack(side="left")
        self.var_cache = datacache.tk_controls(row2, c.get("use_cache", True), self.log)
        autoscan.tk_button(row2, "inflection", self.log, before_save=lambda: ei.save_settings(self._collect()))
        self.ai_lbl = ttk.Label(row2, foreground="#6c3483")
        self.ai_lbl.pack(side="left", padx=12)
        self._ai_label()

        prog = ttk.Frame(self, padding=(8, 2))
        prog.pack(fill="x")
        self.pbar = ttk.Progressbar(prog, mode="determinate")
        self.pbar.pack(side="left", fill="x", expand=True)
        self.plabel = ttk.Label(prog, text="대기 중", width=36)
        self.plabel.pack(side="left", padx=6)

        self.nb = ttk.Notebook(self)
        self.nb.pack(fill="both", expand=True, padx=8, pady=4)
        self.t_cand = self._tree(self.nb, CAND_COLS)
        self.nb.add(self.t_cand.master, text="  🚀 변곡점 후보 (촉매 조사 종목)  ")
        ttk.Label(self.t_cand.master, foreground="#555", padding=(4, 2), text=(
            "총점(100) = 촉매 30 · 미래 이익 25 · 선반영 여부 25 · 전망치 변화 10 · 실현 가능성 10 | "
            "🚀 = 총점 60↑ & 촉매 12↑ & 미래이익 12↑ & 선반영 10↑ & 현재가 < 적정가치 & 전망치 꺾이지 않음 (🟢 = 그중 지금 매수 구간) · 💡 = 촉매는 있는데 전망치엔 아직 안 잡힘 · "
            "🔎 = 숫자는 변곡점인데 촉매 미확인 · ⚠ = 주가가 이미 반영 | 더블클릭 = 상세, 오른쪽 클릭 = 메뉴")).grid(
            row=2, column=0, columnspan=2, sticky="w")
        self.t_ev = self._tree(self.nb, EV_COLS, ev=True)
        self.nb.add(self.t_ev.master, text="  🧭 촉매 근거  ")
        ttk.Label(self.t_ev.master, foreground="#555", padding=(4, 2), text=(
            "공시·리포트·뉴스에서 찾은 근거 문장 (키워드 방식이라 오탐 가능 — 반드시 원문 확인). 빨간 줄 = 연기·취소·하향 등 부정 신호. "
            "점수 = 유형 × 시점(1~12개월 뒤 1.0, 임박 0.7, 지난 일 0.35, 시점 불명 0.45) × 규모 표현 × 출처")).grid(
            row=2, column=0, columnspan=2, sticky="w")
        self.nb.add(self._my_tab(), text="  📝 내 촉매 입력  ")
        self.t_q = self._tree(self.nb, QUANT_COLS)
        self.nb.add(self.t_q.master, text="  🔢 전체 정량 순위  ")
        ttk.Label(self.t_q.master, foreground="#555", padding=(4, 2), text=(
            "모든 종목의 정량 점수(미래 이익 25 + 선반영 25 + 전망 변화 10 + 매출·재무 6 = 66). "
            "시장별 상위 종목만 촉매를 조사합니다(상단에서 개수 조절).")).grid(row=2, column=0, columnspan=2, sticky="w")
        self.nb.add(self._trk_tab(), text="  📈 추적 (선정 종목 성과)  ")

        logf = ttk.Frame(self, padding=(8, 0, 8, 8))
        logf.pack(fill="x")
        self.log_txt = tk.Text(logf, height=6, state="disabled", bg="#f6f6f6")
        self.log_txt.pack(fill="x")
        self.log("찾는 것: 이미 잘 버는 기업이 아니라, 앞으로 이익이 급증할 구체적 계기가 있는데 시장이 그 규모를 과소평가하는 기업.")
        self.log("※ 투자 참고용이며 투자 권유가 아닙니다. 촉매는 키워드로 찾으므로 근거 원문을 반드시 확인하세요.")
        self.menu = tk.Menu(self, tearoff=0)
        self.menu.add_command(label="🔍 상세 보기 (점수·근거)", command=lambda: self._detail(self._mt))
        self.menu.add_command(label="📈 차트 보기", command=lambda: self._chart(self._mt))
        self.menu.add_command(label="📝 내 촉매에 추가", command=lambda: self._to_my(self._mt))
        self.menu.add_separator()
        self.menu.add_command(label="🏛 공시 (SEC / DART)", command=lambda: self._web(self._mt, "filing"))
        self.menu.add_command(label="🔎 야후 애널리스트 전망", command=lambda: self._web(self._mt, "yahoo"))
        self.menu.add_command(label="🌐 네이버금융 / Finviz", command=lambda: self._web(self._mt, "home"))
        self._mt = None

    def _ai_label(self):
        c = self.cfg
        self.ai_lbl.configure(text=(f"🤖 AI 촉매 분석 켜짐 ({c.get('ai_model')}, 상위 {c.get('ai_max')}종목)" if c.get("ai_on")
                                    else "🤖 AI 촉매 분석 꺼짐 (⚙ 설정에서 Anthropic API 키로 켤 수 있음)"))

    def _my_tab(self):
        f = ttk.Frame(self.nb)
        form = ttk.Frame(f, padding=6)
        form.pack(fill="x")
        self.my_vars = {}
        fields = [("ticker", "티커(예: TTWO, 042660.KS)", 16), ("name", "종목명", 14),
                  ("market", "시장", 8), ("event", "이벤트 (예: GTA6 출시)", 34), ("when", "예상 시점 (2027-03, 2027 상반기, 2027Q2)", 16),
                  ("type", "유형", 16), ("impact", "영향(상/중/하)", 5), ("note", "메모", 30)]
        for i, (k, lab, w) in enumerate(fields):
            ttk.Label(form, text=lab).grid(row=(i // 4) * 2, column=i % 4, sticky="w", padx=4)
            v = tk.StringVar(value={"market": "US", "impact": "중", "type": cat.TYPE_NAMES[0]}.get(k, ""))
            if k == "market":
                wdg = ttk.Combobox(form, textvariable=v, values=["US", "KOSPI", "KOSDAQ"], width=w, state="readonly")
            elif k == "type":
                wdg = ttk.Combobox(form, textvariable=v, values=cat.TYPE_NAMES, width=w + 4, state="readonly")
            elif k == "impact":
                wdg = ttk.Combobox(form, textvariable=v, values=["상", "중", "하"], width=w, state="readonly")
            else:
                wdg = ttk.Entry(form, textvariable=v, width=w)
            wdg.grid(row=(i // 4) * 2 + 1, column=i % 4, sticky="we", padx=4, pady=(0, 4))
            self.my_vars[k] = v
        bar = ttk.Frame(f, padding=(6, 0))
        bar.pack(fill="x")
        ttk.Button(bar, text="➕ 추가·수정", command=self._my_add).pack(side="left")
        ttk.Button(bar, text="🗑 선택 삭제", command=self._my_del).pack(side="left", padx=6)
        ttk.Label(bar, foreground="#555", text=(
            "  직접 조사한 촉매를 넣으면 다음 스캔부터 그 종목을 반드시 조사하고(유니버스 밖이어도), 점수에 반영합니다. "
            "영향: 상=이익 30%↑ 변화 가능 · 중=10~30% · 하=10% 미만")).pack(side="left")
        self.t_my = self._tree(f, MY_COLS, height=12)
        self.t_my.master.pack(fill="both", expand=True, padx=6, pady=6)
        return f

    def _trk_tab(self):
        f = ttk.Frame(self.nb)
        bar = ttk.Frame(f, padding=4)
        bar.pack(fill="x")
        ttk.Button(bar, text="↻ 추적 갱신 (현재가로 다시 계산)", command=self.refresh_tracking).pack(side="left")
        ttk.Label(bar, foreground="#555", text=(
            "  스캔할 때마다 🚀·💡 종목과 총점 상위 종목을 그날 가격으로 기록 → 이후 성과를 같은 기간 지수와 비교. "
            f"(기록 위치: {ei.data_dir()})")).pack(side="left")
        pw = ttk.PanedWindow(f, orient="vertical")
        pw.pack(fill="both", expand=True)
        self.t_trs = self._tree(pw, TRK_SUM_COLS, height=8)
        self.t_trd = self._tree(pw, TRK_DET_COLS)
        pw.add(self.t_trs.master, weight=1)
        pw.add(self.t_trd.master, weight=2)
        return f

    def _tree(self, parent, cols, height=None, ev=False):
        frame = ttk.Frame(parent)
        tree = ttk.Treeview(frame, columns=[c[0] for c in cols], show="headings", **({"height": height} if height else {}))
        for key, title, w in cols:
            tree.heading(key, text=title, command=lambda k=key, t=tree: self._sort(t, k, False))
            tree.column(key, width=w, minwidth=40, anchor="w" if key in WRAP else "center", stretch=False)
        ys = ttk.Scrollbar(frame, orient="vertical", command=tree.yview)
        xs = ttk.Scrollbar(frame, orient="horizontal", command=tree.xview)
        tree.configure(yscrollcommand=ys.set, xscrollcommand=xs.set)
        tree.grid(row=0, column=0, sticky="nsew")
        ys.grid(row=0, column=1, sticky="ns")
        xs.grid(row=1, column=0, sticky="ew")
        frame.rowconfigure(0, weight=1)
        frame.columnconfigure(0, weight=1)
        tree.tag_configure("buy", background="#c8f7c5", font=(FONT[0], 10, "bold"))
        tree.tag_configure("buynow", background="#9fe6a0", font=(FONT[0], 10, "bold"))
        tree.tag_configure("idea", background="#fff3c4")
        tree.tag_configure("check", background="#e8f1fb")
        tree.tag_configure("priced", background="#fdebd0")
        tree.tag_configure("failed", background="#f5d5d5")
        tree.tag_configure("downrev", background="#e3e9f7")
        tree.tag_configure("neg", foreground="#c0392b")
        tree.tag_configure("pos", foreground="#c0392b")
        tree.tag_configure("down", foreground="#2471a3")
        if ev:
            tree.bind("<Double-1>", lambda e, t=tree: self._open_ev(t))
        else:
            tree.bind("<Double-1>", lambda e, t=tree: self._detail(t))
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

    @staticmethod
    def _tag(r):
        v = r.get("verdict")
        if r.get("action") == ei.BUY_NOW_ACTION:
            return "buynow"
        return {ei.BUY: "buy", ei.IDEA: "idea", ei.CHECK: "check", ei.PRICED: "priced", ei.FAILED: "failed", ei.DOWNREV: "downrev"}.get(v, "")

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
            vals = []
            for k, _, _ in tree.cols:
                if tree is self.t_ev and k == "score":
                    vals.append(f"{row.get('score', 0):.2f}")
                else:
                    vals.append(fmt(k, row))
            tag = (tagfn or self._tag)(row)
            iid = f"r{i}"
            tree.insert("", "end", iid=iid, values=vals, tags=(tag,) if tag else ())
            self.rowdata[tree][iid] = row
        f = tkfont.Font(family=FONT[0], size=10)
        rows = [tree.item(k, "values") for k in tree.get_children("")][:300]
        for j, (key, title, w) in enumerate(tree.cols):
            need = max(f.measure(str(t)) for t in [title] + [r[j] for r in rows]) + 24
            tree.column(key, width=max(w if key in WRAP else 40, min(need, 900 if key == "text" else 520)))

    # ------------------------------------------------------------------ 메뉴·상세·차트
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
        t = str(r.get("ticker"))
        us = r.get("market") == "US"
        if kind == "filing":
            webbrowser.open(f"https://www.sec.gov/cgi-bin/browse-edgar?action=getcompany&CIK={t}&type=8-K" if us else
                            "https://dart.fss.or.kr/dsab007/main.do?option=corp&textCrpNm=" + str(r.get("name", "")))
        elif kind == "yahoo":
            webbrowser.open(f"https://finance.yahoo.com/quote/{t}/analysis")
        elif us:
            webbrowser.open(f"https://finviz.com/quote.ashx?t={t}")
        else:
            webbrowser.open(f"https://finance.naver.com/item/main.naver?code={t[:6]}")

    def _open_ev(self, tree):
        r = self._sel(tree)
        if r and r.get("url"):
            webbrowser.open(r["url"])

    def _to_my(self, tree):
        r = self._sel(tree)
        if not r:
            return
        self.my_vars["ticker"].set(r.get("ticker", ""))
        self.my_vars["name"].set(r.get("name", ""))
        self.my_vars["market"].set(r.get("market", "US"))
        self.nb.select(2)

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
            info = {"title": f"{r.get('name', t)} ({t}) — {r.get('verdict')} 총점 {fmt('score', r)} · {str(r.get('cat_summary', ''))[:70]}",
                    "lines": [(r.get("fair_value"), "#8e44ad", ":", "적정가치(내년 EPS×업종 PER)"),
                              (r.get("bear_value"), "#c0392b", "--", "약세 시나리오(이익 -30%·멀티플 -20%)"),
                              (r.get("review_line"), "#7f8c8d", "-.", "재검토선(-25%)")],
                    "legend_note": "   보라 점선 = 적정가치 · 빨간 점선 = 약세 시나리오 · 회색 = 재검토선(-25%) · 화면 범위 밖 가격선은 생략"}
            chart.open_window(self, df, info, self.bench.get("US" if mk == "US" else mk))
        except Exception:  # noqa: BLE001
            messagebox.showerror("차트 오류", traceback.format_exc())

    def _detail(self, tree):
        r = self._sel(tree)
        if not r:
            return
        if tree in (self.t_trs, self.t_trd, self.t_my):
            return
        win = tk.Toplevel(self)
        win.title(f"{r.get('name')} ({r.get('ticker')}) — 상세")
        win.geometry("1100x760")
        bar = ttk.Frame(win, padding=4)
        bar.pack(fill="x")
        ttk.Button(bar, text="📈 차트", command=lambda: self._chart(tree)).pack(side="left")
        ttk.Button(bar, text="📝 내 촉매에 추가", command=lambda: (self._to_my(tree), win.destroy())).pack(side="left", padx=6)
        txt = tk.Text(win, wrap="word")
        txt.pack(fill="both", expand=True, padx=8, pady=4)
        txt.tag_configure("h", font=(FONT[0], 11, "bold"))
        txt.tag_configure("neg", foreground="#c0392b")
        txt.tag_configure("link", foreground="#2471a3", underline=True)

        def line(s, tag=None):
            txt.insert("end", s + "\n", tag or ())
        line(f"{r.get('name')} ({r.get('ticker')}, {r.get('market')})  현재가 {fmt('price', r)}  — {r.get('verdict')}", "h")
        line(f"판정 사유: {r.get('verdict_reason')}")
        line(f"점수: {r.get('score_detail')}   (정량 {fmt('quant', r)})")
        if r.get("notes") not in (None, "-"):
            line(f"메모: {r.get('notes')}")
        line("")
        line("■ 미래 이익", "h")
        line(f"  작년 EPS {r.get('fy0_eps')} → 올해(E) {r.get('fy1_eps')} → 내년(E) {r.get('fy2_eps')}   최근 4분기 실적 EPS {r.get('ttm_eps')}")
        line(f"  향후 4개 분기 EPS 증가율: {enrich(pd.DataFrame([r]))['ntm_txt'][0]}   작년→내년 누적: {enrich(pd.DataFrame([r]))['cum2_txt'][0]}"
             f"   애널리스트 {fmt('analysts', r)}명")
        line(f"  매출 성장(올해/내년): {enrich(pd.DataFrame([r]))['rev_txt'][0]}   수주잔고·계약: {r.get('backlog_txt')}")
        line("■ 주가 선반영 여부", "h")
        line(f"  6개월 주가 {fmt('ret_6m', r)} vs 이익 증가율 → 괴리 {fmt('gap', r)}  (클수록 덜 반영)")
        line(f"  적정가치 {fmt('fair_value', r)} = 내년 EPS × {r.get('fair_pe') and round(r['fair_pe'], 1)}배 ({r.get('fair_pe_basis')})"
             f" → 상승 여력 {fmt('upside', r)}   (이 종목 내년 PER {fmt('pe_fy2', r)})")
        line(f"  약세 시나리오 {fmt('bear_value', r)} (이익이 전망의 70%, 멀티플 20% 할인) → 하락 위험 {fmt('downside', r)}")
        line("■ 전망치 변화", "h")
        line(f"  90일: 올해 {fmt('fy1_rev90', r)} · 내년 {fmt('fy2_rev90', r)}   30일 상향 {r.get('up30')} / 하향 {r.get('down30')}")
        line("■ 촉매", "h")
        if r.get("ai_summary"):
            line(f"  AI 요약: {r.get('ai_summary')}")
        if r.get("discovered_by"):
            line(f"  이벤트 탐색: {r.get('discovered_by')}")
        evs = r.get("evidence") or []
        if not evs:
            line("  (조사 안 함 또는 근거 없음)" + (f" — 오류: {r.get('cat_errors')}" if r.get("cat_errors") else ""))
        for e in evs[:15]:
            line(f"  [{e['score']:.2f}] {e['type']} · {e['timing']} · {e['source']} {e['date']}")
            line(f"      {e['text'][:400]}")
            if e.get("url"):
                tag = f"u{id(e)}"
                txt.insert("end", "      원문 열기\n", ("link", tag))
                txt.tag_bind(tag, "<Button-1>", lambda ev_, u=e["url"]: webbrowser.open(u))
        negs = r.get("negatives") or []
        if negs:
            line("■ 부정 신호 (연기·취소·하향 등)", "h")
            for n in negs[:8]:
                line(f"  {n['source']} {n['date']} — {n['text'][:300]}", "neg")
        line("■ 보유 시 점검", "h")
        line(f"  {r.get('hold_check')}   재검토선(-25%) {fmt('review_line', r)}   주가 추세(참고): {r.get('trend_txt', '-')}")
        txt.configure(state="disabled")

    # ------------------------------------------------------------------ 내 촉매
    def _refresh_my(self):
        items = cat.load_manual()
        self._fill(self.t_my, pd.DataFrame(items), tagfn=lambda r: "")

    def _my_add(self):
        it = {k: v.get().strip() for k, v in self.my_vars.items()}
        if not it["ticker"] or not it["event"]:
            messagebox.showwarning("알림", "티커와 이벤트는 꼭 입력하세요.")
            return
        it["ticker"] = it["ticker"].upper()
        if it["ticker"].isdigit() and len(it["ticker"]) == 6:
            it["ticker"] += ".KQ" if it["market"] == "KOSDAQ" else ".KS"
        if it["when"] and cat.parse_when(it["when"]) is None:
            messagebox.showwarning("알림", "예상 시점 형식을 확인하세요 (예: 2027-03, 2027 상반기, 2027Q2).")
            return
        it["added"] = dt.date.today().isoformat()
        items = [x for x in cat.load_manual() if not (x.get("ticker") == it["ticker"] and x.get("event") == it["event"])]
        cat.save_manual(items + [it])
        self._refresh_my()
        self.log(f"내 촉매 추가: {it['ticker']} — {it['event']} ({it['when'] or '시점 미정'}) · 다음 스캔부터 반영")

    def _my_del(self):
        r = self._sel(self.t_my)
        if not r:
            return
        items = [x for x in cat.load_manual() if not (x.get("ticker") == r.get("ticker") and x.get("event") == r.get("event"))]
        cat.save_manual(items)
        self._refresh_my()

    # ------------------------------------------------------------------ 설정
    def settings(self):
        win = tk.Toplevel(self)
        win.title("설정")
        c = self.cfg
        f = ttk.Frame(win, padding=12)
        f.pack(fill="both", expand=True)
        v_ua = tk.StringVar(value=c.get("sec_ua") or cat.SEC_UA_DEFAULT)
        v_on = tk.BooleanVar(value=bool(c.get("ai_on")))
        v_key = tk.StringVar(value=c.get("ai_key") or "")
        v_model = tk.StringVar(value=c.get("ai_model") or cat.AI_MODEL_DEFAULT)
        v_max = tk.StringVar(value=str(c.get("ai_max") or "15"))
        ttk.Label(f, text="SEC 접속 이름 (미국 공시 이용 규칙: '프로그램명 이메일' 형식 권장)").grid(row=0, column=0, sticky="w")
        ttk.Entry(f, textvariable=v_ua, width=60).grid(row=1, column=0, columnspan=2, sticky="we", pady=(0, 10))
        ttk.Checkbutton(f, text="🤖 Claude AI 촉매 분석 사용 (상위 종목의 공시·리포트 발췌를 AI가 읽고 촉매를 구조화)",
                        variable=v_on).grid(row=2, column=0, columnspan=2, sticky="w")
        ttk.Label(f, text="Anthropic API 키 (비워 두면 환경변수 ANTHROPIC_API_KEY 사용)").grid(row=3, column=0, sticky="w")
        ttk.Entry(f, textvariable=v_key, width=60, show="•").grid(row=4, column=0, columnspan=2, sticky="we")
        ttk.Label(f, text="모델").grid(row=5, column=0, sticky="w", pady=(8, 0))
        ttk.Combobox(f, textvariable=v_model, values=["claude-opus-5-5", "claude-sonnet-5-5", "claude-haiku-5-5"],
                     width=24).grid(row=6, column=0, sticky="w")
        ttk.Label(f, text="AI 분석 종목 수 (총점 상위)").grid(row=7, column=0, sticky="w", pady=(8, 0))
        ttk.Combobox(f, textvariable=v_max, values=["5", "10", "15", "25", "40"], width=6,
                     state="readonly").grid(row=8, column=0, sticky="w")
        ttk.Label(f, foreground="#777", justify="left", text=(
            "· 비용: 종목당 입력 약 1만 토큰 — Opus 5.5 기준 종목당 대략 0.05~0.1달러 (Haiku 5.5는 약 1/40)\n"
            "· API 키는 이 PC의 설정 파일(%APPDATA%\\EarningsInflection\\settings.json)에 평문으로 저장됩니다.\n"
            "· AI가 없어도 규칙 기반 촉매 탐지는 그대로 동작합니다.")).grid(row=9, column=0, columnspan=2, sticky="w", pady=8)

        def ok():
            c.update(sec_ua=v_ua.get().strip() or cat.SEC_UA_DEFAULT, ai_on=v_on.get(), ai_key=v_key.get().strip(),
                     ai_model=v_model.get().strip() or cat.AI_MODEL_DEFAULT, ai_max=v_max.get())
            ei.save_settings(self._collect())
            self._ai_label()
            win.destroy()
        ttk.Button(f, text="저장", command=ok).grid(row=10, column=0, sticky="w")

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
    def start(self):
        if not (self.var_kr.get() or self.var_us.get()):
            messagebox.showwarning("알림", "국장 또는 미장을 하나 이상 선택하세요.")
            return
        if self.busy:
            return
        self.busy = True
        self.btn.configure(state="disabled")
        c = self._collect()
        o = dict(kr=c["kr"], us=c["us"], kr_n=int(c["kr_n"]), ndx=c["ndx"], mid=c["mid"], small=c["small"],
                 top_n=int(c["top_n"]), discover=c["discover"], sec_ua=c.get("sec_ua"),
                 ai={"on": bool(c.get("ai_on")), "key": c.get("ai_key"), "model": c.get("ai_model"), "max": c.get("ai_max")})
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
                seen = {u["ticker"] for u in uni}
                uni += [u for u in universe.load_us_ext(o["mid"], o["small"], log=log) if u["ticker"] not in seen]
            for u in uni:
                u.setdefault("code", u["ticker"])
            log(f"총 {len(uni)}종목 — 전망치 조회 후 상위 종목의 공시·리포트를 읽으므로 10~30분 걸릴 수 있습니다.")
            bidx = screener.download_prices(list(universe.BENCHMARKS.values()), log=log)
            self.bench = {k: bidx.get(v) for k, v in universe.BENCHMARKS.items()}
            res, prices = ei.run_scan(uni, log=log, progress=prog, top_n=o["top_n"], discover=o["discover"],
                                      sec_ua=o["sec_ua"], ai=o["ai"],
                                      markets={m for m, on in (("KR", o["kr"]), ("US", o["us"])) if on},
                                      bench=self.bench)
            self.prices = prices
            self.health = health.check("inflection", uni, prices, res, self.bench)
            for w in self.health:
                log("⚠ " + w)
            snap = ei.save_snapshot(res)
            n = ei.record_picks(res)
            log(f"스냅샷 저장: {snap} · 추적 목록 {n}건 기록")
            datacache.finish_log(log)
            self.q.put(("done", res))
        except Exception:  # noqa: BLE001
            self.q.put(("error", traceback.format_exc()))

    def _show(self, res):
        self.res = res
        df = enrich(res)
        inv = df[df["investigated"]] if not df.empty else df
        self._fill(self.t_cand, inv, rank=True)
        rows = []
        neg_rows = []
        for r in inv.to_dict("records"):
            for e in (r.get("evidence") or [])[:8]:
                if e["score"] >= 0.3:
                    rows.append({**e, "market": r["market"], "name": r["name"], "ticker": r["ticker"]})
            for n in (r.get("negatives") or [])[:3]:
                neg_rows.append({**n, "market": r["market"], "name": r["name"], "ticker": r["ticker"], "timing": "부정 신호",
                                 "neg": True})
        ev = pd.DataFrame(rows + neg_rows)
        if not ev.empty:
            ev = ev.sort_values(["ticker", "score"], ascending=[True, False])
            order = {t: i for i, t in enumerate(inv["ticker"])}
            ev = ev.assign(_o=ev["ticker"].map(order)).sort_values(["_o", "score"], ascending=[True, False]).drop(columns="_o")
        self._fill(self.t_ev, ev, tagfn=lambda r: "neg" if r.get("neg") is True else "")
        q = df.sort_values("quant", ascending=False) if not df.empty else df
        self._fill(self.t_q, q, rank=True)
        nb = int((inv["verdict"] == ei.BUY).sum()) if not inv.empty else 0
        ni = int((inv["verdict"] == ei.IDEA).sum()) if not inv.empty else 0
        nf = int(df["error"].notna().sum()) if "error" in df else 0
        hw = getattr(self, "health", [])
        nnow = int((inv["action"] == ei.BUY_NOW_ACTION).sum()) if not inv.empty and "action" in inv else 0
        self._idle(f"완료: 🚀 {nb}(🟢 {nnow}) · 💡 {ni} / 촉매 조사 {len(inv)}" + (f" / ⚠ 조회 실패 {nf}" if nf else "")
                   + (f" / ⚠ 데이터 경고 {len(hw)}" if hw else ""))
        self.nb.select(0)
        msg = ((health.text(hw) + "\n\n") if hw else "") + \
            f"촉매 조사 {len(inv)}종목 중  🚀 변곡점 후보 {nb}종목 (그중 🟢 지금 매수 구간 {nnow}) · 💡 촉매 있음·전망 미반영 {ni}종목"
        for v, label in ((ei.BUY_NOW_ACTION, None), (ei.BUY_WAIT_ACTION, None), (ei.IDEA, ei.IDEA)):
            if inv.empty:
                continue
            sub = (inv[inv["action"] == v] if label is None and "action" in inv else inv[inv["verdict"] == v]).head(10)
            if len(sub):
                msg += f"\n\n{v}\n" + "\n".join(
                    f"• [{r['market']}] {r['name']} ({r['code']}) 총점 {r['score']:.0f} · 향후4분기 {r['ntm_txt']} · "
                    f"여력 {fmt('upside', r)}"
                    + (f" · 매수 구간 {r.get('t_zone_txt')} · 손절 {fmt('t_stop', r)}" if v == ei.BUY_NOW_ACTION else
                       (f"\n    대기 사유: {str(r.get('t_reason'))[:90]}" if v == ei.BUY_WAIT_ACTION else ""))
                    + f"\n    {str(r.get('cat_summary'))[:110]}"
                    for r in sub.to_dict("records"))
        if nf:
            msg += f"\n\n⚠ Yahoo 요청 제한 등으로 전망치를 받지 못한 종목 {nf}개 — 몇 분 뒤 다시 스캔하면 대부분 해결됩니다."
        msg += ("\n\n※ 촉매는 공시·리포트의 키워드로 찾습니다. '🧭 촉매 근거' 탭에서 원문을 꼭 확인하세요."
                "\n※ 사건이 알려졌다는 것과 주가에 충분히 반영됐다는 것은 별개 — '괴리'·'상승 여력'·'하락 위험'을 함께 보세요.")
        messagebox.showinfo("스캔 결과", msg)

    # ------------------------------------------------------------------ 추적
    def refresh_tracking(self):
        picks = ei.load_picks()
        if picks.empty:
            messagebox.showinfo("알림", "아직 기록된 선정 종목이 없습니다. 스캔하면 자동으로 기록됩니다.")
            return
        if self.busy:
            return
        self.busy = True

        def work():
            try:
                import earnmom
                need = [t for t in picks["ticker"].unique() if t not in self.prices]
                p = dict(self.prices)
                if need:
                    self.q.put(("log", f"추적 종목 가격 조회 {len(need)}종목..."))
                    p.update(screener.download_prices(need, log=lambda m: None))
                if not self.bench:
                    b = screener.download_prices(list(universe.BENCHMARKS.values()), log=lambda m: None)
                    self.bench = {k: b.get(v) for k, v in universe.BENCHMARKS.items()}
                summ, det = earnmom.tracking(picks, p, self.bench)
                if not det.empty:
                    det["손절·매도 결과"] = (det["손절·매도 결과"].str.replace("손절", "재검토선(-25%) 이탈")
                                         .str.replace("1차 매도", "적정가치 도달"))
                self.q.put(("track", (summ, det)))
            except Exception:  # noqa: BLE001
                self.q.put(("error", traceback.format_exc()))
        threading.Thread(target=work, daemon=True).start()

    def _show_tracking(self, summ, det):
        self.busy = False
        tg = lambda r: "pos" if (r.get("평균초과수익") or r.get("초과수익") or 0) > 0 else "down"  # noqa: E731
        self._fill(self.t_trs, summ, tagfn=tg)
        self._fill(self.t_trd, det, tagfn=tg)
        self.nb.select(4)
        self.log(f"추적 갱신: 선정 기록 {len(det)}건")

    # ------------------------------------------------------------------ 저장·종료
    def _collect(self):
        self.cfg.update(kr=self.var_kr.get(), us=self.var_us.get(), kr_n=self.var_kr_n.get(), ndx=self.var_ndx.get(),
                        mid=self.var_mid.get(), small=self.var_small.get(), top_n=self.var_topn.get(),
                        discover=self.var_disc.get(), use_cache=self.var_cache.get())
        return self.cfg

    def _on_close(self):
        ei.save_settings(self._collect())
        self.destroy()

    def save_csv(self):
        if self.res.empty:
            messagebox.showinfo("알림", "먼저 스캔하세요.")
            return
        d = filedialog.askdirectory(title="CSV 저장 폴더 선택")
        if not d:
            return
        stamp = dt.datetime.now().strftime("%Y%m%d_%H%M")
        df = enrich(self.res).drop(columns=["evidence", "negatives"], errors="ignore")
        df.to_csv(os.path.join(d, f"실적변곡점_{stamp}.csv"), index=False, encoding="utf-8-sig")
        ev = []
        for r in self.res.to_dict("records"):
            for e in r.get("evidence") or []:
                ev.append({"ticker": r["ticker"], "name": r.get("name"), **e})
        if ev:
            pd.DataFrame(ev).to_csv(os.path.join(d, f"실적변곡점_촉매근거_{stamp}.csv"), index=False, encoding="utf-8-sig")
        self.log(f"CSV 저장: {d}")

    def help(self):
        win = tk.Toplevel(self)
        win.title("도움말 — 미래 실적 변곡점 스크리너")
        t = tk.Text(win, width=118, height=46, wrap="word")
        t.insert("1.0", HELP)
        t.configure(state="disabled")
        t.pack(fill="both", expand=True, padx=8, pady=8)


HELP = """[무엇을 찾나] 이미 돈을 잘 버는 기업이 아니라, 앞으로 돈을 많이 벌 수밖에 없는 '구체적인 계기'가 있는데
시장이 그 규모를 과소평가하는 기업 — 예: GTA6 출시 6~12개월 전의 테이크투.
실적 변곡점 투자(미래 이익의 구조적 급증) + 촉매 투자(신제품·공장 가동·대형 계약 등)를 결합한 전략입니다.
CAN SLIM(이미 오르기 시작한 성장주)·실적 모멘텀(전망치가 오르는 종목)과 따로 운용하는 세 번째 전략입니다.

[총점 100 — 백테스트 전 초기 설계값]
 ① 미래 실적 개선 촉매 30 : 6~12개월 안에 실현될 구체적 사업 이벤트
    가장 강한 촉매 × 20 + 다른 유형의 두 번째 촉매 × 6 + 서로 다른 출처(공시·리포트·뉴스·내 입력) 2곳 이상 확인 4
    부정 신호(연기·취소·하향·해지 등) 1건당 -3 (최대 -6)
    근거 점수 = 유형 가중치 × 시점 가중치 × 규모 표현(금액·%·사상 최대 등 ×1.15) × 출처 가중치
    시점 가중치: 1~12개월 뒤 1.0 · 13~24개월 0.6 · 임박(1개월 안) 0.7 · 이미 지남 0.35 · 시점 불명 0.45
 ② 미래 이익 증가율 25 : 향후 4개 분기(NTM) EPS가 최근 4개 분기보다 +30%↑ 또는 흑자 전환 15 (비례)
    + 작년 → 내년(2년) 누적 EPS +60%↑ 또는 흑자 전환 10 (비례) · 적자 축소 4 · 애널리스트 3명 미만이면 절반
    NTM EPS = 올해 예상 × (남은 기간) + 내년 예상 × (경과 기간)  ← 회계연도 경과 비율로 가중
    최근 4개 분기 EPS = 실적 발표 이력(전망치와 같은 조정 EPS 기준)의 합. 없으면 GAAP, 국장은 네이버 분기 EPS
 ③ 주가 선반영 여부 25 :
    괴리 10 = 이익 증가율(흑자 전환은 100%) - 6개월 주가 상승률, +50%p에서 만점
       예) A: 이익 +80% · 주가 +10% → 괴리 +70%p(만점)   B: 이익 +40% · 주가 +70% → 괴리 -30%p(0점)
    상승 여력 10 = 적정가치(내년 EPS × 업종 중앙값 PER) 대비, +40%에서 만점
       업종 표본 5개 미만이면 섹터, 그것도 없으면 시장 중앙값. PER은 6~40배로 제한
       자기 PER이 업종의 40% 미만이면 '경기 정점·일회성 이익' 의심 → 여력 +100% 상한·점수 절반
    하락 위험 5 = 약세 시나리오(이익이 전망의 70% + 멀티플 20% 할인) 대비: 상승 여력 ÷ 하락 위험 ≥2 5점, ≥1 3점, ≥0.5 1점
 ④ 실적 전망치 변화 10 : 최근 90일 내년 EPS 상향 6(+15%에서 만점) + 올해 2 + 30일 하향 0건·상향 있음 2
 ⑤ 실적 실현 가능성 10 : 수주잔고(RPO)·계약부채(선수금·예약판매) 전년 대비 +15%↑ 4 / 국장은 최근 180일 공급계약 합계가
    매출의 30%↑ 4 · 10%↑ 2 + 매출 성장 10%↑ 3 + 재무(순현금 또는 부채비율 낮음 1.5, 잉여현금흐름 흑자 1.5)
 ※ 적자 기업이라는 이유로 제외하지 않고, 52주 신고가 근접 같은 주가 조건도 넣지 않았습니다.

[판정]
 🚀 변곡점 후보        : 총점 60↑ · 촉매 12↑ · 미래이익 12↑ · 선반영 10↑ · 현재가가 적정가치보다 낮음(상승 여력 > 0)
                        (나머지 조건은 맞는데 적정가치를 이미 넘었으면 ⚠ 선반영 큼)
 📉 전망치 하향 중     : 후보 조건은 맞지만 최근 30일 전망치가 꺾이는 중 — 향후 4개 분기 EPS 전망 -3% 이하,
                        또는 하향 3건↑·상향의 2배↑이면서 향후 4개 분기 전망이 오르지 않음
 💡 촉매 있음·전망 미반영 : 구체적 촉매는 있는데 전망치에 큰 이익 증가가 아직 안 잡힘 (시장이 과소평가 중일 수 있음 — 직접 추정 필요)
 🔎 촉매 확인 필요      : 숫자는 변곡점인데 공시·리포트에서 구체적 촉매를 못 찾음
 ⚠ 선반영 큼           : 이익 증가는 예상되지만 주가가 이미 많이 오름
 · 관찰 / － 전망치 없음

[🟢 최종 판단 — 무엇을 살지(변곡점) + 언제 살지(매수 구간)]
 🚀🟢 변곡점 · 지금 매수 구간 : 변곡점 후보이면서 실적 모멘텀 스크리너와 같은 매수 타이밍 조건을 모두 충족
   ① 추세: 주가 > 50일선 > 200일선  ② 단기 과열 아님(10일 +15%↓, 20일선 +10%↓)
   ③ 실적 발표(추정) 급등 직후·거래량 동반 급락 직후 아님
   ④ 매수 구간: 돌파형 = 베이스 피벗 거래량 동반 돌파 후 피벗~+5% / 눌림목형 = 50일선~+5% + 50일선 지지 유지
 🚀⏳ 변곡점 · 매수 구간 대기 : 후보이지만 지금은 매수 자리가 아님 — '매수 타이밍 사유'와 '매수 구간'(앞으로 살 자리) 참고
 손절가(차트) = 지지선(피벗·50일선) -3%, 단 매수가 대비 최대 -10% · 1차 매도 = 적정가치 · 재검토선(-25%)은 투자 논리 점검선
 ※ 매수 타이밍 조건은 실적 모멘텀 스크리너의 백테스트에서 평균 수익을 높이지는 못했고 손절만 줄였습니다(EARNINGS_MOMENTUM.md).
   📈 추적 탭에서 '🚀 변곡점 후보'와 '🚀🟢 변곡점+매수 구간'의 성과를 따로 비교하세요.

[2단계 계산]
 1단계: 전체 종목의 정량 점수(66점: 미래 이익·선반영·전망 변화·매출·재무)
 2단계: 시장별 정량 상위 N개 + 내 촉매 입력 종목 + 이벤트 탐색 종목만 공시·리포트·뉴스를 읽어 촉매·수주잔고 확인
 📡 이벤트 먼저 찾기: 최근 45일 SEC 공시 전문 검색('commercial launch', 'mass production', 'record backlog',
   'raises full-year guidance', 'FDA approval of', 'pre-orders' 등)과 증권사 리포트 제목(변곡·턴어라운드·신작·양산·수주·증설 등)
   → 유니버스 밖 종목도 조사 (미장은 시총 3억달러 미만 제외)

[촉매 데이터]
 미장: SEC 8-K/6-K 보도자료(실적 발표문·주주서한·신제품·계약 발표) 최근 150일 + XBRL 수주잔고(RPO)·계약부채
 국장: DART 공시 — 단일판매·공급계약(계약금액·매출액 대비 %·계약기간), 공급계약 해지(부정), 신규시설투자, 투자판단 주요경영사항
       + 네이버 증권 리포트(제목·요약, 최근 150일) + 그 회사 이름이 들어간 뉴스 제목
 내 입력: '📝 내 촉매 입력' 탭 — 직접 조사한 이벤트·예상 시점·영향(상/중/하)
 🤖 AI(선택): ⚙ 설정에서 Anthropic API 키를 넣으면 총점 상위 종목의 발췌문을 Claude가 읽고 촉매(유형·시점·영향·확신도·원문 인용)를
       구조화해 점수에 합칩니다. 비용이 들고(종목당 약 0.05~0.1달러, Opus 5.5 기준), AI도 틀릴 수 있습니다.

[한계 — 꼭 읽어 주세요]
 · 촉매는 키워드·날짜 표현으로 찾습니다. 오탐(엉뚱한 문장)·누락이 있으니 근거 원문을 반드시 확인하세요.
 · 사건이 알려졌다는 것과 주가에 충분히 반영됐다는 것은 별개입니다. 괴리·상승 여력·하락 위험을 함께 보세요.
 · 적정가치는 '내년 EPS × 업종 중앙값 PER'의 단순 추정입니다. 경기순환주(반도체 메모리·조선·해운·화학)는 이익 정점에서
   PER이 낮게 거래되는 게 정상이라 여력이 부풀려질 수 있습니다.
 · 과거 시점의 전망치·공시 촉매 데이터가 없어 이 점수 그대로의 백테스트는 불가능합니다.
   사후 검증(미장 S&P500·400, 2017~2025, 다음 4분기 이익을 맞혔다고 가정):
     실제 이익 변곡 종목 12개월 초과수익 +11.4%p (흑자 전환 +21.5%p, +100%↑ +17.2%p, 이익 감소 -10.9%p)
     → 큰 변곡을 미리 찾는 것은 가치가 큼. 단 '주가가 덜 오른 A형이 낫다'는 지지되지 않음
       (같은 이익 증가 폭에서 직전 6개월 +40%↑ 오른 B형이 더 좋았음 — 생존 편향 가능성 있음). 자세한 표는 EARNINGS_INFLECTION.md
 · 재검토선(-25%)은 기계적 손절가가 아니라 '투자 논리를 다시 점검할 선'입니다. 이 전략의 매도 신호는
   촉매 지연·취소, 전망치 하향, 적정가치 도달입니다('보유 시 점검' 칸).

데이터: Yahoo Finance(전망치·재무·주가), SEC EDGAR, DART, 네이버 증권. ※ 투자 참고용이며 투자 권유가 아닙니다."""


def selftest():
    try:
        import chart
        assert chart.open_window and ei.run_scan and cat.collect
        os.environ.setdefault("APPDATA", os.getcwd())
        a = App()
        a.after(1500, a.destroy)
        a.mainloop()
        with open("selftest_ei.log", "w", encoding="utf-8") as f:
            f.write("OK\n")
        os._exit(0)
    except Exception:  # noqa: BLE001
        with open("selftest_ei.log", "w", encoding="utf-8") as f:
            f.write(traceback.format_exc())
        os._exit(1)


if __name__ == "__main__":
    if "--auto" in sys.argv or "--auto-selftest" in sys.argv:      # 매일 자동 스캔 (창 없이)
        import autoscan as _auto
        os._exit(_auto.main("inflection", selftest="--auto-selftest" in sys.argv))
    if "--selftest" in sys.argv:
        selftest()
    App().mainloop()
