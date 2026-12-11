"""💼 보유 종목 탭 — 통합 창(es_app) 안에서 쓴다. 점검 로직은 holdings.py."""
from __future__ import annotations

import datetime as dt
import os
import sys
import tkinter as tk
import tkinter.font as tkfont
from tkinter import ttk, messagebox

import pandas as pd

import earnscan
import holdings
import stocksearch
import uitable

IS_WIN = sys.platform.startswith("win")
FONT = ("Malgun Gothic", 10) if IS_WIN else ("TkDefaultFont", 10)
COLS = [
    ("status", "상태", 105), ("market", "시장", 65), ("code", "코드", 80), ("name", "종목명", 170),
    ("buy_price", "매수가", 90), ("price", "현재가", 90), ("pnl", "수익률", 75), ("days", "보유일", 60),
    ("stop_txt", "손절가", 130), ("to_stop", "손절까지", 75), ("alerts", "점검 내용 (🔴 매도 검토 · 🟡 주의)", 640),
    ("fair_value", "적정가치", 95), ("ei_verdict", "변곡점 판정", 160), ("grade", "모멘텀 등급", 90),
    ("fy1_rev30", "올해 전망 30일", 105), ("earn_date", "다음 실적 발표", 110), ("buy_date", "매수일", 95),
    ("qty", "수량", 70), ("memo", "메모", 220),
]
LEFT = {"status", "name", "alerts", "ei_verdict", "memo", "stop_txt"}
TAGS = {holdings.SELL: "sell", holdings.WATCH: "watch", holdings.HOLD: "hold", holdings.NODATA: "nodata"}
COPY_ABOUT = ("내용: 내가 보유한 종목의 점검 결과 — 매수가·현재가·수익률과 매도 검토·주의 신호. "
              "신호는 스크리너 기준에 따른 점검이고 매도 추천이 아닙니다. 수치는 스캔한 시점 기준입니다.")
INTRO = ("산 종목을 넣어 두면 스캔할 때마다(⏰ 자동 스캔 포함) 매도·주의 신호를 점검합니다.   "
         "🔴 매도 검토 = 손절가 이탈 · 전망치가 꺾이는 중   "
         "🟡 주의 = 촉매 부정 신호 · 적정가치 도달 · 200일선/50일선 아래 · 실적 발표 임박 · 위험 점검 사유\n"
         "신호는 '팔아라'가 아니라 투자 이유가 아직 유효한지 다시 볼 때라는 표시입니다. 스캔 범위 밖의 보유 종목도 스캔할 때 함께 조회합니다. "
         f"손절가를 적지 않으면 매수가 −{holdings.DEFAULT_STOP:.0%}를 씁니다.")


def _nan(v):
    return v is None or (isinstance(v, float) and pd.isna(v))


def fmt(key, r):
    v = r.get(key)
    if key == "stop_txt":
        s = r.get("stop_used")
        return "-" if _nan(s) else fmt_price(s, r) + str(r.get("stop_note") or "")
    if _nan(v) or v == "":
        return "-"
    if key in ("buy_price", "price", "fair_value"):
        return fmt_price(v, r)
    if key in ("pnl", "to_stop", "fy1_rev30"):
        return f"{v * 100:+.1f}%"
    if key in ("days", "qty", "rs"):
        return f"{v:,.0f}"
    return str(v)


def fmt_price(v, r):
    return f"{v:,.0f}" if r.get("market") != "US" and v >= 1000 else f"{v:,.2f}"


class HoldingsPanel(ttk.Frame):
    """host = 통합 창 (out · log · lookup · chart_ticker · open_search · search_index 를 쓴다).
    주도주 스크리너는 보유 목록 파일·점검 규칙·칸이 달라서 load/save/evaluate/cols/intro 를 따로 넘긴다."""

    def __init__(self, parent, host, *, load=None, save=None, evaluate=None, cols=None, intro=None, left=None,
                 stop_hint=None, detail_label="🔎 두 전략 판정 보기", copy_app=""):
        super().__init__(parent)
        self.host = host
        self.load_items = load or holdings.load
        self.save_items = save or holdings.save
        self.evaluate = evaluate or holdings.evaluate
        self.cols = cols or COLS
        self.left = left or LEFT
        self.intro = intro or INTRO
        self.stop_hint = stop_hint or f"손절가 (선택 — 비우면 매수가 −{holdings.DEFAULT_STOP:.0%})"
        self.detail_label = detail_label
        self.copy_app = copy_app                      # 복사한 글 맨 위에 적을 프로그램 이름
        self.rows: dict = {}
        self.df = pd.DataFrame()
        self._build()
        self.show(None)

    # ------------------------------------------------------------------ UI
    def _build(self):
        bar = ttk.Frame(self, padding=(8, 6, 8, 2))
        bar.pack(fill="x")
        ttk.Button(bar, text="＋ 보유 종목 추가", command=self.add).pack(side="left")
        ttk.Button(bar, text="수정", command=self.edit).pack(side="left", padx=4)
        ttk.Button(bar, text="삭제", command=self.delete).pack(side="left")
        ttk.Button(bar, text="📈 차트", command=self._chart).pack(side="left", padx=(12, 4))
        ttk.Button(bar, text=self.detail_label, command=self._detail).pack(side="left")
        self.sum_lbl = ttk.Label(bar, foreground="#333")
        self.sum_lbl.pack(side="left", padx=14)
        ttk.Label(self, text=self.intro, foreground="#555", padding=(8, 2, 8, 4), justify="left").pack(fill="x")
        frame = ttk.Frame(self)
        frame.pack(fill="both", expand=True, padx=8, pady=(0, 6))
        tree = ttk.Treeview(frame, columns=[c[0] for c in self.cols], show="headings")
        for key, title, w in self.cols:
            tree.heading(key, text=title)
            tree.column(key, width=w, minwidth=40, anchor="w" if key in self.left else "center", stretch=False)
        ys = ttk.Scrollbar(frame, orient="vertical", command=tree.yview)
        xs = ttk.Scrollbar(frame, orient="horizontal", command=tree.xview)
        tree.configure(yscrollcommand=ys.set, xscrollcommand=xs.set)
        tree.grid(row=0, column=0, sticky="nsew")
        ys.grid(row=0, column=1, sticky="ns")
        xs.grid(row=1, column=0, sticky="ew")
        frame.rowconfigure(0, weight=1)
        frame.columnconfigure(0, weight=1)
        tree.tag_configure("sell", background="#f8d0d0", font=(FONT[0], 10, "bold"))
        tree.tag_configure("watch", background="#fff3c4")
        tree.tag_configure("hold", background="#eefaf0")
        tree.tag_configure("nodata", foreground="#777")
        tree.bind("<Double-1>", lambda e: self._detail())
        uitable.enable_copy(tree, self.copy_app, COPY_ABOUT, self.host.log)
        self.tree = tree

    # ------------------------------------------------------------------ 표
    def show(self, out, items=None):
        """보유 종목을 점검해 표를 채운다. 반환 점검표(DataFrame). items 를 주면 저장 파일 대신 그것을 쓴다."""
        items = self.load_items() if items is None else items
        self.items = items
        self.df = self.evaluate(items, out)
        self.tree.delete(*self.tree.get_children())
        self.rows = {}
        keys = [k for k, _, _ in self.cols]
        allvals = []
        for i, r in enumerate(self.df.to_dict("records") if not self.df.empty else []):
            iid = f"h{i}"
            vals = [fmt(k, r) for k in keys]
            self.tree.insert("", "end", iid=iid, values=vals, tags=(TAGS.get(r.get("status"), ""),))
            self.rows[iid] = r
            allvals.append(vals)
        if allvals:
            if not hasattr(self, "_font"):
                self._font = tkfont.Font(family=FONT[0], size=10, weight="bold")
            uitable.autosize(self.tree, self.cols, allvals, self._font,
                             floor=lambda key, w: w if key in self.left else 40, cap=900)
        self.sum_lbl.configure(text=holdings.summary(self.df) or "보유 종목이 없습니다 — '＋ 보유 종목 추가'로 넣으세요.")
        return self.df

    def refresh(self):
        return self.show(self.host.out)

    def _sel(self):
        return self.rows.get(uitable.pick(self.tree))        # 여러 행을 골랐으면 마지막에 누른 행

    def _chart(self):
        r = self._sel()
        if r:
            self.host.chart_ticker(r["ticker"])

    def _detail(self):
        r = self._sel()
        if r:
            self.host.open_search(str(r.get("code") or r["ticker"]))

    def save_csv(self, folder, stamp):
        if not self.df.empty:
            self.df.drop(columns=["n_red", "n_yellow"], errors="ignore").to_csv(
                os.path.join(folder, f"보유종목_점검_{stamp}.csv"), index=False, encoding="utf-8-sig")

    # ------------------------------------------------------------------ 추가·수정·삭제
    def add(self, stock=None):
        HoldingDialog(self, stock=stock)

    def edit(self):
        r = self._sel()
        if not r:
            messagebox.showinfo("알림", "수정할 종목을 고르세요.", parent=self)
            return
        HoldingDialog(self, stock={k: r.get(k) for k in ("ticker", "code", "name", "market")}, old=r)

    def delete(self):
        r = self._sel()
        if not r:
            return
        if messagebox.askyesno("삭제", f"{r.get('name')} ({r['ticker']}) 을(를) 보유 종목에서 뺄까요?", parent=self):
            self.save_items(holdings.remove(self.load_items(), r["ticker"]))
            self.refresh()

    def saved(self, item):
        """보유 종목이 저장된 뒤: 표를 다시 채우고, 스캔 결과에 없는 종목이면 그 종목만 바로 조회한다."""
        self.refresh()
        out = self.host.out
        if out is None:
            return
        have = {s["ticker"] for s in self.host.search_index()}
        if item["ticker"] not in have:
            self.host.lookup({k: item[k] for k in ("ticker", "code", "name", "market")}, lambda ok, msg: self.refresh())


class HoldingDialog(tk.Toplevel):
    def __init__(self, panel: HoldingsPanel, stock=None, old=None):
        super().__init__(panel)
        self.panel, self.stock, self.cands = panel, stock, []
        self.title("보유 종목 " + ("수정" if old else "추가"))
        self.resizable(False, False)
        f = ttk.Frame(self, padding=12)
        f.pack(fill="both", expand=True)
        ttk.Label(f, text="종목").grid(row=0, column=0, sticky="w", pady=3)
        self.var_q = tk.StringVar()
        self.ent_q = ttk.Entry(f, textvariable=self.var_q, width=26)
        self.ent_q.grid(row=0, column=1, sticky="w")
        self.ent_q.bind("<Return>", lambda e: self.find())
        self.btn_find = ttk.Button(f, text="찾기", width=6, command=self.find)
        self.btn_find.grid(row=0, column=2, padx=4)
        self.lst = tk.Listbox(f, height=6, width=52, exportselection=False)
        self.lst.grid(row=1, column=1, columnspan=2, sticky="w", pady=(0, 6))
        self.lst.bind("<<ListboxSelect>>", lambda e: self._pick())
        self.sel_lbl = ttk.Label(f, text="종목명·코드·티커로 찾아서 고르세요 (목록에 없는 미장 종목은 티커를 그대로)", foreground="#666")
        self.sel_lbl.grid(row=2, column=1, columnspan=2, sticky="w")
        self.vars = {}
        fields = (("buy_price", "매수가 *"), ("buy_date", "매수일"), ("qty", "수량 (선택)"),
                  ("stop", panel.stop_hint), ("memo", "메모 (선택)"))
        for i, (k, lab) in enumerate(fields, start=3):
            ttk.Label(f, text=lab).grid(row=i, column=0, sticky="w", pady=3, padx=(0, 8))
            v = tk.StringVar(value="" if old is None or _nan(old.get(k)) else
                             (f"{old[k]:g}" if isinstance(old[k], float) else str(old[k])))
            self.vars[k] = v
            ttk.Entry(f, textvariable=v, width=40 if k == "memo" else 18).grid(row=i, column=1, columnspan=2, sticky="w")
        if not self.vars["buy_date"].get():
            self.vars["buy_date"].set(dt.date.today().isoformat())
        bar = ttk.Frame(f)
        bar.grid(row=9, column=0, columnspan=3, sticky="e", pady=(10, 0))
        ttk.Button(bar, text="저장", command=self.ok).pack(side="left", padx=4)
        ttk.Button(bar, text="취소", command=self.destroy).pack(side="left")
        if stock:
            self._set_stock(stock)
            if old:                                   # 수정할 때는 종목을 바꾸지 않는다
                self.ent_q.configure(state="disabled")
                self.btn_find.configure(state="disabled")
        else:
            self.ent_q.focus_set()

    def _set_stock(self, s):
        self.stock = {k: s.get(k) for k in ("ticker", "code", "name", "market")}
        self.sel_lbl.configure(text=f"선택: [{s.get('market', '-')}] {s.get('name') or s['ticker']} ({s.get('code') or s['ticker']})",
                               foreground="#1a5d1a")

    def find(self):
        q = self.var_q.get().strip()
        if not q:
            return
        idx = self.panel.host.search_index()
        hits = stocksearch.find(q, idx, limit=20)
        try:
            hits += earnscan.outside(q, {s["ticker"] for s in idx}, log=self.panel.host.log, limit=20)
        except Exception as e:  # noqa: BLE001
            self.panel.host.log(f"종목 목록 검색 실패: {e}")
        self.cands = hits
        self.lst.delete(0, "end")
        for s in hits:
            name = "(목록에 없는 티커 — 그대로 사용)" if s.get("raw") else s.get("name")
            self.lst.insert("end", f"[{s.get('market', '-')}] {name} ({s.get('code') or s['ticker']})")
        if len(hits) == 1:
            self.lst.selection_set(0)
            self._pick()
        elif not hits:
            self.sel_lbl.configure(text=f"'{q}' 에 맞는 종목이 없습니다.", foreground="#b9770e")

    def _pick(self):
        sel = self.lst.curselection()
        if sel:
            self._set_stock(self.cands[sel[0]])

    def ok(self):
        if not self.stock:
            messagebox.showwarning("알림", "종목을 찾아서 고르세요.", parent=self)
            return
        try:
            items = holdings.upsert(self.panel.load_items(), {**self.stock, **{k: v.get() for k, v in self.vars.items()}})
        except ValueError as e:
            messagebox.showwarning("알림", str(e), parent=self)
            return
        self.panel.save_items(items)
        item = next(h for h in items if h["ticker"] == str(self.stock["ticker"]).upper())
        self.destroy()
        self.panel.saved(item)
