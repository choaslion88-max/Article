"""실적 스크리너 (실적 모멘텀 + 실적 변곡점 통합 · 국장 · 미장) — Tkinter GUI.

스캔 한 번으로 두 전략을 함께 계산한다 (earnscan).
  ⭐ 종합       : 두 전략의 판정을 나란히 — 둘 다 충족한 종목, 지금 매수 구간인 종목이 위로
  📊 실적 모멘텀 : AAII 5% 상향 · 모멘텀 점수 · 매수 등급 S·A·B·C  (em_app.MomentumPanel)
  🚀 실적 변곡점 : 미래 이익 변곡점 · 촉매 · 매수 타이밍           (ei_app.InflectionPanel)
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
import earnscan
import ei_app
import em_app
import es_search
import health
import inflection as ei
import uitable

APP_TITLE = "실적 스크리너 (실적 모멘텀 + 실적 변곡점 · 국장 · 미장)"
APP_KEY = "earnings"
IS_WIN = sys.platform.startswith("win")
FONT = ("Malgun Gothic", 10) if IS_WIN else ("TkDefaultFont", 10)

COMBO_COLS = [
    ("combo", "종합 판단", 250), ("market", "시장", 65), ("code", "코드", 80), ("name", "종목명", 170), ("price", "현재가", 90),
    ("ei_verdict", "변곡점 판정", 165), ("ei_score", "변곡점 총점", 85), ("grade", "모멘텀 등급", 85),
    ("em_score", "모멘텀 점수", 85), ("aaii_txt", "AAII", 60),
    ("timing", "매수 판단", 120), ("timing_reason", "매수 타이밍 사유", 330), ("method", "매수 방식", 130),
    ("zone_txt", "매수 구간", 150), ("stop", "손절가(차트)", 95), ("stop_pct", "손절폭", 65),
    ("fair_value", "적정가치", 95), ("upside", "상승 여력", 80), ("ntm_txt", "향후 4분기 EPS", 110),
    ("cat_summary", "핵심 촉매 (유형·시점·근거)", 420), ("fy1_rev30", "올해 전망 30일", 100), ("fy2_rev30", "내년 전망 30일", 100),
    ("rs", "RS", 45), ("ei_reason", "변곡점 판정 사유", 330), ("grade_reason", "모멘텀 등급 사유", 300),
    ("data_txt", "전망치 데이터 검증", 240), ("review_line", "재검토선(-25%)", 110), ("industry_txt", "업종", 180),
]
LEFT = {"combo", "name", "ei_verdict", "timing_reason", "method", "cat_summary", "ei_reason", "grade_reason", "data_txt",
        "industry_txt", "timing"}
PRICE = {"price", "stop", "fair_value", "review_line"}
PCT = {"upside", "stop_pct"}
PCT1 = {"fy1_rev30", "fy2_rev30"}


def _nan(v):
    return v is None or (isinstance(v, float) and pd.isna(v))


def fmt(key, row):
    v = row.get(key)
    if _nan(v):
        return "-"
    if key in PRICE:
        return f"{v:,.0f}" if row.get("market") != "US" and v >= 1000 else f"{v:,.2f}"
    if key in PCT:
        return f"{v * 100:+.0f}%"
    if key in PCT1:
        return f"{v * 100:+.1f}%"
    if key in ("ei_score", "em_score", "rs"):
        return f"{v:.0f}"
    return str(v)


def enrich(df: pd.DataFrame):
    if df is None or df.empty:
        return df
    df = df.copy()
    recs = df.to_dict("records")

    def zone(r):
        lo, hi = r.get("zone_lo"), r.get("zone_hi")
        if _nan(lo) or _nan(hi):
            return "-"
        f = (lambda v: f"{v:,.0f}") if (r.get("market") != "US" and lo >= 1000) else (lambda v: f"{v:,.2f}")
        return f"{f(lo)} ~ {f(hi)}"

    def ntm(r):
        if r.get("turnaround"):
            return "흑자 전환"
        g = r.get("ntm_growth")
        return "-" if _nan(g) else f"{g * 100:+.0f}%"

    def ind(r):
        a, b = r.get("industry"), r.get("sector")
        return " / ".join(x for x in (b, a) if isinstance(x, str) and x) or "-"
    df["zone_txt"] = [zone(r) for r in recs]
    df["ntm_txt"] = [ntm(r) for r in recs]
    df["industry_txt"] = [ind(r) for r in recs]
    df["aaii_txt"] = ["✔" if r.get("aaii") else "-" for r in recs]
    df["stop_pct"] = [(r["stop"] / r["price"] - 1) if not _nan(r.get("stop")) and not _nan(r.get("price")) and r["price"] > 0
                      and r.get("timing") == em.NOW_BUY else None for r in recs]
    return df


def combo_tag(r):
    c = str(r.get("combo", ""))
    if c == earnscan.BOTH_NOW:
        return "bothnow"
    if c == earnscan.BOTH_WAIT:
        return "both"
    if "🟢" in c:
        return "now"
    return "us" if r.get("market") == "US" else "kr"


class App(tk.Tk):
    def __init__(self):
        super().__init__()
        self.title(APP_TITLE)
        self.geometry("1480x920")
        self.option_add("*Font", FONT)
        style = ttk.Style(self)
        try:
            style.theme_use("vista" if IS_WIN else "clam")
        except tk.TclError:
            pass
        style.configure("Treeview", rowheight=24)
        self.q: queue.Queue = queue.Queue()
        self.prices: dict = {}
        self.bench: dict = {}
        self.busy = False
        self.out: dict | None = None
        self.combo = pd.DataFrame()
        self.rows: dict = {}
        self.health: list = []
        self.search_win = None
        self._build()
        self.protocol("WM_DELETE_WINDOW", self._on_close)
        self.after(100, self._poll)
        self.after(600, lambda: autoscan.startup_notice(APP_KEY, self.log, self))

    # ------------------------------------------------------------------ UI
    def _build(self):
        top = ttk.Frame(self, padding=(8, 8, 8, 2))
        top.pack(fill="x")
        prog = ttk.Frame(self, padding=(8, 2))
        prog.pack(fill="x")
        ttk.Label(prog, text="🔎 종목 검색").pack(side="left")
        self.var_find = tk.StringVar()
        self.ent_find = ttk.Entry(prog, textvariable=self.var_find, width=18)
        self.ent_find.pack(side="left", padx=(6, 2))
        self.ent_find.bind("<Return>", lambda e: self.open_search())
        ttk.Button(prog, text="찾기", width=5, command=self.open_search).pack(side="left", padx=(0, 12))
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
        self.nb.add(self._combo_tab(), text="  ⭐ 종합 (두 전략 함께)  ")
        self.mom = em_app.MomentumPanel(self.nb, self)
        self.inf = ei_app.InflectionPanel(self.nb, self)
        self.nb.add(self.mom, text="  📊 실적 모멘텀 (전망치 상향)  ")
        self.nb.add(self.inf, text="  🚀 실적 변곡점 (미래 이익·촉매)  ")

        c = self.inf.cfg                                   # 종목 범위는 변곡점 설정(중형·소형주 포함)을 기준으로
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
        use_cache = bool(c.get("use_cache", True)) and bool(self.mom.cfg.get("use_cache", True))
        self.var_cache = datacache.tk_controls(top, use_cache, self.log)
        autoscan.tk_button(top, APP_KEY, self.log, before_save=self.save_settings)

        self.menu = tk.Menu(self, tearoff=0)
        self.menu.add_command(label="📈 차트 보기", command=self._chart)
        self.menu.add_command(label="🔎 야후 애널리스트 전망 페이지", command=lambda: self._web("yahoo"))
        self.menu.add_command(label="🌐 네이버금융 / Finviz", command=lambda: self._web("home"))
        self.log("스캔 한 번으로 실적 모멘텀(전망치 상향)과 실적 변곡점(미래 이익·촉매)을 함께 계산합니다. "
                 "종목 더블클릭 = 차트·상세, 오른쪽 클릭 = 메뉴, 🔎 종목 검색(Ctrl+F) = 종목명·코드·초성으로 찾기.")
        self.log("※ 투자 참고용이며 투자 권유가 아닙니다. 점수·등급 기준은 검증된 값이 아니고, 촉매는 키워드로 찾으므로 원문을 확인하세요.")

    def _combo_tab(self):
        f = ttk.Frame(self.nb)
        ttk.Label(f, foreground="#444", padding=(6, 6, 6, 2), justify="left", text=(
            "⭐ 둘 다 충족 = 🚀 변곡점 후보이면서 모멘텀도 충족(AAII 5% 상향 충족 또는 모멘텀 점수 "
            f"{earnscan.MOM_OK_SCORE}점↑).  🟢 지금 매수 구간 = 추세·과열·매수 구간(돌파 / 50일선 눌림) 조건 충족.\n"
            "종합 판단은 두 전략의 판정을 묶어 보여 주는 표시이고 새로 검증한 점수가 아닙니다. "
            "'⭐ 둘 다 충족'은 추적 목록에 따로 기록되어 🚀 실적 변곡점 탭의 📈 추적에서 성과를 비교할 수 있습니다.")).pack(fill="x")
        frame = ttk.Frame(f)
        frame.pack(fill="both", expand=True)
        tree = ttk.Treeview(frame, columns=[c[0] for c in COMBO_COLS], show="headings")
        for key, title, w in COMBO_COLS:
            tree.heading(key, text=title, command=lambda k=key: self._sort(k, False))
            tree.column(key, width=w, minwidth=40, anchor="w" if key in LEFT else "center", stretch=False)
        ys = ttk.Scrollbar(frame, orient="vertical", command=tree.yview)
        xs = ttk.Scrollbar(frame, orient="horizontal", command=tree.xview)
        tree.configure(yscrollcommand=ys.set, xscrollcommand=xs.set)
        tree.grid(row=0, column=0, sticky="nsew")
        ys.grid(row=0, column=1, sticky="ns")
        xs.grid(row=1, column=0, sticky="ew")
        frame.rowconfigure(0, weight=1)
        frame.columnconfigure(0, weight=1)
        tree.tag_configure("bothnow", background="#9fe6a0", font=(FONT[0], 10, "bold"))
        tree.tag_configure("both", background="#c8f7c5", font=(FONT[0], 10, "bold"))
        tree.tag_configure("now", background="#dff5d8")
        tree.tag_configure("kr", background="#fff8f0")
        tree.tag_configure("us", background="#f0f6ff")
        tree.bind("<Double-1>", lambda e: self._chart())
        tree.bind("<Button-3>", self._popup)
        self.t_combo = tree
        return f

    def _sort(self, col, rev):
        tree = self.t_combo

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
        tree.heading(col, command=lambda: self._sort(col, not rev))

    def _fill_combo(self, combo):
        tree = self.t_combo
        tree.delete(*tree.get_children())
        self.rows = {}
        self.combo = combo if combo is not None else pd.DataFrame()
        if self.combo.empty:
            return
        recs = enrich(self.combo).to_dict("records")
        keys = [k for k, _, _ in COMBO_COLS]
        allvals = []
        for i, row in enumerate(recs):
            iid = f"r{i}"
            vals = [fmt(k, row) for k in keys]
            tree.insert("", "end", iid=iid, values=vals, tags=(combo_tag(row),))
            self.rows[iid] = row
            allvals.append(vals)
        if not hasattr(self, "_font"):
            self._font = tkfont.Font(family=FONT[0], size=10, weight="bold")
        uitable.autosize(tree, COMBO_COLS, allvals, self._font, floor=lambda key, w: w if key in LEFT else 40, cap=520)

    # ------------------------------------------------------------------ 종합 탭: 메뉴·차트
    def _sel(self):
        s = self.t_combo.selection()
        return self.rows.get(s[0]) if s else None

    def _popup(self, e):
        iid = self.t_combo.identify_row(e.y)
        if not iid or iid not in self.rows:
            return
        self.t_combo.selection_set(iid)
        self.menu.tk_popup(e.x_root, e.y_root)

    def _web(self, kind):
        r = self._sel()
        if not r:
            return
        t = str(r.get("ticker"))
        if kind == "yahoo":
            webbrowser.open(f"https://finance.yahoo.com/quote/{t}/analysis")
        elif r.get("market") == "US":
            webbrowser.open(f"https://finviz.com/quote.ashx?t={t}")
        else:
            webbrowser.open(f"https://finance.naver.com/item/main.naver?code={t[:6]}")

    def _chart(self):
        self._chart_row(self._sel())

    def _chart_row(self, r):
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
            now = r.get("timing") == em.NOW_BUY
            info = {"title": f"{r.get('name', t)} ({t}) — {r.get('combo')}  {r.get('method') or ''}",
                    "stop": r.get("stop") if now and not _nan(r.get("stop")) else None, "entry_basis": "매수가",
                    "stop_label": fmt("stop_pct", r) if now else None,
                    "pivot": r.get("zone_lo") if str(r.get("method", "")).startswith("돌파") and not _nan(r.get("zone_lo")) else None,
                    "lines": [(r.get("fair_value"), "#8e44ad", ":", "적정가치(내년 EPS×업종 PER)"),
                              (r.get("review_line"), "#7f8c8d", "-.", "재검토선(-25%)")],
                    "legend_note": "   빨간 점선 = 차트 손절가 · 보라 점선 = 적정가치 · 회색 = 재검토선(-25%) · 화면 범위 밖 가격선은 생략"}
            info["lines"] = [x for x in info["lines"] if not _nan(x[0])]
            chart.open_window(self, df, info, self.bench.get("US" if mk == "US" else mk))
        except Exception:  # noqa: BLE001
            messagebox.showerror("차트 오류", traceback.format_exc())

    # ------------------------------------------------------------------ 🔎 종목 검색
    def open_search(self, query=None):
        """검색 창을 연다(이미 열려 있으면 그 창에서 다시 찾는다)."""
        q = self.var_find.get().strip() if query is None else query
        if self.search_win is not None and self.search_win.winfo_exists():
            self.search_win.set_query(q)
            self.search_win.lift()
            self.search_win.entry.focus_set()
        else:
            self.search_win = es_search.SearchWindow(self, q)
        return self.search_win

    def search_index(self):
        """검색용 종목 한 줄 목록 — 결과가 바뀔 때만 다시 만든다."""
        out = self.out
        key = None if out is None else (id(out["em"]), id(out["ei"]), id(out["combo"]))
        if getattr(self, "_idx_key", ()) != key:
            self._idx, self._idx_key = earnscan.index(out), key
        return self._idx

    def chart_ticker(self, ticker):
        if self.out is not None:
            self._chart_row(earnscan.brief(ticker, self.out))

    def show_in_table(self, where, ticker):
        """검색한 종목을 결과 표에서 골라 보여 준다. where = combo | em | ei"""
        ok = False
        if where == "combo":
            iid = next((k for k, r in self.rows.items() if r.get("ticker") == ticker), None)
            if iid:
                self.nb.select(0)
                self.t_combo.selection_set(iid)
                self.t_combo.focus(iid)
                self.t_combo.see(iid)
                ok = True
        elif where == "em":
            ok = self.mom.focus_ticker(ticker)
            if ok:
                self.nb.select(self.mom)
        elif where == "ei":
            ok = self.inf.focus_ticker(ticker)
            if ok:
                self.nb.select(self.inf)
        if ok:
            self.lift()
        else:
            self.log(f"{ticker}: 그 표에는 없는 종목입니다.")
        return ok

    def lookup(self, stock, done=None):
        """스캔 결과에 없는 종목 하나를 지금 조회해 결과 표에 넣는다. 시작했으면 True. done(성공 여부, 안내 문구)"""
        if self.out is None:
            messagebox.showinfo("알림", "먼저 '▶ 스캔 시작'을 한 번 하세요.\n\nRS·업종 PER·적정가치는 다른 종목과 비교해 정하므로 "
                                "비교할 스캔 결과가 있어야 합니다.", parent=self.search_win or self)
            return False
        if self.busy:
            messagebox.showinfo("알림", "스캔(또는 다른 종목 조회)이 진행 중입니다. 끝난 뒤 다시 눌러 주세요.",
                                parent=self.search_win or self)
            return False
        self.busy = True
        self.btn.configure(state="disabled")
        ce, ci = self.save_settings()
        out = self.out
        label = stock.get("name") or stock["ticker"]
        self.plabel.configure(text=f"{label} 조회 중…")
        self.log(f"🔎 {label} ({stock['ticker']}) — 이 종목만 조회합니다 (가격 · 전망치 · 공시).")

        def work():
            log = lambda m: self.q.put(("log", m))  # noqa: E731
            try:
                patch, msg = earnscan.lookup(stock, out, dict(ce), dict(ci), log=log)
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

    def _refresh_tables(self):
        """self.out 으로 세 탭의 표를 다시 채운다 (안내 창 없이)."""
        out = self.out
        self.prices, self.bench = out["prices"], out["bench"]
        self.mom.show(out["em"], None, out["top"])
        self.inf.show(out["ei"])
        self._fill_combo(out["combo"])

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

    # ------------------------------------------------------------------ 설정
    def save_settings(self):
        """화면 값을 두 전략의 설정 파일에 저장한다 (자동 스캔도 이 값을 쓴다). 반환 (모멘텀 cfg, 변곡점 cfg)."""
        shared = dict(kr=self.var_kr.get(), us=self.var_us.get(), kr_n=self.var_kr_n.get(), ndx=self.var_ndx.get(),
                      use_cache=self.var_cache.get())
        ce, ci = self.mom.collect(), self.inf.collect()
        ce.update(shared)
        ci.update(shared, mid=self.var_mid.get(), small=self.var_small.get())
        em.save_settings(ce)
        ei.save_settings(ci)
        return ce, ci

    def _on_close(self):
        try:
            self.save_settings()
        finally:
            self.destroy()

    # ------------------------------------------------------------------ 스캔
    def start(self):
        if not (self.var_kr.get() or self.var_us.get()):
            messagebox.showwarning("알림", "국장 또는 미장을 하나 이상 선택하세요.")
            return
        if self.busy:
            return
        self.busy = True
        self.btn.configure(state="disabled")
        ce, ci = self.save_settings()
        threading.Thread(target=self._worker, args=(dict(ce), dict(ci)), daemon=True).start()

    def _worker(self, ce, ci):
        log = lambda m: self.q.put(("log", m))  # noqa: E731
        prog = lambda label, a, b: self.q.put(("prog", (label, a, b)))  # noqa: E731
        try:
            out = earnscan.scan_all(ce, ci, log=log, progress=prog)
            datacache.finish_log(log)
            self.q.put(("done", out))
        except Exception:  # noqa: BLE001
            self.q.put(("error", traceback.format_exc()))

    def _show(self, out):
        self.out = out
        self.prices, self.bench, self.health = out["prices"], out["bench"], out.get("warnings") or []
        st1, sum1, _ = self.mom.show(out["em"], out.get("val"), out["top"])
        st2, sum2, _ = self.inf.show(out["ei"])
        self._fill_combo(out["combo"])
        c = self.combo["combo"] if not self.combo.empty else pd.Series(dtype=str)
        n_both, n_now = int(c.isin([earnscan.BOTH_NOW, earnscan.BOTH_WAIT]).sum()), int((c == earnscan.BOTH_NOW).sum())
        hw = self.health
        self.log(f"결과 — ⭐ 둘 다 충족 {n_both}(🟢 {n_now}) | 변곡점 {st2} | 모멘텀 {st1}")
        self._idle(f"완료: ⭐ 둘 다 {n_both}(🟢 {n_now})" + (f" · ⚠ 데이터 경고 {len(hw)}" if hw else "")
                   + " — 자세한 수는 아래 로그")
        self.nb.select(0)
        msg = (health.text(hw) + "\n\n") if hw else ""
        msg += f"⭐ 두 전략 모두 충족 {n_both}종목 (그중 🟢 지금 매수 구간 {n_now})"
        top = enrich(self.combo).head(14).to_dict("records") if not self.combo.empty else []
        if top:
            msg += "\n\n" + "\n".join(
                f"{r['combo']}\n    [{r['market']}] {r['name']} ({r['code']})  변곡점 {r['ei_verdict']} {fmt('ei_score', r)}"
                f" · 모멘텀 등급 {r['grade']} {fmt('em_score', r)}점"
                + (f" · 매수 구간 {r['zone_txt']} · 손절 {fmt('stop', r)}" if r.get("timing") == em.NOW_BUY else "")
                for r in top)
        msg += f"\n\n{sum2}\n{sum1}"
        e = out["em"]
        nf = int(e["fetch_failed"].sum()) if e is not None and not e.empty and "fetch_failed" in e else 0
        if nf:
            names = ", ".join(str(x) for x in e[e["fetch_failed"]]["name"].head(8))
            msg += (f"\n\n⚠ Yahoo 요청 제한 등으로 전망치를 받지 못한 종목 {nf}개는 판정에서 빠졌습니다 ({names}"
                    f"{' …' if nf > 8 else ''}). 몇 분 뒤 다시 스캔하면 받은 종목은 건너뛰고 실패한 종목만 이어서 받습니다.")
        warns = getattr(self.mom, "warns", None)
        if warns:
            msg += "\n\n⚠ 분산 점검 (모멘텀 매수 가능 종목)\n" + "\n".join("• " + w for w in warns[:4])
        msg += ("\n\n※ '종합'은 두 판정을 나란히 보여 주는 표시입니다. 자세한 근거는 📊·🚀 탭을 보세요."
                "\n※ 후보는 '사라'가 아니라 조사할 종목입니다. 촉매 원문과 전망치 추이를 직접 확인하세요.")
        messagebox.showinfo("스캔 결과", msg)
        if self.search_win is not None and self.search_win.winfo_exists():
            self.search_win.search()                              # 열려 있는 검색 창도 새 결과로

    def momentum_changed(self, em_res, status):
        """모멘텀 탭에서 '조건 다시 적용'을 눌렀을 때 — 종합 표를 새 등급으로 다시 만든다."""
        if self.out is None:
            return
        self.out["em"] = em_res
        self.out["combo"] = earnscan.combine(em_res, self.out["ei"])
        self._fill_combo(self.out["combo"])
        self.plabel.configure(text=f"조건 다시 적용: 모멘텀 {status}")

    # ------------------------------------------------------------------ 저장·도움말
    def save_csv(self):
        if self.out is None:
            messagebox.showinfo("알림", "먼저 스캔하세요.")
            return
        d = filedialog.askdirectory(title="CSV 저장 폴더 선택")
        if not d:
            return
        stamp = dt.datetime.now().strftime("%Y%m%d_%H%M")
        if not self.combo.empty:
            enrich(self.combo).drop(columns=["_o"], errors="ignore").to_csv(
                os.path.join(d, f"실적스크리너_종합_{stamp}.csv"), index=False, encoding="utf-8-sig")
        self.mom.save_csv(d, stamp)
        self.inf.save_csv(d, stamp)
        self.log(f"CSV 저장: {d} (종합 · 실적모멘텀 · 실적변곡점 · 촉매근거)")

    def help(self):
        win = tk.Toplevel(self)
        win.title("도움말 — 실적 스크리너")
        nb = ttk.Notebook(win)
        nb.pack(fill="both", expand=True, padx=8, pady=8)
        for title, text in (("⭐ 종합·공통", HELP), ("📊 실적 모멘텀", em_app.HELP), ("🚀 실적 변곡점", ei_app.HELP)):
            t = tk.Text(nb, width=118, height=44, wrap="word")
            t.insert("1.0", text)
            t.configure(state="disabled")
            nb.add(t, text=f"  {title}  ")


HELP = f"""[이 프로그램] 실적 모멘텀 스크리너와 실적 변곡점 스크리너를 하나로 합친 프로그램입니다.
 '▶ 스캔 시작' 한 번으로 같은 종목 목록·가격·애널리스트 전망치를 한 번만 받아 두 전략을 함께 계산합니다.

 📊 실적 모멘텀 : 애널리스트 EPS 전망치가 빠르게 오르는 종목 (AAII '전망치 5% 상향' + 모멘텀 점수 + 매수 등급 S·A·B·C)
 🚀 실적 변곡점 : 앞으로 이익이 급증할 구체적 계기(촉매)가 있는데 주가가 덜 반영한 종목 + 매수 타이밍
 ⭐ 종합       : 두 판정을 종목별로 나란히 놓은 표

[⭐ 종합 판단 — 위에서부터 차례로]
 {earnscan.BOTH_NOW}  : 🚀 변곡점 후보 + 모멘텀 충족 + 지금 매수 구간
 {earnscan.BOTH_WAIT}  : 🚀 변곡점 후보 + 모멘텀 충족, 매수 구간은 아직
 {earnscan.INF_NOW}      : 변곡점 후보만 충족, 지금 매수 구간
 📊🟢 모멘텀 등급 S·A·B · 지금 매수 구간 : 모멘텀만 충족 (등급 S·A·B는 매수 구간일 때만 나옴)
 {earnscan.INF_WAIT}      : 변곡점 후보만 충족, 매수 구간 대기
 📊 모멘텀 후보 (등급 C·대기)     : 모멘텀 후보이지만 추가 검토 필요 또는 매수 구간 대기
 {earnscan.IDEA}       : 구체적 촉매는 있는데 전망치에 아직 안 잡힘

 · '모멘텀 충족' = AAII 5% 상향 조건 충족 또는 모멘텀 점수 {earnscan.MOM_OK_SCORE}점 이상
 · '지금 매수 구간' = 주가 > 50일선 > 200일선, 단기 과열 아님, 실적 발표(추정) 급등·급락 직후 아님,
                      돌파형(피벗~+5%) 또는 눌림목형(50일선~+5%, 50일선 지지 유지)
 · 종합 판단은 두 판정을 묶어 보여 주는 표시입니다. 새 점수가 아니고 검증된 기준도 아닙니다.
   '⭐ 둘 다 충족' 종목은 추적 목록에 따로 기록됩니다 → 🚀 실적 변곡점 탭의 📈 추적에서 성과 비교.
 · 후보는 "지금 사라"가 아니라 조사할 종목입니다. 촉매 원문, 전망치 추이, 애널리스트 수를 직접 확인하세요.

[종목 범위] 상단에서 국장(시총 상위 N)·미장(S&P500, +나스닥100, +중형주 S&P400, +소형주 S&P600)을 고릅니다.
 두 전략이 같은 목록을 씁니다. 변곡점의 '📡 이벤트 먼저 찾기'로 추가된 목록 밖 종목은 변곡점에만 나옵니다.

[🔎 종목 검색] 상단 검색창(Ctrl+F)에 종목명·코드·티커·초성을 넣고 Enter.
 · 찾는 방법: 종목명 일부(삼성, 전자) · 국장 종목코드(005930) · 미장 티커(NVDA, BRK.B) · 영문 회사명(nvidia) · 초성(ㅅㅅㅈㅈ)
   미장 종목은 한글 이름(엔비디아)으로는 찾지 못합니다.
 · 스캔 결과에 있는 종목: ⭐ 종합 판단, 🚀 변곡점 판정·사유, 📊 모멘텀 등급·점수·AAII 미충족 사유, ⏱ 매수 타이밍을 한 화면에 보여 줍니다.
   ⭐ 종합 표에 없는 종목(두 전략 모두 후보가 아닌 종목)도 "왜 후보가 아닌지"를 여기서 볼 수 있습니다.
   아래 버튼으로 차트를 열거나 각 탭의 표에서 그 종목 줄로 바로 갈 수 있습니다.
 · 스캔 결과에 없는 종목('스캔 밖'): '🔄 이 종목 지금 조회'를 누르면 그 종목만 받아서 두 전략으로 판정합니다(보통 10초~1분).
   RS·업종 PER·적정가치처럼 다른 종목과 비교하는 값은 이번에 스캔한 종목들과 견주어 계산하므로, 먼저 스캔을 한 번 해야 합니다.
   같은 시장 종목을 30개 이상 스캔하지 않았으면 RS는 비워 둡니다(예: 국장만 스캔하고 미장 종목 조회).
   조회한 종목은 결과 표에 들어가지만 추적 목록·스냅샷에는 기록하지 않고, 다음 전체 스캔 때는 다시 빠집니다.
 · 전체 종목 목록 = 국장 전 종목(보통주) + 미장 S&P500·나스닥100·S&P400·S&P600. 그 밖의 미장 종목(예: TSM)은 티커를 그대로 넣으면 조회합니다.
   우선주·ETF·스팩·리츠는 목록에서 제외돼 있습니다.

[속도] 종목당 Yahoo 요청 1번으로 전망치·실적 이력·기업 정보를 함께 받습니다(미장은 손익계산서 2번 추가, 분기마다 한 번).
 받은 데이터는 저장해 두고 재사용합니다 ('저장 데이터 재사용' 체크, 🗑 비우기).

[⏰ 자동 스캔] 매일 같은 시각에 창 없이 스캔해 스냅샷·추적 기록을 쌓습니다. 화면에서 마지막으로 저장한 설정을 씁니다.
[🚨 데이터 이상 경고] 국장 목록 1위가 삼성전자가 아니거나, 가격·전망치를 못 받은 비율이 높으면 결과 창 맨 위에 경고합니다.

각 전략의 점수·판정 기준은 옆 탭(📊 실적 모멘텀 / 🚀 실적 변곡점)을 보세요.
※ 투자 참고용이며 투자 권유가 아닙니다."""


def selftest():
    """빌드된 exe 가 실제 Windows 에서 뜨는지 CI 에서 확인: 창 생성 → 가짜 결과로 세 탭 채우기 → 종료."""
    try:
        import chart
        import numpy as np
        assert chart.open_window and em.score and ei.run_scan and earnscan.combine
        os.environ.setdefault("APPDATA", os.getcwd())
        a = App()

        def fill():
            idx = pd.bdate_range(end="2026-11-27", periods=300)
            c = np.linspace(60, 100, 300)
            px = pd.DataFrame({"Open": c, "High": c * 1.01, "Low": c * 0.99, "Close": c, "Volume": 1e6}, index=idx)
            uni = [{"ticker": f"T{k}", "code": f"T{k}", "name": f"테스트{k}", "market": "US"} for k in range(6)]
            f_em = lambda items, progress=None: {u["ticker"]: {  # noqa: E731
                "ticker": u["ticker"], "fy1_eps": 5.5, "fy1_eps_30d": 5.0, "fy2_eps": 6.6, "fy2_eps_30d": 6.0, "fy1_up30": 5,
                "fy1_down30": 0, "fy2_up30": 5, "fy2_down30": 0, "fy1_analysts": 10, "fy2_analysts": 10, "q_growth": 0.3,
                "surprise_last": 0.12, "surprise_beats": 4, "fcf": 1e9, "de_ratio": 50.0, "sector": "Tech"} for u in items}
            f_ei = lambda items, progress=None: {u["ticker"]: {  # noqa: E731
                "ticker": u["ticker"], "fy0_eps": 1.0, "fy1_eps": 2.0, "fy2_eps": 3.5 + k, "ttm_eps": 1.2, "fy2_eps_90d": 3.0,
                "fy1_eps_90d": 1.8, "fy1_analysts": 10, "fy2_analysts": 10, "industry": "X", "sector": "Tech"}
                for k, u in enumerate(items)}
            em_res, ei_res, prices, combo = earnscan.run(
                uni, top=5, top_n=3, manual=[], prices={u["ticker"]: px for u in uni}, fetch_em=f_em, fetch_ei=f_ei,
                markets={"US"}, log=lambda m: None, today=dt.date(2026, 11, 30),
                collect_fn=lambda r, **k: {"cat_points": 22.0, "cat_summary": "[신제품] 자체 점검", "evidence": [],
                                           "negatives": [], "cat_neg": "-"})
            a.prices = prices
            a.mom.show(em_res, em.validate(em_res, prices, {}), 5)
            a.inf.show(ei_res)
            a._fill_combo(combo)
            assert len(a.t_combo.get_children()) > 0 and len(a.mom.t_all.get_children()) == 6
            # 🔎 종목 검색: 스캔 결과에서 찾기 → 상세 → 표에서 보기 → 스캔에 없는 종목 한 개 조회
            a.out = {"em": em_res, "ei": ei_res, "prices": prices, "bench": {}, "combo": combo, "universe": uni, "top": 5}
            earnscan._listing[:] = uni + [{"ticker": "NEW", "code": "NEW", "name": "새종목", "market": "US"}]
            w = a.open_search("ㅌㅅㅌ3")                                        # 초성 + 숫자
            kids = w.tree.get_children()
            assert len(kids) == 1 and w.items[kids[0]]["ticker"] == "T3", [w.items[k]["ticker"] for k in kids]
            w._selected()
            assert "종합 판단" in w.txt.get("1.0", "end") and "실적 모멘텀" in w.txt.get("1.0", "end")
            assert a.show_in_table("em", "T3") and a.show_in_table("ei", "T3")
            assert a.mom.rowdata[a.mom.t_all][a.mom.t_all.selection()[0]]["ticker"] == "T3"
            patch, msg = earnscan.lookup({"ticker": "NEW", "name": "새종목", "market": "US"}, a.out, {"top": 5}, {},
                                         log=lambda m: None, fetch_em=f_em, fetch_ei=f_ei, manual=[],
                                         prices={"NEW": px}, today=dt.date(2026, 11, 30),
                                         collect_fn=lambda r, **k: {"cat_points": 22.0, "cat_summary": "[신제품] 자체 점검",
                                                                    "evidence": [], "negatives": [], "cat_neg": "-"})
            assert patch is not None, msg
            a._lookup_done(a.out, patch, msg, None)
            assert len(a.mom.t_all.get_children()) == 7 and a.show_in_table("em", "NEW")
            w.set_query("새종목")
            kids = w.tree.get_children()
            assert len(kids) == 1 and w.items[kids[0]]["looked_up"], [w.items[k] for k in kids]
            w._selected()
            assert "검색으로 따로 조회한 종목" in w.txt.get("1.0", "end")
            w._chart()
        errs = []

        def safe_fill():
            try:
                fill()
            except Exception:  # noqa: BLE001  (Tk 콜백 안의 오류는 밖으로 안 나오므로 직접 잡는다)
                errs.append(traceback.format_exc())
        a.after(400, safe_fill)
        a.after(2500, a.destroy)
        a.mainloop()
        if errs:
            raise RuntimeError(errs[0])
        with open("selftest_es.log", "w", encoding="utf-8") as f:
            f.write("OK\n")
        os._exit(0)
    except Exception:  # noqa: BLE001
        with open("selftest_es.log", "w", encoding="utf-8") as f:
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
