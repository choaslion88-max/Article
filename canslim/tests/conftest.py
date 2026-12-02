import os
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))


@pytest.fixture(autouse=True)
def _isolated_cache(monkeypatch, tmp_path):
    """테스트가 사용자 폴더(%APPDATA%)에 저장 파일을 남기거나, 남아 있던 저장분을 읽지 않게 한다."""
    monkeypatch.setenv("APPDATA", str(tmp_path / "appdata"))
    import datacache
    import ydata
    monkeypatch.setattr(datacache, "ENABLED", True)
    datacache.stats.clear()
    # 요청 속도 조절·요청 제한 휴식은 실제 시간이 걸리므로 테스트에서는 0으로
    monkeypatch.setattr(ydata, "BASE_INTERVAL", 0.0)
    monkeypatch.setattr(ydata, "COOLDOWNS", (0,))
    monkeypatch.setattr(ydata, "_supported", None)        # 테스트마다 가짜 yfinance 가 달라서 매번 다시 판단
    ydata.reset_limiter()
    # 위험 점검의 국장 후보 2단계(DART 공시·네이버 수급)는 네트워크를 쓰므로 기본으로 끈다
    import quality
    monkeypatch.setattr(quality, "stage2_kr", lambda r, today=None: {"rk_s2": True})
    yield
    ydata.reset_limiter()
