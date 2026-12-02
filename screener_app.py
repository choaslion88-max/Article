"""exe 진입점. 인자 없이 실행하면 메뉴가 뜬다."""
from screener.__main__ import main

if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        pass
