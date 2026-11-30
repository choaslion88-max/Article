import os
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))


@pytest.fixture(autouse=True)
def _isolated_cache(monkeypatch, tmp_path):
    """테스트가 사용자 폴더(%APPDATA%)에 저장 파일을 남기거나, 남아 있던 저장분을 읽지 않게 한다."""
    monkeypatch.setenv("APPDATA", str(tmp_path / "appdata"))
    import datacache
    monkeypatch.setattr(datacache, "ENABLED", True)
    datacache.stats.clear()
    yield
