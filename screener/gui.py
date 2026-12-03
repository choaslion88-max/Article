"""Tkinter 창. 스캔·백테스트를 백그라운드 스레드로 돌리고 결과를 표로 보여 준다."""
import os
import queue
import sys
import threading
import traceback
import webbrowser
import tkinter as tk
from tkinter import messagebox, simpledialog, ttk

import pandas as pd

from . import dart, paths
from .backtest import backtest, breakeven_winrate
from .config import Config

IS_WIN = sys.platform.startswith("win")
FONT = ("Malgun Gothic", 10) if IS_WIN else ("NanumGothic", 10)
BOLD = (FONT[0], 10, "bold")
OUT = paths.BASE / "out"

# (열 키, 제목, 너비, 형식)  형식: s 문자열, i 정수, f1/f2 소수, p 퍼센트(+부호), d 날짜, b O/X
A_COLS = [
    ("code", "코드", 70, "s"), ("name", "종목명", 150, "s"), ("market", "시장", 65, "s"), ("close", "현재가", 85, "i"),
    ("target", "익절가(+10%)", 95, "i"), ("stop", "손절가(-5%)", 90, "i"),
    ("실적공개일", "실적 공개일", 95, "d"), ("경과일", "경과(거래일)", 85, "i"), ("공개후등락", "공개 후 등락", 90, "p"),
    ("거래량배수", "거래량 배수", 85, "f2"), ("영업이익YoY", "영업이익 YoY", 95, "p"), ("매출YoY", "매출 YoY", 80, "p"),
    ("atr_pct", "ATR%", 60, "f2"), ("ret20", "20일 등락", 80, "p"), ("disparity20", "이격도", 65, "f1"),
    ("rsi14", "RSI", 55, "f1"), ("mktcap_억", "시총(억)", 85, "i"), ("adv20_억", "거래대금(억)", 90, "i"),
]
B_COLS = [
    ("code", "코드", 70, "s"), ("name", "종목명", 150, "s"), ("market", "시장", 65, "s"), ("close", "현재가", 85, "i"),
    ("target", "익절가(+10%)", 95, "i"), ("stop", "손절가(-5%)", 90, "i"),
    ("ret5", "5일 등락", 75, "p"), ("ret20", "20일 등락", 80, "p"), ("rsi14", "RSI", 55, "f1"),
    ("disparity20", "이격도", 65, "f1"), ("above_ma120", "120일선 위", 80, "b"), ("op_ttm", "4분기 영업이익(억)", 125, "i"),
    ("debt_ratio", "부채비율", 75, "f1"), ("atr_pct", "ATR%", 60, "f2"), ("vol_ratio", "거래량 배수(5/60일)", 125, "f2"),
    ("mktcap_억", "시총(억)", 85, "i"), ("adv20_억", "거래대금(억)", 90, "i"),
]
STAT_COLS = [
    ("trades", "거래 수", 65, "i"), ("win_rate", "승률", 60, "f1"), ("target_rate", "익절 비율", 75, "f1"),
    ("stop_rate", "손절 비율", 75, "f1"), ("time_rate", "시한 청산", 75, "f1"), ("avg_ret", "평균 수익률", 85, "p2"),
    ("median_ret", "중앙값", 65, "p2"), ("payoff", "손익비", 60, "f2"), ("profit_factor", "수익계수", 70, "f2"),
    ("avg_days", "평균 보유일", 85, "f1"),
]
ABL_COLS = [("variant", "조건 조합", 250, "s"), *STAT_COLS]
YEAR_COLS = [("year", "진입 연도", 80, "s"), *STAT_COLS]
TRADE_COLS = [
    ("code", "코드", 70, "s"), ("name", "종목명", 150, "s"), ("signal", "신호일", 95, "d"), ("entry", "진입일", 95, "d"),
    ("exit", "청산일", 95, "d"), ("reason", "청산 사유", 80, "s"), ("ret", "수익률", 75, "p2"), ("days", "보유일", 60, "i"),
]
COND_KR = {
    "mktcap": "시총 2,000억 이상", "adv20": "거래대금 50억 이상", "atr": "ATR 3~5%", "market": "지수 추세 필터",
    "listed": "상장 1년 이상", "ret20_cap": "20일 등락률 +30% 이하", "disparity_cap": "이격도 115 이하",
    "a_fund": "실적 조건(영업이익·매출 증가)", "a_post_ret": "공개 후 등락 0~+10%", "a_vol": "공개일 거래량 1.5배",
    "a_ma20": "종가 > 20일선", "a_rs": "지수 대비 강세", "b_drop": "낙폭 조건", "b_oversold": "과매도 조건",
    "b_ma120": "종가 > 120일선",
}
REASON_KR = {"target": "익절", "stop": "손절", "time": "시한"}

GUIDE = """[스크린 A] 실적 공개 후 추가 반영형
 · 분기 영업이익 흑자, 전년 동기 대비 +20% 이상(흑자 전환 포함), 매출 증가
 · 실적 공개(잠정실적 공시, 없으면 정기보고서 제출) 후 1~5거래일
 · 공개 전일 종가 대비 0~+10%, 공개일(또는 다음 날) 거래량이 직전 20일 평균의 1.5배 이상
 · 종가 > 20일선, 최근 20일 수익률이 지수보다 높음
 · DART 인증키가 필요합니다. 컨센서스 대비 서프라이즈는 무료 데이터가 없어 전년 동기 대비로 대신합니다.

[스크린 B] 낙폭과대형
 · 5일 -10% 이하 또는 20일 -15% 이하
 · RSI(14) 30 이하 또는 이격도(20일) 90 이하
 · 최근 4분기 합산 영업이익 흑자, 부채비율 200% 이하

[공통 필터]
 · 시총 2,000억 이상, 20일 평균 거래대금 50억 이상, ATR(14)/종가 3~5%, 상장 1년 이상
 · 지수 종가 > 20일선 > 60일선 (끄면 후보만 볼 수 있습니다. 규칙상으로는 신규 진입 중단 구간입니다)
 · 스크린 A는 20일 등락률 +30% 이하, 이격도 115 이하도 적용

[청산 규칙] 익절 +10% / 손절 -5% / 21거래일 시한

[백테스트 읽는 법]
 · 신호 다음 날 시가 진입, 같은 날 익절·손절이 모두 닿으면 손절 처리, 왕복 비용 0.3% 가정
 · '조건 조합' 표는 조건을 하나씩 뺐을 때 성과가 어떻게 달라지는지 보여 줍니다.
 · 유니버스가 현재 상장·현재 시총 기준이라 상장폐지 종목이 빠져 있습니다. 결과가 실제보다 좋게 나옵니다.
 · 스크린 B 백테스트는 가격 조건만 검증합니다(재무 조건 미포함).
 · 스크린 A 백테스트는 첫 실행에서 DART 재무를 받느라 30분가량 걸리고, 이후에는 캐시를 씁니다.

[직접 확인할 것]
 · 유상증자, 전환사채, 횡령·배임, 대주주 매각 같은 악재 공시
 · 신용잔고율, 관리종목·투자경고 지정 여부
 · 종목을 더블클릭하면 네이버 증권 페이지가 열립니다.

임계값은 연구로 검증된 값이 아니라 출발값입니다. 투자 판단과 책임은 본인에게 있습니다.
"""


def _nan(v) -> bool:
    return v is None or (isinstance(v, float) and pd.isna(v)) or v is pd.NaT


def fmt(v, kind: str) -> str:
    if _nan(v):
        return "-"
    if kind == "i":
        return f"{float(v):,.0f}"
    if kind in ("f1", "f2"):
        return f"{float(v):,.{kind[1]}f}"
    if kind == "p":
        return f"{float(v):+.1f}%"
    if kind == "p2":
        return f"{float(v):+.2f}%"
    if kind == "d":
        return str(v)[:10]
    if kind == "b":
        return "O" if v else "X"
    return str(v)


class Table(ttk.Frame):
    """정렬 가능한 표. 원본 값을 보관해 숫자 기준으로 정렬한다."""

    def __init__(self, master, cols, height=12, on_open=None):
        super().__init__(master)
        self.cols, self.rows, self.sort_state = cols, [], {}
        self.tree = ttk.Treeview(self, columns=[c[0] for c in cols], show="headings", height=height)
        for key, title, width, kind in cols:
            self.tree.heading(key, text=title, command=lambda k=key: self.sort_by(k))
            self.tree.column(key, width=width, minwidth=40, stretch=False, anchor="w" if kind == "s" else "e")
        ys = ttk.Scrollbar(self, orient="vertical", command=self.tree.yview)
        xs = ttk.Scrollbar(self, orient="horizontal", command=self.tree.xview)
        self.tree.configure(yscrollcommand=ys.set, xscrollcommand=xs.set)
        self.tree.grid(row=0, column=0, sticky="nsew")
        ys.grid(row=0, column=1, sticky="ns")
        xs.grid(row=1, column=0, sticky="ew")
        self.rowconfigure(0, weight=1)
        self.columnconfigure(0, weight=1)
        self.tree.tag_configure("pos", foreground="#c0392b")
        self.tree.tag_configure("neg", foreground="#1f5fbf")
        self.tree.tag_configure("head", font=BOLD)
        if on_open:
            self.tree.bind("<Double-1>", lambda e: self._open(on_open))

    def _open(self, fn):
        sel = self.tree.selection()
        if sel:
            fn(self.rows[int(sel[0])])

    def set(self, df: pd.DataFrame, tag_key: str | None = None, head_first: bool = False):
        self.rows = df.to_dict("records")
        self._draw(tag_key, head_first)
        self._tag_key, self._head_first = tag_key, head_first

    def _draw(self, tag_key=None, head_first=False):
        self.tree.delete(*self.tree.get_children())
        for i, r in enumerate(self.rows):
            tags = []
            if tag_key and not _nan(r.get(tag_key)):
                tags.append("pos" if r[tag_key] > 0 else "neg")
            if head_first and i == 0:
                tags.append("head")
            self.tree.insert("", "end", iid=str(i), tags=tags,
                             values=[fmt(r.get(k), kind) for k, _, _, kind in self.cols])

    def sort_by(self, key):
        desc = not self.sort_state.get(key, False)
        self.sort_state = {key: desc}
        have = [r for r in self.rows if not _nan(r.get(key))]
        none = [r for r in self.rows if _nan(r.get(key))]
        have.sort(key=lambda r: r[key], reverse=desc)
        self.rows = have + none
        self._draw(getattr(self, "_tag_key", None), False)


class App:
    def __init__(self, root: tk.Tk):
        self.root, self.q, self.busy = root, queue.Queue(), False
        root.title("단기 스윙 스크리너 - 실적 공개 후 추가 반영 / 낙폭과대")
        root.geometry("1280x760")
        root.minsize(980, 600)
        style = ttk.Style()
        if "vista" in style.theme_names():
            style.theme_use("vista")
        style.configure(".", font=FONT)
        style.configure("Treeview", rowheight=24, font=FONT)
        style.configure("Treeview.Heading", font=BOLD)
        style.configure("Run.TButton", font=BOLD, padding=(10, 5))

        top = ttk.Frame(root, padding=(10, 8, 10, 4))
        top.pack(fill="x")
        self.buttons = [
            ttk.Button(top, text="오늘 스캔", style="Run.TButton", command=self.run_scan),
            ttk.Button(top, text="스크린 A 백테스트", command=lambda: self.run_backtest("A")),
            ttk.Button(top, text="스크린 B 백테스트", command=lambda: self.run_backtest("B")),
        ]
        for b in self.buttons:
            b.pack(side="left", padx=(0, 6))
        ttk.Separator(top, orient="vertical").pack(side="left", fill="y", padx=8)
        self.use_market = tk.BooleanVar(value=True)
        self.use_ma120 = tk.BooleanVar(value=False)
        ttk.Checkbutton(top, text="지수 추세 필터", variable=self.use_market).pack(side="left", padx=(0, 10))
        ttk.Checkbutton(top, text="B: 120일선 위만", variable=self.use_ma120).pack(side="left")
        ttk.Button(top, text="결과 폴더", command=self.open_out).pack(side="right")
        ttk.Button(top, text="DART 인증키", command=self.ask_key).pack(side="right", padx=6)

        self.info = tk.StringVar(value="[오늘 스캔]을 누르면 스크린 A·B 통과 종목을 찾습니다.")
        self.info_lbl = ttk.Label(root, textvariable=self.info, padding=(12, 2), font=BOLD)
        self.info_lbl.pack(fill="x")

        nb = ttk.Notebook(root)
        nb.pack(fill="both", expand=True, padx=10, pady=6)
        self.nb = nb
        self.tab_a = Table(nb, A_COLS, on_open=self.open_stock)
        self.tab_b = Table(nb, B_COLS, on_open=self.open_stock)
        nb.add(self.tab_a, text="스크린 A (실적)")
        nb.add(self.tab_b, text="스크린 B (낙폭과대)")

        bt = ttk.Frame(nb)
        self.bt_title = tk.StringVar(value="백테스트를 실행하면 결과가 여기에 표시됩니다.")
        ttk.Label(bt, textvariable=self.bt_title, padding=(4, 6), font=BOLD, wraplength=1200, justify="left").pack(fill="x")
        ttk.Label(bt, text="조건을 하나씩 뺐을 때", padding=(4, 2)).pack(anchor="w")
        self.tab_abl = Table(bt, ABL_COLS, height=14)
        self.tab_abl.pack(fill="both", expand=True)
        ttk.Label(bt, text="진입 연도별", padding=(4, 6, 4, 2)).pack(anchor="w")
        self.tab_year = Table(bt, YEAR_COLS, height=5)
        self.tab_year.pack(fill="x")
        nb.add(bt, text="백테스트 요약")
        self.tab_tr = Table(nb, TRADE_COLS, on_open=self.open_stock)
        nb.add(self.tab_tr, text="백테스트 거래 내역")

        guide = tk.Text(nb, wrap="word", font=FONT, padx=14, pady=10, relief="flat")
        guide.insert("1.0", GUIDE)
        guide.configure(state="disabled")
        nb.add(guide, text="조건 설명")

        bottom = ttk.Frame(root, padding=(10, 0, 10, 8))
        bottom.pack(fill="x")
        self.bar = ttk.Progressbar(bottom, mode="indeterminate", length=160)
        self.bar.pack(side="right")
        self.status = tk.StringVar(value="대기 중" if dart.api_key() else "DART 인증키가 없습니다. 스크린 A를 쓰려면 [DART 인증키]를 눌러 입력하세요.")
        ttk.Label(bottom, textvariable=self.status).pack(side="left")

        paths.log = lambda m: self.q.put(("log", m))
        root.after(150, self.poll)

    # ---- 실행 ----
    def cfg(self) -> Config:
        return Config(use_market_filter=self.use_market.get(), b_require_ma120=self.use_ma120.get())

    def start(self, label: str, fn, done):
        if self.busy:
            return
        self.busy = True
        for b in self.buttons:
            b.state(["disabled"])
        self.bar.start(12)
        self.status.set(f"{label}...")

        def work():
            try:
                self.q.put(("done", done, fn()))
            except BaseException as e:  # noqa: BLE001 - 창에서 오류를 보여 준다
                self.q.put(("error", f"{type(e).__name__}: {e}", traceback.format_exc()))

        threading.Thread(target=work, daemon=True).start()

    def poll(self):
        try:
            while True:
                msg = self.q.get_nowait()
                if msg[0] == "log":
                    self.status.set(msg[1])
                    continue
                self.busy = False
                self.bar.stop()
                for b in self.buttons:
                    b.state(["!disabled"])
                if msg[0] == "done":
                    msg[1](msg[2])
                else:
                    self.status.set("오류가 발생했습니다.")
                    OUT.mkdir(exist_ok=True)
                    (OUT / "error.log").write_text(msg[2], encoding="utf-8")
                    messagebox.showerror("오류", f"{msg[1]}\n\n자세한 내용: {OUT / 'error.log'}")
        except queue.Empty:
            pass
        self.root.after(150, self.poll)

    def run_scan(self):
        from .screen import scan
        cfg = self.cfg()
        self.start("오늘 스캔", lambda: scan(cfg, 2), self.show_scan)

    def run_backtest(self, screen: str):
        if screen == "A" and not dart.api_key():
            messagebox.showinfo("DART 인증키", "스크린 A 백테스트에는 DART 인증키가 필요합니다.")
            self.ask_key()
            if not dart.api_key():
                return
        if screen == "A" and not (paths.CACHE / "dart").exists() and not messagebox.askokcancel(
                "스크린 A 백테스트", "첫 실행은 DART 재무를 받느라 30분가량 걸립니다. 이후에는 캐시를 씁니다.\n계속할까요?"):
            return
        cfg = self.cfg()
        self.start(f"스크린 {screen} 백테스트", lambda: (screen, cfg, backtest(cfg, 5, screen)), self.show_backtest)

    # ---- 결과 표시 ----
    @staticmethod
    def with_levels(df: pd.DataFrame, cfg: Config) -> pd.DataFrame:
        df = df.reset_index()
        df["target"] = df["close"] * (1 + cfg.take_profit)
        df["stop"] = df["close"] * (1 - cfg.stop_loss)
        return df

    def show_scan(self, res):
        cfg = self.cfg()
        a, b = self.with_levels(res["A"], cfg), self.with_levels(res["B"], cfg)
        self.tab_a.set(a)
        self.tab_b.set(b)
        OUT.mkdir(exist_ok=True)
        res["A"].to_csv(OUT / "screen_A.csv", encoding="utf-8-sig")
        res["B"].to_csv(OUT / "screen_B.csv", encoding="utf-8-sig")
        i = res["info"].iloc[0]
        on = lambda v: "켜짐" if v else "꺼짐"
        txt = (f"기준일 {i['asof']}  |  코스피 추세 {on(i['KOSPI_uptrend'])} · 코스닥 추세 {on(i['KOSDAQ_uptrend'])}"
               f"  |  스크린 A {len(a)}종목 · 스크린 B {len(b)}종목  |  대상 {i['universe']}종목")
        if not res["use_a"]:
            txt += "  |  DART 인증키 없음: 스크린 A 생략"
        elif not _nan(i.get("실적공개_5일내")):
            txt += f"  |  최근 5거래일 내 실적 공개 {int(i['실적공개_5일내'])}종목"
        off = not (i["KOSPI_uptrend"] and i["KOSDAQ_uptrend"])
        if off:
            txt += "\n지수 추세가 꺼진 시장은 규칙상 신규 진입 중단 구간입니다." + (
                "" if self.use_market.get() else " (지수 필터를 끄고 본 후보입니다)")
        self.info.set(txt)
        self.info_lbl.configure(foreground="#c0392b" if off else "")
        self.nb.tab(0, text=f"스크린 A (실적) {len(a)}")
        self.nb.tab(1, text=f"스크린 B (낙폭과대) {len(b)}")
        self.nb.select(0 if len(a) or not len(b) else 1)
        self.status.set(f"스캔 완료. CSV 저장: {OUT}")

    def show_backtest(self, payload):
        screen, cfg, res = payload
        abl = res["ablation"].copy()

        def label(v: str) -> str:
            for sign, word in (("- ", "제외"), ("+ ", "추가")):
                if v.startswith(sign):
                    key = v[2:].rsplit(" ", 1)[0]
                    return f"{sign}{COND_KR.get(key, key)} {word}"
            return v

        abl["variant"] = abl["variant"].map(label)
        self.tab_abl.set(abl, tag_key="avg_ret", head_first=True)
        self.tab_year.set(res["by_year"], tag_key="avg_ret")
        tr = res["trades"].copy()
        if not tr.empty:
            tr["ret"] = tr["ret"] * 100
            tr["reason"] = tr["reason"].map(REASON_KR)
            tr = tr.sort_values("entry", ascending=False)
        self.tab_tr.set(tr, tag_key="ret")
        OUT.mkdir(exist_ok=True)
        for k, d in res.items():
            d.to_csv(OUT / f"backtest_{screen}_{k}.csv", index=False, encoding="utf-8-sig")
        t = res["ablation"].iloc[0]
        be = breakeven_winrate(cfg) * 100
        if t["trades"]:
            small = "  ※ 표본이 300건 미만이라 참고용입니다." if t["trades"] < 300 else ""
            self.bt_title.set(
                f"스크린 {screen} (최근 약 4년, +10% / -5% / 21거래일)   거래 {int(t['trades'])}건 · 승률 {t['win_rate']:.1f}% "
                f"(본전 승률 {be:.1f}%) · 평균 {t['avg_ret']:+.2f}% · 수익계수 {t['profit_factor']:.2f}{small}\n"
                "현재 상장 종목만 대상이라(생존 편향) 실제보다 좋게 나옵니다.")
        else:
            self.bt_title.set(f"스크린 {screen}: 조건을 만족한 거래가 없습니다.")
        self.nb.select(2)
        self.status.set(f"백테스트 완료. CSV 저장: {OUT}")

    # ---- 기타 ----
    def open_stock(self, row):
        code = row.get("code")
        if code:
            webbrowser.open(f"https://finance.naver.com/item/main.naver?code={code}")

    def ask_key(self):
        k = simpledialog.askstring("DART 인증키", "DART 오픈API 인증키 (opendart.fss.or.kr 에서 무료 발급)\n"
                                   f"입력한 키는 이 PC의 {paths.KEY_FILE.name} 에만 저장됩니다.", parent=self.root)
        if k and k.strip():
            paths.KEY_FILE.write_text(k.strip(), encoding="utf-8")
            self.status.set("DART 인증키를 저장했습니다.")

    def open_out(self):
        OUT.mkdir(exist_ok=True)
        if IS_WIN:
            os.startfile(OUT)  # noqa: S606
        else:
            webbrowser.open(OUT.as_uri())


def demo_fill(app: App) -> None:
    """자체 점검·화면 확인용 가짜 데이터."""
    a = pd.DataFrame([{"code": "000000", "name": "예시종목A", "market": "KOSPI", "close": 52300.0, "mktcap_억": 8200,
                       "adv20_억": 120.5, "atr_pct": 3.8, "ret5": 4.1, "ret20": 9.5, "disparity20": 104.2, "rsi14": 61.0,
                       "실적공개일": pd.Timestamp("2026-11-05").date(), "경과일": 2, "공개후등락": 4.2, "거래량배수": 2.31,
                       "영업이익YoY": 48.3, "매출YoY": 12.0}]).set_index("code")
    b = pd.DataFrame([{"code": "000001", "name": "예시종목B", "market": "KOSDAQ", "close": 18450.0, "mktcap_억": 3100,
                       "adv20_억": 64.0, "atr_pct": 4.4, "ret5": -11.2, "ret20": -17.5, "disparity20": 89.1, "rsi14": 27.4,
                       "vol_ratio": 1.8, "above_ma120": False, "op_ttm": 412.0, "debt_ratio": 85.3}]).set_index("code")
    info = pd.DataFrame([{"asof": "2026-11-09", "universe": 800, "KOSPI_uptrend": True, "KOSDAQ_uptrend": False,
                          "실적공개_5일내": 41}])
    app.show_scan({"A": a, "B": b, "info": info, "use_a": True})
    stat = {"trades": 72, "win_rate": 43.1, "target_rate": 37.5, "stop_rate": 54.2, "time_rate": 8.3, "avg_ret": 0.93,
            "payoff": 1.71, "profit_factor": 1.30, "median_ret": -5.3, "avg_days": 9.1}
    abl = pd.DataFrame([{"variant": "전체 조건", **stat}, {"variant": "- a_rs 제외", **stat, "avg_ret": -0.15}])
    tr = pd.DataFrame([{"code": "000000", "name": "예시종목A", "signal": pd.Timestamp("2025-11-06"),
                        "entry": pd.Timestamp("2025-11-07"), "exit": pd.Timestamp("2025-11-20"), "reason": "target",
                        "ret": 0.097, "days": 10}])
    app.show_backtest(("A", Config(), {"trades": tr, "ablation": abl, "by_year": pd.DataFrame([{"year": 2025, **stat}])}))


def main() -> int:
    args = sys.argv[1:]
    root = tk.Tk()
    app = App(root)
    if "--selftest" in args or "--demo" in args:
        try:
            demo_fill(app)
            root.update()
            assert len(app.tab_a.rows) == 1 and len(app.tab_abl.rows) == 2
            app.tab_a.sort_by("close")
            root.update()
            if "--demo" in args:
                app.nb.select(int(args[args.index("--demo") + 1]) if len(args) > args.index("--demo") + 1 else 0)
                root.mainloop()
                return 0
            (paths.BASE / "selftest.log").write_text("selftest ok\n", encoding="utf-8")
            root.destroy()
            return 0
        except Exception:  # noqa: BLE001
            (paths.BASE / "selftest.log").write_text(traceback.format_exc(), encoding="utf-8")
            return 1
    root.mainloop()
    return 0
