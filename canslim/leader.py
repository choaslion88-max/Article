"""주도주 스크리너 엔진 — '강한 주가(RS) × 실제 실적 성장' (국장 · 미장).

규칙 (검증: leader_bt.py · 문서: LEADERS.md)
  고르기   미장 RS 90↑ / 국장 RS 80~94  그리고  분기 EPS 전년 대비 +25%↑ 또는 흑자 전환
  판단     🟢 매수 · ⏸ 매수 보류(실적 발표 임박·희석·현금흐름·거래대금·내년 이익 감소 전망 / 국장은 거품 주의도) · 👀 관찰 · ✖ 매수 아님
  사는 때  돌파를 기다리지 않는다. 실적 발표 7일 이내만 '발표 뒤 매수'
  파는 때  RS 가 70 아래로 내려가면 매도 검토. 고정 익절(+20%)·좁은 손절(-7%)은 쓰지 않는다
  적정가   내년 EPS 전망 × 같은 업종 다른 종목들의 PER 중앙값 — 표시만 한다(과거 전망치가 없어 검증 불가)
  거품     최근 회계연도 이익 기준 PER 이 같은 시장 중앙값의 2.5배↑ → 🔴 거품 주의. 검증에서 국장은 뚜렷이 부진해 매수 보류,
           미장은 뚜렷한 차이가 없어 표시만 한다
  이익 정점 애널리스트의 내년 EPS 전망이 올해보다 5% 넘게 낮으면 ❔ 이익 정점 의심 → 매수 보류, 적정가는 평년 이익 기준으로 다시 계산.
           (과거 전망치가 없어 이 기준은 검증하지 못했다. 실제로 이익이 꺾인 종목이 부진했다는 것만 사후 확인 — leader_bt.py 6번)

왜 이렇게 했나 — 4년치 가격(국장 전 종목 + 미장 S&P 1500)과 미국 공시 실적 3만 건으로 확인한 것
  · RS 만 높고 실적 성장이 없는 종목은 부진했고, 둘이 같이 있을 때만 차이가 났다 (두 시장 공통)
  · 국장은 RS 최상위(95~99)가 오히려 나빴다 → 80~94
  · 돌파 대기·-7% 손절·+20% 익절로 끊으면 수익 대부분이 사라졌다
  · 시장 약세 달에 현금으로 있으면 수익이 낮아졌다 → 시장 국면은 표시만 한다
  · 애널리스트 전망치 상향은 과거 검증을 할 수 없었다 → 표시만 하고 기록을 쌓는다

데이터는 실적 모멘텀 엔진(earnmom)의 조회·저장을 그대로 쓴다 (같은 날 실적 스크리너를 돌렸으면 다시 받지 않는다).
  · Yahoo 가 EPS 항목을 비워 보내면 순이익 ÷ 주식 수로 계산한 EPS 를 쓴다 (ydata.eps_series — '·계산' 표시)
  · 🟢 매수의 '할 일' 끝 '⚠ 사기 전 확인' 은 판단을 바꾸지 않는 표시다 (cautions)
  · 추적은 '처음 뽑힌 날' 기준으로 5·20·60거래일 수익률과 최대 낙폭을 묶음별로 본다 (track)
"""
from __future__ import annotations

import datetime as dt
import json
import os

import numpy as np
import pandas as pd

import datacache
import earnmom as em
from ydata import EPS_DERIVED
import holdings
import inflection as ei
import quality

US_RS_MIN = 90                # 미장: RS 90 이상
KR_RS_MIN, KR_RS_MAX = 80, 95  # 국장: RS 80 이상 95 미만 (최상위는 과열 뒤 꺼지는 경우가 많았다)
NEAR = 5                      # 기준에 RS 5 이내로 모자라면 '관찰'
GROWTH_MIN = 0.25             # 분기(또는 연간) EPS 전년 대비 +25% 이상
EXIT_RS = 70                  # 보유 종목: RS 가 이 아래로 내려가면 매도 검토 (검증한 매도 기준)
LOSS_WARN = 0.20              # 보유 종목: 매수가 대비 -20% → 주의 (검증에서 손절은 수익을 깎았으므로 '주의'로만)
EST_DOWN = -0.03              # 올해·내년 전망이 30일 새 3% 넘게 하향 → 표시
HOT_10D = 0.20                # 최근 10거래일 +20% 넘게 급등 → 표시만
VAL_CHEAP, VAL_RICH, VAL_VERY = 0.80, 1.25, 2.0   # 현재가 ÷ 적정가 — 쌈 / 비쌈 / 많이 비쌈 (표시 기준. 과거 전망치가 없어 검증하지 못했다)
PE_HOT = 2.5                  # 최근 회계연도 이익 기준 PER 이 같은 시장 중앙값의 2.5배↑ → 거품 주의 (검증: 국장은 매수 보류)
PE_PEERS_MIN = 30             # 그 중앙값을 낼 최소 종목 수
PEAK_DROP = 0.05              # 내년 EPS 전망이 올해 전망보다 5% 넘게 낮음 → 이익 정점 의심 → 매수 보류
#                               (과거 전망치가 없어 이 기준 자체는 검증하지 못했다. '실제로 이익이 꺾인 종목'이 부진했다는 것만 사후 확인)
PEAK_MIN_ANALYSTS, PEAK_COVER = 3, 0.5   # 내년 전망을 낸 애널리스트가 3명 미만이거나 올해의 절반 미만이면 두 전망의 기준이 다를 수 있다 → 표시만
NORM_MIN_YEARS = 2            # 평년 이익(최근 실제 EPS 와 올해·내년 전망의 중앙값)을 낼 최소 실제 연도 수
REV_PRIO = 0.15               # 국장: 🟢 매수 중 매출 +15%↑ 를 '우선'으로 (검증: 3개월 뒤 플러스 57% → 63%, 금융업 제외)
REV_SKIP_SECTORS = {"Financial Services"}   # 금융업(은행·보험·증권·투자지주)은 '매출'에 평가이익이 섞여 매출 기준을 적용하지 않는다
CORE, RISK, WATCH, NONE = "🟢 매수", "⏸ 매수 보류", "👀 관찰", "✖ 매수 아님"
ORDER = {CORE: 0, RISK: 1, WATCH: 2, NONE: 3}
PRIO_MARK = " · 우선"                 # 화면의 판단 칸: 🟢 매수 · 우선
PRIO_LIST = CORE + PRIO_MARK          # 추적 탭에서는 따로 묶어 실제로 더 나았는지 본다
OLD_TIERS = {"⭐ 주도주 후보": CORE, "⚠ 후보 · 위험 확인": RISK}   # 이전 판 이름으로 기록된 추적 목록을 읽을 때
SETTINGS = {"kr": True, "us": True, "kr_n": "300", "ndx": True, "mid": False, "small": False, "use_cache": True}
EVIDENCE = """[검증 요약] 매달 조건에 맞는 종목을 같은 금액씩 사서 한 달 뒤 다시 고른 포트폴리오 (비용 반영, 그 시점에 상위였던 종목만 대상)
            다시 돌려 보기:  python leader_bt.py   ·   자세한 표: LEADERS.md   ·   아래 숫자는 2026-12-10 실행 결과
            (국장 숫자는 돌릴 때마다 1%p 안팎 달라집니다 — 과거 시가총액을 그날의 시가총액으로 추정해 대상 종목이 조금 바뀌기 때문)

 미장 (2023-01 ~ 2026-12 · 그 시점 거래대금 상위 500)        연 수익률   최대 낙폭   2023  2024  2025  2026
   대상 전체                                                 +15%       -14%       +6%  +21%  +12%   +9%
   RS 90↑ 만                                                 +24%       -32%      +13%  +59%  +29%   -4%
   실적 성장만 (EPS +25%↑·흑자 전환)                          +17%       -15%       +5%  +31%  +17%   +6%
   RS 90↑ + 실적 성장  ← 🟢 매수의 조건                        +36%       -37%      +29%  +71%  +51%   +1%
   RS 90↑ 인데 실적 성장 없음                                  +10%       -30%       +3%  +43%   +2%   -8%

 국장 (2024-04 ~ 2026-12 · 그 시점 추정 시가총액 상위 300)    연 수익률   최대 낙폭   2024  2025  2026
   대상 전체                                                 +13%       -31%       -6%  +81%  -20%
   RS 80~94 만                                               +14%       -53%       +4% +124%  -39%
   실적 성장만 (직전 연도 EPS +25%↑·흑자 전환)                 +19%       -34%       +5%  +86%  -19%
   RS 80~94 + 실적 성장  ← 🟢 매수의 조건 (거품 주의 제외 전)   +43%       -48%      +25% +152%  -20%
   RS 80↑ 인데 실적 성장 없음                                   -1%       -57%      -17% +134%  -50%

[파는 규칙] 같은 종목을 매달 말 다음날 시가에 샀을 때, 파는 규칙만 다르게 (거래당 평균)
                                        미장 RS 90↑                  국장 RS 80~94
   그냥 3개월 보유                    승률 54% · 평균  +7.7%        승률 49% · 평균  +7.0%
   손절 -7% / 익절 +20% (CAN SLIM)    승률 36% · 평균  +2.1%        승률 30% · 평균  +0.9%   (평균 18일 / 9일 만에 끝남)
   익절 +20% 만                       승률 62% · 평균  +4.7%        승률 63% · 평균  +3.7%   (오르는 종목을 일찍 팖)
   RS 70 미만이면 매도 (최대 12개월)   승률 52% · 평균 +34.0%        승률 40% · 평균 +25.9%   (평균 135일 / 101일 보유)  ← 이 프로그램의 매도 기준

[🔴 거품 주의 — 비싼 종목을 빼면 나아졌나]
 🟢 매수 조건에 맞는 종목을 '최근 회계연도 이익 기준 PER ÷ 그 달 대상 전체의 PER 중앙값' 으로 나눈 3개월 뒤 성과
                                        미장 RS 90↑ + 실적 성장              국장 RS 80~94 + 실적 성장
                                        대상 평균 대비   -20%↓ 급락 비율      대상 평균 대비   -20%↓ 급락 비율
   싼 편 (0.8배 미만)                      -0.9%            10%                 +8.9%            17%
   보통 (0.8~1.5배)                        +9.1%            11%                +15.6%            14%
   비싼 편 (1.5~2.5배)                     +8.8%            13%                +20.3%            16%
   매우 비쌈 (2.5배↑)  ← 🔴 거품 주의       +5.0%            17%                 +0.9%            26%
   연도별 (매우 비쌈 / 그 밖)       2023 +3.8/+6.0 · 2024 +8.0/+5.0 · 2025 +10.9/+11.8 · 2026 -6.7/+6.2    |    2024 +0.9/+9.8 · 2025 +5.5/+16.3 · 2026 -6.2/+20.0
   포트폴리오  매우 비싼 종목만 따로        연 +40%                              연  +7%   (2026 -44%)
               매우 비싼 종목을 뺀 나머지   연 +40%                              연 +70%   (2024 +30% · 2025 +193% · 2026 +3%)
               (둘을 합친 조건 전부         연 +36%                              연 +43%)
 → 국장: 3년 모두 '매우 비쌈'이 부진했고 기준을 2배·3배로 바꿔도 같았습니다 → ⏸ 매수 보류에 넣었습니다.
 → 미장: 해마다 엇갈렸고, 매우 비싼 종목만 따로 사도 나머지와 같았습니다 → 🔴 표시만 합니다 (급락 비율은 17%로 높았으니 비중을 줄이는 근거로만).
   (미장에서 합친 것이 둘보다 낮은 것은 달마다 두 묶음의 종목 수 비중이 달라서입니다. 월 평균 수익은 +3.5% / +3.7% 로 같았습니다.)
 · 싸다고 더 좋지도 않았습니다 (미장은 '싼 편'이 가장 부진).
 · 적정가(내년 EPS 전망 × 같은 업종 다른 종목들의 PER 중앙값)는 과거 전망치가 없어 검증하지 못했습니다 → 판단에 쓰지 않고 표시만 합니다.
 · 국장 결과는 2년 반 한 구간, '매우 비쌈' 244건입니다. 기존 조건을 정한 뒤 같은 자료로 한 번 더 걸러 본 것이라 우연일 가능성이 더 큽니다.

[❔ 이익 정점 의심 — 내년 이익 감소 전망 종목을 ⏸ 매수 보류로 두는 근거]
 과거의 애널리스트 전망치는 구할 수 없어 '내년 감익이 전망됐던 종목'을 직접 검증하지는 못했습니다. 대신 🟢 매수 조건에 맞았던 종목을
 '그 뒤 1년 안에 실제로 이익이 꺾였나'로 나눠 봤습니다 (사후 확인 — 그 시점에는 알 수 없는 정보. 성과는 대상 평균 대비).
                                        미장 RS 90↑ + 실적 성장                        국장 RS 80~94 + 실적 성장
                                        3개월 뒤  6개월 뒤  3개월 플러스  -20%↓ 급락     3개월 뒤  6개월 뒤  3개월 플러스  -20%↓ 급락
   이익이 계속 늘어난 종목                 +9.7%    +22.4%      63%          9%          +14.3%    +27.7%      66%         14%
   이익이 꺾인 종목 (4개 중 1개)           +1.4%    +10.3%      49%         16%           +6.2%     +4.0%      55%         16%
   포트폴리오  꺾인 종목만 따로            연 +21%                                       연 +47%
               꺾인 종목을 뺀 나머지       연 +41%   (합친 조건 전부 +36%)                연 +51%   (합친 조건 전부 +42%)
 → 미장: 이익이 실제로 꺾인 종목은 뚜렷이 부진했습니다.  국장: 종목별 성과는 낮았지만 포트폴리오로는 차이가 작았습니다(2025년 급등장).
 → 그래서 애널리스트가 내년 EPS 를 올해보다 5% 넘게 낮게 보는 종목은 ⏸ 매수 보류로 둡니다. 다만 '그 전망이 맞는지'는 검증하지 못했습니다.
   전망이 틀리면 좋은 종목을 놓칩니다 — 스냅샷에 기록해 두고 나중에 확인합니다.
 · 경기순환 업종이라는 이유만으로 빼면 오히려 손해였습니다 (미장 3개월 뒤: 경기순환 +8.5% · 그 밖 +5.9% — 반도체 등이 강했음) → 업종만으로는 보류하지 않습니다.
   그 안에서 에너지 업종은 55건 중 33%만 플러스(-5.4%)였지만 표본이 작아 판단에는 쓰지 않습니다.
 · 이익 정점이 의심되면 '쌈'이라고 표시하지 않습니다. 내년 감익 전망 종목의 적정가는 평년 이익(최근 4년 실제 EPS 와 올해·내년 전망의 중앙값)으로
   다시 계산합니다 — 검증하지 못한 참고값입니다.

[국장 매출 — '매출 감소·영업적자 → ⏸ 매수 보류', '매출 +15%↑ → 🟢 매수 · 우선'의 근거]   (이 항목은 2026-12-11 실행 결과)
 🟢 매수 조건에 맞았던 종목을 '그때 알 수 있던 매출 증가율(전년 대비)'로 나눈 3개월 뒤 성과 (성과는 대상 평균 대비)
                                  국장 RS 80~94 + 실적 성장 (금융업 제외)              미장 RS 90↑ + 실적 성장
                                  관측   대상 평균 대비  3개월 플러스  -20%↓ 급락      관측   대상 평균 대비  3개월 플러스  -20%↓ 급락
   매출 감소                        31       -1.4%         35%         35%            87      +11.0%         63%          6%
   매출 0~15% 증가                 170       +9.5%         56%         18%           252       +1.7%         60%         10%
   매출 15~30% 증가                140      +13.2%         63%         15%           392       +9.6%         62%         12%
   매출 30%↑ 증가                  123      +17.7%         64%         15%           410       +6.4%         48%         19%
   매출 15%↑ 합계                  263      +15.3%         63%         15%           802       +8.0%         55%         16%
   (조건에 맞는 종목 전부           647                     57%                      1148                     57%)
   포트폴리오  조건 전부                      연 +42%  (2024 +25% · 2025 +157% · 2026 -22%)                연 +36%
               매출 감소·영업적자 제외         연 +45%  ← 지금의 🟢 매수                                    연 +33%
                 그 가운데 매출 15%↑ 만        연 +73%  ← '우선' (평균 9종목 · 2024 +75% · 2025 +142% · 2026 -2%)   연 +39%
                 그 가운데 나머지              연 +17%  (평균 12종목 · 2026 -47%)                           연 +12%
 → 국장: 매출이 줄었는데 EPS 만 늘어난 종목은 3개월 뒤 플러스가 35%뿐이었고, 35%가 -20% 넘게 빠졌습니다 → ⏸ 매수 보류.
         매출이 15% 넘게 같이 늘어난 종목은 플러스 비율이 57% → 63%로 높았습니다 → 🟢 가운데 '우선'으로 먼저 보여 줍니다.
 → 미장: 매출 감소 종목이 오히려 좋았고(+11.0%), 매출 15%↑ 의 플러스 비율은 55%로 전체(57%)보다 낮았습니다 → 판단에 쓰지 않고 매출 칸에 표시만 합니다.
 · 금융업(증권·보험·투자지주 — 검증에서는 15종목)은 뺐습니다. '매출'에 평가이익이 섞여 증권사·SK스퀘어 같은 종목이 '매출 +100%↑'로 잡히기 때문입니다.
   금융업을 넣으면 매출 15%↑ 의 플러스 비율이 67%로 더 높게 나오지만(금융업만 28건 중 96%), 2025년 증권주 급등이 섞인 숫자라 쓰지 않았습니다.
 · 영업적자는 국장 11건뿐이라 검증하지 못했습니다. '순이익은 흑자인데 본업은 적자'라는 이유로 넣은 것입니다
   (미장은 영업적자 61건이 +4.2%로 다른 종목과 차이가 없어 넣지 않았습니다).
 · 검증은 직전 회계연도 매출(결산 95일 뒤부터) 기준이고, 프로그램은 더 최신인 최근 분기 매출(전년 같은 분기 대비)을 씁니다. 영업적자도 프로그램은 최근 분기 기준입니다.
 · '나머지'가 낮은 것은 매출 자료가 없던 종목(129건, 대상 평균 대비 -7.4%) 때문입니다. 매출 0~15% 증가 종목만 보면 +9.5%로 나쁘지 않았습니다.
   자료가 없던 이유(Yahoo 재무 공백)를 확인하지 못해 규칙으로는 쓰지 않고, 그런 종목에는 '매출 자료 없음(직접 확인)'이라고만 적습니다.
 · 2년 반 한 구간이고, 조건을 정한 같은 자료로 한 번 더 걸러 본 것이라 실제 효과는 더 작을 수 있습니다. '우선'은 평균 9종목이라 변동도 더 큽니다(최대 낙폭 -53%).
 · 함께 확인했지만 넣지 않은 것 (차이가 없거나 반대였음)
     영업이익률 상승 여부      국장 3개월 뒤: 상승 +11.7% · 하락 +15.9%   /   미장: 상승 +6.7% · 하락 +5.2%
     주식 수 5%↑ 증가 감점     미장: 5~10% 증가 종목이 +14.5%로 가장 좋았음. 10%↑ 는 급락 비율이 19%로 높아 지금처럼 10%부터 보류
     덜 오른 종목 우선         국장: 직전 3개월 +30% 미만만 사면 연 -6%, 많이 오른 종목만 사면 +27%  /  미장: +37% vs +25% (해마다 엇갈림)
     적정가보다 싼 종목 우선   위 [🔴 거품 주의] 표 — 싼 편이 미장은 가장 부진, 국장도 보통·비싼 편보다 낮았음

[꼭 알아야 할 것]
 · 🟢 매수는 '과거에 통했던 조건을 지금 충족한다'는 뜻이지 오른다는 보장이 아닙니다. '우선'도 플러스 비율이 63%였다는 뜻입니다.
 · 승률이 높은 방식이 아닙니다. 조건에 맞는 종목도 3개월 뒤 플러스인 비율은 57%였고, 수익은 소수의 큰 상승에서 나왔습니다.
   3개월 보유 거래에서 상위 10% 를 빼면 평균이 마이너스였습니다(미장 -0.5%, 국장 -3.3%) → 여러 종목(검증에서는 평균 20여 종목)에 나눠 사고, 오르는 종목을 오래 들고 가야 성립합니다.
 · 2026년에는 미장 조건이 +1%로 대상 전체(+9%)보다 못했습니다. 특히 가을에 강했던 종목이 크게 빠졌습니다. 해마다 통하는 방식이 아닙니다.
 · 4년 한 구간이고 미장은 강세장이었습니다. 연 36%·43% 같은 숫자는 기대 수익이 아닙니다.
 · 지금 상장돼 있는 종목만 썼습니다(상장폐지·지수 편출 종목 제외) → 실제보다 좋게 나왔습니다.
 · 국장 실적은 직전 회계연도 기준 2년 반치로만 검증했습니다. 프로그램은 더 최신인 분기 EPS 를 먼저 봅니다(분기 기준은 미장에서만 검증).
 · 낙폭이 큽니다 (미장 -37%, 국장 -48%).
 · 시장 약세 달에 현금으로 있으면 미장은 연 +36% → +27%, 국장(RS 80~94)은 +13% → +3.5%로 낮아졌습니다. 다만 2026년 미장은 +1% → +15%로 나았습니다.
 · 애널리스트 전망치 상향은 과거 자료가 없어 검증하지 못했습니다. 확인 가능한 최근 60일은 오히려 상향 종목이 부진했습니다.
"""


def _m(x):
    return x is None or (isinstance(x, float) and np.isnan(x))


def _f(x):
    try:
        v = float(x)
        return None if np.isnan(v) else v
    except (TypeError, ValueError):
        return None


def _s(x):
    return x if isinstance(x, str) and x else None


def is_us(r) -> bool:
    return r.get("market") == "US"


# ======================================================================
# 1) 조건 판정
# ======================================================================
def rs_zone(r: dict):
    """RS 가 기준 구간인지 → (상태, 설명). 상태: in(충족) · near(조금 부족) · hot(국장 95↑) · out · na"""
    rs = _f(r.get("rs"))
    if rs is None:
        return "na", "RS 없음(가격 자료 부족)"
    if is_us(r):
        if rs >= US_RS_MIN:
            return "in", f"RS {rs:.0f}"
        if rs >= US_RS_MIN - NEAR:
            return "near", f"RS {rs:.0f} (기준 {US_RS_MIN}↑에 조금 부족)"
        return "out", f"RS {rs:.0f} (기준 {US_RS_MIN}↑)"
    if rs >= KR_RS_MAX:
        return "hot", f"RS {rs:.0f} — 국장은 RS {KR_RS_MAX}↑ 최상위가 오히려 부진했음(과열 주의)"
    if rs >= KR_RS_MIN:
        return "in", f"RS {rs:.0f}"
    if rs >= KR_RS_MIN - NEAR:
        return "near", f"RS {rs:.0f} (기준 {KR_RS_MIN}~{KR_RS_MAX - 1}에 조금 부족)"
    return "out", f"RS {rs:.0f} (기준 {KR_RS_MIN}~{KR_RS_MAX - 1})"


def annual_growth(a_eps) -> tuple:
    """연간 EPS(오래된 해 → 최근 해) → (직전 회계연도 증가율 또는 None, 라벨 또는 None)."""
    if a_eps is None:
        return None, None
    v = [x for x in (_f(y) for y in list(a_eps)) if x is not None]
    if len(v) < 2:
        return None, None
    cur, prev = v[-1], v[-2]
    if prev > 0:
        return cur / prev - 1, ("적자전환" if cur <= 0 else None)
    return None, ("흑자전환" if cur > 0 else "적자지속")


def _pct(g):
    return f"{g * 100:+.0f}%"


def growth(r: dict) -> dict:
    """실적 성장 판정. 분기 EPS 전년 동기 대비(+25%↑ 또는 흑자 전환)가 기준이고, 분기 자료가 없으면 직전 회계연도.
    국장은 연간 기준으로 과거 검증했으므로 연간만 충족해도 인정한다 — 단 최근 분기가 감익·적자이면 인정하지 않는다
    (실데이터에서 셀트리온 분기 -76%·연간 +144% 같은 종목이 후보로 올라와, 꺾이는 종목은 '관찰'로 내렸다)."""
    q, qn = _f(r.get("q_growth")), _s(r.get("q_eps_note"))
    a, an = _f(r.get("a_yoy")), _s(r.get("a_yoy_note"))
    q_known, a_known = q is not None or qn is not None, a is not None or an is not None
    q_ok = (q is not None and q >= GROWTH_MIN and qn != "적자전환") or qn == "흑자전환"
    a_ok = (a is not None and a >= GROWTH_MIN and an != "적자전환") or an == "흑자전환"
    q_txt = "-" if not q_known else (qn if q is None else _pct(q) + (f"({qn})" if qn else ""))
    a_txt = "-" if not a_known else (an if a is None else _pct(a) + (f"({an})" if an else ""))
    derived = q_known and _s(r.get("q_eps_src")) == EPS_DERIVED       # Yahoo 에 EPS 항목이 없어 순이익 ÷ 주식 수로 계산한 값
    if derived:
        q_txt += " ·계산"
    q_drop = bool((q is not None and q < 0) or qn in ("적자전환", "적자지속"))     # 최근 분기가 감익·적자
    mixed = False
    if is_us(r):
        ok = q_ok if q_known else (a_ok if a_known else None)
        basis = "분기" if q_known else ("연간" if a_known else "")
    else:
        ok = (q_ok or a_ok) if (q_known or a_known) else None
        basis = "분기·연간" if (q_ok and a_ok) else "분기" if q_ok else "연간" if a_ok else ""
        if ok and not q_ok and q_drop:                 # 직전 연도는 성장했지만 최근 분기는 꺾임 → 후보가 아니라 관찰
            ok, mixed = False, True
    if ok is None:
        txt = "실적 자료 없음"
    elif ok:
        txt = f"실적 성장({basis} 기준) — 분기 EPS {q_txt} · 직전 연도 {a_txt}"
    elif mixed:
        txt = f"직전 연도는 성장({a_txt})했지만 최근 분기 EPS {q_txt} — 실적이 꺾이는 중일 수 있음"
    else:
        txt = f"실적 성장 미충족 — 분기 EPS {q_txt} · 직전 연도 {a_txt} (기준 +{GROWTH_MIN:.0%}↑·흑자 전환)"
    if derived and ok is not None:
        txt += " (분기 EPS = 순이익 ÷ 주식 수로 계산 — Yahoo 에 EPS 항목 없음)"
    short = f"분기 EPS {q_txt}" if q_known else (f"직전 연도 EPS {a_txt} (분기 자료 없음)" if a_known else "실적 자료 없음")
    return {"g_ok": ok, "g_txt": txt, "g_basis": basis, "q_ok": bool(q_ok), "a_ok": bool(a_ok), "q_txt": q_txt, "a_txt": a_txt,
            "q_drop": q_drop, "g_mixed": mixed, "g_short": short, "eps_derived": bool(derived)}


def stock_block(r: dict) -> str:
    """위험 점검의 매수 보류 사유 중 종목 자체의 것 (시장 국면은 뺀다 — 검증에서 시장 약세 때 쉬면 수익이 낮아졌다)."""
    v = r.get("risk_block")
    if not isinstance(v, str) or not v:
        return ""
    return "; ".join(p for p in v.split("; ") if not p.startswith("시장 "))


HOLD_CATS = (                      # 매수 보류 사유 → 추적 탭에서 묶어 보는 이름 (앞에서부터 맞는 것)
    (lambda b: b.startswith("실적 발표"), "실적 발표 임박"),
    (lambda b: "희석" in b or "유상증자" in b, "희석(증자·주식 수)"),
    (lambda b: "영업현금흐름" in b, "영업현금흐름 적자"),
    (lambda b: b.startswith("거래대금 부족"), "거래대금 부족"),
    (lambda b: b.startswith("거품 주의"), "거품 주의(국장)"),
    (lambda b: b.startswith("매출 감소"), "매출 감소(국장)"),
    (lambda b: b.startswith("영업적자"), "영업적자(국장)"),
    (lambda b: b.startswith("내년 이익 감소 전망"), "내년 이익 감소 전망"),
)
CAUTION_MAX = 3


def hold_cats(hold: list[str]) -> list[str]:
    out = []
    for b in hold:
        out.append(next((name for test, name in HOLD_CATS if test(b)), "기타"))
    return list(dict.fromkeys(out))


def cautions(r: dict) -> list[str]:
    """🟢 매수 옆에 함께 적는 '확인할 것' — 위험 점검의 주의(△) 가운데 주식 수가 늘 수 있는 사유와, 점검하지 못한 항목.
    판단은 바꾸지 않는다: 국장은 CB·BW·주식 수 증가가 이후 수익에 미친 영향을 검증하지 못했고(공시 이력 없음),
    미장은 주식 수 +5~10% 종목이 오히려 좋았다. 추적 탭이 이 표시가 붙은 종목을 따로 묶어 기록한다."""
    out = []
    w = r.get("risk_warn")
    for part in (w.split("; ") if isinstance(w, str) and w else []):
        if "잠재 희석" in part:                                   # 전환사채·신주인수권부사채 발행 결정(날짜) — 잠재 희석
            out.append(part.split(" — ")[0])
        elif part.startswith("주식 수 "):                         # 주식 수 +7%(1년) …
            out.append(part.split(" — ")[0])
    if _f(r.get("fy1_eps")) is None and _f(r.get("fy2_eps")) is None:
        out.append("애널리스트 전망 없음(이익 정점·적정가 점검 못 함)")
    return out[:CAUTION_MAX]


def _rev_pct(g: float, edge: bool = True) -> str:
    """매출 증가율 표시. 우선 기준(+15%) 바로 아래 값(14.96% 등)이 반올림돼 '+15%'로 보이지 않게, 그때만 소수 한 자리로 내려 적는다."""
    if edge and g < REV_PRIO <= round(g, 2):
        return f"{int(g * 1000) / 10:+.1f}%"
    return _pct(g)


def revenue(r: dict) -> dict:
    """매출 증가율(최근 분기 전년 동기 대비, 없으면 직전 회계연도)과 최근 분기 영업손익.
    국장만 판단에 쓴다 — 매출 감소·영업적자는 매수 보류, 매출 +15%↑ 는 🟢 안에서 '우선'. 미장은 표시만 (검증에서 타율이 오르지 않았다).
    금융업은 '매출'(영업수익)에 평가이익이 섞여 어느 쪽에도 쓰지 않는다."""
    q, a = _f(r.get("rk_rev_yoy")), _f(r.get("rk_rev_a_yoy"))
    g, basis = (q, "분기") if q is not None else ((a, "직전 연도") if a is not None else (None, ""))
    op = _f(r.get("rk_op_q"))
    skip = r.get("sector") in REV_SKIP_SECTORS
    use = not is_us(r) and not skip
    hold = []
    if use and g is not None and g < 0:
        hold.append(f"매출 감소({basis} {_pct(g)}) — 매출 없이 늘어난 이익은 오래가지 못한 경우가 많았음")
    if use and op is not None and op < 0:
        hold.append("영업적자(최근 분기) — 본업은 적자인데 순이익만 흑자")
    txt = "-" if g is None else (_rev_pct(g, use) + ("" if basis == "분기" else " (직전 연도)")
                                 + (" · 금융업(기준 제외)" if skip and not is_us(r) else ""))   # 미장은 기준이 없으니 표시만
    return {"rev_g": g, "rev_basis": basis, "rev_txt": txt, "rev_hold": hold, "rev_use": use,
            "op_loss_q": bool(op is not None and op < 0),
            "rev_prio": bool(use and g is not None and g >= REV_PRIO)}


def tier_label(r) -> str:
    """화면에 보이는 판단 이름 — 🟢 매수 가운데 '우선'(국장 매출 +15%↑)은 따로 적는다."""
    t = r.get("tier")
    return (t + PRIO_MARK) if t == CORE and r.get("prio") is True else t


def est_text(r: dict) -> str:
    a, b = _f(r.get("fy1_rev30")), _f(r.get("fy2_rev30"))
    if a is None and b is None:
        return "-"
    t = f"올해 {'-' if a is None else f'{a * 100:+.1f}%'} · 내년 {'-' if b is None else f'{b * 100:+.1f}%'}"
    if a is not None and b is not None:
        if a <= EST_DOWN and b <= EST_DOWN:
            return "▼ 하향 중 (" + t + ")"
        if a > 0 and b > 0:
            return "▲ 상향 (" + t + ")"
    return t


def fy2_change(r: dict):
    """내년 EPS 전망이 올해 전망보다 얼마나 높은가(낮으면 음수). 올해가 흑자 전망일 때만."""
    e1, e2 = _f(r.get("fy1_eps")), _f(r.get("fy2_eps"))
    if e1 is None or e2 is None or e1 <= 0:
        return None
    return e2 / e1 - 1


def fy2_thin(r: dict) -> str:
    """내년 전망을 올해 전망과 견주기 어려운 이유(없으면 빈 문자열) — 애널리스트 수가 너무 적거나 크게 다를 때.
    (예: 올해 54명 · 내년 20명이면 조정 EPS 와 회계 기준 EPS 가 섞여 내년이 반 토막으로 보이기도 한다.)"""
    n1, n2 = _f(r.get("fy1_analysts")), _f(r.get("fy2_analysts"))
    if n2 is not None and n2 < PEAK_MIN_ANALYSTS:
        return f"내년 전망 애널리스트 {n2:.0f}명"
    if n1 and n2 is not None and n2 < n1 * PEAK_COVER:
        return f"애널리스트 올해 {n1:.0f}명 · 내년 {n2:.0f}명"
    return ""


def _eps_years(r: dict) -> list[float]:
    v = r.get("eps_years")
    if not isinstance(v, (list, tuple)):
        h = r.get("eps_hist")
        v = [x[1] for x in h] if isinstance(h, (list, tuple)) else []
    return [x for x in (_f(y) for y in v) if x is not None]


def normal_eps(r: dict):
    """평년 이익 — 최근 실제 연간 EPS(최대 4년)와 올해·내년 전망의 중앙값. 내년 전망보다 높게는 잡지 않는다.
    실제 EPS 와 전망치의 기준(통화 등)이 달라 보이면(직전 연도 값이 2배 넘게 차이) 계산하지 않는다."""
    e1, e2 = _f(r.get("fy1_eps")), _f(r.get("fy2_eps"))
    hist = _eps_years(r)[-4:]
    if len(hist) < NORM_MIN_YEARS or e2 is None or e2 <= 0:
        return None
    ya = _f(r.get("fy1_year_ago"))
    if ya is not None and ya > 0 and hist[-1] > 0 and not 0.5 <= hist[-1] / ya <= 2.0:
        return None
    n = min(float(np.median(hist + [x for x in (e1, e2) if x is not None])), e2)
    return n if n > 0 else None


def _level(ratio: float) -> str:
    """현재가 ÷ 적정가 → 짧은 말."""
    if ratio >= VAL_RICH:
        return f"{'많이 ' if ratio >= VAL_VERY else ''}비쌈(적정가의 {ratio:.1f}배)"
    if ratio <= VAL_CHEAP:
        return f"쌈({1 - ratio:.0%} 낮음)"
    return "적정가 근처"


def _eps_txt(v: float) -> str:
    return f"{v:,.0f}" if abs(v) >= 1000 else f"{v:,.2f}"


def _val_fields(r: dict, med) -> dict:
    """한 종목의 적정가 대비 수준과 거품 판단 (apply_valuation 이 붙인 값 + 같은 시장 PER 중앙값 med).
    이익 정점이 의심되면 '쌈'이라고 하지 않는다:
      내년 EPS 전망이 올해보다 PEAK_DROP 넘게 낮음 → 적정가를 평년 이익 기준으로 다시 계산 (매수 보류 사유)
      자기 PER 이 업종의 40% 미만 · 경기순환 업종의 이익률이 최고인데 싸 보임 → 적정가 판단 보류 (표시만)"""
    price, fair = _f(r.get("price")), _f(r.get("fair_value"))
    own, fpe, pe_t = _f(r.get("pe_fy2")), _f(r.get("fair_pe")), _f(r.get("pe_trailing"))
    e1, e2 = _f(r.get("fy1_eps")), _f(r.get("fy2_eps"))
    mk = "미장" if is_us(r) else "국장"
    rel = pe_t / med if pe_t is not None and pe_t > 0 and med else None
    hot = rel is not None and rel >= PE_HOT
    ratio0 = price / fair if price and fair and fair > 0 else None       # 내년 전망 기준
    chg = fy2_change(r)
    thin = fy2_thin(r) if chg is not None and chg <= -PEAK_DROP else ""  # 줄어든 것처럼 보이지만 두 전망의 기준이 다를 수 있음
    drop = chg is not None and chg <= -PEAK_DROP and not thin
    low = fair is not None and bool(r.get("pe_anomaly"))                 # 자기 PER 이 업종의 40% 미만
    cyc = "cyclical_peak" in (_s(r.get("risk_keys")) or "").split(",") and ratio0 is not None and ratio0 <= VAL_CHEAP
    norm = normal_eps(r) if drop and fpe and not r.get("fx_mismatch") else None
    fair_n = norm * fpe if norm else None
    if drop:
        ratio, shown, basis = (price / fair_n if price and fair_n else None), fair_n, "평년 이익"
        why = "내년 적자 전망" if e2 <= 0 else f"내년 EPS {chg:+.0%} 전망"
    elif thin or low or cyc:
        ratio, shown, basis, why = None, None, "", ""
    else:
        ratio, shown, basis, why = ratio0, fair, "내년 전망", ""
    if ratio is None:
        shown, basis = None, ""
    out = {"pe_rel": rel, "val_hot": bool(hot), "fair_show": shown, "fv_gap": None if ratio is None else ratio - 1,
           "val_block": "", "fy2_chg": chg, "peak_drop": bool(drop), "peak_block": "", "eps_norm": norm, "fair_basis": basis}
    if drop:
        out["peak_block"] = ("내년 이익 감소 전망 — " + ("적자 전환 전망 " if e2 <= 0 else "")
                             + f"EPS {_eps_txt(e1)} → {_eps_txt(e2)}" + ("" if e2 <= 0 else f" ({chg:+.0%})"))
    if hot:                                                      # 이미 번 이익 기준 (적정가는 내년 전망 기준이라 서로 다를 수 있다)
        out["val_state"] = "bubble"
        out["val_txt"] = (f"🔴 거품 주의 · PER {pe_t:.0f}배 ({mk} 중앙값의 {rel:.1f}배)"
                          + (f" · {why}" if drop else " · 내년 전망대로면 비싸지 않음" if ratio is not None and ratio < VAL_RICH else ""))
        out["val_block"] = f"거품 주의 — 최근 연도 이익 기준 PER {pe_t:.0f}배({mk} 중앙값의 {rel:.1f}배)"
    elif drop:
        out["val_state"] = "peak"
        out["val_txt"] = f"❔ 이익 정점 의심 · {why} · " + ("적정가 판단 보류" if ratio is None else f"평년 이익 기준 {_level(ratio)}")
    elif thin:
        out["val_state"] = "peak"
        out["val_txt"] = f"❔ 판단 보류 · 내년 EPS {chg:+.0%} 전망이나 근거 약함({thin})"
    elif low:
        out["val_state"] = "peak"
        out["val_txt"] = (f"❔ 적정가 보류 · 자기 PER {own:.1f}배가 업종 {fpe:.1f}배보다 크게 낮아 업종 PER 을 그대로 곱하기 어려움 "
                          "(지주사·일회성 이익·이익 정점이면 이렇게 나옴 — 위험 신호는 아님)")
    elif cyc:
        out["val_state"] = "peak"
        out["val_txt"] = "❔ 판단 보류 · 싸 보이지만 경기순환 업종 이익률이 최고 — 이익 정점 가능"
    elif ratio is None:
        why = ("주가·전망치 통화 다름" if r.get("fx_mismatch") else "내년 EPS 전망 없음" if e2 is None
               else "내년 적자 전망" if e2 <= 0 else "비교할 종목 부족")
        out["val_state"], out["val_txt"] = "na", f"계산 불가 · {why}"
    elif ratio >= VAL_RICH:
        out["val_state"], out["val_txt"] = "rich", f"🟠 {'많이 ' if ratio >= VAL_VERY else ''}비쌈 · 적정가의 {ratio:.1f}배"
    elif ratio <= VAL_CHEAP:
        out["val_state"], out["val_txt"] = "cheap", f"🟢 쌈 · 적정가보다 {1 - ratio:.0%} 낮음"
    else:
        out["val_state"], out["val_txt"] = "fair", "⚪ 적정가 근처"
    return out


def valuation(rows: list[dict], ctx: list[dict] | None = None):
    """적정가와 거품 판단을 rows 에 붙인다. ctx = 비교 대상으로만 쓰는 종목(한 종목만 조회할 때의 기존 스캔 결과).
      적정가   = 내년 EPS 전망 × 같은 업종(없으면 섹터·시장) '다른' 종목들의 내년 EPS 기준 PER 중앙값   — 표시만
                 (내년 이익이 줄 것으로 전망되면 내년 EPS 대신 평년 이익 — normal_eps — 을 쓴다. quality.assess 뒤에 부를 것)
      거품 주의 = 최근 회계연도 이익 기준 PER 이 같은 시장 중앙값의 PE_HOT 배 이상                         — 검증한 기준"""
    own = {r.get("ticker") for r in rows}
    allr = rows + [c for c in (ctx or []) if c.get("ticker") not in own]
    for r in allr:
        r["fx_mismatch"] = em._ccy_mismatch(r)
    ei.apply_valuation(allr, exclude_self=True)
    med = {}
    for us in (False, True):
        v = [x for x in (_f(r.get("pe_trailing")) for r in allr if is_us(r) == us) if x is not None and x > 0]
        med[us] = float(np.median(v)) if len(v) >= PE_PEERS_MIN else None
    for r in rows:
        r.update(_val_fields(r, med[is_us(r)]))
    return rows


def todo(r: dict, tier: str, z: str, g: dict, hold: list[str], rv: dict | None = None) -> str:
    """판단 옆에 적는 '할 일' 한 줄. (파는 기준 — RS 70 미만 — 은 보유 종목 탭이 알려 준다.)"""
    if tier == CORE:
        c = cautions(r)
        tail = f" · ⚠ 사기 전 확인: {', '.join(c)}" if c else ""   # 판단은 그대로 — 무엇을 확인할지만 같이 적는다
        if r.get("val_hot"):                                     # 미장만 여기로 온다 (국장은 매수 보류)
            return "매수 대상 · 🔴 거품 주의 → 비중 작게" + tail
        rv = rv or {}
        if rv.get("rev_prio"):
            return f"우선 매수 대상 — 매출 {_pct(rv['rev_g'])} 동반 · 여러 종목에 나눠서" + tail
        if rv.get("rev_use"):                                    # 국장(금융업 제외)인데 우선이 아닌 이유를 적는다
            g_ = rv.get("rev_g")
            return ("매수 대상 — 매출 자료 없음(직접 확인) · 여러 종목에 나눠서" if g_ is None
                    else f"매수 대상 — 매출 {_rev_pct(g_)}(우선 기준 +{REV_PRIO:.0%} 미만) · 여러 종목에 나눠서") + tail
        return "매수 대상 — 여러 종목에 나눠서" + tail
    if tier == RISK:
        act = []
        for b in hold:
            if b.startswith("실적 발표"):
                n = _f(r.get("days_to_earn"))
                act.append(f"실적 발표({'곧' if n is None else f'D-{n:.0f}'}) 뒤 조건 유지되면 매수")
            elif "희석" in b or "유상증자" in b:
                act.append("증자·주식 수 증가 내용 확인 뒤 판단")
            elif "영업현금흐름" in b:
                act.append("영업현금흐름 적자 원인 확인 뒤 판단")
            elif b.startswith("거래대금 부족"):
                act.append("거래대금 적음 — 사더라도 소액만")
            elif b.startswith("거품 주의"):
                act.append("거품 주의 (다음 실적에서 이익이 따라오는지 확인)")
            elif b.startswith("매출 감소"):
                act.append("매출이 줄었는데 이익만 증가 — 다음 분기 매출이 다시 늘면 매수 대상")
            elif b.startswith("영업적자"):
                act.append("본업(영업)은 적자 — 영업이익이 흑자로 돌아서면 매수 대상")
            elif b.startswith("내년 이익 감소 전망"):
                c = _f(r.get("fy2_chg"))
                act.append("이익 정점 가능 — 내년 " + ("적자 전망" if c is None or c <= -1 else f"EPS {c:+.0%} 전망") + " (다음 실적·전망 확인)")
            else:
                act.append(b)
        return "보류 — " + " · ".join(dict.fromkeys(act))
    if tier == WATCH:
        if z == "near":
            return f"아직 아님 — RS {US_RS_MIN if is_us(r) else KR_RS_MIN} 이상 되면 매수 대상"
        if z == "hot":
            return f"아직 아님 — 과열(RS {KR_RS_MAX}↑), RS {KR_RS_MIN}~{KR_RS_MAX - 1} 로 내려오면 매수 대상"
        if g["g_mixed"]:
            return "아직 아님 — 다음 분기 실적이 다시 늘면 매수 대상"
        return "실적 자료 없음 — 직접 확인 (성장이 맞으면 매수 대상)"
    if r.get("fetch_failed") is True:
        return "판정 불가 — 잠시 뒤 다시 스캔"
    if z == "in":
        return "매수 아님 — 주가는 강하지만 실적 성장 없음"
    return "매수 아님 — 주가 강도(RS) 부족" + (" · 실적 성장도 없음" if g["g_ok"] is False else "")


def judge(r: dict) -> dict:
    """한 종목의 판단. 반환 dict 를 행에 update 한다. (valuation 을 먼저 돌려 두면 국장 '거품 주의'가 매수 보류에 들어간다.)"""
    z, ztxt = rs_zone(r)
    g = growth(r)
    blk = stock_block(r)
    hold = [x for x in blk.split("; ") if x]
    if r.get("val_hot") and not is_us(r) and _s(r.get("val_block")):   # 검증: 국장은 뚜렷이 부진, 미장은 뚜렷한 차이 없음
        hold.append(r["val_block"])
    if r.get("peak_drop") is True and _s(r.get("peak_block")):         # 애널리스트가 내년 이익 감소를 전망 → 이익 정점 의심
        hold.append(r["peak_block"])
    rv = revenue(r)
    hold += rv["rev_hold"]                                             # 국장: 매출 감소·영업적자 (금융업 제외)
    out = {**g, "rs_state": z, "est_txt": est_text(r), "lk_block": "; ".join(hold),
           "rev_g": rv["rev_g"], "rev_txt": rv["rev_txt"], "op_loss_q": rv["op_loss_q"]}
    notes = []
    r10 = _f(r.get("ret_10d"))
    if r10 is not None and r10 >= HOT_10D:
        notes.append(f"최근 10거래일 {r10:+.0%} 급등")
    if out["est_txt"].startswith("▼"):
        notes.append("애널리스트 전망치 하향 중")
    if r.get("fetch_failed") is True:
        tier, why = NONE, "실적·전망치를 받지 못함 — 잠시 뒤 다시 스캔"
    elif z == "in" and g["g_ok"]:
        tier = RISK if hold else CORE
        why = f"{ztxt} + {g['g_txt']}" + (f" / ⏸ {'; '.join(hold)}" if hold else "")
    elif z == "in" and g["g_ok"] is None:
        tier, why = WATCH, f"{ztxt} · 실적 자료 없음 — 직접 확인"
    elif z in ("near", "hot") and g["g_ok"]:
        tier, why = WATCH, f"{ztxt} · {g['g_txt']}"
    elif z == "in" and g["g_mixed"]:
        tier, why = WATCH, f"{ztxt} · {g['g_txt']}"
    elif z == "in":
        tier, why = NONE, f"{ztxt} 이지만 {g['g_txt']}"
    else:
        tier, why = NONE, ztxt + ("" if g["g_ok"] is None else " · " + ("실적 성장 충족" if g["g_ok"] else "실적 성장 미충족"))
    if r.get("val_hot") and is_us(r) and tier in (CORE, RISK):
        notes.append("거품 주의(미장은 표시만 — 검증에서 뚜렷한 차이가 없었음)")
    prio = bool(tier == CORE and rv["rev_prio"])
    if prio:
        why += f" / ★ 우선: 매출 {_pct(rv['rev_g'])}({rv['rev_basis']}) 동반"
    c = cautions(r) if tier in (CORE, RISK) else []
    out.update(tier=tier, tier_ord=ORDER[tier], why=why, notes=" · ".join(notes), todo=todo(r, tier, z, g, hold, rv),
               prio=prio, pick_list=PRIO_LIST if prio else tier,
               hold_cats="|".join(hold_cats(hold)) if tier == RISK else "", caution="; ".join(c))
    return out


# ======================================================================
# 2) 스캔
# ======================================================================
def _annual_eps(ticker: str):
    """직전 두 회계연도 EPS (Yahoo 연간 재무 — 실적 모멘텀 엔진이 받아 둔 것을 재사용)."""
    import ydata
    try:
        a = ydata.statements(ticker)["a"]
    except Exception:  # noqa: BLE001
        return None
    if a is None or getattr(a, "empty", True):
        return None
    for s in (ydata.eps_series(a)[0], ydata.stmt_row(a, ydata.NI_ROWS)):     # EPS(보고 → 순이익÷주식 수) → 순이익
        if s is not None and len(s) >= 2:
            return list(s.values)
    return None


def _ret10(df):
    if df is None or len(df) < 12:
        return None
    c = df["Close"].astype(float)
    return float(c.iloc[-1] / c.iloc[-11] - 1)


def sort_result(df: pd.DataFrame) -> pd.DataFrame:
    if df is None or df.empty:
        return df
    if "rs" not in df:                                   # 가격을 못 받은 종목만 있을 때
        df = df.assign(rs=np.nan)
    pr = df["prio"].eq(True) if "prio" in df else pd.Series(False, index=df.index)     # 🟢 안에서는 '우선'(국장 매출 +15%↑) 먼저
    df = df.assign(_us=df["market"] == "US", _np=~pr)
    return (df.sort_values(["tier_ord", "_us", "_np", "rs"], ascending=[True, True, True, False], na_position="last")
              .drop(columns=["_us", "_np"]).reset_index(drop=True))


def run(universe: list[dict], *, bench: dict | None = None, log=print, progress=None, prices=None, fetch_fn=None,
        stage2_fn=None, annual_fn=None, today=None, peers: pd.DataFrame | None = None):
    """반환 (결과 DataFrame, prices). peers = 이미 스캔한 결과(한 종목만 더 조회할 때 RS 를 그 종목들과 견주어 매긴다)."""
    from concurrent.futures import ThreadPoolExecutor, as_completed
    afn = annual_fn or _annual_eps
    with datacache.session():
        # 조회·RS·위험 점검용 값은 실적 모멘텀 엔진을 그대로 쓴다. 국장 후보 2단계는 여기서 따로(대상이 다르므로) 한다.
        base, prices = em.run_scan(universe, log=log, progress=progress, prices=prices, fetch_fn=fetch_fn, bench=bench,
                                   stage2_fn=lambda r, today=None: {}, today=today, peers=peers)
        rows = base.to_dict("records") if not base.empty else []
        for r in rows:
            g, note = annual_growth(afn(r["ticker"]))
            r["a_yoy"], r["a_yoy_note"] = g, note
            r["ret_10d"] = _ret10(prices.get(r["ticker"]))
        # 국장 후보(RS 구간 + 실적 성장)만 희석 공시·수급을 더 받는다
        kr_cand = [r for r in rows if not is_us(r) and rs_zone(r)[0] in ("in", "near", "hot") and growth(r)["g_ok"]]
        if kr_cand:
            fn = stage2_fn or quality.stage2_kr
            log(f"위험 점검: 국장 매수 대상 {len(kr_cand)}종목의 희석 공시·수급 조회 중...")
            with ThreadPoolExecutor(max_workers=4) as ex:
                futs = {ex.submit(fn, r, today): r for r in kr_cand}
                for i, f in enumerate(as_completed(futs), 1):
                    try:
                        futs[f].update(f.result() or {})
                    except Exception:  # noqa: BLE001
                        pass
                    if progress:
                        progress("공시·수급", i, len(futs))
    for r in rows:
        r.update(quality.assess(r, price_df=prices.get(r["ticker"]), market=None, today=today))   # 시장 국면은 판정에 안 쓴다
    valuation(rows, None if peers is None or peers.empty else peers.to_dict("records"))
    for r in rows:
        r.update(judge(r))
    df = sort_result(pd.DataFrame(rows))
    if not df.empty:
        c = df["tier"].value_counts()
        log(f"매수 판단: {CORE} {int(c.get(CORE, 0))} · {RISK} {int(c.get(RISK, 0))} · {WATCH} {int(c.get(WATCH, 0))} (전체 {len(df)}종목)")
    return df, prices


def market_states(bench: dict | None) -> dict:
    import screener
    out = {}
    for mk in ("KOSPI", "KOSDAQ", "US"):
        b = (bench or {}).get(mk)
        if b is not None:
            try:
                out[mk] = screener.market_direction(b, region=screener.region_of_index(mk))["state"]
            except Exception:  # noqa: BLE001
                pass
    return out


def market_line(states: dict) -> str:
    return " · ".join(f"{'미장' if k == 'US' else k} {v}" for k, v in (states or {}).items())


# ======================================================================
# 3) 설정·기록
# ======================================================================
def data_dir():
    base = os.environ.get("APPDATA") or os.path.join(os.path.expanduser("~"), ".config")
    d = os.path.join(base, "LeaderScreener")
    os.makedirs(d, exist_ok=True)
    return d


def load_settings():
    d = dict(SETTINGS)
    try:
        with open(os.path.join(data_dir(), "settings.json"), encoding="utf-8") as f:
            d.update(json.load(f))
    except (OSError, ValueError):
        pass
    return d


def save_settings(d):
    try:
        with open(os.path.join(data_dir(), "settings.json"), "w", encoding="utf-8") as f:
            json.dump(d, f, ensure_ascii=False, indent=1)
    except OSError:
        pass


def holdings_path():
    return os.path.join(data_dir(), "holdings.json")


SNAP_COLS = ["ticker", "name", "market", "price", "rs", "rs_raw", "tier", "why", "g_ok", "g_basis", "q_growth", "q_eps_note",
             "a_yoy", "a_yoy_note", "fy1_eps", "fy2_eps", "fy1_eps_30d", "fy2_eps_30d", "fy1_rev30", "fy2_rev30",
             "fy1_up30", "fy1_down30", "analysts", "risk_keys", "lk_block", "rk_earn_date", "rk_shares_yoy", "rk_ocf", "rk_ni",
             "avg_value", "ret_10d", "from_high", "above_50", "above_200", "sector", "industry", "est_src",
             "fair_value", "fair_pe", "fair_pe_basis", "pe_fy2", "fv_gap", "pe_trailing", "pe_rel", "val_hot", "val_state",
             "fair_show", "fair_basis", "eps_norm", "fy2_chg", "peak_drop",
             "prio", "rev_g", "rk_rev_yoy", "rk_rev_a_yoy", "rk_op_q", "rk_opm_ttm",
             "q_eps_src", "q_eps_end", "pick_list", "hold_cats", "caution"]


def save_snapshot(res: pd.DataFrame, when: dt.datetime | None = None):
    """스캔 결과를 날짜별로 저장 — 나중에 '그때의 판정'이 실제로 맞았는지 확인하는 자료."""
    when = when or dt.datetime.now()
    d = os.path.join(data_dir(), "snapshots")
    os.makedirs(d, exist_ok=True)
    path = os.path.join(d, f"{when:%Y%m%d_%H%M}.csv")
    res[[c for c in SNAP_COLS if c in res.columns]].assign(scan_time=when.isoformat(timespec="minutes")).to_csv(
        path, index=False, encoding="utf-8-sig")
    return path


def record_picks(res: pd.DataFrame, when: dt.datetime | None = None):
    """🟢 매수·⏸ 매수 보류 종목을 추적 목록에 추가 (선정일 가격 기준). 같은 날 다시 스캔하면 덮어쓴다."""
    when = when or dt.datetime.now()
    if res is None or res.empty:
        return 0
    sub = res[res["tier"].isin([CORE, RISK])]
    if sub.empty:
        return 0
    def col(name):
        return sub[name] if name in sub else ""
    rec = pd.DataFrame({"ticker": sub["ticker"], "name": sub["name"], "market": sub["market"], "price": sub["price"],
                        "score": sub["rs"], "list": sub["pick_list"] if "pick_list" in sub else sub["tier"],
                        "date": when.strftime("%Y-%m-%d"),
                        # 나중에 '어떤 보류 사유·경고가 실제로 손실을 막았나'를 가르기 위한 기록
                        "reason": col("hold_cats"), "val": col("val_state"), "caution": col("caution"),
                        "ver": PICKS_VER})          # 빈 칸('주의 없음')은 CSV 에서 '기록 없음'과 구별되지 않으므로 기록 판을 같이 남긴다
    path = os.path.join(data_dir(), "picks.csv")
    old = pd.read_csv(path) if os.path.exists(path) else pd.DataFrame()
    allp = pd.concat([old, rec], ignore_index=True).drop_duplicates(["date", "ticker"], keep="last")
    allp.to_csv(path, index=False, encoding="utf-8-sig")
    return len(rec)


PICKS_VER = 2                       # 2 = 보류 사유·거품 판단·사기 전 확인을 같이 기록하는 판
TRACK_HORIZONS = (5, 20, 60)        # 거래일
TRACK_SPLIT_BAND = (0.7, 1.4)       # 기록한 선정가와 그날 종가가 이만큼 넘게 다르면(분할 등) 종가를 기준으로 쓴다
BUY_LISTS = (PRIO_LIST, CORE)


def _entries(picks: pd.DataFrame) -> pd.DataFrame:
    """매일 쌓인 기록 → '진입' 목록. 같은 종목이 같은 목록으로 이어지는 동안은 처음 뽑힌 날 한 번만 센다.
    스캔한 날 기준으로 이어짐을 본다: 어느 스캔에서 빠졌다가 다시 들어오거나 목록이 바뀌면(매수 ↔ 보류, 우선 ↔ 우선 아님) 새 진입.
    first = 매수(또는 보류)가 이어지는 구간의 첫 진입 — 우선 ↔ 우선 아님만 바뀐 진입은 False (묶음 전체를 셀 때 두 번 세지 않게).
    보류 사유·거품 판단·주의는 처음 뽑힌 날 값이고, 그날 기록이 없으면(예전 버전의 기록) 이어진 날 가운데 처음 있는 값.
    '우선' 표시가 생기기 전의 기록은 우선인지 알 수 없다: 그 뒤로 이어지면 처음 알게 된 값으로 채우고(새 진입으로 쪼개지 않음),
    이어지지 않으면 prio_known=False 로 남겨 우선 여부 비교에서 뺀다."""
    if picks is None or picks.empty:
        return pd.DataFrame()
    p = picks.copy()
    p["date"] = p["date"].astype(str)
    p["kind"] = np.where(p["list"].isin(BUY_LISTS), "buy", "hold")
    dates = sorted(p["date"].unique())
    pos = {d: i for i, d in enumerate(dates)}
    extra = ("reason", "val", "caution")

    def has(row, k):                # 그날 이 칸을 기록했나 — '주의 없음'은 빈 칸으로 저장되므로 기록 판으로 가린다
        if k in row and not pd.isna(row[k]):
            return True
        return k == "caution" and not pd.isna(row.get("ver", np.nan))
    prio_dates = p.loc[p["list"] == PRIO_LIST, "date"]
    prio_start = prio_dates.min() if len(prio_dates) else None         # '우선' 표시를 기록하기 시작한 날
    out = []
    for _, g in p.sort_values("date").groupby("ticker", sort=False):
        prev_i, prev, cur = None, None, None
        for row in g.to_dict("records"):
            i = pos[row["date"]]
            cont = cur is not None and i == prev_i + 1 and row["kind"] == prev["kind"]
            if cont and row["list"] != prev["list"] and prio_start is not None and prev["date"] < prio_start <= row["date"]:
                cur["list"] = row["list"]                         # 표시가 없던 날 → 생긴 날: 같은 진입, 우선 여부만 채운다
                prev = {**prev, "list": row["list"]}
            if not cont or row["list"] != prev["list"]:
                cur = {**row, "last": row["date"], "first": not cont, "seen": {k for k in extra if has(row, k)}}
                out.append(cur)
            else:
                cur["last"] = row["date"]
                for k in extra:                                   # 그날 기록이 없던 칸만 채운다 (빈 문자열도 '기록 있음')
                    if k not in cur["seen"] and has(row, k):
                        cur[k] = row.get(k)
                        cur["seen"].add(k)
            prev_i, prev = i, row
    e = pd.DataFrame(out)
    e["caution_known"] = e.pop("seen").map(lambda v: "caution" in v)      # '사기 전 확인'을 기록하기 전의 진입인지 가르는 용도
    e["on"] = e["last"] == dates[-1]                    # 마지막 스캔에서도 같은 목록이었나
    e["prio_known"] = False if prio_start is None else e["last"] >= prio_start
    return e


def _path_after(c: pd.Series, date, base: float):
    """선정일 뒤의 종가 ÷ 기준가 − 1 (거래일 순서). 기준가 = 기록한 선정가 (분할 등으로 어긋나면 그날 종가)."""
    p0 = c.asof(pd.Timestamp(date))
    if base is None or pd.isna(base) or base <= 0 or (not pd.isna(p0) and p0 > 0 and not
                                                      TRACK_SPLIT_BAND[0] <= p0 / base <= TRACK_SPLIT_BAND[1]):
        base = p0
    if base is None or pd.isna(base) or base <= 0:
        return None
    return c[c.index > pd.Timestamp(date)] / base - 1


def track(picks: pd.DataFrame, prices: dict, bench: dict | None, horizons=TRACK_HORIZONS):
    """추적 탭: 진입(첫 선정) 뒤 5·20·60거래일 수익률, 지수 대비, 선정 뒤 최대 낙폭 — 목록별·보류 사유별·경고별.
    반환 (요약, 진입별 상세). 매도 규칙은 반영하지 않은 단순 보유 기준이고, 기간이 아직 안 지난 진입은 그 칸을 비운다."""
    ent = _entries(picks)
    if ent.empty:
        return pd.DataFrame(), pd.DataFrame()
    rows = []
    for r in ent.to_dict("records"):
        df = prices.get(r["ticker"])
        if df is None or len(df) == 0:
            continue
        path = _path_after(df["Close"].astype(float), r["date"], _f(r.get("price")))
        if path is None:
            continue
        b = (bench or {}).get("US" if r["market"] == "US" else r["market"])
        bpath = None
        if b is not None and len(b):
            bc = b["Close"].astype(float)
            bpath = _path_after(bc, r["date"], float("nan"))
        n = len(path)
        ret = float(path.iloc[-1]) if n else None
        bret = float(bpath.iloc[-1]) if bpath is not None and len(bpath) else None
        reason = _s(r.get("reason")) or ""
        rec = {"선정일": r["date"], "목록": r["list"], "market": r["market"], "ticker": r["ticker"], "name": r["name"],
               "보류 사유": reason.replace("|", " · ") if r["kind"] == "hold" else "",
               "거품 판단": {"bubble": "🔴 거품 주의", "rich": "🟠 비쌈", "cheap": "🟢 쌈", "fair": "⚪ 근처",
                         "peak": "❔ 보류", "na": "계산 불가"}.get(_s(r.get("val")), "기록 없음"),
               "주의": _s(r.get("caution")) or "", "선정가": _f(r.get("price")),
               "현재가": float(df["Close"].iloc[-1]), "경과": n, "지금 판단": "유지" if r.get("on") else f"빠짐({r['last']} 까지)",
               "수익률": ret, "같은기간 지수": bret, "초과수익": None if ret is None or bret is None else ret - bret,
               "최대 낙폭": float(min(path.min(), 0.0)) if n else None,
               "_kind": r["kind"], "_first": bool(r.get("first")), "_reason": reason, "_val": _s(r.get("val")) or "",
               "_caution": bool(_s(r.get("caution"))), "_cknown": bool(r.get("caution_known")),
               "_pknown": bool(r.get("prio_known"))}
        for h in horizons:
            v = float(path.iloc[h - 1]) if n >= h else None
            bv = float(bpath.iloc[h - 1]) if bpath is not None and len(bpath) >= h else None
            rec[f"{h}일"] = v
            rec[f"{h}일 초과"] = None if v is None or bv is None else v - bv
        rows.append(rec)
    det = pd.DataFrame(rows)
    if det.empty:
        return det, det
    allbuy, hold = det[det["_kind"] == "buy"], det[det["_kind"] == "hold"]
    buy = allbuy[allbuy["_first"]]                      # 우선 ↔ 우선 아님만 바뀐 진입은 '전체' 묶음에서 한 번만
    kr_buy = allbuy[(allbuy["market"] != "US") & allbuy["_pknown"]]    # 우선 여부는 국장에만 있고, 표시가 생긴 뒤의 기록만
    groups = [("목록", "🟢 매수 전체", buy), ("목록", RISK, hold),
              ("시장", "🟢 매수 · 국장", buy[buy["market"] != "US"]), ("시장", "🟢 매수 · 미장", buy[buy["market"] == "US"]),
              ("국장 우선 여부", PRIO_LIST + " (매출 +15%↑)", kr_buy[kr_buy["목록"] == PRIO_LIST]),
              ("국장 우선 여부", CORE + " (우선 아님)", kr_buy[kr_buy["목록"] == CORE])]
    cats = list(dict.fromkeys(c for x in hold["_reason"] for c in str(x).split("|") if c))
    groups += [("보류 사유", c, hold[hold["_reason"].map(lambda x, c=c: c in str(x).split("|"))]) for c in cats]
    known = buy[buy["_val"] != ""]                      # 거품 판단을 기록하기 전의 진입은 뺀다
    groups += [("거품 경고 (🟢 매수)", "🔴 거품 주의", known[known["_val"] == "bubble"]),
               ("거품 경고 (🟢 매수)", "경고 없음", known[known["_val"] != "bubble"]),
               ("사기 전 확인 (🟢 매수)", "⚠ CB·BW·주식 수 증가 등 있음", buy[buy["_cknown"] & buy["_caution"]]),
               ("사기 전 확인 (🟢 매수)", "없음", buy[buy["_cknown"] & ~buy["_caution"]])]
    srows = []
    for kind, name, g in groups:
        if g.empty:
            continue
        x = g["초과수익"].dropna()
        rec = {"구분": kind, "묶음": name, "진입": len(g), "집계": int(g["수익률"].notna().sum()),      # 집계 = 선정 뒤 종가가 하루라도 있는 진입
               "평균 수익률": g["수익률"].mean(),
               "평균 초과": x.mean() if len(x) else None, "지수 이긴 비율": (x > 1e-9).mean() if len(x) else None,
               "평균 최대 낙폭": g["최대 낙폭"].mean(), "최악 낙폭": g["최대 낙폭"].min()}
        for h in horizons:
            v, xv = g[f"{h}일"].dropna(), g[f"{h}일 초과"].dropna()
            rec[f"{h}일 건수"] = len(v)
            rec[f"{h}일 수익률"] = v.mean() if len(v) else None
            rec[f"{h}일 초과"] = xv.mean() if len(xv) else None
            rec[f"{h}일 플러스"] = (v > 0).mean() if len(v) else None
        srows.append(rec)
    det = det.drop(columns=[c for c in det.columns if c.startswith("_")])
    return pd.DataFrame(srows), det.sort_values(["선정일", "수익률"], ascending=[False, False]).reset_index(drop=True)


def load_picks():
    path = os.path.join(data_dir(), "picks.csv")
    df = pd.read_csv(path) if os.path.exists(path) else pd.DataFrame()
    if not df.empty and "list" in df:
        df["list"] = df["list"].replace(OLD_TIERS)             # 이전 판 이름(⭐ 주도주 후보 …) → 지금 이름
    return df


# ======================================================================
# 4) 보유 종목 — 검증한 매도 기준(RS 70 미만)으로 점검
# ======================================================================
def check_holding(h: dict, r: dict | None, price_df=None, today: dt.date | None = None) -> dict:
    today = today or dt.date.today()
    bp = holdings._f(h.get("buy_price"))
    price = _f(r.get("price")) if r is not None else None
    if price is None and price_df is not None and len(price_df):
        price = float(price_df["Close"].astype(float).iloc[-1])
    try:
        days = (today - pd.Timestamp(h.get("buy_date")).date()).days
    except Exception:  # noqa: BLE001
        days = None
    row = {**{k: h.get(k) for k in holdings.FIELDS}, "price": price, "pnl": (price / bp - 1) if price and bp else None,
           "days": days}
    if r is None or price is None:
        return {**row, "status": holdings.NODATA, "alerts": "스캔 결과에 없음 — 스캔하면 점검합니다", "n_red": 0, "n_yellow": 0}
    red, yellow = [], []
    fp = (lambda v: f"{v:,.0f}") if h.get("market") != "US" and price >= 1000 else (lambda v: f"{v:,.2f}")
    rs = _f(r.get("rs"))
    if rs is not None and rs < EXIT_RS:
        red.append(f"RS {rs:.0f} — {EXIT_RS} 아래로 내려감 (검증한 매도 기준)")
    stop = holdings._f(h.get("stop"))
    if stop and price <= stop:
        red.append(f"직접 정한 손절가 {fp(stop)} 이탈 (현재가 {fp(price)})")
    g = growth(r)
    if g["g_ok"] is False:
        yellow.append(f"실적 성장 조건 이탈 — 분기 EPS {g['q_txt']} · 직전 연도 {g['a_txt']}")
    if row["pnl"] is not None and row["pnl"] <= -LOSS_WARN:
        yellow.append(f"매수가 대비 {row['pnl']:+.0%} — 손실이 큼(-{LOSS_WARN:.0%} 이상), 비중 점검")
    if est_text(r).startswith("▼"):
        yellow.append("애널리스트 전망치 하향 중")
    if r.get("peak_drop") is True and _s(r.get("peak_block")):
        yellow.append(r["peak_block"] + " · 이익 정점 가능")
    rvh = revenue(r)["rev_hold"]
    if rvh:                                                # 국장(금융업 제외): 매출 감소·영업적자
        yellow.append(" · ".join(x.split(" — ")[0] for x in rvh) + " — 이익이 매출·본업에서 나오는지 확인")
    blk = stock_block(r)
    rest = [x for x in blk.split("; ") if x and not x.startswith("실적 발표")]
    if rest:
        yellow.append("위험 점검: " + " · ".join(rest))
    n = _f(r.get("days_to_earn"))
    if n is not None and 0 <= n <= quality.EARN_BLOCK_DAYS:
        yellow.append(f"실적 발표 D-{n:.0f} — 발표 뒤 실적 성장이 이어지는지 확인")
    status = holdings.SELL if red else holdings.WATCH if yellow else holdings.HOLD
    alerts = " / ".join([f"🔴 {x}" for x in red] + [f"🟡 {x}" for x in yellow]) or f"이상 없음 (RS {'-' if rs is None else f'{rs:.0f}'})"
    return {**row, "status": status, "alerts": alerts, "n_red": len(red), "n_yellow": len(yellow), "rs": rs,
            "tier": r.get("tier"), "g_both": f"분기 {g['q_txt']} · 연간 {g['a_txt']}", "earn_date": r.get("rk_earn_date")}


def evaluate_holdings(items: list[dict], out: dict | None, today: dt.date | None = None) -> pd.DataFrame:
    res = (out or {}).get("res")
    rows_by = {r["ticker"]: r for r in res.to_dict("records")} if res is not None and not res.empty else {}
    prices = (out or {}).get("prices") or {}
    rows = [check_holding(h, rows_by.get(h["ticker"]), prices.get(h["ticker"]), today) for h in items]
    df = pd.DataFrame(rows)
    if df.empty:
        return df
    df["_o"] = df["status"].map(holdings.ORDER).fillna(9)
    return df.sort_values(["_o", "pnl"], ascending=[True, True], na_position="last").drop(columns="_o").reset_index(drop=True)


def lookup(stock: dict, out: dict, log=print, *, fetch_fn=None, stage2_fn=None, annual_fn=None, today=None, prices=None):
    """스캔 결과에 없는 종목 하나를 지금 조회 (보유 종목·검색용). RS 는 이미 스캔한 종목들과 견주어 매긴다.
    반환 (바꿀 결과 dict 또는 None, 안내 문구). out 은 건드리지 않는다."""
    stock = {**stock}
    t = stock["ticker"]
    stock.setdefault("code", t[:6] if t[:6].isdigit() else t)
    stock.setdefault("name", t)
    new, pr = run([stock], bench=out.get("bench"), log=log, prices=prices, fetch_fn=fetch_fn, stage2_fn=stage2_fn,
                  annual_fn=annual_fn, today=today, peers=out["res"])
    df = pr.get(t)
    if df is None or not len(df):
        return None, f"'{t}' 의 가격 데이터를 찾지 못했습니다. 티커(코드)가 맞는지 확인하세요 (미장은 Yahoo 티커 — 예: TSM, BRK-B)."
    prev = out["res"]
    merged = new if prev is None or prev.empty else pd.concat([prev[prev["ticker"] != t], new], ignore_index=True)
    name = next(iter(new["name"]), t)
    return ({"res": sort_result(merged), "prices": {**out["prices"], **{k: v for k, v in pr.items() if v is not None}},
             "looked_up": list(dict.fromkeys(list(out.get("looked_up") or []) + [t]))},
            f"{name} ({t}) 조회 완료 — 결과 표에 넣었습니다 (다음 전체 스캔 때는 다시 빠집니다).")


def check_holdings(out: dict, log=print, items=None, lookup_fn=None):
    """보유 종목 점검. 스캔 범위 밖의 보유 종목은 그 종목만 따로 조회해 결과에 넣는다."""
    items = holdings.load(holdings_path()) if items is None else items
    if not items:
        out["holdings"] = pd.DataFrame()
        return out["holdings"]
    have = set(out["res"]["ticker"]) if out.get("res") is not None and not out["res"].empty else set()
    for st in holdings.stocks(items):
        if st["ticker"] in have:
            continue
        log(f"💼 보유 종목 {st['name']} ({st['ticker']}) — 스캔 범위 밖이라 따로 조회합니다")
        try:
            patch, msg = (lookup_fn or lookup)(st, out, log=log)
        except Exception as e:  # noqa: BLE001
            log(f"  조회 실패: {e}")
            continue
        if patch:
            out.update(patch)
        else:
            log("  " + msg)
    df = out["holdings"] = evaluate_holdings(items, out)
    log(holdings.summary(df))
    for r in df[df["status"].isin([holdings.SELL, holdings.WATCH])].to_dict("records"):
        log(f"  {r['status']} {r['name']} ({r['ticker']}): {r['alerts']}")
    return df


# ======================================================================
# 5) 설정 → 스캔 → 기록 (화면과 자동 스캔이 함께 쓴다)
# ======================================================================
def scan_all(cfg: dict, log=print, progress=None):
    import earnscan
    import health
    uni = earnscan.load_universe(cfg, log)
    log(f"총 {len(uni)}종목 — 가격·실적·전망치를 받아 RS 와 실적 성장을 판정합니다.")
    bench = earnscan.load_bench(log)
    states = market_states(bench)
    if states:
        log("시장 국면(참고) — " + market_line(states))
    res, prices = run(uni, bench=bench, log=log, progress=progress)
    warns = health.check("leaders", uni, prices, res, bench)
    for w in warns:
        log("⚠ " + w)
    path = save_snapshot(res) if not res.empty else "-"
    n = record_picks(res)
    log(f"스냅샷 저장: {path} · 추적 목록에 {n}건 기록")
    out = {"res": res, "prices": prices, "bench": bench, "universe": uni, "warnings": warns, "markets": states}
    check_holdings(out, log)
    return out


def summary(out: dict):
    """자동 스캔 기록용 한 줄 요약."""
    res = out["res"]
    if res is None or res.empty:
        return {"결과": "없음"}

    def cnt(tier):
        s = res[res["tier"] == tier]
        return f"{len(s)} (국장 {int((s['market'] != 'US').sum())} · 미장 {int((s['market'] == 'US').sum())})"
    d = {CORE: cnt(CORE), RISK: cnt(RISK), WATCH: cnt(WATCH)}
    if "prio" in res:
        pr = res[(res["tier"] == CORE) & res["prio"].eq(True)]
        if len(pr):
            d[f"{PRIO_LIST} (국장 매출 +{REV_PRIO:.0%}↑)"] = f"{len(pr)}종목 — " + ", ".join(str(x) for x in pr["name"].head(10))
    h = out.get("holdings")
    if h is not None and not h.empty:
        c = h["status"].value_counts()
        d["보유 종목"] = f"{len(h)}종목 (🔴 매도 검토 {int(c.get(holdings.SELL, 0))} · 🟡 주의 {int(c.get(holdings.WATCH, 0))})"
        red = h[h["status"] == holdings.SELL]
        if len(red):
            d["🔴 매도 검토"] = ", ".join(str(x) for x in red["name"].head(8))
    return d
