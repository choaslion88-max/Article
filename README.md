# Article

This repository is initialized for a public financial bulletin connectivity test.
The diagnostic work is isolated on the `finance-disclosure-probe` branch.
Only public bulletin URLs and diagnostic code are used; no Telegram credentials or personal chat data are included.

## 단기 스윙 스크리너 (`screener/`)

임계값은 `screener/config.py`에 모여 있고, 연구가 제시한 값이 아니라 백테스트용 출발값입니다.

### Windows exe

GitHub의 Actions 탭 → "Build Windows exe" → 최신 실행 → Artifacts의 `Swing_Screener-windows`를 내려받아 압축을 풀고 `Swing_Screener.exe`를 실행하면 창이 뜹니다.

- **오늘 스캔**: 스크린 A·B 통과 종목을 탭별 표로 보여 줍니다. 종목을 더블클릭하면 네이버 증권이 열립니다.
- **스크린 A/B 백테스트**: 조건을 하나씩 뺐을 때의 성과, 연도별 성과, 거래 내역을 보여 줍니다.
- **DART 인증키**: 버튼으로 입력하면 exe 옆 `dart_key.txt`에 저장됩니다. 없으면 스크린 B만 동작합니다.
- 결과 CSV는 exe 옆 `out/`, 캐시는 `.cache/`에 저장됩니다.

스크린 A 백테스트는 첫 실행에서 DART 재무를 받느라 30분가량 걸리고, 이후에는 캐시를 씁니다.

### 파이썬으로 실행

```bash
pip install -r requirements.txt
```

```bash
python screener_app.py
```

창 없이 명령줄로 쓰려면:

```bash
python -m screener scan
```

```bash
python -m screener backtest --screen A
```

```bash
python -m screener experiments --screen A
```

옵션: `--screen A|B`, `--no-market`(지수 추세 필터 끄기), `--ma120`(스크린 B에 종가 > 120일선 추가), `--years N`. DART 인증키는 환경변수 `DART_API_KEY` 또는 `dart_key.txt`에서 읽습니다(저장소에 올리지 않음).

데이터: 종목·시총은 네이버 모바일 증권, 일봉은 야후 파이낸스, 실적 공시일과 분기 재무는 DART 오픈API.

### 스크린 A: 실적 공개 후 추가 반영형

| 조건 | 값 |
|---|---|
| 공통 | 시총 2,000억 이상, 20일 거래대금 50억 이상, ATR(14)/종가 3~5%, 지수 종가 > 20일선 > 60일선, 상장 1년 이상, 20일 등락률 +30% 이하, 이격도 115 이하 |
| 실적 | 분기 영업이익 흑자, 전년 동기 대비 +20% 이상(흑자 전환 포함), 매출 증가 |
| 시점 | 실적 공개(잠정실적 공시, 없으면 정기보고서 제출) 후 1~5거래일 |
| 가격 반응 | 공개 전일 종가 대비 0~+10%, 공개일 또는 다음 날 거래량이 직전 20일 평균의 1.5배 이상 |
| 추세 | 종가 > 20일선, 최근 20일 수익률이 지수보다 높음 |

컨센서스 대비 서프라이즈, 컨센서스 상향 여부는 무료 데이터가 없어 넣지 못했습니다. 공시 시각을 알 수 없어 공개일 다음 거래일 종가부터 신호로 봅니다.

### 스크린 B: 낙폭과대형

5일 −10% 또는 20일 −15% 하락, RSI(14) 30 이하 또는 이격도 90 이하, 최근 4분기 합산 영업이익 흑자, 부채비율 200% 이하. 백테스트는 가격 조건만 검증합니다.

### 백테스트 해석 시 주의

- 유니버스가 **현재 상장·현재 시총 기준**이라 상장폐지·시총 급감 종목이 빠져 있습니다(생존 편향, 결과가 실제보다 좋게 나옴).
- 과거 시총은 현재 주식 수 × 당시 종가로 근사합니다.
- 스크린 A의 재무 수치는 정기보고서 확정치입니다. 잠정실적 공시일에 이 수치를 쓰므로 잠정치와 다르면 약간의 오차가 있습니다.
- 신호 다음 날 시가 진입, 같은 날 익절·손절이 모두 닿으면 손절 처리, 왕복 비용 0.3% 가정.
- 신용잔고율, 관리종목·투자경고, 악재 공시는 걸러지지 않습니다.
