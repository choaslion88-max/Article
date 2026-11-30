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

    def xi(ts):
        """날짜 → 현재 화면의 x 위치 (화면 밖이면 None)"""
        if ts is None:
            return None
        ts = pd.Timestamp(ts)
        if ts < d.index[0] or ts > d.index[-1]:
            return None
        return int(d.index.get_indexer([ts], method="nearest")[0])

    fmtp = (lambda v: f"{v:,.2f}") if c[-1] < 1000 else (lambda v: f"{v:,.0f}")
    piv = info.get("pivot")
    if piv:
        # 베이스 구간(회색) · 핸들(노랑)
        x0, x1 = xi(info.get("base_start")), xi(info.get("base_end"))
        if x1 is not None:
            ax.axvspan(x0 if x0 is not None else 0, x1, color="#7f8c8d", alpha=0.08,
                       label=f"베이스: {info.get('pattern', '')}")
        hd = info.get("handle")
        if hd:
            h0, h1 = xi(hd[0]), xi(hd[1])
            if h0 is not None and h1 is not None:
                ax.axvspan(h0, h1, color="#f1c40f", alpha=0.18, label="핸들")
        ax.axhspan(piv, piv * 1.05, color="#2ecc71", alpha=0.15, label="매수 구간(피벗~+5%)")
        ax.axhline(piv, color="#1e8449", ls="--", lw=1.1, label=f"피벗 {fmtp(piv)}")
        # 패턴 근거 지점 표시 (좌측 고점·저점·중간 고점·핸들 고점 등)
        for ts, price, lab in info.get("base_marks") or []:
            x_ = xi(ts)
            if x_ is None:
                continue
            is_low = "저점" in lab
            ax.scatter([x_], [price], s=46, marker="^" if is_low else "v", zorder=6,
                       color="#2471a3" if is_low else "#c0392b", edgecolor="white", linewidth=0.6)
            ax.annotate(f"{lab}\n{pd.Timestamp(ts):%y-%m-%d} {fmtp(price)}", (x_, price),
                        xytext=(0, -26 if is_low else 10), textcoords="offset points", ha="center",
                        fontsize=7, color="#333",
                        bbox=dict(boxstyle="round,pad=0.2", fc="white", ec="#bbb", alpha=0.85))
        xp = xi(info.get("pivot_date"))
        if xp is not None:
            ax.scatter([xp], [piv], s=120, marker="*", color="#1e8449", zorder=7, label="피벗 산출 지점")
        xb = xi(info.get("bo_date"))
        if xb is not None:
            ax.axvline(xb, color="#1e8449", lw=0.8, alpha=0.6)
            ax.annotate("돌파일", (xb, piv), xytext=(4, -14), textcoords="offset points", fontsize=7, color="#1e8449")
    basis = info.get("entry_basis") or "매수가"
    if info.get("stop"):
        ax.axhline(info["stop"], color="#c0392b", ls="--", lw=1, label=f"손절 {fmtp(info['stop'])} ({basis} {info.get('stop_label') or '-7%'})")
    if info.get("target"):
        ax.axhline(info["target"], color="#8e44ad", ls=":", lw=1, label=f"1차 목표 {fmtp(info['target'])} ({info.get('target_label') or '+20%'})")
    for price, color, style, label in info.get("lines") or []:      # 추가 가격선 (적정가치·약세 시나리오 등)
        if price and c[-1] * 0.3 <= price <= c[-1] * 3:
            ax.axhline(price, color=color, ls=style, lw=1.1, label=f"{label} {fmtp(price)}")
    if info.get("buy_price"):
        ax.axhline(info["buy_price"], color="#34495e", ls="-.", lw=1, label=f"내 매수가 {fmtp(info['buy_price'])}")

    # 백테스트 매매 표시
    for key, mk, col in (("entry_date", "^", "#1e8449"), ("exit_date", "v", "#c0392b")):
        dt_ = info.get(key)
        if dt_ is not None and dt_ in d.index:
            i = d.index.get_loc(dt_)
            ax.scatter([i], [l[i] * 0.985 if mk == "^" else h[i] * 1.015], marker=mk, s=90, color=col, zorder=5)

    y0, y1 = ax.get_ylim()
    ax.set_ylim(y0 - (y1 - y0) * 0.09, y1 + (y1 - y0) * 0.06)   # 저점·고점 라벨이 잘리지 않게 여백
    ax.legend(loc="upper left", fontsize=7.5, ncol=3, framealpha=0.85)
    ax.grid(alpha=0.25)
    ax.set_title(info.get("title", ""), fontsize=11, loc="left")
    ax.tick_params(labelbottom=False)

    # 거래량
    axv.bar(x, d["Volume"].values, color=np.where(up, UP, DOWN), alpha=0.6, width=0.7)
    axv.plot(x, d["v50"].values, color="#555", lw=1, label="50일 평균")
    vmax = np.nanmax(d["v50"].values) if d["v50"].notna().any() else None
    if vmax:
        axv.set_ylim(0, min(np.nanmax(d["Volume"].values), vmax * 4) * 1.05)   # 이례적 거래량 하루에 눌리지 않게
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
    note = info.get("pivot_note")
    if note:
        fig.text(0.07, 0.012, "피벗 근거 — " + note, fontsize=8.5, color="#1e5631")
    fig.subplots_adjust(left=0.07, right=0.98, top=0.95, bottom=0.085 if note else 0.07)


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
    tk.Label(bar, text=info.get("legend_note") or "   회색 = 베이스 구간 · 노랑 = 핸들 · ★ = 피벗 산출 지점 · 초록 띠 = 매수 구간(피벗~+5%) · 빨간 점선 = 손절 · RS선 파란 점 = 52주 신고가").pack(side="left")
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
