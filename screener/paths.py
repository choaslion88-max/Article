"""실행 위치 기준 폴더. exe로 실행하면 exe가 있는 폴더를 쓴다."""
import sys
from pathlib import Path

BASE = Path(sys.executable).resolve().parent if getattr(sys, "frozen", False) else Path.cwd()
CACHE = BASE / ".cache"
KEY_FILE = BASE / "dart_key.txt"
