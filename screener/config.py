"""조건검색 임계값. 연구가 제시한 값이 아니라 출발값이므로 백테스트로 조정한다."""
from dataclasses import dataclass


@dataclass
class Config:
    # 공통 필터
    min_mktcap: float = 2000e8        # 시가총액 2,000억 원 이상
    min_adv20: float = 50e8           # 20일 평균 거래대금 50억 원 이상
    atr_min: float = 0.03             # ATR(14) / 종가 하한
    atr_max: float = 0.05             # ATR(14) / 종가 상한
    max_ret20: float = 0.30           # 20일 등락률 +30% 이하
    max_disparity20: float = 115.0    # 이격도(20일) 115 이하
    max_vol_ratio: float = 3.0        # 5일 평균 거래량 / 60일 평균 거래량
    min_listing_days: int = 250       # 상장 1년(약 250거래일) 미만 제외
    use_market_filter: bool = True    # 지수 추세 필터 사용 여부

    # 스크린 A (실적 발표 후 추가 반영형). 컨센서스 데이터가 없어 전년 동기 대비 성장률을 쓴다.
    a_min_op_yoy: float = 0.20        # 영업이익 전년 동기 대비 +20% 이상 (흑자 전환 포함)
    a_min_sales_yoy: float = 0.0      # 매출 전년 동기 대비 플러스
    a_max_days: int = 5               # 실적 공개 후 1~5거래일
    a_max_post_ret: float = 0.10      # 공개 전일 종가 대비 0~+10%
    a_min_vol_mult: float = 1.5       # 공개일(또는 다음 날) 거래량 >= 직전 20일 평균의 1.5배

    # 스크린 B (낙폭과대 역추세형)
    b_ret5: float = -0.10             # 5일 등락률 -10% 이하
    b_ret20: float = -0.15            # 또는 20일 등락률 -15% 이하
    b_rsi: float = 30.0               # RSI(14) 30 이하
    b_disparity20: float = 90.0       # 또는 이격도(20일) 90 이하
    b_max_debt_ratio: float = 200.0   # 부채비율 200% 이하
    b_require_ma120: bool = False     # 종가 > 120일선 (선택)

    # 청산 규칙
    take_profit: float = 0.10         # 익절 +10%
    stop_loss: float = 0.05           # 손절 -5%
    max_hold: int = 21                # 21거래일 시한
    cost: float = 0.003               # 왕복 비용(수수료+거래세+슬리피지) 가정
