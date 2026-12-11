import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import uitable  # noqa: E402


def test_rows_tsv_puts_what_it_is_on_top_then_titles_then_one_line_per_row():
    text = uitable.rows_tsv(["판단", "코드", "종목명", "할 일"],
                            [("🟢 매수", "005930", "삼성전자", "매수 대상 — 여러 종목에 나눠서"), ("⏸ 매수 보류", "000660", "SK하이닉스", "-")],
                            ["[주도주 스크리너 · 🟢 매수 판단 · 2종목 · 2026-12-11 복사]", "내용: 매수 판단"])
    lines = text.splitlines()
    assert lines[0].startswith("[주도주 스크리너") and lines[1] == "내용: 매수 판단"
    assert lines[2] == "판단\t코드\t종목명\t할 일"
    assert lines[3].split("\t") == ["🟢 매수", "005930", "삼성전자", "매수 대상 — 여러 종목에 나눠서"]      # 앞자리 0 유지
    assert lines[4].split("\t")[-1] == "-" and len(lines) == 5 and text.endswith("\n")


def test_rows_tsv_keeps_columns_aligned_when_cells_have_tabs_newlines_or_are_missing():
    text = uitable.rows_tsv(["a", "b", "c"], [("x\ty", "여러\n줄\r\n글", None), ("1",)], header=["", "머리말"])
    lines = text.splitlines()
    assert lines[0] == "머리말"                                    # 빈 머리말 줄은 뺀다
    assert lines[2].split("\t") == ["x y", "여러 줄 글", ""]         # 칸 안의 탭·줄바꿈은 빈칸으로
    assert lines[3].split("\t") == ["1", "", ""]                   # 모자란 칸은 빈 칸으로 채운다
    assert all(ln.count("\t") == 2 for ln in lines[1:])
