"""공개 문서는 집계/가정/한계만 담고 농가별 값·그림·기간표는 비공개 기록으로 연결한다."""
from pathlib import Path
import pandas as pd
from .report import table


def write_reports(root,private,summary,validation):
    root,private=Path(root),Path(private)
    timing=pd.read_csv(private/'file_timing_quality.csv')
    integrations=pd.read_csv(private/'research_integration_summary.csv')
    primary=integrations[integrations.lookback_days==7]
    tests=validation.get('tests',[])
    test_text=table(pd.DataFrame(tests)) if tests else '미실행 (--validate 필요)'
    anchors=[]
    for fid,diag in summary['empirical_anchors'].items():
        candidates=diag.get('selected_candidates',[])
        boundaries={(c['period_origin'],c['first_week']) for c in candidates}
        anchors.append(dict(감사ID=fid,동률후보수=len(candidates),서로다른경계수=len(boundaries),
            최상위수치일치율=min(c['mean_match_rate'] for c in candidates) if candidates else None,
            공식확정=False))
    anchor_table=table(pd.DataFrame(anchors))
    text=f'''# 5-4B 확장·5-4C 다중 시간 단위 검증

검토일 2026-12-19. 신규 시간/일 환경18개, 기존 주 환경9개·생육9개와 공식 HWPX를 실제 탐색해 검토했다. 원본/기존 조원 노트북·RDA 정책·모델/metadata·UI를 변경하지 않았다. 원본 이용/재배포 권한 및 원격 반영은 여전히 미확인이다.

## 확보 자료와 감사 범위

시간 {summary['hourly_records']:,}행·일 {summary['daily_records']:,}행을 확인했다. 시간 원문 형식은 YYYY-MM-DD HHMMSS, 일은 YYYY-MM-DD다. 유효 시간표기 오류 {summary['invalid_timestamps']}개·동일 시각 중복 {summary['duplicate_timestamps']}개다. 각 파일 첫~끝 시각 사이의 완전 시간 격자 대비 미존재 {summary['absent_hourly_records']}시간이 있으며 변수값 결측은 별도다. 첫 관측 전/마지막 후의 수집 유무는 이 공백 수에 포함하지 않는다. 과거 센서 원시 주기/시간별 평균·최종값·센서별 집계 순서·개별 센서ID는 미확인이다. 파일의 시간기준은 1시간 내보내기 해상도이며 센서 원시 기록을 확보했다는 뜻이 아니다.

5-4A의 공식 카드/농가·작기/품목/시설 맥락과 원본/정의서 해시를 재사용했다. 새 파일은 같은 폴더·같은 변수 구조·기간의 출처 맥락이며 본문 키로 농가/작기/품목을 전수 검증한 것은 아니다. 비닐8·유리1을 구분했다. 환경 단위는 신규 파일에도 미기재이며 공식 정의서 단위는 후보로 구분한다. 일자료의 적산온도/24시간평균온도는 주/시간 원본과 구조가 다르고 정의서에 계산식이 없다. 재배 적산온도/GDD로 확정하거나 모델 입력으로 쓰지 않았다.

실제 경로·파일명·SHA-256·바이트·원 헤더/구조·농가/작기/품목은 비공개 source_inventory.csv와 농가별 sources.json에 있다. file_timing_quality.csv, variable_quality.csv는 변수별 결측/숫자 오류/0·분포·IQR·조건부 물리 범위·연속0/시각 공백을 기록한다. 0/꼬리값은 삭제·보정하지 않았다. 파일에서 센서ID가 없어 동일 시간 복수 센서 여부는 미확인이다.

## 시간→일, 일→주, 시간→주 검증

변수 성격별 후보는 aggregation_rules.csv를 따른다. 온도·습도·CO2·EC/pH 등 상태는 평균/중앙값/최솟값/최댓값, 일사는 평균/최대 등 수치 재현, 누적일사/공급·배액 읽기는 평균/최대/첫·끝 유효값/합/양의 변화량을 **진단 후보**로 비교했다. 풍향은 원형평균 후보를 별도로 두고 강우상태는 최대/평균/합의 의미를 분리했다. 공급·누적값의 합이나 양의 차이는 실제 급액 총량/일적산 에너지로 인정하지 않는다. 모든 변수를 단일 농업 집계 함수로 확정하지 않았다.

시간값의 날짜별 단순 평균과 제공 일값은 수치 허용차0.011 내 **{summary['hourly_daily_mean_weighted_rounding_match']:.2%}** 일치했다. 비교 가능 셀 {summary['hourly_daily_mean_comparable_cells']:,}개, 최대 절대 차이 {summary['hourly_daily_mean_max_error']:.6g}다. 허용차는 소수2자리 내보내기의 재집계 반올림 점검이며 센서 정확도나 환경 허용범위가 아니다. 양쪽 결측은 일치율 분모에 넣지 않았다. MAE/RMSE 열은 **집계 수치 재현 오차**이며 실제 농가 수확량 모델 성능이 아니다.

주 단위는 최초 관측일과7개 요일의 이전 경계, 주차 라벨 -1/0/+1 이동을 모두 비교했다. 제공 주차의 실제 관측 라벨을 기준으로 부분 주차·누락 주차를 보존했고, 날짜를 공식 주차로 확정하지 않았다. 일→주 단순 평균, 관측 시간 수로 가중한 일→주 후보, 시간→주 직접 집계를 나눴다. 가중치는 확보된 시간 레코드 수이며 그 이전 센서 원시 샘플 수가 아니다. 일평균을 다시 평균하면 결측/부분일의 유효 수가 달라져 직접 시간평균과 차이가 날 수 있다.

{anchor_table}

동일 경계가 최초일/요일 두 이름으로 반복되는 동률도 보존했다. 최상위 후보는 정보 있는3개 이상 변수의 수치 일치/자료 포함률을 함께 검토한 **경험적 재현 후보**이며 공식 집계 정의가 아니다. 후보별 원 단위 오차·정확/허용차 일치율·자료 포함률·유효수·부분 기간은 비공개 aggregation_method_comparison.csv와 각 농가의 기간표에 있다. 평균/합 등 서로 다른 단위의 오차를 원값으로 더해 농가를 순위화하지 않았다.

경험적 기간표에는 주 전체 기대168시간, 실제 시각 수, 내보내기 시작/종료 범위 밖 시간, 범위 안 미존재 시각과 변수별 유효수를 분리했다. 파일 범위 밖을 센서 결측/실제 미수집으로 확정하지 않는다.

## 2번 농가의 기존4행/36개 값 재검토

공식 검색 두 번째 농가는 가명F03이다. 신규 시각으로 재집계하면 과거 같은 주차 번호 후보의36개 값 중 {summary['target_four_rows'].get('within_tolerance',0)}개가 경험적 주 기간의 시간평균으로 허용차 내 재현된다. 최대 오차 {summary['target_four_rows'].get('max_abs_error')}다. 같은 열에서 과거 행순서 결합이2개 주차 번호만큼 다른 행을 가져온다는5-4B 결과는 유지되며 기존 CSV를 교체하지 않았다. 실제 작성 코드/공식 주차 정의를 확보한 것은 아니다.

해당 경험적 기간은 조사일00시 이후를 포함한다. 따라서 제공된 같은 주의 값을 그대로 미래 예측 입력으로 넣으면 조사 후 환경을 볼 가능성이 있다. 이 문제를 피하기 위해 연구 통합은 주차 라벨 대신 **조사 당일을 제외한 과거 달력 기간**을 별도 정의했다. 개별 날짜/값/경계 비교는 비공개 target_four_rows_period_recheck.csv에만 있다.

## 급액 관련 조사

공급량 읽기는2농가, 배액량 읽기는1농가에 있다. 공급/배액 EC·pH와 공급/배액량은 구분했다. 원문에 공급량 단위·분모/대상·순간/누적/일합계 정의가 없으며 공식 정의서에 해당량 항목의 확정 대응도 없다. 시간→일/주 평균이 제공 파일과 수치상 맞아도 실제1일 급액 총량으로 해석할 근거는 아니다.

0의 연속성·양/음 변화와 시각 공백을 넘는 변화는 supply_counter_diagnostics.csv에 분리했다. 감소는 초기화/운전/집계 차이 후보일 뿐 누적 카운터로 확정하지 않는다. 0은 실제 무급액·미수집·기록/상위 집계 가공 중 무엇인지 미확인이다. 임의 L/mL·주당·면적당·온실 전체 환산과 음의 변화량 보정은 하지 않았다.

주 자료는 실제 시각/기간 정의가 미확인이므로 감소 횟수는 세되, 연속 시각 감소/시각 공백 경유 감소의 구분은null로 남겼다.

## 검증과 보존

보호 파일 {validation.get('protected_files','미확인')}개 해시 일치: {validation.get('preserved_unchanged','미검증')}. 모든 모델 서비스 허용false: {validation.get('service_use_allowed_all_false','미검증')}. Git index/추적 상태 보존: {validation.get('git_state_unchanged','미검증')}. 새18개는 작업 시작 때 미추적·기존 원본 폴더 ignore 규칙 적용 상태이며 index를 변경하지 않았다.

기존 테스트 중1개는 과거 단계 시작의 Git 목록을 현재 목록과 비교하여 사용자 정상 커밋 후 실패했다. 과거 코드/스냅샷을 보존하고 테스트 실행 시작~종료의 추적/index 보존을 검증하도록 수정했다. 테스트 삭제/건너뜀 없이 기존128개를 유지하며 수정 전후 해시/이유는 비공개 test_maintenance.json에 있다. 전체 실행의 Git 보존은 새 실행기에서도 별도로 확인한다. 기존 데이터·분석·모델 테스트 계산은 바꾸지 않았다.

{test_text}

전체 테스트 {sum(t['tests'] for t in tests)}개. 기존 테스트의 기준표 내부 재적합·저장 모델 로딩 확인은 신규 농가 학습과 구분한다. 새 분석에서는 모델 학습·가중치/metadata 변경·농가 예측·진단 정답 생성을 하지 않았다. 노트북 로컬 실행: {validation.get('notebook_execution','미실행')}. 실제 Colab·브라우저/현장·센서 원시 샘플/실제 이용가능시각·실제 모델 성능은 미검증이다.

마지막 검증 모드: {validation.get('validation_mode','full_analysis')}. 검증 전용 모드는 기존 분석 산출물{validation.get('reused_analysis_artifacts',0)}개 해시와 원본 보존을 확인하고 테스트만 재실행하며, 노트북 실행 기록은 직전 전체 분석 실행에서 유지한다. 수식/기간/자료를 바꿨다면 검증 전용이 아니라 전체 재분석을 실행해야 한다. 한글NFC/NFD·확장자 대소문자와 실제 경로/바이트 보존은 별도 임시 자료 구조 테스트에 포함했다.

재현: `python scripts/analyze_smartfarmkorea_multiscale.py --validate --execute-notebooks`. 필요한 데이터/개인 Colab 설정·규칙은 docs/farm_data_processing_guide.md를 따른다. 개별 값·그림·분석 노트북은 모두 기존 Git 제외 reports/smartfarmkorea_private/multiscale_5_4C/ 아래에 보관한다.
'''
    (root/'reports/smartfarmkorea_multiscale_validation.md').write_text(text,encoding='utf-8')
    text=f'''# 5-4C 실제 농가 탐색적 분석

## 실제 수행 범위

비닐 온실8곳의 조사별 연구용7일 통합 {summary['primary_7d_rows']}행을 농가별로 생성했다. 1일/14일 민감도도 별도 보관하며 하나의 학습표로 합치지 않았다. 유리1곳은 별도 품질/시계열 그림으로 관리하고 RDA 비닐 기준 비교/비닐 코호트 통합에서 제외했다. 공식 확인 통합은0행이며 연구 가정을 사용한 통합만 생성했다.

{table(primary[['farm_id','rows','environment_usable_rows','status','official']])}

시간·일·주 환경, 주차별 생장길이/줄기직경/화방높이, 월별 결측 열지도, 변수 분포, 공급/배액 기록, 농가 내 환경-생육 상관, 비닐8농가 기술적 분포 비교 그림 **{summary['figures']}개**를 만들었다. 세부 그림은 비공개 figure_index.json과 각 농가 figures/에 있다. 서로 다른 단위의 변수는 분리된 축에 표시했다. 누락 시각을 그릴 때만 NaN 격자를 사용해 선을 끊으며 관측값을 생성/보간하지 않았다. 원본0·분포 꼬리와 큰 줄기직경 기록도 그대로 포함했다.

## 연구 가정과 영향

- 시계: 원문에 시간대가 없어 한국 농가 자료라는 맥락에서 source-local-clock를 Asia/Seoul로 연구 가정했다. UTC 변환은 하지 않았다. 실제 시간대가 다르면 기간 대응도 달라질 수 있다.
- 주 분석 기간: 조사일00시 직전7일의 [시작,종료) 구간이다. 시간 라벨을 [t,t+1시간)로 보수적으로 해석해 종료가 조사일00시를 넘는 레코드는 넣지 않는다. 조사 당일 집계는 예측용 입력에 넣지 않았다. 실제 생육 반응 기간/조사 시각을 확정한 것은 아니다.
- 유효수: 변수별 기대168시간 대비75% 이상을 기본 연구 가용성으로 삼고50%/100%, 기간1일/14일도 비교했다. 이는 농업 적정 기준이 아닌 분석 품질 선택이다. 미달 변수의 원 요약값과 상태/유효수는 남기고 분석용 값은 결측으로 둔다. 0은 유효한 기록으로 세되 의미가 미확인임을 유지한다.
- 상태 변수는 같은 시간 가중 평균/최소/최대, 누적/급액 읽기는 진단 통계로 구분했다. 방사·공급량 합/차이를 일적산/실제 부피로 확정하지 않는다. 기존 공통 함수로 원mm를 남기고 cm를 별도 생성하며 중복 변환을 막았다.
- 실제 이용가능시각은 없어 과거 시각의 환경만 포함했다는 내용 기준 검증과 실시간 예측 가능성을 구분한다. 제공 지연까지 검증한 것은 아니다. 모델은 계속 차단한다.

## 주요 발견과 탐색적 관계

시간→일 상태 평균은 제공 일값을 반올림 허용차 내 재현하며, 제공 주값에는 농가별 경험적 주 경계와 시간 레코드 가중이 중요했다. 기존2번 농가의 행순서 어긋남과 같은 주 집계의 조사 이후 정보 포함 가능성을 구분했다. 따라서 명시적 이전7일 연구 기간을 사용했다.

파일 전체의 시각 공백 {summary['absent_hourly_records']}시간과 변수별 장기 결측은 다른 문제다. 특히 일부 농가의 온실 센서가 긴 기간 비어 있어, 토양/급배액 기록이 있다고 온실 CO2·습도까지 비교 가능하다고 보지 않는다. 농가별 계절·품종/시설·센서와 기간이 다르므로 박스플롯을 농가의 우수성 순위로 해석하지 않는다. 유리 자료는 별도다.

농가별 Spearman 기술통계 {summary['correlation_records']}쌍을 수준값/인접 조사 차분으로 기록했다. 최소8쌍 미만이나 상수 변수는 계수를 표시하지 않는다. 차분은14일 초과 조사 공백을 건너뛰지 않는다. 중첩 기간·시계열 의존·계절 추세·0의 의미·측정 정의가 남아 있으며 차분이 이를 모두 제거하는 것은 아니다. p값·독립 농가 표본 가정·인과효과·수확량 관련성은 산출하지 않았다. 실제 수확량/병장해 정답은 여전히 없다.

상관 그림의 회색은 계수 미산출(결측/상수/8쌍 미만)이며0이 아니다. 농가별 박스플롯의n은 유효 기록 수이며 독립 표본 수/동일 기간 표본 수가 아니다. 일부 센서의 소수 날짜만 있는 분포를 안정적인 온실 상태로 해석하지 않는다.

## RDA 기준 비교와 모델별 다음 연동

기존127행/선정 정책은 그대로 사용한다. 실제 농가에는 확인된 생육 시기·외부 일적산/단위·외기온 집계가 함께 준비되지 않아 실제 기준 선택은 **{summary['benchmark_selected_rows']}행**이다. 월이나 작기 주차로 시기를 추정하거나 내부일사를 외부로 바꾸지 않았다. 온실 시계열·생육 EDA는 계속 진행하되 기준 비교는 조건을 충족할 때만 기존 함수로 연동하도록 준비했다.

| 모델 | 다음 웹 단계에서 가능한 설명/시연 | 계속 제한하는 부분 |
|---|---|---|
| 환경 요인 회귀 | 기존 저장 계수/1SD·불확실성·LOCO/VIF와 기준표 분석의 한계 표시 | 농가별 인과효과/수확량 예측으로 표시 금지 |
| 수확량 예측 | 기존 연구 평가·입력 단위/누락/범위 점검 설명, 현재 농가의 입력 준비 상태 시연 | 공급량 단위/분모/집계 및 수확량 기간 불명으로 실제 농가 추론·kg 표시/성능 평가 금지 |
| 생육 이상 분류 | 생산량 하위 순위 대리 라벨과 전처리 변형의 한계 설명, 환경 시계열/노출 통계 시연 | 대리 분류를 실제 정상/부진으로 표시 금지. 위험 임계치·지속시간/병장해 판정에는 별도 농업 문헌·현장 라벨 필요 |

현재 UI를 바꾸거나 모델을 연결하지 않았다. 모두 service_use_allowed=false다. 환경 시계열/입력 품질·유효 관측수·분석 기간을 보여 주는 연구용 화면은 다음 단계 구현 가능하다. 공식 근거 없는 처방/정상 판정·가상 예측은 만들지 않는다.

## 산출물과 검증

추가 공통 코드: src/smartfarmkorea/multiscale.py, farm_analysis.py, farm_plots.py, multiscale_workflow.py, multiscale_reporting.py, multiscale_notebooks.py. 실행기 scripts/analyze_smartfarmkorea_multiscale.py, tests/smartfarmkorea_multiscale_checks.py, docs/farm_data_processing_guide.md와 이 단계 공개 검증 문서/집계JSON을 추가했다. AGENTS/README/로드맵에는 새 단계 이력을 추가하고 기존 Git 테스트1개를 실행 범위 기준으로 정비했다. 과거 모델 통합 안내는 보존하고 새 활용 조건은 새 안내/보고서에 기록했다.

실제 농가 CSV·집계 비교표·규칙·상관/유효수·기간/원본행 추적·그림·Colab 노트북06/07은 **모두** reports/smartfarmkorea_private/multiscale_5_4C/ 아래 Git 제외 상태다. 소스 원본과 과거 산출물은 보존했다. 노트북은 관측값/그림 출력을 포함하므로 공개 notebooks/에 저장하지 않았다.

전체 자동 테스트 {sum(t['tests'] for t in tests)}개, 보호 파일 {validation.get('protected_files','미확인')}개 해시 보존 {validation.get('preserved_unchanged','미검증')}. 실제 실행 기록은 smartfarmkorea_multiscale_execution.json이다. 새 노트북 로컬 실행은 {validation.get('notebook_execution','미실행')}, 실제 Colab·현장/브라우저·실제 농가 예측/진단 성능은 미검증이다. 모델 재학습/가중치/metadata·UI·Git index/기존 추적·commit/push 변경은 하지 않았다.
'''
    (root/'reports/actual_farm_data_analysis.md').write_text(text,encoding='utf-8')
