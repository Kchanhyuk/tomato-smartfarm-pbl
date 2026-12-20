# EDA 주요 결과

이 결과는 기준표의 기술통계이며 실제 농가의 성능·인과 효과가 아니다.

## 시기별 행 수/생산량 (kg/3.3m², 집계 기간 미확인)

```
            count  min  median  max
stage_id                           
early           1  0.5     0.5  0.5
mid_09_10      20  0.3     1.2  3.0
mid_11_12      33  0.5     1.9  3.5
mid_01_02      24  0.8     1.7  3.1
mid_03_06      36  0.8     2.5  5.3
late_07_08     13  0.4     1.9  3.8
```

## 시기별 환경 중앙값 (전체 기준 행; 권장 설정 평균 아님)

```
            daily_temperature  day_humidity    co2
stage_id                                          
early                   25.50         88.60  350.0
mid_09_10               20.55         77.10  377.0
mid_11_12               17.70         80.80  432.0
mid_01_02               16.85         82.35  510.0
mid_03_06               19.30         72.45  432.0
late_07_08              24.80         74.30  358.0
```

## 결측 셀

```
                      missing_cells  missing_percent
yield                             0         0.000000
growth_length                     1         0.787402
stem_diameter                     1         0.787402
inflorescence_height              1         0.787402
daily_temperature                 0         0.000000
day_temperature                   0         0.000000
night_temperature                 0         0.000000
dawn_temperature                  1         0.787402
day_humidity                      0         0.000000
co2                               1         0.787402
irrigation_count                  3         2.362205
irrigation_ec                     3         2.362205
irrigation_ph                     3         2.362205
irrigation_per_event              9         7.086614
irrigation_daily                  3         2.362205
```

외부 환경 사각 구간 50개, 구간 최대 생산량 후보 50행(동률 유지).
시기별 외부 환경 구간 수: {'early': 1, 'mid_09_10': 9, 'mid_11_12': 12, 'mid_01_02': 8, 'mid_03_06': 12, 'late_07_08': 8}

전체 기준값 분포와 구간별 최대 후보를 구분했다. 초기 1행은 분포 추정에 부족하다.
표에 없는 환경 조합은 관측되지 않은 실제 농가라는 뜻이 아니라 비교 기준 미제공 상태다.
시기별 행 수·구간 수가 달라 전체 평균/상관은 농가 모집단 통계가 아니다.
일일 평균온도 중앙값은 초기 25.50℃, 1~2월 16.85℃, 7~8월 24.80℃이다. 같은 농가의 계절 변화가 아니라 시기별 기준표 요약이다.
생산량 기준값 전체 범위는 0.3~5.3 kg/3.3m²이며 집계 기간 미확인으로 월간/주간 수량이라고 해석하지 않는다.
급액 1회량은 9행 결측으로 가장 많다. 초기 생육/급액은 비교 가능한 값 자체가 없다.
기온·습도 등 변화는 기준표 구성의 차이이며 실제 농가의 시간적 변화나 최적 관리 효과가 아니다.
품질 플래그 및 미확인 의미는 docs/sources_and_limitations.md와 reports/quality_flags.csv 참조.