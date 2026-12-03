"""사용법:  python -m screener scan                 오늘 기준 통과 종목 (A, B)
          python -m screener backtest --screen A  스크린 A 백테스트 (DART 키 필요)
          python -m screener backtest --screen B  스크린 B 백테스트
          python -m screener experiments          변형 비교
인자 없이 실행하면 메뉴가 뜬다."""
import argparse
import sys

import pandas as pd

from . import dart
from .backtest import backtest, breakeven_winrate
from .config import Config
from .paths import BASE, KEY_FILE

MENU = """
[한국 주식 단기 스윙 스크리너]
 1. 오늘 스캔 (스크린 A + B)
 2. 오늘 스캔 - 지수 추세 필터 끄고 후보 보기
 3. 스크린 A 백테스트 (실적 공개 후 추가 반영형, 5~10분)
 4. 스크린 B 백테스트 (낙폭과대형, 2~3분)
 5. DART 인증키 다시 입력
 0. 종료
"""


def ensure_key(force: bool = False) -> None:
    if dart.api_key() and not force:
        return
    print("스크린 A에는 DART 오픈API 인증키가 필요합니다 (opendart.fss.or.kr 에서 무료 발급).")
    k = input("인증키 입력 (없으면 Enter, 스크린 B만 실행): ").strip()
    if k:
        KEY_FILE.write_text(k, encoding="utf-8")
        print(f"저장: {KEY_FILE}")


def run(cmd: str, cfg: Config, years: int | None, screen: str, out) -> None:
    out.mkdir(exist_ok=True)
    if cmd == "scan":
        from .screen import scan
        res = scan(cfg, years or 2)
        print(res["info"].to_string(index=False))
        if not res["use_a"]:
            print("\nDART 인증키가 없어 스크린 A는 건너뜁니다.")
        for k, title in (("A", "스크린 A: 실적 공개 후 추가 반영형"), ("B", "스크린 B: 낙폭과대형")):
            print(f"\n== {title}: {len(res[k])}종목 ==")
            if len(res[k]):
                print(res[k].to_string())
            res[k].to_csv(out / f"screen_{k}.csv", encoding="utf-8-sig")
        print("\n통과 종목은 유상증자·CB·횡령 등 악재 공시를 직접 확인하세요.")
    elif cmd == "experiments":
        from .experiments import run as run_exp
        res = run_exp(cfg, years or 5, screen)
        print(res.to_string(index=False))
        res.to_csv(out / f"experiments_{screen}.csv", index=False, encoding="utf-8-sig")
    else:
        if screen == "A" and not dart.api_key():
            raise SystemExit("스크린 A 백테스트에는 DART 인증키가 필요합니다 (DART_API_KEY 또는 dart_key.txt).")
        res = backtest(cfg, years or 5, screen)
        print(f"스크린 {screen} / 본전 승률(익절·손절·비용 기준): {breakeven_winrate(cfg) * 100:.1f}%\n")
        print(res["ablation"].to_string(index=False))
        print("\n== 진입 연도별 ==")
        print(res["by_year"].to_string(index=False))
        for k, d in res.items():
            d.to_csv(out / f"backtest_{screen}_{k}.csv", index=False, encoding="utf-8-sig")
    print(f"\nCSV 저장 위치: {out}")


def menu(out) -> None:
    ensure_key()
    while True:
        print(MENU)
        ch = input("번호 선택: ").strip()
        if ch == "0":
            return
        if ch == "5":
            ensure_key(force=True)
            continue
        job = {"1": ("scan", Config(), "A"), "2": ("scan", Config(use_market_filter=False), "A"),
               "3": ("backtest", Config(), "A"), "4": ("backtest", Config(), "B")}.get(ch)
        if not job:
            continue
        try:
            print("데이터를 받는 중입니다...")
            run(job[0], job[1], None, job[2], out)
        except (Exception, SystemExit) as e:  # 메뉴에서는 오류가 나도 창을 닫지 않는다
            print(f"\n오류: {e}")


def main() -> None:
    for s in (sys.stdout, sys.stderr):
        if hasattr(s, "reconfigure"):
            s.reconfigure(errors="replace")
    pd.set_option("display.width", 250, "display.max_columns", 30, "display.max_rows", 200,
                  "display.unicode.east_asian_width", True)
    if len(sys.argv) == 1:
        menu(BASE / "out")
        return
    ap = argparse.ArgumentParser(prog="screener")
    ap.add_argument("cmd", choices=["scan", "backtest", "experiments"])
    ap.add_argument("--screen", choices=["A", "B"], default="A", help="backtest/experiments 대상")
    ap.add_argument("--years", type=int, help="시세 조회 기간(년). scan 기본 2, 나머지 기본 5")
    ap.add_argument("--ma120", action="store_true", help="스크린 B에 '종가 > 120일선' 조건 추가")
    ap.add_argument("--no-market", action="store_true", help="지수 추세 필터를 끄고 후보만 본다")
    ap.add_argument("--out", default=str(BASE / "out"))
    a = ap.parse_args()
    from pathlib import Path
    run(a.cmd, Config(b_require_ma120=a.ma120, use_market_filter=not a.no_market), a.years, a.screen, Path(a.out))


if __name__ == "__main__":
    main()
