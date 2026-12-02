"""표(Treeview) 공통 도우미 — 열 너비 자동 맞춤.

예전에는 모든 칸의 글자 폭을 Tk 에 물어봤다(font.measure). 800종목 × 수십 열이면 4만 번이라
표를 채우는 데 30초 가까이 걸리고 그동안 창이 멈췄다. 여기서는 열마다 '가장 길어 보이는' 글자만 골라
그 한 개만 잰다 (열당 Tk 호출 2번: 제목 + 가장 긴 값).
"""
from __future__ import annotations


def display_len(s: str) -> int:
    """화면에서 차지하는 대략의 폭: 한글·한자·이모지 등 넓은 글자는 2, 나머지는 1."""
    n = 0
    for ch in s:
        n += 2 if ord(ch) >= 0x1100 else 1
    return n


def autosize(tree, cols, values, font, floor, cap=700, pad=24):
    """values = 표에 넣은 행들의 값 목록(열 순서대로). floor(key, 기본폭) → 최소 폭, cap(key) 또는 숫자 → 최대 폭."""
    for j, (key, title, w) in enumerate(cols):
        best, bl = "", 0
        for r in values:
            t = r[j]
            if not isinstance(t, str):
                t = str(t)
            if len(t) * 2 <= bl:                       # 넓은 글자만 있어도 못 넘는 길이는 건너뜀
                continue
            ln = display_len(t)
            if ln > bl:
                best, bl = t, ln
        need = max(font.measure(str(title)), font.measure(best) if best else 0) + pad
        mx = cap(key) if callable(cap) else cap
        tree.column(key, width=max(floor(key, w), min(need, mx)))
