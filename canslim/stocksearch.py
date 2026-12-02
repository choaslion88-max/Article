"""종목 검색 — 종목명·코드·티커·초성으로 찾기 (화면과 무관한 순수 함수).

  삼성 / 삼성전자       종목명 (앞부분·중간 어디든)
  005930 / 0059        국장 종목코드 (앞자리부터)
  nvda / NVDA / brk.b  미장 티커 (대소문자·점·하이픈 무시)
  ㅅㅅㅈㅈ              한글 초성
"""
from __future__ import annotations

import re

CHO = "ㄱㄲㄴㄷㄸㄹㅁㅂㅃㅅㅆㅇㅈㅉㅊㅋㅌㅍㅎ"
_DROP = re.compile(r"[\s.,\-&'’()·/]+")
EXACT, CODE_PREFIX, NAME_PREFIX, NAME_PART, ALT_PART, CHO_PART = range(6)


def norm(s) -> str:
    """비교용 문자열: 소문자, 공백·구두점 제거."""
    return _DROP.sub("", str(s or "")).casefold()


def chosung(s) -> str:
    """한글 음절을 초성으로 바꾼다 (삼성전자 → ㅅㅅㅈㅈ). 한글이 아닌 글자는 그대로."""
    out = []
    for ch in str(s or ""):
        o = ord(ch)
        out.append(CHO[(o - 0xAC00) // 588] if 0xAC00 <= o <= 0xD7A3 else ch)
    return "".join(out)


def is_chosung(q: str) -> bool:
    """초성 검색어인가 — 초성 자모가 2개 이상 (ㅅㅅㅈㅈ, SKㅎㅇ 처럼 다른 글자가 섞여도 됨)."""
    return sum(c in CHO for c in q) >= 2


def base_ticker(t) -> str:
    """005930.KS → 005930, BRK-B → brkb (비교용)."""
    t = str(t or "")
    if re.match(r"^\d{6}\.[A-Za-z]{2}$", t):
        t = t[:6]
    return norm(t)


def _part(q: str, text) -> bool:
    """검색어가 이름의 한 낱말 안에 있거나, 낱말이 시작하는 곳부터 이어지는가.
    (공백을 지운 채로 아무 데서나 찾으면 'tsm' 이 'Scotts Miracle' 에 걸리는 식의 엉뚱한 결과가 나온다.)"""
    words = [w.casefold() for w in _DROP.split(str(text or "")) if w]
    return any(q in w for w in words) or any("".join(words[i:]).startswith(q) for i in range(1, len(words)))


def rank(q: str, name="", code="", ticker="", alt="") -> int | None:
    """검색어가 이 종목에 맞는 정도 — 작을수록 잘 맞음, 안 맞으면 None."""
    q = norm(q)
    if not q:
        return None
    n, c, t, a = norm(name), norm(code), base_ticker(ticker), norm(alt)
    if q in (n, c, t) or (a and q == a):
        return EXACT
    if q.isdigit():                                   # 숫자만 → 종목코드로만 찾는다
        return CODE_PREFIX if (c.startswith(q) or t.startswith(q)) and len(q) >= 2 else None
    if (c and c.startswith(q)) or (t and t.startswith(q)):
        return CODE_PREFIX
    if n.startswith(q):
        return NAME_PREFIX
    if len(q) >= 2 and _part(q, name):
        return NAME_PART
    if a and len(q) >= 2 and (a.startswith(q) or _part(q, alt)):
        return ALT_PART
    if is_chosung(q) and q in norm(chosung(name)):
        return CHO_PART
    return None


def find(q: str, stocks, limit: int = 60) -> list[dict]:
    """stocks(dict: ticker·code·name·[yname]) 중 검색어에 맞는 것을 잘 맞는 순으로. 원래 순서는 같은 순위 안에서 유지."""
    hits = []
    for i, s in enumerate(stocks):
        r = rank(q, s.get("name"), s.get("code"), s.get("ticker"), s.get("yname") or "")
        if r is not None:
            hits.append((r, len(str(s.get("name") or "")) if r >= NAME_PREFIX else 0, i, s))
    hits.sort(key=lambda x: x[:3])
    return [h[3] for h in hits[:limit]]


def us_ticker(q: str) -> str | None:
    """검색어가 미장 티커처럼 생겼으면 Yahoo 표기(대문자, 점 → 하이픈)로. 아니면 None."""
    q = str(q or "").strip().upper()
    return q.replace(".", "-") if re.match(r"^[A-Z]{1,5}([.\-][A-Z])?$", q) else None


def kr_code(q: str) -> str | None:
    q = str(q or "").strip()
    return q if re.match(r"^\d{6}$", q) else None
