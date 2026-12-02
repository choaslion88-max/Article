import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import stocksearch as ss  # noqa: E402

STOCKS = [
    {"ticker": "005930.KS", "code": "005930", "name": "삼성전자", "market": "KOSPI", "yname": "Samsung Electronics Co., Ltd."},
    {"ticker": "006400.KS", "code": "006400", "name": "삼성SDI", "market": "KOSPI"},
    {"ticker": "000660.KS", "code": "000660", "name": "SK하이닉스", "market": "KOSPI"},
    {"ticker": "034730.KS", "code": "034730", "name": "SK", "market": "KOSPI"},
    {"ticker": "NVDA", "code": "NVDA", "name": "Nvidia", "market": "US"},
    {"ticker": "BRK-B", "code": "BRK-B", "name": "Berkshire Hathaway", "market": "US"},
    {"ticker": "AMAT", "code": "AMAT", "name": "Applied Materials", "market": "US"},
    {"ticker": "A", "code": "A", "name": "Agilent Technologies", "market": "US"},
]


def names(q):
    return [s["name"] for s in ss.find(q, STOCKS)]


def test_name_code_ticker():
    assert names("삼성") == ["삼성전자", "삼성SDI"] or names("삼성") == ["삼성SDI", "삼성전자"]
    assert names("삼성전자") == ["삼성전자"]
    assert names("전자") == ["삼성전자"]                       # 이름 중간
    assert names("005930") == ["삼성전자"] and names("0059") == ["삼성전자"]
    assert names("nvda") == ["Nvidia"] and names("NVDA") == ["Nvidia"] and names("nvidia") == ["Nvidia"]
    assert names("brk.b") == ["Berkshire Hathaway"] and names("BRK-B") == ["Berkshire Hathaway"]
    assert names("samsung") == ["삼성전자"]                    # Yahoo 영문명
    assert names("없는종목") == [] and names("") == [] and names("   ") == []


def test_exact_match_comes_first():
    assert names("sk")[0] == "SK" and "SK하이닉스" in names("sk")   # 정확히 같은 이름이 먼저
    assert names("a")[0] == "Agilent Technologies"               # 티커 'A' 정확히 일치가 먼저
    assert "Applied Materials" in names("a")                     # 티커가 a 로 시작
    assert names("hathaway") == ["Berkshire Hathaway"]


def test_digits_match_code_only():
    assert names("00") == ["삼성전자", "삼성SDI", "SK하이닉스"]      # 코드 앞자리 (034730 은 03 으로 시작)
    assert names("5") == []                                      # 한 자리는 찾지 않음


def test_chosung():
    assert ss.chosung("삼성전자") == "ㅅㅅㅈㅈ" and ss.chosung("SK하이닉스") == "SKㅎㅇㄴㅅ"
    assert names("ㅅㅅㅈㅈ") == ["삼성전자"] and names("ㅎㅇㄴㅅ") == ["SK하이닉스"]
    assert names("ㅅㅅ") == ["삼성전자", "삼성SDI"] or names("ㅅㅅ") == ["삼성SDI", "삼성전자"]
    assert names("ㅅ") == []                                      # 초성 한 글자는 찾지 않음
    assert names("skㅎㅇ") == ["SK하이닉스"] and names("ㅅㅅsdi") == ["삼성SDI"]   # 영문·숫자가 섞인 이름
    assert names("ㅅa") == []


def test_rank_values_and_helpers():
    assert ss.rank("삼성전자", "삼성전자") == ss.EXACT and ss.rank("삼성", "삼성전자") == ss.NAME_PREFIX
    assert ss.rank("전자", "삼성전자") == ss.NAME_PART and ss.rank("ㅅㅅ", "삼성전자") == ss.CHO_PART
    assert ss.rank("0059", "삼성전자", "005930", "005930.KS") == ss.CODE_PREFIX
    assert ss.rank("x", "삼성전자", "005930", "005930.KS") is None
    assert ss.base_ticker("005930.KS") == "005930" and ss.base_ticker("BRK-B") == "brkb"
    assert ss.us_ticker("tsm") == "TSM" and ss.us_ticker("brk.b") == "BRK-B"
    assert ss.us_ticker("삼성") is None and ss.us_ticker("toolong") is None and ss.us_ticker("005930") is None
    assert ss.kr_code("005930") == "005930" and ss.kr_code("0059") is None and ss.kr_code("nvda") is None


def test_limit_and_shorter_names_first():
    many = [{"ticker": f"X{i}", "code": f"X{i}", "name": "가나다" + "라" * i, "market": "US"} for i in range(100)]
    out = ss.find("가나", many, limit=10)
    assert len(out) == 10 and out[0]["name"] == "가나다"


def test_name_part_respects_word_boundaries():
    stocks = [{"ticker": "SMG", "code": "SMG", "name": "Scotts Miracle-Gro Company", "market": "US"},
              {"ticker": "AMAT", "code": "AMAT", "name": "Applied Materials", "market": "US"}]
    f = lambda q: [s["ticker"] for s in ss.find(q, stocks)]  # noqa: E731
    assert f("tsm") == []                                # 'scotTS Miracle' 처럼 낱말 사이에 걸친 것은 찾지 않음
    assert f("miracle") == ["SMG"] and f("gro") == ["SMG"] and f("miracle gro") == ["SMG"]
    assert f("scotts mir") == ["SMG"] and f("applied mat") == ["AMAT"] and f("materials") == ["AMAT"]
    assert f("erial") == ["AMAT"]                        # 한 낱말 안에서는 중간도 찾음

