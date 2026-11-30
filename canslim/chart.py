"""종목 차트 창: 캔들 + 50/200일선 + 피벗·매수구간·손절·목표선 + 거래량 + RS선."""
from __future__ import annotations

import sys
import tkinter as tk

import numpy as np
import pandas as pd

import matplotlib
matplotlib.use("TkAgg")
from matplotlib import font_manager, rcParams  # noqa: E402
from matplotlib.backends.backend_tkagg import FigureCanvasTkAgg, NavigationToolbar2Tk  # noqa: E402
from matplotlib.figure import Figure  # noqa: E402


def _setup_font():
    names = {f.name for f in font_manager.fontManager.ttflist}
    for cand in ("Malgun Gothic", "NanumGothic", "AppleGothic", "Noto Sans CJK KR", "NanumSquareRound"):
        if cand in names:
            rcParams["font.family"] = cand
            break
    rcParams["axes.unicode_minus"] = False


_setup_font()

UP, DOWN = "#d64545", "#2f6bd6"   # 한국식: 상승 빨강, 하락 파랑


def draw(fig: Figure, df: pd.DataFrame, info: dict, bench: pd.DataFrame | None = None, days: int = 250):
    fig.clear()
    full = df.copy()
    full["ma50"] = full["Close"].rolling(50).mean()
    full["ma200"] = full["Close"].rolling(200).mean()
    full["v50"] = full["Volume"].rolling(50).mean()
    d = full.iloc[-days:]
    x = np.arange(len(d))
    o, h, l, c = (d[k].values for k in ("Open", "High", "Low", "Close"))
    up = c >= o

    gs = fig.add_gridspec(3, 1, height_ratios=[3.2, 1, 1], hspace=0.05)
    ax = fig.add_subplot(gs[0])
    axv = fig.add_subplot(gs[1], sharex=ax)
    axr = fig.add_subplot(gs[2], sharex=ax)

    # 캔들
    ax.vlines(x, l, h, color=np.where(up, UP, DOWN), linewidth=0.8)
    ax.bar(x, np.maximum(np.abs(c - o), (h - l) * 0.02 + 1e-9), bottom=np.minimum(o, c),
           color=np.where(up, UP, DOWN), width=0.7)
    ax.plot(x, d["ma50"].values, color="#2a9d4b", lw=1.2, label="50일선")
    ax.plot(x, d["ma200"].values, color="#e07b00", lw=1.2, label="200일선")

    piv = info.get("pivot")
    if piv:
        ax.axhspan(piv, piv * 1.05, color="#2ecc71", alpha=0.15, label="매수 구간(피벗~+5%)")
        ax.axhline(piv, color="#1e8449", ls="--", lw=1.1, label=f"피벗 {piv:,.2f}")
        if info.get("stop"):
            ax.axhline(info["stop"], color="#c0392b", ls="--", lw=1, label=f"손절 {info['stop']:,.2f}")
        if info.get("target"):
            ax.axhline(info["target"], color="#8e44ad", ls=":", lw=1, label=f"1차 목표 {info['target']:,.2f}")

    # 백테스트 매매 표시
    for key, mk, col in (("entry_date", "^", "#1e8449"), ("exit_date", "v", "#c0392b")):
        dt_ = info.get(key)
        if dt_ is not None and dt_ in d.index:
            i = d.index.get_loc(dt_)
            ax.scatter([i], [l[i] * 0.985 if mk == "^" else h[i] * 1.015], marker=mk, s=90, color=col, zorder=5)

    ax.legend(loc="upper left", fontsize=8, ncol=3, framealpha=0.85)
    ax.grid(alpha=0.25)
    ax.set_title(info.get("title", ""), fontsize=11, loc="left")
    ax.tick_params(labelbottom=False)

    # 거래량
    axv.bar(x, d["Volume"].values, color=np.where(up, UP, DOWN), alpha=0.6, width=0.7)
    axv.plot(x, d["v50"].values, color="#555", lw=1, label="50일 평균")
    axv.legend(loc="upper left", fontsize=7)
    axv.grid(alpha=0.25)
    axv.tick_params(labelbottom=False)
    axv.set_ylabel("거래량", fontsize=8)

    # RS선 (종목/지수)
    if bench is not None and len(bench):
        b = bench["Close"].reindex(full.index).ffill()
        rs = (full["Close"] / b)
        rs_d = rs.iloc[-days:]
        rs_d = rs_d / rs_d.dropna().iloc[0] * 100 if rs_d.notna().any() else rs_d
        axr.plot(x, rs_d.values, color="#6c3483", lw=1.2, label="RS선(종목/지수)")
        hi = rs.rolling(252, min_periods=150).max().iloc[-days:]
        newhi = (rs.iloc[-days:] >= hi * 0.999).values
        axr.scatter(x[newhi], rs_d.values[newhi], s=8, color="#2e86c1", label="RS선 신고가")
        axr.legend(loc="upper left", fontsize=7)
    axr.grid(alpha=0.25)
    axr.set_ylabel("RS", fontsize=8)

    step = max(1, len(d) // 8)
    axr.set_xticks(x[::step])
    axr.set_xticklabels([t.strftime("%y-%m-%d") for t in d.index[::step]], fontsize=8)
    fig.subplots_adjust(left=0.07, right=0.98, top=0.95, bottom=0.07)


def open_window(master, df: pd.DataFrame, info: dict, bench: pd.DataFrame | None = None, days: int = 250):
    win = tk.Toplevel(master)
    win.title(info.get("title", "차트"))
    win.geometry("1100x760")
    fig = Figure(figsize=(11, 7.6), dpi=100)
    canvas = FigureCanvasTkAgg(fig, master=win)
    bar = tk.Frame(win)
    bar.pack(fill="x")
    for label, n in (("3개월", 63), ("6개월", 126), ("1년", 250), ("2년", 500)):
        tk.Button(bar, text=label, command=lambda n=n: (draw(fig, df, info, bench, n), canvas.draw())).pack(side="left")
    tk.Label(bar, text="   초록 띠 = 매수 구간(피벗~+5%) · 빨간 점선 = 손절 · 보라 점선 = 1차 목표 · RS선 파란 점 = 신고가").pack(side="left")
    draw(fig, df, info, bench, days)
    canvas.get_tk_widget().pack(fill="both", expand=True)
    NavigationToolbar2Tk(canvas, win).update()
    canvas.draw()
    return win


if __name__ == "__main__" and len(sys.argv) > 1:  # 수동 테스트: python chart.py AAPL
    import yfinance as yf
    t = sys.argv[1]
    df = yf.download(t, period="2y", auto_adjust=True, progress=False, multi_level_index=False)
    root = tk.Tk(); root.withdraw()
    open_window(root, df, {"title": t}).protocol("WM_DELETE_WINDOW", root.destroy)
    root.mainloop()
