"""CAN SLIM 종목 추천기 (국장 / 미장) - Tkinter GUI."""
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

import buypoint
import screener
import session
import settings
import universe

APP_TITLE = "CAN SLIM 종목 추천기 (국장 · 미장)"
IS_WIN = sys.platform.startswith("win")
FONT = ("Malgun Gothic", 10) if IS_WIN else ("TkDefaultFont", 10)
WATCH_STATUSES = ("피벗 근접", "돌파(거래량 부족)", "매수 구간")

BUY_COLS = [
    ("rank", "순위", 45), ("market", "시장", 65), ("code", "코드", 80), ("name", "종목명", 150),
    ("action", "판단", 200), ("bp_status", "상태", 110), ("price", "현재가", 90),
    ("pivot", "매수기준가(피벗)", 115), ("buy_hi", "매수 상한(+5%)", 110), ("ext", "피벗 대비", 75),
    ("bo_vol", "돌파 거래량", 90), ("rs", "RS", 45), ("rs_line", "RS선", 60),
    ("stop", "손절가(-7%)", 95), ("target", "1차 목표(+20%)", 105),
    ("base_weeks", "베이스(주)", 75), ("base_depth", "베이스 깊이", 80), ("score", "점수", 55),
    ("source", "출처", 110),
]
WATCH_COLS = [
    ("market", "시장", 65), ("code", "코드", 80), ("name", "종목명", 150), ("action", "판단", 200),
    ("bp_status", "상태", 110), ("price", "현재가", 90), ("pivot", "매수기준가(피벗)", 115),
    ("ext", "피벗 대비", 75), ("bo_vol", "돌파 거래량", 90), ("rs", "RS", 45), ("rs_line", "RS선", 60),
    ("stop", "손절가(-7%)", 95), ("target", "1차 목표(+20%)", 105), ("score", "점수", 55),
    ("C", "C", 30), ("A", "A", 30), ("N", "N", 30), ("L", "L", 30), ("M", "M", 30),
    ("q_growth", "분기EPS%", 80), ("a_growth", "연EPS%", 70),
]
LEADER_COLS = [
    ("rank", "순위", 45), ("market", "시장", 65), ("code", "코드", 80), ("name", "종목명", 170),
    ("price", "현재가", 90), ("score", "점수", 55),
    ("C", "C", 30), ("A", "A", 30), ("N", "N", 30), ("S", "S", 30), ("L", "L", 30),
    ("I", "I", 30), ("M", "M", 30),
    ("q_growth", "분기EPS%", 80), ("a_growth", "연EPS%", 70), ("eps_est_growth", "EPS전망%", 75),
    ("rev_growth", "매출%", 65), ("rs", "RS", 45), ("rs_line", "RS선", 60),
    ("from_high", "고점대비", 75), ("ud_ratio", "업/다운볼륨", 85),
    ("inst", "기관·외인%", 75), ("flow_days", "외인·기관 순매수일", 120), ("sector", "업종", 120),
    ("action", "매수 판단", 200),
]
TURN_COLS = [
    ("rank", "순위", 45), ("market", "시장", 65), ("code", "코드", 80), ("name", "종목명", 170),
    ("price", "현재가", 90), ("score", "점수", 55),
    ("rs", "RS", 45), ("rs_chg", "RS변화", 60), ("q_growth", "분기EPS%", 80),
    ("from_high", "고점대비", 75), ("from_low", "저점대비", 75), ("vol_surge", "거래량배수", 80),
    ("action", "매수 판단", 200), ("signals", "발생 신호", 420),
]
BT_SUM_COLS = [
    ("조건", "조건", 330), ("신호 수", "신호 수", 65), ("승률", "승률", 65), ("평균 수익", "평균 수익", 75),
    ("중앙값", "중앙값", 65), ("익절 도달", "익절 도달", 75), ("손절", "손절", 65),
    ("평균 보유일", "평균 보유일", 80), ("같은기간 지수", "같은기간 지수", 95), ("초과수익", "초과수익(종목-지수)", 130),
]
BT_TRADE_COLS = [
    ("date", "진입일", 90), ("market", "시장", 65), ("code", "코드", 80), ("name", "종목명", 150),
    ("entry", "진입가", 90), ("exit", "청산가", 90), ("ret", "수익률", 70), ("reason", "청산 사유", 80),
    ("days", "보유일", 55), ("rs", "RS", 45), ("market_ok", "시장OK", 60), ("trend_ok", "상승추세", 70),
    ("vol_ratio", "돌파 거래량", 85), ("bench_ret", "같은기간 지수", 95), ("exit_date", "청산일", 90),
]

PCT0 = {"q_growth", "a_growth", "rev_growth", "eps_est_growth", "from_high", "from_low", "ext", "base_depth"}
PRICE = {"price", "pivot", "buy_hi", "stop", "target", "entry", "exit"}


def _isnan(v):
    return v is None or (isinstance(v, float) and pd.isna(v))


def fmt(key, v, market=""):
    if _isnan(v):
        return "-"
    if key in PCT0:
        return f"{v * 100:+.0f}%"
    if key == "inst":
        return f"{v * 100:.0f}%"
    if key in ("ret", "bench_ret"):
        return f"{v * 100:+.1f}%"
    if key in PRICE:
        return f"{v:,.0f}" if market != "US" else f"{v:,.2f}"
    if key in ("ud_ratio", "vol_surge", "bo_vol", "vol_ratio"):
        return f"{v:.2f}"
    if key == "base_weeks":
        return f"{v:.0f}"
    if key in ("rs", "rs_chg", "rank", "days"):
        return f"{int(v)}"
    if key in ("market_ok", "trend_ok"):
        return "O" if v else "X"
    if key in ("date", "exit_date"):
        return pd.Timestamp(v).strftime("%Y-%m-%d")
    return str(v)


def fmt_bt(key, v):
    if _isnan(v):
        return "-"
    if key in ("승률", "익절 도달", "손절"):
        return f"{v * 100:.1f}%"
    if key in ("평균 수익", "중앙값", "같은기간 지수", "초과수익"):
        return f"{v * 100:+.1f}%"
    if key == "평균 보유일":
        return f"{v:.0f}일"
    if key == "신호 수":
        return f"{int(v)}"
    return str(v)


def _concat(dfs):
    dfs = [d for d in dfs if d is not None and not d.empty]
    return pd.concat(dfs, ignore_index=True) if dfs else pd.DataFrame()


class App(tk.Tk):
    def __init__(self):
        super().__init__()
        self.cfg = settings.load()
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
        self.results = {"buy": pd.DataFrame(), "leaders": pd.DataFrame(), "turn": pd.DataFrame(),
                        "watch": pd.DataFrame()}
        self.prices: dict = {}           # 최근 스캔/감시의 2년 일봉
        self.bench: dict | None = None
        self.bt: dict = {}               # 백테스트 결과 (summary, trades, prices, bench)
        self.rowdata: dict = {}          # tree → {iid: row dict}
        self.kr_names: dict = {}         # 코드 → (이름, 시장)
        self.busy = False
        self.monitor_job = None
        self._build()
        self.protocol("WM_DELETE_WINDOW", self._on_close)
        self.after(100, self._poll)
        if self.cfg["watchlist"]:
            self._refill_watch()

    # ================================================================== UI
    def _build(self):
        c = self.cfg
        top = ttk.Frame(self, padding=(8, 8, 8, 2))
        top.pack(fill="x")
        self.var_kr = tk.BooleanVar(value=c["kr"])
        self.var_us = tk.BooleanVar(value=c["us"])
        ttk.Checkbutton(top, text="국장 (KOSPI·KOSDAQ)", variable=self.var_kr).pack(side="left")
        ttk.Label(top, text=" 시총 상위").pack(side="left")
        self.var_kr_n = tk.StringVar(value=c["kr_n"])
        ttk.Combobox(top, textvariable=self.var_kr_n, values=["100", "300", "500", "1000", "2000"],
                     width=6, state="readonly").pack(side="left")
        ttk.Label(top, text="종목   ").pack(side="left")
        ttk.Checkbutton(top, text="미장 (S&P500", variable=self.var_us).pack(side="left")
        self.var_ndx = tk.BooleanVar(value=c["ndx"])
        ttk.Checkbutton(top, text="+ 나스닥100)", variable=self.var_ndx).pack(side="left")
        ttk.Label(top, text="    결과 개수").pack(side="left")
        self.var_top = tk.StringVar(value=c["top"])
        ttk.Combobox(top, textvariable=self.var_top, values=["10", "20", "30", "50", "100"],
                     width=5, state="readonly").pack(side="left")
        self.btn = ttk.Button(top, text="▶ 스캔 시작", command=self.start)
        self.btn.pack(side="left", padx=12)
        ttk.Button(top, text="CSV 저장", command=self.save_csv).pack(side="left")
        ttk.Button(top, text="도움말", command=self.help).pack(side="left", padx=6)

        row2 = ttk.Frame(self, padding=(8, 2))
        row2.pack(fill="x")
        self.var_mon = tk.BooleanVar(value=False)
        ttk.Checkbutton(row2, text="⏱ 실시간 감시 (장중 자동 재확인 → '지금 매수!' 전환 시 알림)",
                        variable=self.var_mon, command=self._toggle_monitor).pack(side="left")
        self.var_mon_min = tk.StringVar(value=c["monitor_min"])
        ttk.Combobox(row2, textvariable=self.var_mon_min, values=["3", "5", "10", "15", "30"],
                     width=4, state="readonly").pack(side="left", padx=(6, 0))
        ttk.Label(row2, text="분마다").pack(side="left")
        self.mon_label = ttk.Label(row2, text="", foreground="#7d3c98")
        self.mon_label.pack(side="left", padx=10)
        ttk.Label(row2, text="⭐ 관심종목 추가 (코드/티커):").pack(side="left", padx=(30, 4))
        self.var_add = tk.StringVar()
        ent = ttk.Entry(row2, textvariable=self.var_add, width=12)
        ent.pack(side="left")
        ent.bind("<Return>", lambda e: self.add_watch_input())
        ttk.Button(row2, text="추가", command=self.add_watch_input).pack(side="left", padx=4)

        self.mkt = ttk.Label(self, text="시장 방향(M): 스캔 후 표시", padding=(8, 2), foreground="#1a5fb4")
        self.mkt.pack(fill="x")

        prog = ttk.Frame(self, padding=(8, 2))
        prog.pack(fill="x")
        self.pbar = ttk.Progressbar(prog, mode="determinate")
        self.pbar.pack(side="left", fill="x", expand=True)
        self.plabel = ttk.Label(prog, text="대기 중", width=34)
        self.plabel.pack(side="left", padx=6)

        self.nb = ttk.Notebook(self)
        self.nb.pack(fill="both", expand=True, padx=8, pady=4)
        self.tree_buy = self._make_tree(self.nb, BUY_COLS)
        self.tree_watch = self._make_tree(self.nb, WATCH_COLS)
        self.tree_lead = self._make_tree(self.nb, LEADER_COLS)
        self.tree_turn = self._make_tree(self.nb, TURN_COLS)
        self.nb.add(self.tree_buy.master, text="  🎯 매수 시점  ")
        self.nb.add(self.tree_watch.master, text="  ⭐ 관심종목  ")
        self.nb.add(self.tree_lead.master, text="  🔥 주도주 (CAN SLIM)  ")
        self.nb.add(self.tree_turn.master, text="  📈 추세 전환 후보  ")
        self.nb.add(self._build_bt_tab(), text="  📊 백테스트(검증)  ")

        logf = ttk.Frame(self, padding=(8, 0, 8, 8))
        logf.pack(fill="x")
        self.log_txt = tk.Text(logf, height=6, state="disabled", bg="#f6f6f6")
        self.log_txt.pack(fill="x")
        self.log("종목 더블클릭 = 차트(피벗·매수구간·손절선), 오른쪽 클릭 = 메뉴(관심종목 추가·네이버/Finviz).")
        self.log("※ 투자 참고용이며 투자 권유가 아닙니다. 백테스트 탭에서 신호의 과거 성과를 꼭 확인하세요.")

        self.menu = tk.Menu(self, tearoff=0)
        self.menu.add_command(label="📈 차트 보기", command=lambda: self._chart(self._menu_tree))
        self.menu.add_command(label="🌐 네이버금융 / Finviz 열기", command=lambda: self._web(self._menu_tree))
        self.menu.add_separator()
        self.menu.add_command(label="⭐ 관심종목 추가", command=lambda: self._watch_from_tree(self._menu_tree, True))
        self.menu.add_command(label="🗑 관심종목에서 삭제", command=lambda: self._watch_from_tree(self._menu_tree, False))
        self._menu_tree = None

    def _build_bt_tab(self):
        f = ttk.Frame(self.nb)
        bar = ttk.Frame(f, padding=4)
        bar.pack(fill="x")
        ttk.Label(bar, text="기간").pack(side="left")
        self.var_bt = tk.StringVar(value=self.cfg["bt_period"])
        ttk.Combobox(bar, textvariable=self.var_bt, values=["3y", "5y", "10y"], width=5,
                     state="readonly").pack(side="left", padx=4)
        self.btn_bt = ttk.Button(bar, text="▶ 백테스트 실행 (위에서 선택한 국장/미장 종목)", command=self.start_bt)
        self.btn_bt.pack(side="left", padx=8)
        ttk.Label(bar, foreground="#666", text=(
            "과거 피벗 돌파일 종가 매수 → -7% 손절 / +20% 익절 / 60일 보유.  "
            "생존편향·실적조건 미반영·수수료 제외 → 실제보다 좋게 나올 수 있음")).pack(side="left")
        pw = ttk.PanedWindow(f, orient="vertical")
        pw.pack(fill="both", expand=True)
        self.tree_bts = self._make_tree(pw, BT_SUM_COLS, height=11)
        self.tree_btt = self._make_tree(pw, BT_TRADE_COLS)
        pw.add(self.tree_bts.master, weight=1)
        pw.add(self.tree_btt.master, weight=2)
        return f

    def _make_tree(self, parent, cols, height=None):
        frame = ttk.Frame(parent)
        tree = ttk.Treeview(frame, columns=[c[0] for c in cols], show="headings",
                            **({"height": height} if height else {}))
        for key, title, w in cols:
            tree.heading(key, text=title, command=lambda k=key, t=tree: self._sort(t, k, False))
            anchor = "w" if key in ("name", "signals", "조건", "action") else "center"
            tree.column(key, width=w, minwidth=40, anchor=anchor, stretch=False)
        ys = ttk.Scrollbar(frame, orient="vertical", command=tree.yview)
        xs = ttk.Scrollbar(frame, orient="horizontal", command=tree.xview)
        tree.configure(yscrollcommand=ys.set, xscrollcommand=xs.set)
        tree.grid(row=0, column=0, sticky="nsew")
        ys.grid(row=0, column=1, sticky="ns")
        xs.grid(row=1, column=0, sticky="ew")
        frame.rowconfigure(0, weight=1)
        frame.columnconfigure(0, weight=1)
        tree.tag_configure("kr", background="#fff8f0")
        tree.tag_configure("us", background="#f0f6ff")
        tree.tag_configure("buy", background="#c8f7c5", font=(FONT[0], 10, "bold"))
        tree.tag_configure("weak", background="#eef7d9")
        tree.tag_configure("watch", background="#fff6bf")
        tree.tag_configure("win", foreground="#c0392b")
        tree.tag_configure("loss", foreground="#2471a3")
        tree.bind("<Double-1>", lambda e, t=tree: self._chart(t))
        tree.bind("<Button-3>", lambda e, t=tree: self._popup(e, t))
        self.rowdata[tree] = {}
        tree.cols = cols
        return tree

    def _sort(self, tree, col, rev):
        def key(v):
            s = str(v).replace(",", "").replace("%", "").replace("+", "").replace("일", "")
            try:
                return (0, float(s))
            except ValueError:
                return (1, s)
        items = [(tree.set(k, col), k) for k in tree.get_children("")]
        items.sort(key=lambda x: key(x[0]), reverse=rev)
        for i, (_, k) in enumerate(items):
            tree.move(k, "", i)
        tree.heading(col, command=lambda: self._sort(tree, col, not rev))

    def _autofit(self, tree):
        f = tkfont.Font(family=FONT[0], size=10, weight="bold")
        rows = [tree.item(k, "values") for k in tree.get_children("")]
        for i, (key, title, w) in enumerate(tree.cols):
            texts = [title] + [str(r[i]) for r in rows if i < len(r)]
            need = max(f.measure(t) for t in texts) + 24
            tree.column(key, width=max(w, min(need, 600)))

    # ================================================================== 표 채우기
    def _fill(self, tree, df, rank=True):
        tree.delete(*tree.get_children())
        self.rowdata[tree] = {}
        if df is None or df.empty:
            return
        df = df.copy()
        if "rs" in df and "rs_1m" in df:
            df["rs_chg"] = df["rs"].fillna(0) - df["rs_1m"].fillna(0)
        if rank:
            df["rank"] = df.groupby(df["market"] == "US").cumcount() + 1
        for _, r in df.iterrows():
            row = r.to_dict()
            vals = []
            for k, _, _ in tree.cols:
                s = fmt(k, row.get(k), row.get("market", ""))
                if k == "bo_vol" and row.get("vol_est") and row.get("bo_days") == 0 and s != "-":
                    s += "(예상)"
                vals.append(s)
            act = str(row.get("action") or "")
            tag = ("buy" if act == buypoint.BUY_NOW else "weak" if act.startswith("🟡")
                   else "watch" if act.startswith("👀") else ("us" if row.get("market") == "US" else "kr"))
            iid = str(row.get("ticker"))
            if tree.exists(iid):
                continue
            tree.insert("", "end", iid=iid, values=vals, tags=(tag,))
            self.rowdata[tree][iid] = row
        self._autofit(tree)

    def _fill_bt(self):
        summ, trades = self.bt.get("summary"), self.bt.get("trades")
        t = self.tree_bts
        t.delete(*t.get_children())
        if summ is not None:
            for i, r in summ.iterrows():
                vals = [fmt_bt(k, r.get(k)) for k, _, _ in t.cols]
                tag = "buy" if str(r["조건"]).startswith("④") else ""
                t.insert("", "end", iid=f"s{i}", values=vals, tags=(tag,))
            self._autofit(t)
        t = self.tree_btt
        t.delete(*t.get_children())
        self.rowdata[t] = {}
        if trades is not None and not trades.empty:
            for i, r in trades.head(3000).iterrows():
                row = r.to_dict()
                row["code"] = row["ticker"].split(".")[0]
                vals = [fmt(k, row.get(k), row.get("market", "")) for k, _, _ in t.cols]
                tag = "win" if row["ret"] > 0 else "loss"
                iid = f"t{i}"
                t.insert("", "end", iid=iid, values=vals, tags=(tag,))
                self.rowdata[t][iid] = row
            self._autofit(t)

    # ================================================================== 메뉴 / 차트 / 웹
    def _popup(self, event, tree):
        iid = tree.identify_row(event.y)
        if not iid or iid not in self.rowdata.get(tree, {}):
            return
        tree.selection_set(iid)
        self._menu_tree = tree
        self.menu.tk_popup(event.x_root, event.y_root)

    def _selected(self, tree):
        sel = tree.selection() if tree else ()
        return self.rowdata.get(tree, {}).get(sel[0]) if sel else None

    def _web(self, tree):
        row = self._selected(tree)
        if not row:
            return
        code = str(row.get("code") or row["ticker"]).split(".")[0]
        if row.get("market") == "US":
            webbrowser.open(f"https://finviz.com/quote.ashx?t={code}")
        else:
            webbrowser.open(f"https://finance.naver.com/item/main.naver?code={code}")

    def _chart(self, tree):
        row = self._selected(tree)
        if not row:
            return
        t = row["ticker"]
        is_trade = tree is self.tree_btt
        src = self.bt.get("prices", {}) if is_trade else self.prices
        bsrc = self.bt.get("bench") if is_trade else self.bench
        df = src.get(t)
        mk = row.get("market")
        info = {"title": f"{row.get('name', t)} ({row.get('code', t)})"}
        if is_trade:
            info.update(entry_date=row["date"], exit_date=row["exit_date"],
                        title=info["title"] + f" — 백테스트 {fmt('ret', row['ret'])} ({row['reason']})")
        else:
            info.update({k: row.get(k) for k in ("pivot", "stop", "target")})
            info["title"] += f" — {row.get('bp_status', '')}  {row.get('action', '')}"
        if df is not None:
            self._open_chart(df, info, (bsrc or {}).get(mk), days=500 if is_trade else 250)
            return
        self.log(f"{t} 차트 데이터 다운로드...")

        def work():
            try:
                p = screener.download_prices([t] + ([] if self.bench else list(universe.BENCHMARKS.values())),
                                             log=lambda m: None)
                if self.bench is None:
                    self.bench = {k: p.get(v) for k, v in universe.BENCHMARKS.items()}
                if t in p:
                    self.prices[t] = p[t]
                    self.q.put(("chart", (p[t], info, self.bench.get(mk), 250)))
                else:
                    self.q.put(("log", f"{t} 데이터를 받지 못했습니다."))
            except Exception as e:  # noqa: BLE001
                self.q.put(("log", f"차트 오류: {e}"))
        threading.Thread(target=work, daemon=True).start()

    def _open_chart(self, df, info, bench, days=250):
        try:
            import chart
            chart.open_window(self, df, info, bench, days)
        except Exception:  # noqa: BLE001
            messagebox.showerror("차트 오류", traceback.format_exc())

    # ================================================================== 로그 / 큐
    def log(self, msg):
        ts = dt.datetime.now().strftime("%H:%M:%S")
        self.log_txt.configure(state="normal")
        self.log_txt.insert("end", f"[{ts}] {msg}\n")
        self.log_txt.see("end")
        self.log_txt.configure(state="disabled")

    def _poll(self):
        try:
            while True:
                kind, payload = self.q.get_nowait()
                if kind == "log":
                    self.log(payload)
                elif kind == "prog":
                    label, a, b = payload
                    self.pbar["maximum"] = max(b, 1)
                    self.pbar["value"] = a
                    self.plabel.configure(text=f"{label} {a}/{b}")
                elif kind == "market":
                    self.mkt.configure(text=payload)
                elif kind == "done":
                    self._show(*payload)
                elif kind == "watch":
                    self.results["watch"] = payload
                    self._fill(self.tree_watch, payload, rank=False)
                elif kind == "bt_done":
                    self.bt = payload
                    self._fill_bt()
                    self._idle("백테스트 완료")
                    self.nb.select(4)
                elif kind == "monitor":
                    self._apply_monitor(*payload)
                elif kind == "chart":
                    self._open_chart(*payload)
                elif kind == "error":
                    self._idle("오류")
                    messagebox.showerror("오류", payload)
        except queue.Empty:
            pass
        self.after(100, self._poll)

    def _idle(self, text):
        self.busy = False
        self.btn.configure(state="normal")
        self.btn_bt.configure(state="normal")
        self.plabel.configure(text=text)

    def _busy(self):
        if self.busy:
            messagebox.showinfo("알림", "다른 작업이 진행 중입니다. 끝난 뒤 다시 시도하세요.")
            return True
        self.busy = True
        self.btn.configure(state="disabled")
        self.btn_bt.configure(state="disabled")
        return False

    def _market_text(self, bench):
        parts = []
        for k, label in (("KOSPI", "코스피"), ("KOSDAQ", "코스닥"), ("US", "S&P500"), ("NASDAQ", "나스닥")):
            md = screener.market_direction(bench.get(k))
            mark = "🟢" if md["buy_ok"] else "🟡" if md["state"].startswith(("조정", "반등")) else "🔴"
            parts.append(f"{mark} {label}: {md['state']}")
        return "시장 방향(M)  " + "  |  ".join(parts) + f"     [{session.market_status_text()}]"

    # ================================================================== 스캔
    def _opts(self):
        return dict(kr=self.var_kr.get(), us=self.var_us.get(), kr_n=int(self.var_kr_n.get()),
                    ndx=self.var_ndx.get(), top=int(self.var_top.get()))

    def _universe(self, o, log):
        groups = []
        if o["kr"]:
            kr = universe.load_kr(o["kr_n"], log=log)
            self.kr_names.update({u["code"]: (u["name"], u["market"]) for u in kr})
            groups.append(("국장", kr))
        if o["us"]:
            groups.append(("미장", universe.load_us(o["ndx"], log=log)))
        return groups

    def start(self):
        if not (self.var_kr.get() or self.var_us.get()):
            messagebox.showwarning("알림", "국장 또는 미장을 하나 이상 선택하세요.")
            return
        if self._busy():
            return
        threading.Thread(target=self._worker, args=(self._opts(),), daemon=True).start()

    def _worker(self, o):
        log = lambda m: self.q.put(("log", m))  # noqa: E731
        prog = lambda label, a, b: self.q.put(("prog", (label, a, b)))  # noqa: E731
        try:
            log("벤치마크 지수 다운로드...")
            bidx = screener.download_prices(list(universe.BENCHMARKS.values()), log=log)
            bench = {k: bidx.get(v) for k, v in universe.BENCHMARKS.items()}
            self.bench = bench
            for k in ("KOSPI", "KOSDAQ", "US", "NASDAQ"):
                log(f"  [M] {k}: {screener.market_direction(bench.get(k))['text']}")
            self.q.put(("market", self._market_text(bench)))

            leaders, turns = [], []
            for label, uni in self._universe(o, log):
                log(f"===== {label} 스캔 ({len(uni)}종목) =====")
                l, t = screener.run_scan(
                    uni, bench, top_n=o["top"], log=log, store=self.prices,
                    progress=lambda kind, a, b, lb=label: prog(f"{lb} {kind}", a, b))
                leaders.append(l)
                turns.append(t)
            self._eval_watch(bench, log)
            self.q.put(("done", (_concat(leaders), _concat(turns))))
        except Exception:  # noqa: BLE001
            self.q.put(("error", traceback.format_exc()))

    def _eval_watch(self, bench, log):
        wl = self.cfg["watchlist"]
        if not wl:
            return
        log(f"관심종목 {len(wl)}개 평가...")
        have = {u["ticker"]: self.prices[u["ticker"]] for u in wl if u["ticker"] in self.prices}
        missing = [u["ticker"] for u in wl if u["ticker"] not in have]
        if missing:
            p = screener.download_prices(missing, log=log)
            self.prices.update(p)
            have.update(p)
        df, _ = screener.evaluate(wl, bench, prices=have, log=log)
        self.q.put(("watch", df))

    def _show(self, ldf, tdf):
        bdf = buypoint.buy_table(ldf, tdf)
        self.results.update(buy=bdf, leaders=ldf, turn=tdf)
        self._fill(self.tree_buy, bdf)
        self._fill(self.tree_lead, ldf)
        self._fill(self.tree_turn, tdf)
        self.nb.select(0)
        self._idle(f"완료: 주도주 {len(ldf)} / 추세전환 {len(tdf)}")
        self.log(f"스캔 완료 — 주도주 {len(ldf)}종목, 추세전환 {len(tdf)}종목")
        self._alert(bdf)

    def _alert(self, bdf):
        if bdf.empty:
            return
        now = bdf[bdf["action"] == buypoint.BUY_NOW]
        if not now.empty:
            self._notify(now.to_dict("records"), "스캔 결과")
            return
        weak = bdf[bdf["action"].astype(str).str.startswith("🟡")]
        blocked = bdf[(bdf["bp_status"] == "매수 구간") & bdf["action"].astype(str).str.startswith(("⏸", "⚠"))]
        watch = bdf[bdf["bp_status"] == "피벗 근접"]
        msg = "지금 매수 조건을 모두 충족한 종목이 없습니다.\n"
        if not weak.empty:
            msg += f"\n🟡 약한 신호(RS·추세 부족): {', '.join(weak['name'].head(5))}"
        if not blocked.empty:
            msg += f"\n⏸ 매수 구간이지만 시장 약세로 보류: {', '.join(blocked['name'].head(5))}"
        if not watch.empty:
            msg += f"\n👀 피벗 근접(돌파 감시): {len(watch)}종목 ({', '.join(watch['name'].head(5))})"
            msg += "\n\n'⏱ 실시간 감시'를 켜두면 돌파 시 알려드립니다."
        messagebox.showinfo("매수 시점 결과", msg)

    def _notify(self, rows, why):
        lines = [f"• [{r['market']}] {r['name']} ({r['code']})  현재가 {fmt('price', r['price'], r['market'])}"
                 f"  피벗 {fmt('pivot', r.get('pivot'), r['market'])}"
                 f"  → 손절 {fmt('stop', r.get('stop'), r['market'])} / 목표 {fmt('target', r.get('target'), r['market'])}"
                 for r in rows]
        for ln in lines:
            self.log(f"🟢 지금 매수! ({why}) {ln[2:]}")
        try:
            if IS_WIN:
                import winsound
                winsound.MessageBeep(winsound.MB_ICONEXCLAMATION)
            else:
                self.bell()
        except Exception:  # noqa: BLE001
            pass
        win = tk.Toplevel(self)
        win.title("🟢 지금 매수!")
        win.attributes("-topmost", True)
        tk.Label(win, text="🟢 지금 매수!", font=(FONT[0], 20, "bold"), fg="#1e8449").pack(padx=20, pady=(16, 4))
        tk.Label(win, text=f"({why} · {dt.datetime.now():%H:%M})", fg="#666").pack()
        tk.Label(win, text="\n".join(lines), justify="left", font=(FONT[0], 11)).pack(padx=20, pady=10)
        tk.Label(win, text="※ 매수 후 손절가를 이탈하면 반드시 손절하세요. 투자 판단은 본인 책임입니다.",
                 fg="#c0392b").pack(padx=20)
        ttk.Button(win, text="확인", command=win.destroy).pack(pady=12)
        win.lift()
        win.focus_force()

    # ================================================================== 실시간 감시
    def _toggle_monitor(self):
        if self.var_mon.get():
            self.log(f"⏱ 실시간 감시 시작 — {self.var_mon_min.get()}분마다 피벗 근접·매수 구간 종목과 관심종목을 재확인합니다.")
            self._monitor_tick()
        else:
            if self.monitor_job:
                self.after_cancel(self.monitor_job)
                self.monitor_job = None
            self.mon_label.configure(text="")
            self.log("⏱ 실시간 감시 중지")

    def _schedule_monitor(self, minutes=None):
        if not self.var_mon.get():
            return
        m = minutes if minutes is not None else int(self.var_mon_min.get())
        self.monitor_job = self.after(int(m * 60_000), self._monitor_tick)
        nxt = dt.datetime.now() + dt.timedelta(minutes=m)
        self.mon_label.configure(text=f"다음 확인 {nxt:%H:%M}")

    def _monitor_targets(self):
        open_regions = {r for r in ("KR", "US") if session.elapsed_fraction(r) is not None}
        items = {}
        bdf = self.results["buy"]
        if not bdf.empty:
            for r in bdf[bdf["bp_status"].isin(WATCH_STATUSES)].to_dict("records"):
                items[r["ticker"]] = r
        for u in self.cfg["watchlist"]:
            items.setdefault(u["ticker"], dict(u))
        return [r for r in items.values() if session.region_of(r["market"]) in open_regions], open_regions

    def _monitor_tick(self):
        self.monitor_job = None
        if not self.var_mon.get():
            return
        if self.busy:
            self._schedule_monitor(1)
            return
        targets, open_regions = self._monitor_targets()
        if not open_regions:
            self.mon_label.configure(text="장 마감/휴장 — 개장 시 자동 확인")
            self._schedule_monitor()
            return
        if not targets:
            self.mon_label.configure(text="감시 대상 없음 — 먼저 스캔하거나 관심종목을 추가하세요")
            self._schedule_monitor()
            return
        self.busy = True
        self.mon_label.configure(text=f"확인 중... ({len(targets)}종목)")
        threading.Thread(target=self._monitor_worker, args=(targets,), daemon=True).start()

    def _monitor_worker(self, targets):
        try:
            tick = [r["ticker"] for r in targets]
            p = screener.download_prices(tick + list(universe.BENCHMARKS.values()), log=lambda m: None)
            old = self.bench or {}
            bench = {k: (p[v] if v in p else old.get(k)) for k, v in universe.BENCHMARKS.items()}
            markets = {mk: screener.market_direction(bench.get(mk)) for mk in ("KOSPI", "KOSDAQ", "US")}
            upd = {}
            for r in targets:
                df = p.get(r["ticker"])
                if df is None:
                    continue
                self.prices[r["ticker"]] = df
                tech = screener.technicals(df)
                row = {**r, **tech}
                if row.get("rs") is None:
                    row["rs"] = screener.rs_from_ref(tech["rs_raw"], session.region_of(r["market"]))
                b = bench.get(r["market"])
                bp = buypoint.analyze(df, session.region_of(r["market"]), b["Close"] if b is not None else None)
                row.update(bp)
                row["action"] = buypoint.action(bp, markets.get(r["market"]), row)
                row["bp_rank"] = buypoint.PRIORITY.get(bp.get("bp_status"), 9)
                upd[r["ticker"]] = row
            self.bench = bench
            self.q.put(("monitor", (upd, self._market_text(bench))))
        except Exception as e:  # noqa: BLE001
            self.q.put(("monitor", ({}, None)))
            self.q.put(("log", f"감시 오류: {e}"))

    def _apply_monitor(self, upd, mtext):
        self.busy = False
        if mtext:
            self.mkt.configure(text=mtext)
        newly = []
        for key, tree in (("buy", self.tree_buy), ("watch", self.tree_watch)):
            df = self.results[key]
            if df.empty:
                continue
            rows = df.to_dict("records")
            for i, r in enumerate(rows):
                u = upd.get(r["ticker"])
                if not u:
                    continue
                if u.get("action") == buypoint.BUY_NOW and r.get("action") != buypoint.BUY_NOW:
                    newly.append(u)
                keep = {k: v for k, v in r.items() if k not in u or k in ("source", "score", "name")}
                rows[i] = {**u, **keep}
            new = pd.DataFrame(rows)
            if key == "buy":
                new["_us"] = new["market"] == "US"
                new = new.sort_values(["_us", "bp_rank", "score"], ascending=[True, True, False]).drop(columns="_us")
            self.results[key] = new.reset_index(drop=True)
            self._fill(tree, self.results[key], rank=(key == "buy"))
        seen, uniq = set(), []
        for r in newly:
            if r["ticker"] not in seen:
                seen.add(r["ticker"])
                uniq.append(r)
        self.log(f"⏱ 감시 확인 완료 — {len(upd)}종목 갱신" + (f", 🟢 신규 매수 신호 {len(uniq)}건" if uniq else ""))
        if uniq:
            self._notify(uniq, "실시간 감시")
        self._schedule_monitor()

    # ================================================================== 관심종목
    def _refill_watch(self):
        wl = self.cfg["watchlist"]
        df = self.results["watch"]
        if df.empty or set(df["ticker"]) != {u["ticker"] for u in wl}:
            known = {r["ticker"]: r for r in df.to_dict("records")} if not df.empty else {}
            df = pd.DataFrame([known.get(u["ticker"], {**u, "bp_status": "스캔/감시 시 갱신", "action": "-"})
                               for u in wl])
        self.results["watch"] = df
        self._fill(self.tree_watch, df, rank=False)

    def _add_watch(self, item):
        if any(u["ticker"] == item["ticker"] for u in self.cfg["watchlist"]):
            self.log(f"이미 관심종목: {item['name']}")
            return
        keep = {k: item[k] for k in ("ticker", "code", "name", "market")}
        self.cfg["watchlist"].append(keep)
        settings.save(self._collect_cfg())
        self.log(f"⭐ 관심종목 추가: {keep['name']} ({keep['code']})")
        self._refill_watch()
        if self.bench and not self.busy:
            def work():
                try:
                    p = {keep["ticker"]: self.prices[keep["ticker"]]} if keep["ticker"] in self.prices else None
                    df, pr = screener.evaluate([keep], self.bench, prices=p, log=lambda m: None)
                    self.prices.update(pr)
                    old = self.results["watch"]
                    old = old[old["ticker"] != keep["ticker"]] if not old.empty else old
                    self.q.put(("watch", _concat([old, df])))
                except Exception as e:  # noqa: BLE001
                    self.q.put(("log", f"관심종목 평가 오류: {e}"))
            threading.Thread(target=work, daemon=True).start()

    def _watch_from_tree(self, tree, add):
        row = self._selected(tree)
        if not row:
            return
        if add:
            code = row.get("code") or row["ticker"].split(".")[0]
            self._add_watch({"ticker": row["ticker"], "code": code, "name": row.get("name", code),
                             "market": row["market"]})
        else:
            self.cfg["watchlist"] = [u for u in self.cfg["watchlist"] if u["ticker"] != row["ticker"]]
            settings.save(self._collect_cfg())
            self.log(f"관심종목 삭제: {row.get('name')}")
            self._refill_watch()

    def add_watch_input(self):
        raw = self.var_add.get().strip().upper()
        if not raw:
            return
        self.var_add.set("")

        def work():
            try:
                if raw.isdigit() and len(raw) == 6:
                    name, mk = self.kr_names.get(raw, (None, None))
                    if mk is None:
                        for suf, m in ((".KS", "KOSPI"), (".KQ", "KOSDAQ")):
                            if screener.download_prices([raw + suf], log=lambda x: None):
                                mk = m
                                break
                    if mk is None:
                        self.q.put(("log", f"{raw}: 종목을 찾지 못했습니다 (상장 1년 미만이면 분석 불가)."))
                        return
                    if not name:
                        try:
                            import krfin
                            name = krfin._get(raw, "integration").get("stockName") or raw
                        except Exception:  # noqa: BLE001
                            name = raw
                    item = {"ticker": raw + (".KS" if mk == "KOSPI" else ".KQ"), "code": raw, "name": name, "market": mk}
                else:
                    t = raw.replace(".", "-")
                    if not screener.download_prices([t], log=lambda x: None):
                        self.q.put(("log", f"{raw}: 종목을 찾지 못했습니다."))
                        return
                    item = {"ticker": t, "code": t, "name": t, "market": "US"}
                self.after(0, lambda: self._add_watch(item))
            except Exception as e:  # noqa: BLE001
                self.q.put(("log", f"관심종목 추가 오류: {e}"))
        threading.Thread(target=work, daemon=True).start()

    # ================================================================== 백테스트
    def start_bt(self):
        o = self._opts()
        if not (o["kr"] or o["us"]):
            messagebox.showwarning("알림", "국장 또는 미장을 하나 이상 선택하세요.")
            return
        n = (o["kr_n"] if o["kr"] else 0) + (600 if o["us"] else 0)
        if n > 1200 and not messagebox.askyesno(
                "확인", f"약 {n}종목 × {self.var_bt.get()} 데이터로 백테스트합니다.\n몇 분 이상 걸릴 수 있습니다. 진행할까요?"):
            return
        if self._busy():
            return
        period = self.var_bt.get()

        def work():
            log = lambda m: self.q.put(("log", m))  # noqa: E731
            prog = lambda label, a, b: self.q.put(("prog", (label, a, b)))  # noqa: E731
            try:
                import backtest
                uni = [u for _, g in self._universe(o, log) for u in g]
                summ, trades, prices, bench = backtest.run(uni, period=period, log=log, progress=prog)
                log(f"백테스트 완료: 신호 {len(trades)}건")
                self.q.put(("bt_done", {"summary": summ, "trades": trades, "prices": prices, "bench": bench}))
            except Exception:  # noqa: BLE001
                self.q.put(("error", traceback.format_exc()))
        threading.Thread(target=work, daemon=True).start()

    # ================================================================== 저장 / 종료
    def _collect_cfg(self):
        self.cfg.update(kr=self.var_kr.get(), us=self.var_us.get(), kr_n=self.var_kr_n.get(),
                        ndx=self.var_ndx.get(), top=self.var_top.get(), monitor_min=self.var_mon_min.get(),
                        bt_period=self.var_bt.get())
        return self.cfg

    def _on_close(self):
        settings.save(self._collect_cfg())
        self.destroy()

    def save_csv(self):
        frames = {"매수시점": self.results["buy"], "관심종목": self.results["watch"],
                  "주도주": self.results["leaders"], "추세전환": self.results["turn"],
                  "백테스트요약": self.bt.get("summary"), "백테스트거래": self.bt.get("trades")}
        frames = {k: v for k, v in frames.items() if v is not None and not v.empty}
        if not frames:
            messagebox.showinfo("알림", "먼저 스캔 또는 백테스트를 실행하세요.")
            return
        d = filedialog.askdirectory(title="CSV 저장 폴더 선택")
        if not d:
            return
        stamp = dt.datetime.now().strftime("%Y%m%d_%H%M")
        for name, df in frames.items():
            df.to_csv(os.path.join(d, f"canslim_{name}_{stamp}.csv"), index=False, encoding="utf-8-sig")
        self.log(f"CSV 저장 완료: {d}")

    def help(self):
        win = tk.Toplevel(self)
        win.title("도움말 — CAN SLIM 기준")
        txt = tk.Text(win, width=92, height=40, wrap="word")
        txt.insert("1.0", HELP)
        txt.configure(state="disabled")
        txt.pack(fill="both", expand=True, padx=8, pady=8)


HELP = """[🎯 매수 시점 탭]
 🟢 지금 매수! = 아래 조건을 모두 충족
   ① 5주 이상 바닥을 다진 베이스의 고점(피벗)을 최근 10일 안에 종가로 돌파
   ② 현재가가 피벗 ~ +5% 이내 (그 이상은 '추격 금지')
   ③ 돌파일 거래량이 50일 평균의 1.4배 이상 (장중엔 시간 경과로 하루 거래량을 추정, '(예상)' 표시)
   ④ 시장(M)이 '상승 추세' 또는 '상승 전환 확인(팔로스루)'
   ⑤ 주가 > 50일선 > 200일선, RS 80 이상
 🟡 약한 신호 = ①~④는 충족했지만 ⑤ 미달. 5년 백테스트에서 지수 대비 초과수익이 거의 없었음
 👀 피벗 근접 = 피벗 아래 5% 이내. 거래량 실린 돌파가 나오면 매수
 손절가 = 피벗 -7%, 1차 목표 = 피벗 +20%
 RS선: 종목÷지수 비율의 52주 신고가. '선행★' = 주가보다 RS선이 먼저 신고가 (강한 종목 신호)

[⏱ 실시간 감시]
 체크하면 장중(국장 09:00~15:30, 미장 09:30~16:00 현지시각)에 설정한 간격마다
 '피벗 근접·돌파(거래량 부족)·매수 구간' 종목과 관심종목을 다시 확인하고,
 새로 '🟢 지금 매수!'가 되면 소리와 함께 창을 띄웁니다. 프로그램을 켜두어야 동작합니다.

[⭐ 관심종목]
 코드(005930) 또는 티커(AAPL)를 입력하거나 표에서 오른쪽 클릭 → '관심종목 추가'.
 관심종목은 저장되어 다음 실행 때도 유지되고, 스캔·감시 때 항상 함께 평가됩니다.

[📊 백테스트(검증)]
 과거 5년 동안 매수 신호가 떴던 날 종가에 샀다면 어땠는지 계산합니다.
 손절 -7% / 익절 +20% / 최대 60거래일. 조건별 승률·평균 수익·같은 기간 지수 대비 초과수익.
 주의: 현재 상장 종목만 대상(생존 편향), 과거 실적(C·A) 미반영, 수수료·세금 제외 → 실제보다 좋게 나올 수 있음.

[시장 방향(M)]
 🟢 상승 추세: 지수 > 50일선 > 200일선, 분배일 5일 이하
 🟢 상승 전환 확인(팔로스루): 반등 4일째 이후 +1.25%↑ & 거래량 증가
 🟡 반등 시도 n일째 / 조정·혼조(200일선 위)   🔴 하락 추세

[🔥 주도주 탭] CAN SLIM 점수 (100점)
 C 분기 EPS 전년동기比 +25%↑ (20) · A 연간 EPS 성장(최대 3년 CAGR) +25%↑ (15)
 N 52주 고점 -15% 이내 (15) · S 상승일 거래량 > 하락일 거래량 (10) · L RS 80↑ (25)
 I 미장: 기관 보유 / 국장: 외국인 보유율 + 최근 외국인·기관 순매수 (5) · M 시장 (10)
 국장 재무·수급은 네이버 증권, 미장은 Yahoo Finance. O=충족 X=미충족 -=데이터 없음

[📈 추세 전환 탭] 골든크로스, 200일선 돌파, 50일선 상승전환, 거래량 동반 베이스 돌파,
 RS 급상승, EPS 증가·가속, 외국인·기관 순매수 등 신호 점수

※ 투자 참고용이며 투자 권유가 아닙니다. 데이터 지연·누락이 있을 수 있습니다."""


def selftest():
    """빌드된 exe 가 실제 Windows 에서 뜨는지 CI 에서 확인 (창 생성 → 차트 그리기 → 종료)."""
    import numpy as np
    try:
        import backtest
        import chart
        import krfin
        assert backtest.find_trades and krfin.fundamentals_kr   # 번들에 포함됐는지 확인
        from matplotlib.figure import Figure
        idx = pd.bdate_range(end="2026-11-27", periods=300)
        c = np.linspace(100, 150, 300)
        df = pd.DataFrame({"Open": c, "High": c * 1.01, "Low": c * 0.99, "Close": c, "Volume": 1e6}, index=idx)
        chart.draw(Figure(), df, {"title": "selftest", "pivot": 140.0, "stop": 130.0, "target": 168.0}, df)
        buypoint.analyze(df, "KR", df["Close"])
        os.environ.setdefault("APPDATA", os.getcwd())
        a = App()
        a.after(1500, a.destroy)
        a.mainloop()
        with open("selftest.log", "w", encoding="utf-8") as f:
            f.write("OK\n")
        os._exit(0)
    except Exception:  # noqa: BLE001
        with open("selftest.log", "w", encoding="utf-8") as f:
            f.write(traceback.format_exc())
        os._exit(1)


if __name__ == "__main__":
    if "--selftest" in sys.argv:
        selftest()
    App().mainloop()
