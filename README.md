# Article

This repository is initialized for a public financial bulletin connectivity test.
The diagnostic work is isolated on the `finance-disclosure-probe` branch.
Only public bulletin URLs and diagnostic code are used; no Telegram credentials or personal chat data are included.

## 단타 스크리너 (`screener/`)

조건검색 표를 코드로 옮긴 것입니다. 임계값은 `screener/config.py`에 모여 있고, 연구가 제시한 값이 아니라 출발값입니다.

```bash
pip install -r requirements.txt
```

```bash
python -m screener scan
```

```bash
python -m screener backtest
```

스크린 B 변형(ATR 완화, 반등 확인, 청산 규칙) 비교는 `python -m screener experiments`.

옵션: `--no-market`(지수 추세 필터 끄고 후보만 보기), `--ma120`(스크린 B에 종가 > 120일선 추가), `--years N`. 결과 CSV는 `out/`에 저장됩니다.

데이터: 종목·시총·분기 재무는 네이버 모바일 증권, 일봉은 야후 파이낸스(당일 캐시 `.cache/`).

### 구현된 조건

| 구분 | 구현 | 미구현(수동 확인) |
|---|---|---|
| 공통 필터 | 시총, 20일 거래대금, ATR(14)/종가, 지수 추세, 20일 등락률, 이격도, 거래량 배수, 거래정지·스팩·우선주·상장 1년 미만 제외 | 신용잔고율, 관리종목·투자경고 |
| 스크린 A | 영업이익 전년 동기 대비 +30%·흑자, PBR ≤ 후보군 중앙값 | 컨센서스 대비 서프라이즈, 발표 후 5거래일 이내, 발표 후 누적 등락률 |
| 스크린 B | 낙폭, RSI/이격도, 4분기 합산 영업이익 흑자, 부채비율, 120일선(선택) | 급락 원인 공시 |
| 청산 | +10% 익절, −5% 손절, 21거래일 시한 (백테스트) | ATR 배수 청산 |

### 백테스트 해석 시 주의

- 스크린 B의 **가격 조건만** 검증합니다. 재무 조건은 과거 시점 데이터가 없어 넣지 않았습니다.
- 유니버스가 **현재 상장·현재 시총 기준**이라 상장폐지·시총 급감 종목이 빠져 있습니다(생존 편향, 결과가 실제보다 좋게 나옴).
- 과거 시총은 현재 주식 수 × 당시 종가로 근사합니다.
- 신호 다음 날 시가 진입, 같은 날 익절·손절이 모두 닿으면 손절 처리, 왕복 비용 0.3% 가정.
