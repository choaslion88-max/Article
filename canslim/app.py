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
import universe

APP_TITLE = "CAN SLIM 종목 추천기 (국장 · 미장)"
FONT = ("Malgun Gothic", 10) if sys.platform.startswith("win") else ("TkDefaultFont", 10)

LEADER_COLS = [
    ("rank", "순위", 45), ("market", "시장", 65), ("code", "코드", 80), ("name", "종목명", 170),
    ("price", "현재가", 90), ("score", "점수", 55),
    ("C", "C", 30), ("A", "A", 30), ("N", "N", 30), ("S", "S", 30), ("L", "L", 30),
    ("I", "I", 30), ("M", "M", 30),
    ("q_growth", "분기EPS%", 80), ("a_growth", "연EPS%", 70), ("rev_growth", "매출%", 65),
    ("rs", "RS", 45), ("from_high", "고점대비", 75), ("ud_ratio", "업/다운볼륨", 85),
    ("inst", "기관%", 60), ("action", "매수 판단", 210),
]
BUY_COLS = [
    ("rank", "순위", 45), ("market", "시장", 65), ("code", "코드", 80), ("name", "종목명", 150),
    ("action", "판단", 230), ("bp_status", "상태", 120), ("price", "현재가", 90),
    ("pivot", "매수기준가(피벗)", 115), ("buy_hi", "매수 상한(+5%)", 110), ("ext", "피벗 대비", 75),
    ("bo_vol", "돌파 거래량", 85), ("stop", "손절가(-7%)", 95), ("target", "1차 목표(+20%)", 105),
    ("base_weeks", "베이스(주)", 75), ("base_depth", "베이스 깊이", 80), ("score", "점수", 55),
    ("source", "출처", 110),
]
TURN_COLS = [
    ("rank", "순위", 45), ("market", "시장", 65), ("code", "코드", 80), ("name", "종목명", 170),
    ("price", "현재가", 90), ("score", "점수", 55),
    ("rs", "RS", 45), ("rs_chg", "RS변화", 60), ("q_growth", "분기EPS%", 80),
    ("from_high", "고점대비", 75), ("from_low", "저점대비", 75), ("vol_surge", "거래량배수", 80),
    ("action", "매수 판단", 210), ("signals", "발생 신호", 420),
]


def fmt(key, v, market=""):
    if v is None or (isinstance(v, float) and pd.isna(v)):
        return "-"
    if key in ("q_growth", "a_growth", "rev_growth", "from_high", "from_low", "inst", "ext", "base_depth"):
        return f"{v * 100:+.0f}%" if key != "inst" else f"{v * 100:.0f}%"
    if key in ("price", "pivot", "buy_hi", "stop", "target"):
        return f"{v:,.0f}" if market != "US" else f"{v:,.2f}"
    if key in ("ud_ratio", "vol_surge", "bo_vol"):
        return f"{v:.2f}"
    if key == "base_weeks":
        return f"{v:.0f}"
    if key in ("rs", "rs_chg", "rank"):
        return f"{int(v)}"
    return str(v)


class App(tk.Tk):
    def __init__(self):
        super().__init__()
        self.title(APP_TITLE)
        self.geometry("1350x780")
        self.option_add("*Font", FONT)
        style = ttk.Style(self)
        try:
            style.theme_use("vista" if sys.platform.startswith("win") else "clam")
        except tk.TclError:
            pass
        style.configure("Treeview", rowheight=24)
        self.q: queue.Queue = queue.Queue()
        self.results = {"buy": pd.DataFrame(), "leaders": pd.DataFrame(), "turn": pd.DataFrame()}
        self._build()
        self.after(100, self._poll)

    # ------------------------------------------------------------------ UI
    def _build(self):
        top = ttk.Frame(self, padding=8)
        top.pack(fill="x")

        self.var_kr = tk.BooleanVar(value=True)
        self.var_us = tk.BooleanVar(value=True)
        ttk.Checkbutton(top, text="국장 (KOSPI·KOSDAQ)", variable=self.var_kr).pack(side="left")
        ttk.Label(top, text=" 시총 상위").pack(side="left")
        self.var_kr_n = tk.StringVar(value="500")
        ttk.Combobox(top, textvariable=self.var_kr_n, values=["100", "300", "500", "1000", "2000"],
                     width=6, state="readonly").pack(side="left")
        ttk.Label(top, text="종목   ").pack(side="left")

        ttk.Checkbutton(top, text="미장 (S&P500", variable=self.var_us).pack(side="left")
        self.var_ndx = tk.BooleanVar(value=True)
        ttk.Checkbutton(top, text="+ 나스닥100)", variable=self.var_ndx).pack(side="left")

        ttk.Label(top, text="    결과 개수").pack(side="left")
        self.var_top = tk.StringVar(value="30")
        ttk.Combobox(top, textvariable=self.var_top, values=["10", "20", "30", "50", "100"],
                     width=5, state="readonly").pack(side="left")

        self.btn = ttk.Button(top, text="▶ 스캔 시작", command=self.start)
        self.btn.pack(side="left", padx=12)
        ttk.Button(top, text="CSV 저장", command=self.save_csv).pack(side="left")
        ttk.Button(top, text="도움말", command=self.help).pack(side="left", padx=6)

        self.mkt = ttk.Label(self, text="시장 방향(M): 스캔 후 표시", padding=(8, 0), foreground="#1a5fb4")
        self.mkt.pack(fill="x")

        prog = ttk.Frame(self, padding=(8, 4))
        prog.pack(fill="x")
        self.pbar = ttk.Progressbar(prog, mode="determinate")
        self.pbar.pack(side="left", fill="x", expand=True)
        self.plabel = ttk.Label(prog, text="대기 중", width=30)
        self.plabel.pack(side="left", padx=6)

        self.nb = ttk.Notebook(self)
        self.nb.pack(fill="both", expand=True, padx=8, pady=4)
        self.tree_buy = self._make_tree(self.nb, BUY_COLS)
        self.tree_lead = self._make_tree(self.nb, LEADER_COLS)
        self.tree_turn = self._make_tree(self.nb, TURN_COLS)
        self.nb.add(self.tree_buy.master, text="  🎯 매수 시점  ")
        self.nb.add(self.tree_lead.master, text="  🔥 지금 잘나가는 주도주 (CAN SLIM 충족)  ")
        self.nb.add(self.tree_turn.master, text="  📈 추세 전환 – 이제 잘나갈 후보  ")

        logf = ttk.Frame(self, padding=(8, 0, 8, 8))
        logf.pack(fill="x")
        self.log_txt = tk.Text(logf, height=7, state="disabled", bg="#f6f6f6")
        self.log_txt.pack(fill="x")
        self.log("종목을 더블클릭하면 차트/정보 페이지(네이버금융·Finviz)가 열립니다.")
        self.log("※ 본 프로그램은 투자 참고용이며 투자 권유가 아닙니다. 최종 판단은 본인 책임입니다.")

    def _make_tree(self, parent, cols):
        frame = ttk.Frame(parent)
        tree = ttk.Treeview(frame, columns=[c[0] for c in cols], show="headings")
        for key, title, w in cols:
            tree.heading(key, text=title, command=lambda k=key, t=tree: self._sort(t, k, False))
            anchor = "w" if key in ("name", "signals") else "center"
            # stretch=False: 열이 많아 창보다 넓어도 강제로 좁혀지지 않음 (가로 스크롤로 보기)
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
        tree.tag_configure("watch", background="#fff6bf")
        tree.bind("<Double-1>", lambda e, t=tree: self._open(t))
        return tree

    def _sort(self, tree, col, rev):
        def key(v):
            s = str(v).replace(",", "").replace("%", "").replace("+", "")
            try:
                return (0, float(s))
            except ValueError:
                return (1, s)
        items = [(tree.set(k, col), k) for k in tree.get_children("")]
        items.sort(key=lambda x: key(x[0]), reverse=rev)
        for i, (_, k) in enumerate(items):
            tree.move(k, "", i)
        tree.heading(col, command=lambda: self._sort(tree, col, not rev))

    def _open(self, tree):
        sel = tree.selection()
        if not sel:
            return
        market, code = tree.set(sel[0], "market"), tree.set(sel[0], "code")
        if market == "US":
            webbrowser.open(f"https://finviz.com/quote.ashx?t={code}")
        else:
            webbrowser.open(f"https://finance.naver.com/item/main.naver?code={code}")

    # ------------------------------------------------------------------ 로그 / 진행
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
                    self.mkt.configure(text="시장 방향(M)  " + payload)
                elif kind == "done":
                    self._show(*payload)
                elif kind == "error":
                    self.btn.configure(state="normal")
                    self.plabel.configure(text="오류")
                    messagebox.showerror("오류", payload)
        except queue.Empty:
            pass
        self.after(100, self._poll)

    # ------------------------------------------------------------------ 실행
    def start(self):
        if not (self.var_kr.get() or self.var_us.get()):
            messagebox.showwarning("알림", "국장 또는 미장을 하나 이상 선택하세요.")
            return
        self.btn.configure(state="disabled")
        for t in (self.tree_buy, self.tree_lead, self.tree_turn):
            t.delete(*t.get_children())
        opts = dict(kr=self.var_kr.get(), us=self.var_us.get(), kr_n=int(self.var_kr_n.get()),
                    ndx=self.var_ndx.get(), top=int(self.var_top.get()))
        threading.Thread(target=self._worker, args=(opts,), daemon=True).start()

    def _worker(self, o):
        log = lambda m: self.q.put(("log", m))  # noqa: E731
        prog = lambda label, a, b: self.q.put(("prog", (label, a, b)))  # noqa: E731
        try:
            log("벤치마크 지수 다운로드...")
            bidx = screener.download_prices(list(universe.BENCHMARKS.values()), log=log)
            bench = {k: bidx.get(v) for k, v in universe.BENCHMARKS.items()}
            mtxt = []
            for k, label in (("KOSPI", "코스피"), ("KOSDAQ", "코스닥"), ("US", "S&P500"), ("NASDAQ", "나스닥")):
                md = screener.market_direction(bench.get(k))
                mtxt.append(f"{label}: {md['state']}")
                log(f"  [M] {label}: {md['text']}")
            self.q.put(("market", "   |   ".join(mtxt)))

            leaders, turns = [], []
            groups = []
            if o["kr"]:
                groups.append(("국장", universe.load_kr(o["kr_n"], log=log)))
            if o["us"]:
                groups.append(("미장", universe.load_us(o["ndx"], log=log)))
            for label, uni in groups:
                log(f"===== {label} 스캔 ({len(uni)}종목) =====")
                l, t = screener.run_scan(
                    uni, bench, top_n=o["top"], log=log,
                    progress=lambda kind, a, b, lb=label: prog(f"{lb} {kind}", a, b))
                leaders.append(l)
                turns.append(t)
            ldf = pd.concat([d for d in leaders if not d.empty], ignore_index=True) if any(not d.empty for d in leaders) else pd.DataFrame()
            tdf = pd.concat([d for d in turns if not d.empty], ignore_index=True) if any(not d.empty for d in turns) else pd.DataFrame()
            self.q.put(("done", (ldf, tdf)))
        except Exception:  # noqa: BLE001
            self.q.put(("error", traceback.format_exc()))

    def _fill(self, tree, df, cols):
        if df.empty:
            return
        df = df.copy()
        if "rs" in df and "rs_1m" in df:
            df["rs_chg"] = df["rs"].fillna(0) - df["rs_1m"].fillna(0)
        # 시장별 순위
        df["rank"] = df.groupby(df["market"] == "US").cumcount() + 1
        for _, r in df.iterrows():
            vals = [fmt(k, r.get(k), r["market"]) for k, _, _ in cols]
            act = str(r.get("action") or "")
            tag = "buy" if act == buypoint.BUY_NOW else "watch" if act.startswith("👀") else \
                ("us" if r["market"] == "US" else "kr")
            tree.insert("", "end", values=vals, tags=(tag,))
        self._autofit(tree, cols)

    def _autofit(self, tree, cols):
        """각 열 너비를 제목/내용 중 가장 긴 글자에 맞춤 (굵은 글씨 행 기준 여유 포함)."""
        f = tkfont.Font(family=FONT[0], size=10, weight="bold")
        rows = [tree.item(k, "values") for k in tree.get_children("")]
        for i, (key, title, w) in enumerate(cols):
            texts = [title] + [str(r[i]) for r in rows if i < len(r)]
            need = max(f.measure(t) for t in texts) + 24
            tree.column(key, width=max(w, min(need, 600)))

    def _show(self, ldf, tdf):
        bdf = buypoint.buy_table(ldf, tdf)
        self.results = {"buy": bdf, "leaders": ldf, "turn": tdf}
        self._fill(self.tree_buy, bdf, BUY_COLS)
        self.nb.select(0)
        self._fill(self.tree_lead, ldf, LEADER_COLS)
        self._fill(self.tree_turn, tdf, TURN_COLS)
        self.btn.configure(state="normal")
        self.plabel.configure(text=f"완료: 주도주 {len(ldf)} / 추세전환 {len(tdf)}")
        self.log(f"스캔 완료 — 주도주 {len(ldf)}종목, 추세전환 {len(tdf)}종목")
        self._alert(bdf)

    def _alert(self, bdf):
        if bdf.empty:
            return
        now = bdf[bdf["action"] == buypoint.BUY_NOW]
        watch = bdf[bdf["bp_status"] == "피벗 근접"]
        if not now.empty:
            lines = [f"• [{r.market}] {r['name']} ({r.code})  현재가 {fmt('price', r.price, r.market)}"
                     f"  → 손절 {fmt('stop', r.stop, r.market)} / 목표 {fmt('target', r.target, r.market)}"
                     for _, r in now.iterrows()]
            messagebox.showinfo("🟢 지금 매수!", "지금 매수 조건을 모두 충족한 종목\n\n" + "\n".join(lines)
                                + "\n\n※ 매수 후 손절가 이탈 시 반드시 손절하세요.")
        else:
            blocked = bdf[bdf["bp_status"] == "매수 구간"]
            msg = "지금 매수 조건을 모두 충족한 종목이 없습니다.\n"
            if not blocked.empty:
                msg += (f"\n종목은 매수 구간이지만 시장이 약해 보류: {len(blocked)}종목"
                        f" ({', '.join(blocked['name'].head(5))})")
            if not watch.empty:
                msg += (f"\n피벗 근접(돌파 감시): {len(watch)}종목"
                        f" ({', '.join(watch['name'].head(5))})")
            messagebox.showinfo("매수 시점 결과", msg)

    def save_csv(self):
        if all(d.empty for d in self.results.values()):
            messagebox.showinfo("알림", "먼저 스캔을 실행하세요.")
            return
        d = filedialog.askdirectory(title="CSV 저장 폴더 선택")
        if not d:
            return
        stamp = dt.datetime.now().strftime("%Y%m%d_%H%M")
        for key, name in (("buy", "매수시점"), ("leaders", "주도주"), ("turn", "추세전환")):
            df = self.results[key]
            if not df.empty:
                df.to_csv(os.path.join(d, f"canslim_{name}_{stamp}.csv"), index=False, encoding="utf-8-sig")
        self.log(f"CSV 저장 완료: {d}")

    def help(self):
        messagebox.showinfo("CAN SLIM 기준", HELP)


HELP = """[매수 시점 탭] 주도주·추세전환 후보의 매수 타이밍
 🟢 지금 매수! = 아래 3가지를 모두 충족
   ① 5주 이상 바닥을 다진 베이스의 고점(피벗)을 최근 10일 안에 종가로 돌파
   ② 현재가가 피벗 ~ +5% 이내 (그 이상은 추격 금지)
   ③ 돌파일 거래량이 50일 평균의 1.4배 이상
   + 시장(M)이 '상승 추세' 또는 '상승 전환 확인(팔로스루)'
 👀 피벗 근접 = 피벗 아래 5% 이내. 거래량 실린 돌파가 나오면 매수
 손절가 = 피벗 -7%, 1차 목표 = 피벗 +20%
 ※ 장중에는 당일 거래량이 덜 집계되어 '거래량 부족'으로 나올 수 있으니
   장 마감 무렵/마감 후 다시 확인하세요.

[시장 방향(M)]
 상승 추세: 지수 > 50일선 > 200일선, 분배일 5일 이하
 반등 시도 n일째: 최저점 이후 첫 상승일부터 카운트
 상승 전환 확인(팔로스루): 반등 4일째 이후 +1.25%↑ & 거래량 증가
 조정/혼조: 200일선 위 / 하락 추세: 그 외

[주도주 탭] 지금 CAN SLIM 조건을 충족하는 종목 (100점 만점)
 C 분기 EPS 전년동기比 +25%↑ (20점)
 A 연간 EPS 성장률(3년 CAGR) +25%↑ (15점)
 N 52주 고점 -15% 이내 (15점)
 S 상승일 거래량 > 하락일 거래량, 거래량 급증 (10점)
 L RS 등급 80↑ (유니버스 내 백분위, 25점)
 I 기관 보유 비중 (5점)
 M 지수 상승 추세 (10점)
 1차 조건: 주가 > 50일선 > 200일선, RS ≥ 70

[추세전환 탭] 하락/횡보 후 상승 추세로 전환 중인 종목
 골든크로스(50일선↑200일선, 40일 이내) 20점
 주가 200일선 상향 돌파(25일 이내) 15점
 50일선 하락→상승 전환 10점
 베이스 고점 돌파 + 거래량 1.5배↑ 20점
 RS 등급 1개월 대비 +15↑(15점) / +8↑(8점)
 분기 EPS 증가·가속 10점, 매집 거래량 5점, 시장 5점

O=충족  X=미충족  -=데이터 없음
데이터: Yahoo Finance (지연/누락이 있을 수 있음)
※ 투자 참고용이며 투자 권유가 아닙니다."""


if __name__ == "__main__":
    App().mainloop()
