"""사용법:  python -m screener scan      오늘 기준 통과 종목
          python -m screener backtest  스크린 B 백테스트
          python -m screener experiments  스크린 B 변형 비교"""
import argparse
from pathlib import Path

import pandas as pd

from .backtest import backtest, breakeven_winrate
from .config import Config
from .screen import scan


def main():
    ap = argparse.ArgumentParser(prog="screener")
    ap.add_argument("cmd", choices=["scan", "backtest", "experiments"])
    ap.add_argument("--years", type=int, help="시세 조회 기간(년). scan 기본 2, backtest 기본 5")
    ap.add_argument("--ma120", action="store_true", help="스크린 B에 '종가 > 120일선' 조건 추가")
    ap.add_argument("--no-market", action="store_true", help="지수 추세 필터를 끄고 후보만 본다")
    ap.add_argument("--out", default="out")
    a = ap.parse_args()
    cfg = Config(b_require_ma120=a.ma120, use_market_filter=not a.no_market)
    out = Path(a.out)
    out.mkdir(exist_ok=True)
    pd.set_option("display.width", 250, "display.max_columns", 30, "display.max_rows", 200,
                  "display.unicode.east_asian_width", True)

    if a.cmd == "scan":
        res = scan(cfg, a.years or 2)
        print(res["info"].to_string(index=False))
        for k, title in (("A", "스크린 A: 실적형 (발표일·컨센서스·공시는 수동 확인)"),
                         ("B", "스크린 B: 낙폭과대 (급락 이유 공시는 수동 확인)")):
            print(f"\n== {title}: {len(res[k])}종목 ==")
            if len(res[k]):
                print(res[k].to_string())
            res[k].to_csv(out / f"screen_{k}.csv", encoding="utf-8-sig")
    elif a.cmd == "experiments":
        from .experiments import run
        res = run(cfg, a.years or 5)
        print(res.to_string(index=False))
        res.to_csv(out / "experiments.csv", index=False, encoding="utf-8-sig")
    else:
        res = backtest(cfg, a.years or 5)
        print(f"본전 승률(익절·손절·비용 기준): {breakeven_winrate(cfg) * 100:.1f}%\n")
        print(res["ablation"].to_string(index=False))
        print("\n== 진입 연도별 ==")
        print(res["by_year"].to_string(index=False))
        for k, d in res.items():
            d.to_csv(out / f"backtest_{k}.csv", index=False, encoding="utf-8-sig")
    print(f"\nCSV 저장 위치: {out}/")


if __name__ == "__main__":
    main()
