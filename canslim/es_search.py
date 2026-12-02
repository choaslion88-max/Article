"""🔎 종목 검색 창 — 통합 창(es_app) 안에서 쓴다.

검색어(종목명·코드·티커·초성)에 맞는 종목을 스캔 결과에서 찾아 두 전략의 판정을 한 화면에 보여 준다.
스캔 결과에 없는 종목은 전체 종목 목록에서 찾아 '이 종목 지금 조회'로 한 종목만 받아 판정한다.
"""
from __future__ import annotations

import sys
import threading
import tkinter as tk
from tkinter import ttk

import earnscan
import stocksearch

IS_WIN = sys.platform.startswith("win")
FONT = ("Malgun Gothic", 10) if IS_WIN else ("TkDefaultFont", 10)
COLS = [("state", "구분", 185), ("market", "시장", 70), ("code", "코드", 75), ("name", "종목명", 235),
        ("combo", "⭐ 종합 판단", 230), ("ei_verdict", "🚀 변곡점 판정", 150), ("grade", "📊 모멘텀 등급", 115),
        ("em_score", "모멘텀 점수", 90), ("timing", "매수 판단", 120)]
LEFT = {"state", "name", "combo", "ei_verdict", "timing"}
HINT = ("종목명(삼성 · 전자) · 종목코드(005930) · 미장 티커(NVDA) · 영문 회사명 · 초성(ㅅㅅㅈㅈ)으로 찾습니다.   "
        "더블클릭 = 차트 (스캔에 없는 종목은 지금 조회)")
OUT_STATE = "스캔 밖 — 지금 조회 가능"
RAW_NAME = "(목록에 없는 티커 — 그대로 조회)"
MAX_ROWS = 60


def state_of(s: dict) -> str:
    if not s.get("scanned"):
        return OUT_STATE
    return "검색으로 조회함" if s.get("looked_up") else "스캔 결과에 있음"


def values_of(s: dict):
    sc = s.get("em_score")
    num = "-" if sc is None or sc != sc else f"{sc:.0f}"
    if not s.get("scanned"):
        return [OUT_STATE, s.get("market", "-"), s.get("code", s["ticker"]),
                RAW_NAME if s.get("raw") else s.get("name", s["ticker"]), "-", "-", "-", "-", "-"]
    return [state_of(s), s.get("market", "-"), s.get("code", s["ticker"]), s.get("name", s["ticker"]), s.get("combo", "-"),
            s.get("ei_verdict", "-"), s.get("grade", "-"), num, s.get("timing", "-")]


def outside_text(s: dict, scanned_any: bool):
    name = s["ticker"] if s.get("raw") else f"{s.get('name')} ({s.get('code', s['ticker'])})"
    lines = [(f"[{s.get('market', '-')}] {name}", "h"), ("", None),
             ("이번 스캔 결과에 없는 종목입니다.", "warn"),
             ("  · 스캔 범위(국장 시총 상위 N종목 / 미장 S&P500·나스닥100 등) 밖이거나, 그 시장을 선택하지 않고 스캔한 경우입니다.", None),
             ("", None)]
    if scanned_any:
        lines += [("'🔄 이 종목 지금 조회'를 누르면 이 종목만 받아서 두 전략(모멘텀·변곡점)으로 판정합니다.", None),
                  ("  · 가격·애널리스트 전망치·공시(촉매)를 받아 오므로 보통 10초~1분쯤 걸립니다.", None),
                  ("  · RS·업종 PER·적정가치처럼 다른 종목과 비교하는 값은 이번에 스캔한 종목들과 견주어 계산합니다.", None),
                  ("  · 조회한 종목은 결과 표에 들어가지만 추적 목록에는 기록하지 않고, 다음 전체 스캔 때는 다시 빠집니다.", None)]
    else:
        lines += [("이 종목을 조회하려면 먼저 '▶ 스캔 시작'을 한 번 하세요.", "warn"),
                  ("  · RS·업종 PER·적정가치는 다른 종목과 비교해 정하므로, 비교할 스캔 결과가 있어야 합니다.", None)]
    if s.get("raw"):
        lines += [("", None), ("※ 종목 목록에 없는 티커라 이름을 확인하지 못했습니다. Yahoo Finance 티커가 맞는지 확인하세요.", None)]
    return lines


class SearchWindow(tk.Toplevel):
    """host = es_app.App (out · q · search_index · lookup · chart_ticker · show_in_table 을 쓴다)."""

    def __init__(self, host, query: str = ""):
        super().__init__(host)
        self.host = host
        self.title("🔎 종목 검색")
        self.geometry("1340x720")
        self.items: dict = {}                 # iid → 종목 dict
        self._seq = 0                         # 검색 번호 (늦게 도착한 예전 검색 결과를 버리려고)
        self._after = None
        self._build()
        self.protocol("WM_DELETE_WINDOW", self._close)
        self.var_q.set(query)
        self.entry.icursor("end")
        self.entry.focus_set()
        self.search()

    # ------------------------------------------------------------------ UI
    def _build(self):
        top = ttk.Frame(self, padding=(8, 8, 8, 2))
        top.pack(fill="x")
        ttk.Label(top, text="검색어").pack(side="left")
        self.var_q = tk.StringVar()
        self.entry = ttk.Entry(top, textvariable=self.var_q, width=28)
        self.entry.pack(side="left", padx=6)
        self.entry.bind("<Return>", lambda e: self.search())
        self.entry.bind("<KeyRelease>", self._typed)
        self.entry.bind("<Down>", lambda e: self._to_list())
        ttk.Button(top, text="찾기", command=self.search).pack(side="left")
        self.status = ttk.Label(top, foreground="#555")
        self.status.pack(side="left", padx=10)
        ttk.Label(self, text=HINT, foreground="#666", padding=(8, 0, 8, 4)).pack(fill="x")

        btns = ttk.Frame(self, padding=(8, 4, 8, 8))
        btns.pack(fill="x", side="bottom")
        self.b_chart = ttk.Button(btns, text="📈 차트", command=self._chart)
        self.b_combo = ttk.Button(btns, text="⭐ 종합 표에서 보기", command=lambda: self._goto("combo"))
        self.b_em = ttk.Button(btns, text="📊 모멘텀 표에서 보기", command=lambda: self._goto("em"))
        self.b_ei = ttk.Button(btns, text="🚀 변곡점 표에서 보기", command=lambda: self._goto("ei"))
        self.b_look = ttk.Button(btns, text="🔄 이 종목 지금 조회", command=self._lookup)
        self.b_hold = ttk.Button(btns, text="💼 보유 종목에 추가", command=self._hold)
        for b in (self.b_chart, self.b_combo, self.b_em, self.b_ei, self.b_look, self.b_hold):
            b.pack(side="left", padx=(0, 6))
        ttk.Button(btns, text="닫기", command=self._close).pack(side="right")

        pw = ttk.PanedWindow(self, orient="vertical")
        pw.pack(fill="both", expand=True, padx=8)
        lf = ttk.Frame(pw)
        tree = ttk.Treeview(lf, columns=[c[0] for c in COLS], show="headings", height=8, selectmode="browse")
        for key, title, w in COLS:
            tree.heading(key, text=title)
            tree.column(key, width=w, minwidth=40, anchor="w" if key in LEFT else "center", stretch=key == "combo")
        ys = ttk.Scrollbar(lf, orient="vertical", command=tree.yview)
        tree.configure(yscrollcommand=ys.set)
        tree.grid(row=0, column=0, sticky="nsew")
        ys.grid(row=0, column=1, sticky="ns")
        lf.rowconfigure(0, weight=1)
        lf.columnconfigure(0, weight=1)
        tree.tag_configure("both", background="#c8f7c5", font=(FONT[0], 10, "bold"))
        tree.tag_configure("now", background="#dff5d8")
        tree.tag_configure("out", foreground="#777")
        tree.tag_configure("looked", background="#eef3ff")
        tree.bind("<<TreeviewSelect>>", lambda e: self._selected())
        tree.bind("<Double-1>", lambda e: self._double())
        tree.bind("<Return>", lambda e: self._double())
        self.tree = tree
        tf = ttk.Frame(pw)
        self.txt = tk.Text(tf, wrap="word", height=16, bg="#fbfbfb", padx=10, pady=8)
        ts = ttk.Scrollbar(tf, orient="vertical", command=self.txt.yview)
        self.txt.configure(yscrollcommand=ts.set, state="disabled")
        self.txt.tag_configure("h", font=(FONT[0], 11, "bold"))
        self.txt.tag_configure("warn", foreground="#b9770e")
        self.txt.pack(side="left", fill="both", expand=True)
        ts.pack(side="left", fill="y")
        pw.add(lf, weight=1)
        pw.add(tf, weight=2)
        self._buttons(None)

    def _close(self):
        self.host.search_win = None
        self.destroy()

    def _typed(self, e):
        if e.keysym in ("Return", "Up", "Down", "Left", "Right", "Shift_L", "Shift_R", "Control_L", "Control_R",
                        "Alt_L", "Alt_R", "Tab"):
            return
        if self._after:
            self.after_cancel(self._after)
        self._after = self.after(300, self.search)          # 입력이 잠깐 멈추면 찾는다

    def _to_list(self):
        kids = self.tree.get_children()
        if kids:
            self.tree.focus_set()
            if not self.tree.selection():
                self.tree.selection_set(kids[0])
            self.tree.focus(self.tree.selection()[0])

    # ------------------------------------------------------------------ 검색
    def set_query(self, q: str):
        self.var_q.set(q)
        self.entry.icursor("end")
        self.search()

    def search(self, select: str | None = None):
        """스캔 결과에서 바로 찾고, 스캔에 없는 종목은 전체 목록에서 따로(백그라운드) 찾아 아래에 덧붙인다."""
        self._after = None
        self._seq += 1
        seq, q = self._seq, self.var_q.get().strip()
        self.tree.delete(*self.tree.get_children())
        self.items = {}
        self._card([])
        self._buttons(None)
        if not q:
            self.status.configure(text="검색어를 입력하세요.")
            return
        idx = self.host.search_index()
        hits = stocksearch.find(q, idx, limit=MAX_ROWS)
        self._add(hits)
        self._pick(select)
        scanned = {s["ticker"] for s in idx}
        self.status.configure(text=f"스캔 결과에서 {len(hits)}종목 · 스캔에 없는 종목 찾는 중…")
        log = lambda m: self.host.q.put(("log", m))  # noqa: E731

        def work():
            try:
                extra = earnscan.outside(q, scanned, log=log)
            except Exception as ex:  # noqa: BLE001
                extra = []
                log(f"종목 목록 검색 실패: {ex}")
            self.host.q.put(("call", lambda: self._outside_done(seq, q, len(hits), extra, select)))
        threading.Thread(target=work, daemon=True).start()

    def _outside_done(self, seq, q, n_hits, extra, select):
        if seq != self._seq or not self.winfo_exists():       # 그 사이 다른 검색을 했거나 창을 닫음
            return
        keep = extra[: max(MAX_ROWS - n_hits, 10)]
        self._add(keep + [s for s in extra[len(keep):] if s.get("raw")])     # '티커 그대로 조회' 후보는 잘리지 않게
        if not self.tree.selection():
            self._pick(select)
        if n_hits or extra:
            self.status.configure(text=f"스캔 결과에서 {n_hits}종목" + (f" · 스캔에 없는 종목 {len(extra)}개" if extra else ""))
        else:
            self.status.configure(text=f"'{q}' 에 맞는 종목이 없습니다.")
            self._card([(f"'{q}' 에 맞는 종목을 찾지 못했습니다.", "h"), ("", None),
                        ("· 국장: 종목명 일부(삼성), 종목코드 6자리(005930), 초성(ㅅㅅㅈㅈ)", None),
                        ("· 미장: 티커(NVDA, BRK.B) 또는 영문 회사명(nvidia) — 한글 이름(엔비디아)으로는 찾지 못합니다", None),
                        ("· 우선주·ETF·스팩·리츠는 종목 목록에서 제외돼 있습니다", None)])

    def _add(self, stocks):
        for s in stocks:
            iid = f"s{len(self.items)}"
            combo = str(s.get("combo", ""))
            tag = ("out" if not s.get("scanned") else "both" if combo.startswith("⭐") else "now" if "🟢" in combo
                   else "looked" if s.get("looked_up") else "")
            self.tree.insert("", "end", iid=iid, values=values_of(s), tags=(tag,) if tag else ())
            self.items[iid] = s

    def _pick(self, ticker=None):
        kids = self.tree.get_children()
        if not kids:
            return
        iid = next((k for k in kids if self.items[k]["ticker"] == ticker), None) if ticker else None
        if ticker and iid is None:
            return                                            # 고르려던 종목이 아직 안 나옴 (목록 검색 뒤 다시 시도)
        iid = iid or kids[0]
        self.tree.selection_set(iid)
        self.tree.see(iid)

    # ------------------------------------------------------------------ 선택·상세
    def _sel(self):
        s = self.tree.selection()
        return self.items.get(s[0]) if s else None

    def _card(self, lines):
        self.txt.configure(state="normal")
        self.txt.delete("1.0", "end")
        for text, tag in lines:
            self.txt.insert("end", text + "\n", (tag,) if tag else ())
        self.txt.configure(state="disabled")

    def _buttons(self, s):
        sc = bool(s and s.get("scanned"))
        on = lambda ok: "normal" if ok else "disabled"  # noqa: E731
        self.b_chart.configure(state=on(sc))
        self.b_combo.configure(state=on(sc and s.get("in_combo")))
        self.b_em.configure(state=on(sc and s.get("in_em")))
        self.b_ei.configure(state=on(sc and s.get("in_ei")))
        self.b_look.configure(state=on(bool(s) and not sc))
        self.b_hold.configure(state=on(bool(s)))

    def _selected(self):
        s = self._sel()
        self._buttons(s)
        if not s:
            return
        if s.get("scanned"):
            self._card(earnscan.card(s["ticker"], self.host.out))
        else:
            self._card(outside_text(s, self.host.out is not None))

    def _double(self):
        s = self._sel()
        if not s:
            return
        self._chart() if s.get("scanned") else self._lookup()

    def _chart(self):
        s = self._sel()
        if s and s.get("scanned"):
            self.host.chart_ticker(s["ticker"])

    def _goto(self, where):
        s = self._sel()
        if s and s.get("scanned"):
            self.host.show_in_table(where, s["ticker"])

    def _hold(self):
        s = self._sel()
        if s:
            self.host.hold.add({k: s.get(k) for k in ("ticker", "code", "name", "market")})

    # ------------------------------------------------------------------ 스캔에 없는 종목 조회
    def _lookup(self):
        s = self._sel()
        if not s or s.get("scanned"):
            return
        stock = {k: s[k] for k in ("ticker", "code", "name", "market") if k in s}
        label = s["ticker"] if s.get("raw") else s.get("name", s["ticker"])

        def done(ok, msg):
            if not self.winfo_exists():
                return
            self.b_look.configure(text="🔄 이 종목 지금 조회")
            if ok:
                self.search(select=stock["ticker"])           # 이제 '스캔 결과에 있음' 으로 다시 찾아 보여 준다
            else:
                self.status.configure(text="조회 실패")
                self._card([(f"{label} — 조회하지 못했습니다.", "h"), ("", None), (msg, "warn")])
                self._buttons(self._sel())
        if self.host.lookup(stock, done):
            self.b_look.configure(state="disabled", text="조회 중…")
            self.status.configure(text=f"{label} 조회 중… (가격 · 전망치 · 공시)")
            self._card([(f"{label} 조회 중입니다…", "h"), ("", None),
                        ("가격·애널리스트 전망치·공시를 받아 두 전략으로 판정합니다. 보통 10초~1분쯤 걸립니다.", None)])
