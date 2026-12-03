"""실행 위치 기준 폴더. exe로 실행하면 exe가 있는 폴더를 쓴다."""
import sys
from pathlib import Path

BASE = Path(sys.executable).resolve().parent if getattr(sys, "frozen", False) else Path.cwd()
CACHE = BASE / ".cache"
KEY_FILE = BASE / "dart_key.txt"


def _default_log(msg: str) -> None:
    import sys
    if sys.stdout is not None:  # 창 모드 exe에는 stdout이 없다
        print(msg, flush=True)


log = _default_log  # 진행 상황 출력. GUI가 자기 함수로 바꿔 끼운다.


def say(msg: str) -> None:
    log(msg)
