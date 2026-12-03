"""실행 위치 기준 폴더. exe로 실행하면 exe가 있는 폴더를 쓴다."""
import sys
from pathlib import Path

BASE = Path(sys.executable).resolve().parent if getattr(sys, "frozen", False) else Path.cwd()
CACHE = BASE / ".cache"
KEY_FILE = BASE / "dart_key.txt"


def read_json(path: Path):
    """캐시 파일을 읽는다. 없거나 깨졌으면 None (다시 받게 한다)."""
    import json
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def write_json(path: Path, val) -> None:
    """UTF-8로, 임시 파일에 쓴 뒤 바꿔치기해서 쓰다 만 파일이 남지 않게 한다."""
    import json
    import os
    import threading
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f"{path.name}.{os.getpid()}.{threading.get_ident()}.tmp")
    tmp.write_text(json.dumps(val, ensure_ascii=False), encoding="utf-8")
    os.replace(tmp, path)


def _default_log(msg: str) -> None:
    import sys
    if sys.stdout is not None:  # 창 모드 exe에는 stdout이 없다
        print(msg, flush=True)


log = _default_log  # 진행 상황 출력. GUI가 자기 함수로 바꿔 끼운다.


def say(msg: str) -> None:
    log(msg)
