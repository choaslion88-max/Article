"""설정·관심종목 저장 (Windows: %APPDATA%\\CANSLIM_Screener\\settings.json)."""
from __future__ import annotations

import json
import os

DEFAULTS = {
    "kr": True, "us": True, "kr_n": "500", "ndx": True, "top": "30",
    "monitor_min": "5", "bt_period": "5y", "bt_entry": "다음날 시가", "bt_costs": True,
    "rally_mode": "close",
    "use_cache": True,  # 저장 데이터 재사용 (datacache)
    "watchlist": [],   # [{ticker, code, name, market}]
}


def _path():
    base = os.environ.get("APPDATA") or os.path.join(os.path.expanduser("~"), ".config")
    d = os.path.join(base, "CANSLIM_Screener")
    os.makedirs(d, exist_ok=True)
    return os.path.join(d, "settings.json")


def load() -> dict:
    data = dict(DEFAULTS)
    try:
        with open(_path(), encoding="utf-8") as f:
            data.update(json.load(f))
    except (OSError, ValueError):
        pass
    return data


def save(data: dict):
    try:
        with open(_path(), "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False, indent=1)
    except OSError:
        pass
