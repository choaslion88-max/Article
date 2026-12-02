import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import uitable  # noqa: E402


class FakeFont:
    def __init__(self):
        self.calls = 0

    def measure(self, s):
        self.calls += 1
        return uitable.display_len(s) * 7


class FakeTree:
    def __init__(self):
        self.w = {}

    def column(self, key, width):
        self.w[key] = width


def test_display_len_counts_wide_chars_double():
    assert uitable.display_len("abc") == 3 and uitable.display_len("삼성전자") == 8 and uitable.display_len("A삼") == 3


def test_autosize_measures_once_per_column_not_per_cell():
    cols = [("name", "종목명", 100), ("price", "현재가", 60), ("note", "메모", 80)]
    rows = [[f"종목{i}", f"{i * 1000:,}", "x" * (i % 50)] for i in range(2000)] + [["가장긴이름의종목입니다", "1", "y"]]
    font, tree = FakeFont(), FakeTree()
    uitable.autosize(tree, cols, rows, font, floor=lambda k, w: w, cap=lambda k: 200 if k == "note" else 700)
    assert font.calls == 6                                             # 열 3개 × (제목 + 가장 긴 값) — 6,000칸을 재지 않음
    assert tree.w["name"] == uitable.display_len("가장긴이름의종목입니다") * 7 + 24
    assert tree.w["price"] == max(60, len("1,999,000") * 7 + 24)
    assert tree.w["note"] == 200                                       # 최대 폭 제한
    uitable.autosize(tree, cols, [], font, floor=lambda k, w: w)       # 빈 표: 기본 폭
    assert tree.w["name"] == 100
