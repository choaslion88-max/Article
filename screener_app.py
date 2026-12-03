"""exe 진입점. 인자 없이 실행하면 창이 뜨고, scan/backtest/experiments 인자를 주면 명령줄로 동작한다."""
import sys

if __name__ == "__main__":
    if len(sys.argv) > 1 and sys.argv[1] in ("scan", "backtest", "experiments"):
        from screener.__main__ import main
        main()
    else:
        from screener.gui import main
        sys.exit(main())
