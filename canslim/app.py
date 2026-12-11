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
import datacache
import autoscan
import health
import screener
import session
import settings
import uitable
import universe

APP_TITLE = "CAN SLIM 종목 추천기 (국장 · 미장)"
IS_WIN = sys.platform.startswith("win")
FONT = ("Malgun Gothic", 10) if IS_WIN else ("TkDefaultFont", 10)
WATCH_STATUSES = ("피벗 근접", "돌파(거래량 부족)", "매수 구간")

BUY_COLS = [
    ("rank", "순위", 45), ("market", "시장", 65), ("code", "코드", 80), ("name", "종목명", 150),
    ("action", "판단", 200), ("buy_reason", "판단 사유", 300), ("bp_status", "상태", 110),
    ("m_state", "시장(M)", 140), ("price", "현재가", 90),
    ("pattern", "패턴", 110), ("pivot", "피벗(매수 기준가)", 115), ("buy_hi", "매수 상한(+5%)", 110),
    ("ext", "피벗 대비", 75), ("bo_vol", "돌파일 거래량(기준 1.4배↑)", 170),
    ("today_vol_ratio", "오늘 거래량(50일 평균 대비)", 175), ("need_vol", "돌파 필요 거래량", 120),
    ("entry_basis", "손절·목표 기준가", 140), ("stop", "손절가(-7%)", 95), ("target", "1차 목표(+20%)", 105),
    ("rs", "RS", 45), ("rs_line", "RS선(52주 신고가?)", 135), ("cs_score", "CAN SLIM 점수", 95),
    ("score_detail", "점수 내역", 210), ("q_growth", "분기EPS%", 80), ("ni_q_growth", "분기순이익%(참고)", 120), ("data_time", "데이터 기준", 150), ("pivot_note", "피벗 근거", 600),
    ("source", "출처", 110),
]
RS90_COLS = [
    ("rank", "순위", 45), ("market", "시장", 65), ("code", "코드", 80), ("name", "종목명", 150), ("rs", "RS", 45),
    ("rs90_group", "RS 90↑ 단계", 290), ("action", "CAN SLIM 판단", 200), ("buy_reason", "판단 사유", 300),
    ("bp_status", "상태", 110), ("m_state", "시장(M)", 140), ("price", "현재가", 90),
    ("pattern", "패턴", 110), ("pivot", "피벗(매수 기준가)", 115), ("buy_hi", "매수 상한(+5%)", 110),
    ("ext", "피벗 대비", 75), ("bo_vol", "돌파일 거래량(기준 1.4배↑)", 170),
    ("today_vol_ratio", "오늘 거래량(50일 평균 대비)", 175), ("need_vol", "돌파 필요 거래량", 120),
    ("entry_basis", "손절·목표 기준가", 140), ("stop", "손절가(-7%)", 95), ("target", "1차 목표(+20%)", 105),
    ("rs_line", "RS선(52주 신고가?)", 135), ("cs_score", "CAN SLIM 점수", 95), ("score_detail", "점수 내역", 210),
    ("q_growth", "분기EPS%", 80), ("from_high", "고점대비", 75), ("data_time", "데이터 기준", 150),
    ("pivot_note", "피벗 근거", 600),
]
WATCH_COLS = [
    ("market", "시장", 65), ("code", "코드", 80), ("name", "종목명", 150),
    ("buy_price", "내 매수가", 90), ("pnl", "수익률", 70), ("sell_signal", "보유 신호", 190),
    ("action", "매수 판단", 200), ("buy_reason", "판단 사유", 300), ("bp_status", "상태", 110),
    ("m_state", "시장(M)", 140),
    ("price", "현재가", 90), ("pattern", "패턴", 110), ("pivot", "피벗(매수 기준가)", 115), ("ext", "피벗 대비", 75),
    ("bo_vol", "돌파일 거래량(기준 1.4배↑)", 170), ("today_vol_ratio", "오늘 거래량(50일 평균 대비)", 175),
    ("entry_basis", "손절·목표 기준가", 140), ("stop", "손절가(-7%)", 95), ("target", "1차 목표(+20%)", 105),
    ("rs", "RS", 45), ("rs_line", "RS선(52주 신고가?)", 135), ("cs_score", "CAN SLIM 점수", 95),
    ("score_detail", "점수 내역", 210), ("q_growth", "분기EPS%", 80), ("ni_q_growth", "분기순이익%(참고)", 120), ("data_time", "데이터 기준", 150), ("pivot_note", "피벗 근거", 600),
]
LEADER_COLS = [
    ("rank", "순위", 45), ("market", "시장", 65), ("code", "코드", 80), ("name", "종목명", 170),
    ("price", "현재가", 90), ("score", "CAN SLIM 점수", 95), ("score_detail", "점수 내역", 210),
    ("C", "C", 30), ("A", "A", 30), ("N", "N", 30), ("S", "S", 30), ("L", "L", 30),
    ("I", "I", 30), ("M", "M", 30),
    ("q_growth", "분기EPS%", 80), ("a_growth", "연EPS%", 70), ("ni_q_growth", "분기순이익%(참고)", 120),
    ("fin_src", "실적 출처", 85), ("eps_est_growth", "EPS전망%", 75),
    ("rev_growth", "매출%", 65), ("rs", "RS", 45), ("rs_line", "RS선(52주 신고가?)", 135),
    ("from_high", "고점대비", 75), ("ud_ratio", "업/다운볼륨", 85),
    ("inst", "기관·외인%", 75), ("flow_days", "외인·기관 순매수일", 120), ("sector", "업종", 120),
    ("action", "매수 판단", 200),
]
TURN_COLS = [
    ("rank", "순위", 45), ("market", "시장", 65), ("code", "코드", 80), ("name", "종목명", 170),
    ("price", "현재가", 90), ("score", "전환 점수", 70), ("cs_score", "CAN SLIM 점수", 95),
    ("rs", "RS", 45), ("rs_chg", "RS변화", 60), ("q_growth", "분기EPS%", 80), ("ni_q_growth", "분기순이익%(참고)", 120),
    ("from_high", "고점대비", 75), ("from_low", "저점대비", 75), ("vol_surge", "거래량배수", 80),
    ("action", "매수 판단", 200), ("signals", "발생 신호", 420),
]
BT_SUM_COLS = [
    ("조건", "조건", 330), ("신호 수", "신호 수", 65), ("거래 수", "거래 수", 65), ("미체결", "미체결(갭)", 80),
    ("승률", "승률", 65), ("평균 수익", "평균 수익", 75),
    ("중앙값", "중앙값", 65), ("익절 도달", "익절 도달", 75), ("손절", "손절", 65),
    ("평균 보유일", "평균 보유일", 80), ("같은기간 지수", "같은기간 지수", 95), ("초과수익", "초과수익(종목-지수)", 130),
]
BT_TRADE_COLS = [
    ("date", "신호일", 90), ("entry_date", "진입일", 90), ("market", "시장", 65), ("code", "코드", 80),
    ("name", "종목명", 150), ("pattern", "패턴", 110), ("pattern_valid", "패턴 유효", 70),
    ("entry", "진입가", 90), ("exit", "청산가", 90), ("gross_ret", "수익률(비용 전)", 105),
    ("ret", "수익률(비용 후)", 105), ("reason", "청산 사유", 80), ("days", "보유일", 55), ("rs", "RS", 45),
    ("market_ok", "시장OK", 60), ("trend_ok", "상승추세", 70), ("vol_ratio", "돌파 거래량", 85),
    ("bench_ret", "같은기간 지수", 95), ("exit_date", "청산일", 90),
]

PCT0 = {"q_growth", "a_growth", "rev_growth", "eps_est_growth", "from_high", "from_low", "ext", "base_depth"}
PRICE = {"price", "pivot", "buy_hi", "stop", "target", "entry", "exit", "buy_price"}


def fmt_shares(v, market):
    if _isnan(v):
        return "-"
    if market == "US":
        return f"{v / 1e6:,.2f}M주" if v >= 1e6 else f"{v / 1e3:,.0f}K주"
    return f"{v / 1e4:,.1f}만주" if v >= 1e4 else f"{v:,.0f}주"


def cell(key, row):
    """행 정보를 함께 써야 하는 칸 (거래량 기준 ✔/✘, (예상) 표시 등)."""
    mk = row.get("market", "")
    v = row.get(key)
    if key == "bo_vol":
        if _isnan(v):
            return "-"
        ok = v >= buypoint.BO_VOL
        est = "(예상)" if row.get("vol_est") and row.get("bo_days") == 0 else ""
        return f"{v:.2f}배{est} {'✔' if ok else '✘'}"
    if key == "today_vol_ratio":
        if _isnan(v):
            return "-"
        return f"{v:.2f}배" + (" (장중 예상)" if row.get("vol_est") else "")
    if key == "need_vol":
        if row.get("bp_status") not in ("피벗 근접", "베이스 형성 중", "피벗 위(돌파 미확인)", "돌파(거래량 부족)"):
            return "-"
        return "≥ " + fmt_shares(v, mk)
    if key == "pnl":
        return "-" if _isnan(v) else f"{v * 100:+.1f}%"
    if key in ("q_growth", "a_growth", "ni_q_growth"):
        note = row.get({"q_growth": "q_eps_note", "a_growth": "a_eps_note", "ni_q_growth": "ni_q_note"}[key])
        note = None if _isnan(note) else note
        if _isnan(v):
            return note or "-"                       # 흑자전환·적자지속은 증가율 대신 라벨로
        return f"{v * 100:+.0f}%" + (f"({note})" if note else "")
    return fmt(key, v, mk)


def _isnan(v):
    return v is None or (isinstance(v, float) and pd.isna(v))


def fmt(key, v, market=""):
    if _isnan(v):
        return "-"
    if key in PCT0:
        return f"{v * 100:+.0f}%"
    if key == "inst":
        return f"{v * 100:.0f}%"
    if key in ("ret", "bench_ret", "gross_ret"):
        return f"{v * 100:+.1f}%"
    if key in PRICE:
        return f"{v:,.0f}" if market != "US" else f"{v:,.2f}"
    if key in ("ud_ratio", "vol_surge", "bo_vol", "vol_ratio"):
        return f"{v:.2f}"
    if key == "base_weeks":
        return f"{v:.0f}"
    if key in ("rs", "rs_chg", "rank", "days"):
        return f"{int(v)}"
    if key in ("market_ok", "trend_ok", "pattern_valid"):
        return "O" if v else "X"
    if key in ("date", "exit_date", "entry_date"):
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
    if key in ("신호 수", "거래 수", "미체결"):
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
                        "watch": pd.DataFrame(), "rs90": pd.DataFrame()}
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
        self.after(600, lambda: autoscan.startup_notice("canslim", self.log, self))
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
        self.var_cache = datacache.tk_controls(top, self.cfg.get("use_cache", True), self.log)
        ttk.Button(top, text="📋 시장 판정 근거", command=self.show_market).pack(side="left")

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
        ttk.Label(row2, text="팔로스루 저점 기준").pack(side="left", padx=(16, 4))
        screener.RALLY_MODE = self.cfg.get("rally_mode", screener.RALLY_MODE)
        self.var_rally = tk.StringVar(value=screener.RALLY_MODES[screener.RALLY_MODE])
        cb = ttk.Combobox(row2, textvariable=self.var_rally, values=list(screener.RALLY_MODES.values()),
                          width=24, state="readonly")
        cb.pack(side="left")
        cb.bind("<<ComboboxSelected>>", lambda e: self._set_rally_mode())
        ttk.Label(row2, text="⭐ 관심종목 추가 (코드/티커):").pack(side="left", padx=(16, 4))
        self.var_add = tk.StringVar()
        ent = ttk.Entry(row2, textvariable=self.var_add, width=12)
        ent.pack(side="left")
        ent.bind("<Return>", lambda e: self.add_watch_input())
        ttk.Button(row2, text="추가", command=self.add_watch_input).pack(side="left", padx=4)
        autoscan.tk_button(row2, "canslim", self.log, before_save=lambda: settings.save(self._collect_cfg()))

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
        self.tree_rs90 = self._make_tree(self.nb, RS90_COLS)
        self.tree_watch = self._make_tree(self.nb, WATCH_COLS)
        self.tree_lead = self._make_tree(self.nb, LEADER_COLS)
        self.tree_turn = self._make_tree(self.nb, TURN_COLS)
        ttk.Label(self.tree_buy.master, text=buypoint.RANK_TEXT, foreground="#555",
                  padding=(4, 2)).grid(row=2, column=0, columnspan=2, sticky="w")
        ttk.Label(self.tree_watch.master, foreground="#555", padding=(4, 2), text=(
            "오른쪽 클릭 → '💰 내 매수가 입력'으로 보유 등록하면 손절가(내 매수가 -7%)·목표가(+20%)를 계산하고, "
            "실시간 감시 중 손절선 이탈·+20% 도달·50일선 대량 이탈 시 알려줍니다.")).grid(row=2, column=0, columnspan=2, sticky="w")
        ttk.Label(self.tree_rs90.master, foreground="#555", padding=(4, 2), justify="left", wraplength=1500, text=(
            f"RS {buypoint.RS90} 이상(같은 시장 상위 10%) 종목만 따로 모았습니다. CAN SLIM 점수와 무관하게 분석한 후보 전부에서 고릅니다.   "
            "🏅 지금 해당 = 거래량 동반 피벗 돌파 · 매수 범위(+5% 이내) · 시장 OK · 주가>50일선>200일선 · RS 90↑ (실적 C·A와 패턴 유효성은 조건에 없음)\n"
            + buypoint.RS90_BT + "  표본이 작고 생존 편향이 있습니다 — 📊 백테스트 탭의 ⑦번 조건으로 직접 확인하세요.")).grid(
            row=2, column=0, columnspan=2, sticky="w")
        self.bt_tab = self._build_bt_tab()
        self.nb.add(self.tree_buy.master, text="  🎯 매수 시점  ")
        self.nb.add(self.tree_rs90.master, text=f"  🏅 RS {buypoint.RS90}↑  ")
        self.nb.add(self.tree_watch.master, text="  ⭐ 관심종목  ")
        self.nb.add(self.tree_lead.master, text="  🔥 주도주 (CAN SLIM)  ")
        self.nb.add(self.tree_turn.master, text="  📈 추세 전환 후보  ")
        self.nb.add(self.bt_tab, text="  📊 백테스트(검증)  ")

        logf = ttk.Frame(self, padding=(8, 0, 8, 8))
        logf.pack(fill="x")
        self.log_txt = tk.Text(logf, height=6, state="disabled", bg="#f6f6f6")
        self.log_txt.pack(fill="x")
        self.log("종목 더블클릭 = 차트(피벗·매수구간·손절선), 오른쪽 클릭 = 메뉴(관심종목 추가·네이버/Finviz).")
        self.log("여러 종목을 고른 뒤(Ctrl+클릭·Shift+클릭, 전체는 Ctrl+A) Ctrl+C → Claude·ChatGPT 나 엑셀에 붙여 넣을 수 있게 복사됩니다.")
        self.log("※ 투자 참고용이며 투자 권유가 아닙니다. 백테스트 탭에서 신호의 과거 성과를 꼭 확인하세요.")

        self.menu = tk.Menu(self, tearoff=0)
        self.menu.add_command(label="📈 차트 보기", command=lambda: self._chart(self._menu_tree))
        self.menu.add_command(label="🌐 네이버금융 / Finviz 열기", command=lambda: self._web(self._menu_tree))
        self.menu.add_separator()
        self.menu.add_command(label="⭐ 관심종목 추가", command=lambda: self._watch_from_tree(self._menu_tree, True))
        self.menu.add_command(label="🗑 관심종목에서 삭제", command=lambda: self._watch_from_tree(self._menu_tree, False))
        self.menu.add_separator()
        self.menu.add_command(label="💰 내 매수가 입력 (보유 등록)", command=lambda: self._set_buy_price(self._menu_tree))
        self.menu.add_command(label="↩ 보유 해제 (매수가 삭제)", command=lambda: self._set_buy_price(self._menu_tree, clear=True))
        self.menu.add_separator()
        self.menu.add_command(label="📋 선택한 종목 복사 (Ctrl+C)", command=lambda: self._menu_tree.copy_selection())
        self._menu_tree = None

    def _build_bt_tab(self):
        f = ttk.Frame(self.nb)
        bar = ttk.Frame(f, padding=4)
        bar.pack(fill="x")
        ttk.Label(bar, text="기간").pack(side="left")
        self.var_bt = tk.StringVar(value=self.cfg["bt_period"])
        ttk.Combobox(bar, textvariable=self.var_bt, values=["3y", "5y", "10y"], width=5,
                     state="readonly").pack(side="left", padx=4)
        ttk.Label(bar, text="  매수").pack(side="left")
        self.var_bt_entry = tk.StringVar(value=self.cfg.get("bt_entry", "다음날 시가"))
        ttk.Combobox(bar, textvariable=self.var_bt_entry, values=["다음날 시가", "돌파일 종가"], width=10,
                     state="readonly").pack(side="left", padx=4)
        self.var_bt_cost = tk.BooleanVar(value=self.cfg.get("bt_costs", True))
        ttk.Checkbutton(bar, text="수수료·세금·슬리피지 반영", variable=self.var_bt_cost).pack(side="left", padx=4)
        self.btn_bt = ttk.Button(bar, text="▶ 백테스트 실행 (위에서 선택한 국장/미장 종목)", command=self.start_bt)
        self.btn_bt.pack(side="left", padx=8)
        ttk.Label(f, foreground="#666", padding=(6, 0), text=(
            "조건마다 그 조건의 신호만으로 독립 매매 · 매수가 기준 -7% 손절 / +20% 익절 / 최대 60일.  "
            "비용: 국장 수수료 0.015%×2 + 매도세 0.20% + 슬리피지 0.1%×2, 미장 수수료 0.07%×2 + 슬리피지 0.1%×2.  "
            "생존편향·실적(C·A) 미반영 → 실제보다 좋게 나올 수 있음")).pack(fill="x")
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
            anchor = "w" if key in ("name", "signals", "조건", "action", "pivot_note", "sell_signal", "buy_reason",
                                    "rs90_group") else "center"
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
        tree.tag_configure("cand", background="#d6eaf8", font=(FONT[0], 10, "bold"))
        tree.tag_configure("nodata", background="#eeeeee")
        tree.tag_configure("observe", foreground="#7f8c8d")
        tree.tag_configure("watch", background="#fff6bf")
        tree.tag_configure("sell", background="#f9d0cc", font=(FONT[0], 10, "bold"))
        tree.tag_configure("take", background="#e8daef", font=(FONT[0], 10, "bold"))
        tree.tag_configure("win", foreground="#c0392b")
        tree.tag_configure("loss", foreground="#2471a3")
        tree.bind("<Double-1>", lambda e, t=tree: self._chart(t))
        tree.bind("<Button-3>", lambda e, t=tree: self._popup(e, t))
        tree.cols = cols
        self.rowdata[tree] = {}
        uitable.enable_copy(tree, COPY_APP, COPY_ABOUT, self.log)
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
        """열 너비 맞춤 — 칸마다 재지 않고 열마다 가장 긴 값만 잰다 (uitable)."""
        if not hasattr(self, "_font"):
            self._font = tkfont.Font(family=FONT[0], size=10, weight="bold")
        n = len(tree.cols)
        rows = [r for r in (tree.item(k, "values") for k in tree.get_children("")) if len(r) >= n]
        uitable.autosize(tree, tree.cols, rows, self._font, floor=lambda key, w: w, cap=900)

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
            vals = [cell(k, row) for k, _, _ in tree.cols]
            act = str(row.get("action") or "")
            sell = str(row.get("sell_signal") or "")
            tag = ("sell" if sell.startswith(("🔴", "⚠")) else "take" if sell.startswith("💰")
                   else "buy" if act == buypoint.BUY_NOW else "cand" if act.startswith("🔵")
                   else "weak" if act.startswith("🟡") else "nodata" if act.startswith("⚪")
                   else "watch" if act.startswith("👀") else "observe" if act.startswith("👁")
                   else ("us" if row.get("market") == "US" else "kr"))
            if "rs90_order" in row and not _isnan(row.get("rs90_order")):      # 🏅 RS 90↑ 탭은 단계로 색을 정한다
                tag = {0: "buy", 1: "watch", 2: "weak"}.get(int(row["rs90_order"]), "us" if row.get("market") == "US" else "kr")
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
        uitable.menu_row(tree, iid)
        self._menu_tree = tree
        self.menu.tk_popup(event.x_root, event.y_root)

    def _selected(self, tree):
        return self.rowdata.get(tree, {}).get(uitable.pick(tree))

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
            info.update(entry_date=row.get("entry_date", row["date"]), exit_date=row["exit_date"],
                        title=info["title"] + f" — 백테스트 {fmt('ret', row['ret'])} ({row['reason']})")
        else:
            info.update({k: row.get(k) for k in (
                "pivot", "stop", "target", "pattern", "pivot_note", "pivot_date", "base_start", "base_end",
                "base_marks", "handle", "bo_date", "entry_basis", "buy_price")})
            info["title"] += f" — {row.get('pattern') or ''} · {row.get('bp_status', '')}  {row.get('action', '')}"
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
                    self.nb.select(self.bt_tab)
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
            md = screener.market_direction(bench.get(k), region=screener.region_of_index(k))
            mark = "🟢" if md["buy_ok"] else "🟡" if md["state"].startswith(("조정", "반등")) else "🔴"
            parts.append(f"{mark} {label}: {md['state']}")
        return ("시장 방향(M)  " + "  |  ".join(parts)
                + f"     [{session.market_status_text()} · 지수 {dt.datetime.now():%H:%M} 조회]")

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
                log(f"  [M] {k}: {screener.market_direction(bench.get(k), region=screener.region_of_index(k))['text']}")
            self.q.put(("market", self._market_text(bench)))

            leaders, turns, pool = [], [], []
            groups = self._universe(o, log)
            for label, uni in groups:
                log(f"===== {label} 스캔 ({len(uni)}종목) =====")
                l, t = screener.run_scan(
                    uni, bench, top_n=o["top"], log=log, store=self.prices, rs90=pool,
                    progress=lambda kind, a, b, lb=label: prog(f"{lb} {kind}", a, b))
                leaders.append(l)
                turns.append(t)
            self._eval_watch(bench, log)
            self.health = health.check("canslim", [u for _, g in groups for u in g], self.prices, None, bench)
            for w in self.health:
                log("⚠ " + w)
            datacache.finish_log(log)
            self.q.put(("done", (_concat(leaders), _concat(turns), pool)))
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

    def _show(self, ldf, tdf, pool=None):
        bdf = buypoint.buy_table(ldf, tdf)
        rdf = buypoint.rs90_table(pool)                       # 🏅 RS 90↑ — 점수로 자르기 전 후보 전체에서
        self.results.update(buy=bdf, leaders=ldf, turn=tdf, rs90=rdf)
        self._fill(self.tree_buy, bdf)
        self._fill(self.tree_rs90, rdf)
        self._fill(self.tree_lead, ldf)
        self._fill(self.tree_turn, tdf)
        self.nb.select(0)
        try:
            autoscan.save_canslim_snapshot(ldf, tdf, bdf, rs90=rdf)   # 나중에 '그때의 판정'으로 검증할 자료
        except Exception:  # noqa: BLE001
            pass
        if not rdf.empty:
            g = rdf["rs90_order"]
            self.log(f"🏅 RS {buypoint.RS90}↑ {len(rdf)}종목 — 지금 해당 {int((g == 0).sum())} · 돌파 대기 {int((g == 1).sum())}"
                     f" · 시장 대기 {int((g == 2).sum())} ('🏅 RS {buypoint.RS90}↑' 탭)")
        hw = getattr(self, "health", [])
        self._idle(f"완료: 주도주 {len(ldf)} / 추세전환 {len(tdf)}" + (f" / ⚠ 데이터 경고 {len(hw)}" if hw else ""))
        self.log(f"스캔 완료 — 주도주 {len(ldf)}종목, 추세전환 {len(tdf)}종목")
        if hw:
            messagebox.showwarning("데이터 이상 경고", health.text(hw) + "\n\n결과를 믿기 전에 위 내용을 확인하세요.")
        self._alert(bdf)

    def _alert(self, bdf):
        if bdf.empty:
            return
        now = bdf[bdf["action"] == buypoint.BUY_NOW]
        if not now.empty:
            self._notify(now.to_dict("records"), "스캔 결과")
            return
        cand = bdf[bdf["action"].astype(str).str.startswith("🔵")]
        weak = bdf[bdf["action"].astype(str).str.startswith("🟡")]
        blocked = bdf[(bdf["bp_status"] == "매수 구간") & bdf["action"].astype(str).str.startswith(("⏸", "⚠"))]
        watch = bdf[bdf["action"].astype(str).str.startswith("👀")]
        observe = bdf[bdf["action"].astype(str).str.startswith("👁")]
        msg = "지금 매수 조건을 모두 충족한 종목이 없습니다.\n"
        for _, r in cand.head(8).iterrows():
            msg += f"\n{r['action']} — {r['name']} ({r['code']})\n    {r.get('buy_reason', '')}"
        if not cand.empty:
            msg += "\n"
        if not weak.empty:
            msg += f"\n🟡 약한 신호(RS·추세 부족): {', '.join(weak['name'].head(5))}"
        if not blocked.empty:
            msg += f"\n⏸ 매수 구간이지만 시장 약세로 보류: {', '.join(blocked['name'].head(5))}"
        if not watch.empty:
            msg += f"\n👀 돌파 대기(매수 자격 충족): {len(watch)}종목 ({', '.join(watch['name'].head(5))})"
            msg += "\n   '⏱ 실시간 감시'를 켜두면 돌파 시 알려드립니다."
        if not observe.empty:
            msg += (f"\n👁 기술적 관찰만(실적·RS·패턴 자격 미달, 돌파해도 매수 불가): {len(observe)}종목"
                    "  — 이유는 '판단 사유' 칸 참고")
        rdf = self.results.get("rs90")
        if rdf is not None and not rdf.empty:
            hit, wait = rdf[rdf["rs90_order"] == 0], rdf[rdf["rs90_order"] == 1]
            msg += (f"\n\n🏅 RS {buypoint.RS90}↑ — '🏅 RS {buypoint.RS90}↑' 탭 "
                    "(5년 백테스트 승률 44% · 단 최근 2년은 28%, 탭 아래 설명 참고)")
            msg += (f"\n   지금 해당 {len(hit)}종목" + (f": {', '.join(hit['name'].head(6))}" if len(hit) else "")
                    + f" · 돌파 대기 {len(wait)}종목" + (f" ({', '.join(wait['name'].head(5))})" if len(wait) else ""))
        messagebox.showinfo("매수 시점 결과", msg)

    def _notify(self, rows, why, sell=False):
        if sell:
            head, color = "🔔 보유 종목 매도 신호", "#c0392b"
            lines = [f"• [{r['market']}] {r['name']} ({r['code']})  {r.get('sell_signal')}  현재가 "
                     f"{fmt('price', r['price'], r['market'])} / 내 매수가 {fmt('price', r.get('buy_price'), r['market'])}"
                     f" ({cell('pnl', r)})  손절가 {fmt('stop', r.get('stop'), r['market'])}" for r in rows]
        else:
            head, color = "🟢 지금 매수!", "#1e8449"
            lines = [f"• [{r['market']}] {r['name']} ({r['code']})  {r.get('pattern') or ''}  현재가 "
                     f"{fmt('price', r['price'], r['market'])}  피벗 {fmt('pivot', r.get('pivot'), r['market'])}"
                     f"  돌파 거래량 {cell('bo_vol', r)}"
                     f"  → 손절 {fmt('stop', r.get('stop'), r['market'])}(현재가 -7%) / 목표 {fmt('target', r.get('target'), r['market'])}"
                     for r in rows]
        for ln in lines:
            self.log(f"{head} ({why}) {ln[2:]}")
        try:
            if IS_WIN:
                import winsound
                winsound.MessageBeep(winsound.MB_ICONEXCLAMATION)
            else:
                self.bell()
        except Exception:  # noqa: BLE001
            pass
        win = tk.Toplevel(self)
        win.title(head)
        win.attributes("-topmost", True)
        tk.Label(win, text=head, font=(FONT[0], 20, "bold"), fg=color).pack(padx=20, pady=(16, 4))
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
            if u["ticker"] in items:
                items[u["ticker"]]["buy_price"] = u.get("buy_price")   # 보유 종목이면 매수가 유지
            else:
                items[u["ticker"]] = dict(u)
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
            fetched = dt.datetime.now()
            p = screener.download_prices(tick + list(universe.BENCHMARKS.values()), log=lambda m: None,
                                         fresh=True)                 # 실시간 감시는 저장분을 쓰지 않음
            old = self.bench or {}
            bench = {k: (p[v] if v in p else old.get(k)) for k, v in universe.BENCHMARKS.items()}
            markets = {mk: screener.market_direction(bench.get(mk), region=screener.region_of_index(mk))
                       for mk in ("KOSPI", "KOSDAQ", "US")}
            upd = {}
            for r in targets:
                df = p.get(r["ticker"])
                if df is None:
                    continue
                self.prices[r["ticker"]] = df
                tech = screener.technicals(df)
                row = {**r, **tech}
                # RS 등급: 최신 주가로 다시 계산 (비교 분포는 최근 스캔의 같은 시장 종목). 분포가 없으면 None → 매수 신호 보류
                row["rs"] = screener.rs_from_ref(tech["rs_raw"], session.region_of(r["market"]))
                b = bench.get(r["market"])
                bp = buypoint.analyze(df, session.region_of(r["market"]), b["Close"] if b is not None else None)
                row.update(bp)
                m = markets.get(r["market"]) or {}
                row["m_state"] = m.get("state", "-")
                # CAN SLIM 점수 재계산 (실적은 스캔 때 값, 주가·RS·거래량·시장은 최신 값)
                cs, flags = screener.score_leader(row, m.get("score", 0.5))
                row.update(flags)
                row["cs_score"] = cs
                if str(row.get("source", "")) == "주도주" or "score" not in row:
                    row["score"] = cs
                row["data_time"] = session.data_stamp(session.region_of(r["market"]), df.index[-1], fetched)
                row["action"], row["buy_reason"] = buypoint.decide(bp, m, row)
                row["bp_rank"] = buypoint.rank_of(row["action"], bp.get("bp_status"))
                if row.get("buy_price"):
                    row.update(buypoint.position(row, row["buy_price"]))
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
        newly, sells = [], []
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
                sig = str(u.get("sell_signal") or "")
                if key == "watch" and sig[:1] in ("🔴", "💰", "⚠") and sig != str(r.get("sell_signal") or ""):
                    sells.append(u)
                keep = {k: v for k, v in r.items() if k not in u or k in ("source", "name")}
                rows[i] = {**u, **keep}
            new = pd.DataFrame(rows)
            if key == "buy":
                new["_us"] = new["market"] == "US"
                new = new.sort_values(["_us", "bp_rank", "cs_score"], ascending=[True, True, False]).drop(columns="_us")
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
        if sells:
            self._notify(sells, "보유 종목", sell=True)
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
        keep = {k: item[k] for k in ("ticker", "code", "name", "market") if k in item}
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

    def _set_rally_mode(self):
        inv = {v: k for k, v in screener.RALLY_MODES.items()}
        screener.RALLY_MODE = inv[self.var_rally.get()]
        settings.save(self._collect_cfg())
        self.log(f"팔로스루 저점 기준 변경: {self.var_rally.get()} — 다음 스캔·감시·백테스트부터 적용")
        if self.bench:
            self.mkt.configure(text=self._market_text(self.bench))

    # ================================================================== 시장 판정 근거
    def show_market(self):
        if not self.bench:
            messagebox.showinfo("알림", "먼저 스캔을 실행하세요.")
            return
        parts = [screener.market_detail(screener.market_direction(self.bench.get(k), region=screener.region_of_index(k)), lab)
                 for k, lab in (("KOSPI", "코스피"), ("KOSDAQ", "코스닥"), ("US", "S&P500 (미장 종목 판정 기준)"),
                                ("NASDAQ", "나스닥 (참고)"))]
        rule = ("\n\n[판정 규칙]\n"
                " 🟢 상승 추세: 지수 > 50일선 > 200일선, 50일선 상승 중, 최근 25일 분배일 5일 이하\n"
                " 🟢 상승 전환 확인: 고점 대비 7%↑ 하락 후 반등 시도 4일째 이후 지수 +1.25%↑ & 거래량 전날보다 증가(팔로스루 데이)\n"
                " · 거래량 데이터가 없으면 팔로스루를 확정하지 않음, 장중(미완성 봉)에는 '후보'로만 표시\n"
                " · 팔로스루 이후 분배일 5일 이상 누적 → 무효 / 기준 저점 이탈 → 반등 시도 실패, 다시 셈\n"
                " · 기준 저점(상단에서 선택): 최저 종가 / 반등 직전 최저 장중저가 / 반등 1일째 장중저가\n"
                " 🟡 조정·혼조: 200일선 위 / 🟡 반등 시도 n일째: 바닥 이후 첫 상승일부터 셈 / 🔴 하락 추세: 그 외\n"
                " 분배일 = 지수가 0.2% 넘게 하락하면서 거래량이 전날보다 늘어난 날 (기관 매도 흔적)\n"
                " 국장 종목은 소속 지수(코스피/코스닥), 미장 종목은 S&P500 기준으로 판정합니다.")
        win = tk.Toplevel(self)
        win.title("시장 방향(M) 판정 근거")
        txt = tk.Text(win, width=118, height=30, wrap="word")
        txt.insert("1.0", "\n\n".join(parts) + rule)
        txt.configure(state="disabled")
        txt.pack(fill="both", expand=True, padx=8, pady=8)

    # ================================================================== 보유 종목(내 매수가)
    def _set_buy_price(self, tree, clear=False):
        from tkinter import simpledialog
        row = self._selected(tree)
        if not row:
            return
        t = row["ticker"]
        item = next((u for u in self.cfg["watchlist"] if u["ticker"] == t), None)
        if clear:
            if item:
                item.pop("buy_price", None)
        else:
            price = simpledialog.askfloat("내 매수가 입력", f"{row.get('name')} ({row.get('code')})\n실제 매수한 가격:",
                                          parent=self, minvalue=0.0001,
                                          initialvalue=round(float(row.get("price") or 0), 2) or None)
            if not price:
                return
            if item is None:
                code = row.get("code") or t.split(".")[0]
                item = {"ticker": t, "code": code, "name": row.get("name", code), "market": row["market"]}
                self.cfg["watchlist"].append(item)
            item["buy_price"] = price
        settings.save(self._collect_cfg())
        # 관심종목 표 즉시 갱신
        df = self.results["watch"]
        rows = df.to_dict("records") if not df.empty else []
        known = {r["ticker"]: r for r in rows}
        base = known.get(t) or {**row}
        base = {k: v for k, v in base.items() if k not in ("buy_price", "pnl", "sell_signal")}
        if not clear:
            base.update(buypoint.position(base, item["buy_price"]))
        elif base.get("entry_basis") == "내 매수가":
            for k in ("stop", "target", "entry_ref", "entry_basis"):
                base.pop(k, None)
        known[t] = base
        order = [u["ticker"] for u in self.cfg["watchlist"]]
        self.results["watch"] = pd.DataFrame([known.get(x, u) for x, u in zip(order, self.cfg["watchlist"])])
        self._fill(self.tree_watch, self.results["watch"], rank=False)
        self.nb.select(self.tree_watch.master)
        self.log(f"💰 {row.get('name')} 매수가 {'삭제' if clear else fmt('price', item['buy_price'], row['market']) + ' 등록 → 손절가 ' + fmt('price', item['buy_price'] * (1 - buypoint.STOP), row['market'])}")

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
        entry = "next_open" if self.var_bt_entry.get() == "다음날 시가" else "close"
        costs = self.var_bt_cost.get()

        def work():
            log = lambda m: self.q.put(("log", m))  # noqa: E731
            prog = lambda label, a, b: self.q.put(("prog", (label, a, b)))  # noqa: E731
            try:
                import backtest
                uni = [u for _, g in self._universe(o, log) for u in g]
                summ, trades, prices, bench = backtest.run(uni, period=period, log=log, progress=prog,
                                                           entry=entry, costs=costs)
                log(f"백테스트 완료: 전체 신호 매매 {len(trades)}건 (팔로스루 기준: "
                    f"{screener.RALLY_MODES[screener.RALLY_MODE]})")
                datacache.finish_log(log)
                self.q.put(("bt_done", {"summary": summ, "trades": trades, "prices": prices, "bench": bench}))
            except Exception:  # noqa: BLE001
                self.q.put(("error", traceback.format_exc()))
        threading.Thread(target=work, daemon=True).start()

    # ================================================================== 저장 / 종료
    def _collect_cfg(self):
        self.cfg.update(kr=self.var_kr.get(), us=self.var_us.get(), kr_n=self.var_kr_n.get(),
                        ndx=self.var_ndx.get(), top=self.var_top.get(), monitor_min=self.var_mon_min.get(),
                        bt_period=self.var_bt.get(), bt_entry=self.var_bt_entry.get(),
                        bt_costs=self.var_bt_cost.get(), rally_mode=screener.RALLY_MODE,
                        use_cache=self.var_cache.get())
        return self.cfg

    def _on_close(self):
        settings.save(self._collect_cfg())
        self.destroy()

    def save_csv(self):
        frames = {"매수시점": self.results["buy"], "RS90": self.results["rs90"], "관심종목": self.results["watch"],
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
        txt = tk.Text(win, width=110, height=46, wrap="word")
        txt.insert("1.0", HELP)
        txt.configure(state="disabled")
        txt.pack(fill="both", expand=True, padx=8, pady=8)


COPY_APP = "CAN SLIM 스크리너"
COPY_ABOUT = ("내용: CAN SLIM(분기·연간 실적, 신고가, 거래량, 주도주, 수급, 시장) 점수와 매수 시점 판단. RS = 같은 시장 종목 중 최근 12개월 수익률 순위(1~99) · 피벗 = 돌파 기준가 · 점수는 순위 정렬용이고 수익과의 관계는 검증되지 않았음. 이 표는 스크리너의 조건 충족 여부를 정리한 것이고 매수 추천이 아닙니다. 수치는 스캔한 시점 기준입니다.")

HELP = """[🎯 매수 시점 탭]
 🟢 지금 매수! = 아래 조건을 모두 충족
   ① 베이스(바닥 다지기, 5주↑)의 피벗을 최근 10일 안에 종가로 처음 돌파
   ② 현재가가 피벗 ~ +5% 이내 (그 이상은 '추격 금지')
   ③ 돌파일 거래량 ≥ 50일 평균 거래량 × 1.4 ('돌파일 거래량' 칸에 배수와 ✔/✘ 표시)
      장중엔 경과 시간으로 하루 전체 거래량을 추정해 '(예상)'으로 표시
      아직 돌파 전이면 '돌파 필요 거래량' 칸에 필요한 주식 수를 표시
   ④ 시장(M)이 '상승 추세' 또는 '상승 전환 확인(팔로스루)'  → [📋 시장 판정 근거] 버튼에서 항목별 확인
   ⑤ 주가 > 50일선 > 200일선, RS 80 이상
 🟡 약한 신호 = ①~④는 충족했지만 ⑤ 미달 (5년 백테스트에서 지수 대비 초과수익 없음)
 ①~⑤(기술적 매수 조건)를 모두 충족해도 아래에 해당하면 '지금 매수!' 대신 🔵로 표시 ('판단 사유' 칸 참고)
   🔵 기술적 매수 후보(C·A 미충족) = 최근 분기 EPS 전년동기 대비 +25% 미만(C), 또는 연간 EPS 성장률
      (최대 3년 연평균) +25% 미만(A), 또는 실적 데이터 없음·흑자전환
   🔵 피벗 유효성 확인 필요 = 베이스 패턴 불명확·오닐 조건 미달 → '판단 사유'에 피벗 산정 근거 표시
   여러 개 해당하면 사유를 함께 표시
 👀 피벗 돌파+거래량 확인 시 매수 = 아직 돌파 전이지만 매수 자격(RS 80↑·상승 추세·C·A·유효한 패턴) 충족 → 돌파 감시
 👁 기술적 관찰만 = 차트상 피벗 근처지만 자격 미달 → 돌파해도 '지금 매수!'가 되지 않음
 모든 종목의 '판단 사유' 칸에 그 판단의 이유(시장 상태·거래량 부족·자격 미달 항목 등)를 표시
 ⚪ 데이터 부족(RS·이동평균) = RS 등급·50일선·200일선 중 하나라도 없으면 매수 신호를 내지 않음

[🏅 RS 90↑ 탭] RS 90 이상(같은 시장 상위 10%) 종목만 따로 모은 표 — CAN SLIM 점수와 무관하게 분석한 후보 전부에서 고릅니다.
 🏅 지금 해당      : 거래량 동반 피벗 돌파 · 매수 범위(+5% 이내) · 시장 OK · 주가>50일선>200일선 · RS 90↑
                     (판단이 🟢 또는 🔵인 종목. 실적 C·A와 패턴 유효성은 이 조합의 조건이 아닙니다)
 👀 돌파 대기      : 위 조건 중 돌파만 남음 — 거래량 실린 돌파가 나오면 '지금 해당'
 ⏸ 시장 대기      : 매수 구간이지만 시장(M)이 약세
 ✋ 추격 금지      : 피벗 +5%를 넘음 — 눌림 대기
 · 관찰            : 추세 미달·베이스 형성 중 등
 왜 따로 보나: 5년 백테스트(손절 -7% · 익절 +20% · 다음날 시가 매수 · 비용 반영)에서 '기술적 매수 조건 + RS 90↑'이
 승률 44% · 평균 +3.6%(지수 +1.9%)로 검증한 조합 중 가장 나았습니다. RS 80↑ 전체는 승률 41% · 지수 대비 +0.1%였습니다.
 손익 구조: 이긴 거래 평균 +18.0%, 진 거래 평균 -7.5% → 승률이 약 30%만 넘으면 본전입니다. 거래의 54%는 손절로 끝났습니다.
 ⚠ 최근에는 안 통했습니다: 앞 절반(2022-12 ~ 2024-11)은 승률 55% · 지수 대비 +4.0%였지만,
    최근 2년(2024-12 ~ 2026-12)은 승률 28% · 평균 -0.3% · 지수 대비 -1.4%였습니다 (연도별 승률 2023년 63% → 2024년 41% → 2025년 26% → 2026년 29%).
 RS가 높을수록 좋은 것도 아닙니다: RS 90~94 지수 대비 +3.0%, RS 95~99 +0.5%, RS 85~89 -0.6%, RS 80~84 -0.9%.
 한계: 거래 85건으로 표본이 작고(승률의 95% 구간 33~54%), 지금 상장된 종목만 써서 실제보다 좋게 나왔을 수 있습니다.
       실시간 감시 중에는 이 탭이 갱신되지 않습니다.

[피벗(매수 기준가)은 차트 패턴에서 산출] — '패턴'·'피벗 근거' 칸, 차트의 ★ 표시
 컵앤핸들   : 컵(깊이 12%↑, 6주↑) 오른쪽이 좌측 고점 85%↑ 회복 후 1~5주·깊이 2~12% 손잡이 → 피벗 = 손잡이 고점
 이중 바닥  : 4% 이내로 비슷한 두 저점(2주↑ 간격) 사이에 7%↑ 반등한 중간 고점 → 피벗 = 중간 고점
 평평한 베이스: 5주↑, 깊이 15% 이하 → 피벗 = 베이스 최고가
 컵(손잡이 없음): 7주↑, 깊이 12%↑, 오른쪽이 좌측 고점 85%↑ 회복 → 피벗 = 좌측 고점
 베이스(패턴 불명확): 위에 해당 없음 → 피벗 = 구간 최고가 (신뢰도 낮음)
 오닐 조건(모양과 별도로 확인): 베이스 전 상승 30%↑(평평한 베이스 20%↑), 컵·이중바닥 깊이 33% 이하,
   손잡이는 50일선 위·베이스 위쪽 절반·깊이 12% 이하, 이중바닥 둘째 저점은 첫 저점을 밑돌거나 1% 이내
   → 모양은 맞지만 조건 미달이면 '패턴(오닐 조건 미달: 사유)'로 표시하고 '🔵 피벗 유효성 확인 필요'
   (V자 컵 판별, 손잡이 쐐기형 판별은 구현하지 않음. 손잡이 거래량 감소는 참고 표시만)
 · 고점 이후 10%↑ 조정 → 고점 95%까지 회복했다면 그 지점부터 새 베이스로 봄(최근 구조 우선)
 · 이미 돌파가 끝난 이중 바닥은 무시

[손절·목표 = 실제 매수가 기준]  '손절·목표 기준가' 칸에 기준 표시
 지금 매수 가능(매수 구간) → 현재가 기준 -7% / +20%
 돌파 전(피벗 근접·베이스 형성 중) → 피벗(돌파 시 매수할 가격) 기준
 보유 종목 → 오른쪽 클릭 '💰 내 매수가 입력' → 내 매수가 기준. 실시간 감시 중
   🔴 손절가 이탈 / 💰 +20% 도달 / ⚠ 50일선 대량 이탈 시 알림

[RS] RS 등급 = 같은 시장 종목 중 최근 12개월(최근 3개월 2배 가중) 수익률 백분위(1~99)
 RS선 = 종목÷지수. ✔ 52주 신고가 / ★ 선행 신고가(주가보다 먼저) / ✘ 고점 대비 % · 추세(50일 평균 위·상승=상승)

[순위·점수]
 매수 시점 탭: ① 판단 단계(🟢 → 🟡 → 시장 대기 → 피벗 근접 → …) ② 같은 단계 안에서 CAN SLIM 점수 순
 점수 내역 예) C20 A8 N15 S6 L25 I5 M10 = 89
   C 분기 EPS 전년비 +25%↑ 20 / +15%↑ 10 · A 연간 EPS(최대 3년 CAGR) +25%↑ 15 / +10%↑ 8
     (C·A는 EPS만 사용. EPS가 없으면 순이익으로 대신하지 않고 '-'. 흑자전환·적자지속은 증가율이 아니므로 X로 보고 라벨 표시.
      순이익 증가율은 '분기순이익%(참고)' 칸에 따로)
   N 52주 고점 -5% 이내 15 / -10% 10 / -15% 5 · S 상승일/하락일 거래량 ≥1.2 6, ≥1.0 3, 거래량 급증 +4
   L RS 90↑ 25 / 80↑ 18 / 70↑ 10 · I 미장 기관 보유 20~90% 5 / 국장 외국인 보유 10%↑ 3 + 외인·기관 순매수 2
   M 상승 추세 10 / 팔로스루 8 / 조정 5 / 반등 시도 2 / 하락 0

[⏱ 실시간 감시] 장중(국장 09:00~15:30, 미장 09:30~16:00 현지)에 정한 간격마다 피벗 근접·매수 구간 종목과
 관심종목을 다시 확인 → 새 '🟢 지금 매수!'나 보유 종목 매도 신호가 생기면 소리와 함께 알림

[📊 백테스트] 과거 신호를 같은 규칙으로 재현(돌파일 종가 매수, -7% 손절/+20% 익절/60일).
 조건마다 그 조건의 신호만으로 독립 매매. 매수 방식(돌파일 종가 / 다음날 시가 — 시가가 피벗~+5%를 벗어나면 미체결)과
 수수료·세금·슬리피지 반영 여부를 고를 수 있음. 조건별·패턴별·연도별 승률과 지수 대비 초과수익.
 생존편향·실적(C·A) 미반영 → 실제보다 좋게 나올 수 있음

[📋 복사 — AI 에게 물어보거나 엑셀로 옮길 때]
 · 표에서 종목을 고른 뒤 Ctrl+C. 여러 개는 Ctrl+클릭(하나씩 추가)·Shift+클릭(사이 전부), 전체는 Ctrl+A. 오른쪽 클릭 메뉴의 '📋 선택한 종목 복사'도 같습니다.
 · 복사되는 글: 맨 위 줄 = 어느 프로그램·어느 탭의 몇 종목인지, 둘째 줄 = 무슨 내용인지와 용어 풀이, 셋째 줄 = 열 제목, 그 아래 종목마다 한 줄.
   칸 사이는 탭이라 Claude·ChatGPT 대화창에 붙여 넣어도 읽히고, 엑셀에 붙이면 칸대로 들어갑니다. 화면에서 잘려 보이는 긴 글도 전부 들어갑니다.
 · 순서는 화면에 보이는 순서(정렬한 그대로)입니다. 💼 보유 종목·📈 추적 표에서도 됩니다.
 · AI 의 답은 이 표의 숫자를 다시 읽은 것입니다. 최신 공시·뉴스·주가는 직접 확인하세요.

※ 이 프로그램은 '매수 추천기'가 아니라 CAN SLIM 규칙에 맞는 '매수 기회 탐지기'입니다.
  투자 참고용이며 투자 권유가 아닙니다. 데이터 지연·누락이 있을 수 있습니다."""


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
        errs, notes = [], []

        def fill():                                    # 🏅 RS 90↑ 탭이 채워지는지 (Tk 콜백 안의 오류는 직접 잡는다)
            try:
                rows = [{"ticker": f"R{k}", "code": f"R{k}", "name": f"테스트{k}", "market": "US", "price": 110.0,
                         "ma50": 100.0, "ma200": 90.0, "rs": 90 + k, "cs_score": 60.0 + k, "bp_status": st, "action": act,
                         "bp_rank": 1.0}
                        for k, (st, act) in enumerate((("매수 구간", buypoint.BUY_NOW), ("피벗 근접", buypoint.WATCH_OK),
                                                       ("베이스 형성 중", "-")))]
                rdf = buypoint.rs90_table(rows)
                a._fill(a.tree_rs90, rdf)
                assert len(a.tree_rs90.get_children()) == 3 and list(rdf["rs90_order"]) == [0, 1, 4]
                notes.append(uitable.selftest_copy(a.tree_rs90, COPY_APP, lambda: a.log_txt.get("1.0", "end")))   # 여러 종목 고르고 Ctrl+C
                a.nb.select(a.tree_rs90.master)
                a.nb.select(a.bt_tab)
            except Exception:  # noqa: BLE001
                errs.append(traceback.format_exc())
            finally:
                a.after(600, a.destroy)     # 점검이 끝난 뒤에 닫는다 (미리 걸어 둔 시간에 닫으면 느린 PC 에서 점검 도중 창이 닫힌다)
        a.after(400, fill)
        a.mainloop()
        if errs:
            raise RuntimeError(errs[0])
        with open("selftest.log", "w", encoding="utf-8") as f:
            f.write("OK\n" + "".join(n + "\n" for n in notes))
        os._exit(0)
    except Exception:  # noqa: BLE001
        with open("selftest.log", "w", encoding="utf-8") as f:
            f.write(traceback.format_exc())
        os._exit(1)


if __name__ == "__main__":
    if "--auto" in sys.argv or "--auto-selftest" in sys.argv:      # 매일 자동 스캔 (창 없이)
        import autoscan as _auto
        os._exit(_auto.main("canslim", selftest="--auto-selftest" in sys.argv))
    if "--selftest" in sys.argv:
        selftest()
    App().mainloop()
