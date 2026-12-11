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


# ---------------------------------------------------------------------- 선택한 행 복사 (Ctrl+C)
def _cell(v) -> str:
    """한 칸의 글 — 탭·줄바꿈은 칸과 줄을 깨뜨리므로 빈칸으로 바꾼다."""
    return " ".join(("" if v is None else str(v)).split())


def rows_tsv(titles, rows, header=()) -> str:
    """복사용 글: 머리말(무슨 프로그램의 무슨 표인지) + 열 제목 한 줄 + 행마다 한 줄. 칸 사이는 탭.
    AI 대화창에 붙여도 읽히고, 엑셀에 붙이면 칸대로 들어간다."""
    n = len(titles)
    lines = [h for h in header if h]
    lines.append("\t".join(_cell(t) for t in titles))
    for r in rows:
        r = list(r)[:n] + [""] * (n - len(r))
        lines.append("\t".join(_cell(v) for v in r))
    return "\n".join(lines) + "\n"


def tab_path(widget) -> str:
    """이 표가 들어 있는 탭 이름 (탭 안의 탭이면 '바깥 › 안')."""
    names, w = [], widget
    while w is not None:
        p = getattr(w, "master", None)
        try:
            if p is not None and p.winfo_class() == "TNotebook":
                names.append(str(p.tab(w, "text")).strip())
        except Exception:  # noqa: BLE001 — 탭에 올리지 않은 위젯
            pass
        w = p
    return " › ".join(n for n in reversed(names) if n)


def selection_text(tree, app="", about="", today=None):
    """선택한 행(화면에 보이는 순서) → (복사할 글, 행 수, 단위). 선택이 없으면 ('', 0, 단위)."""
    import datetime as dt
    keys = list(tree["columns"])
    unit = "종목" if "name" in keys else "행"
    sel = set(tree.selection())
    iids = [i for i in tree.get_children("") if i in sel]
    if not iids:
        return "", 0, unit
    titles = [tree.heading(k, "text") or k for k in keys]
    where = " · ".join(x for x in (app, tab_path(tree)) if x)
    head = [f"[{where + ' · ' if where else ''}{len(iids)}{unit} · {(today or dt.date.today()).isoformat()} 복사]", about]
    return rows_tsv(titles, [tree.item(i, "values") for i in iids], head), len(iids), unit


def enable_copy(tree, app="", about="", notify=None):
    """표에 Ctrl+C(선택한 행 복사)·Ctrl+A(전체 선택)를 붙인다. tree.copy_selection() 으로도 부를 수 있다(우클릭 메뉴).
    app·about = 복사한 글 맨 위에 적을 '무슨 프로그램의 무슨 내용인지'. notify(글) = 결과를 알릴 곳(로그)."""
    import sys
    say = notify or (lambda m: None)

    def copy(e=None):
        text, n, unit = selection_text(tree, app, about)
        if not n:
            say(f"복사할 {unit}을 먼저 고르세요 — 클릭, 여러 개는 Ctrl+클릭·Shift+클릭, 전체는 Ctrl+A.")
            return "break"
        try:
            tree.clipboard_clear()
            tree.clipboard_append(text)
            tree.update_idletasks()
        except Exception as ex:  # noqa: BLE001
            say(f"복사하지 못했습니다: {ex}")
            return "break"
        say(f"📋 {n}{unit} 복사 — Claude·ChatGPT 대화창이나 엑셀에 Ctrl+V 로 붙여넣으세요 (맨 위 줄 = 무슨 표인지, 다음 줄 = 열 제목).")
        return "break"

    def select_all(e=None):
        if str(tree.cget("selectmode")) == "extended":
            tree.selection_set(tree.get_children(""))
        return "break"

    def by_keycode(e):          # 한글 입력 상태에서는 글쇠 이름이 c·a 로 오지 않을 수 있다 → Windows 가상 키 코드로 한 번 더 본다
        if sys.platform == "win32" and e.keycode == 67:
            return copy()
        if sys.platform == "win32" and e.keycode == 65:
            return select_all()
        return None

    for seq in ("<Control-c>", "<Control-C>"):
        tree.bind(seq, copy)
    for seq in ("<Control-a>", "<Control-A>"):
        tree.bind(seq, select_all)
    tree.bind("<Control-KeyPress>", by_keycode)
    tree.copy_selection = copy


def menu_row(tree, iid) -> None:
    """우클릭한 행: 이미 선택한 여러 행 안이면 선택을 그대로 두고(복사용), 아니면 그 행만 고른다. 차트 등은 이 행을 쓴다(pick)."""
    if iid not in tree.selection():
        tree.selection_set(iid)
    tree.focus(iid)


def pick(tree):
    """한 종목만 쓰는 동작(차트·웹·수정)의 대상: 여러 행을 골랐으면 마지막에 누른 행, 아니면 선택한 행. 없으면 None."""
    s = tree.selection() if tree else ()
    if not s:
        return None
    f = tree.focus()
    return f if f in s else s[0]


def show_tab(widget) -> None:
    """이 위젯이 들어 있는 탭을 앞으로 (탭 안의 탭이면 바깥부터)."""
    chain, w = [], widget
    while w is not None:
        p = getattr(w, "master", None)
        try:
            if p is not None and p.winfo_class() == "TNotebook":
                chain.append((p, w))
        except Exception:  # noqa: BLE001
            pass
        w = p
    for nb, child in reversed(chain):
        try:
            nb.select(child)
        except Exception:  # noqa: BLE001
            pass


def selftest_copy(tree, app, log_text, n=2) -> str:
    """자체 점검용: 위 n행을 고르고 Ctrl+C 를 눌러 본다. 복사할 글의 모양(머리말 2줄 + 열 제목 + 행, 칸 사이 탭)을 확인하고,
    단축키가 전달됐는지·클립보드에서 되읽었는지를 한 줄로 돌려준다. 글쇠 전달과 되읽기는 창이 입력 포커스를 못 얻는 환경
    (화면 없는 빌드 서버)에서는 안 될 수 있어, 그때는 같은 함수를 직접 불러 확인하고 그 사실을 적는다."""
    kids = tree.get_children("")[:n]
    assert len(kids) == n, f"행이 {len(kids)}개뿐"
    tree.selection_set(kids)
    text, cnt, unit = selection_text(tree, app, "내용: 자체 점검")
    lines = text.splitlines()
    ncol = len(tree["columns"])
    assert cnt == n and lines[0].startswith(f"[{app} · ") and f" · {n}{unit} · " in lines[0], lines[0]
    assert lines[1] == "내용: 자체 점검" and len(lines) == n + 3, lines[:3]
    assert all(ln.count("\t") == ncol - 1 for ln in lines[2:]), [ln.count("\t") for ln in lines[2:]]
    done = f"📋 {n}{unit} 복사"
    before = log_text().count(done)
    show_tab(tree)
    tree.update()
    tree.focus_force()
    tree.update()
    tree.event_generate("<Control-c>")
    tree.update()
    key = "Ctrl+C 글쇠 OK"
    if log_text().count(done) == before:
        key = "Ctrl+C 글쇠는 전달 안 됨(입력 포커스 없음) — 같은 함수를 직접 불러 확인"
        tree.copy_selection()
    assert log_text().count(done) == before + 1, "복사가 동작하지 않음"
    try:
        got = tree.clipboard_get()
        clip = "클립보드 되읽기 OK" if got.splitlines()[2:] == lines[2:] else "클립보드 내용 다름"
    except Exception as ex:  # noqa: BLE001
        clip = f"클립보드 되읽지 못함 ({ex})"
    assert clip != "클립보드 내용 다름", clip
    return f"복사[{lines[0].split(' · ')[0][1:]} › {tab_path(tree) or '-'}]: {key} · {clip}"
