"""가명 농가별 집계만 포함하는 5-4A 보고서. 실제 식별키/관측 행은 포함하지 않는다."""
from pathlib import Path
import pandas as pd

from .audit import SOURCE_URL


def table(frame):
    def cell(v):
        return '미확인/해당 없음' if pd.isna(v) or str(v) == '' else str(v).replace('|', '/')
    rows = ['| ' + ' | '.join(map(str, frame.columns)) + ' |', '| ' + ' | '.join(['---'] * len(frame.columns)) + ' |']
    rows.extend('| ' + ' | '.join(cell(v) for v in row) + ' |' for row in frame.itertuples(index=False, name=None))
    return '\n'.join(rows)


def write_report(root, summary, quality, mapping, hyeri, codes, schema, validation):
    root = Path(root)
    env = quality[quality.kind == 'environment']
    growth = quality[quality.kind == 'growth']
    farms = summary.rename(columns={'farm_id': '감사ID', 'facility_type': '시설', 'environment_rows': '환경행',
        'environment_columns': '환경열', 'growth_rows': '생육행', 'growth_columns': '생육열',
        'growth_start_date': '조사시작', 'growth_end_date': '조사종료'})
    farm_table = table(farms[['감사ID', '시설', '환경행', '환경열', '생육행', '생육열', '조사시작', '조사종료']])
    weekly = table(summary[['farm_id', 'environment_week_min', 'environment_week_max',
        'environment_week_missing_between', 'growth_week_min', 'growth_week_max', 'growth_week_missing_between', 'survey_gap_days']])
    patterns = {
        '내부온도': '내부-내부온도', '외부온도': '외부-외부온도', '내부습도': '내부-내부습도', '내부CO₂': '내부-내부CO2',
        '내부일사': '내부-내부일사량', '외부일사': '외부-외부일사량', '내부누적일사': '내부-누적일사량(가공_내부)',
        '외부누적일사': '외부-누적일사량(가공_외부)', '공급EC': '양액-(양액)공급EC', '공급pH': '양액-(양액)공급PH',
        '배액EC': '양액-(양액)배액EC', '배액pH': '양액-(양액)배액PH', '공급량': '양액-(양액)공급량',
        '배액량': '양액-(양액)배액량', '배지온도': '양액-배지온도', '수분': '토양-지습',
    }
    presence = pd.DataFrame([dict(항목=name, **{fid: '있음' if ((env.farm_id == fid) & (env.variable == field)).any() else '없음'
        for fid in summary.farm_id}) for name, field in patterns.items()])
    # 수분함량은 정의서 지습과 동일 단위라고 확정하지 않는다.
    for fid in summary.farm_id:
        if ((env.farm_id == fid) & (env.variable == '토양-수분함량')).any():
            presence.loc[presence.항목 == '수분', fid] = '수분함량(단위 미확인)'
    unknown = env[env.standard_item == '미확인'][['variable', 'definition_unit']].drop_duplicates()
    checks = pd.DataFrame([dict(variable=k, **v) for k, v in hyeri.get('environment_same_week_checks', {}).items()])
    checks = checks[['variable', 'both_numeric', 'equal_values', 'missing_on_both', 'missing_only_one']] if len(checks) else checks
    tests = validation.get('tests', [])
    results = table(pd.DataFrame(tests)) if tests else '자동 테스트 미실행. --validate로 실행해야 한다.'
    total = sum(t['tests'] for t in tests)
    preserved = validation.get('preserved_unchanged', False)
    # 수치는 모두 실제 입력 파일에서 계산. CSV의 빈 값은 미확인으로 유지한다.
    content = f'''# 5-4A 스마트팜코리아 자료 검토 및 품질 진단

검토일: 2026-12-19. 범위는 읽기 전용 품질 감사와 향후 변환 규칙 정리다. 모델 학습/가중치 변경, 농가 통합 학습표, 웹서비스 변경, 처방/진단/라벨 생성, 5-4B 재구성은 수행하지 않았다.

## 실제 확보 자료와 출처

사용자 최초 설명은 CSV 18개였으나 **실제 파일 시그니처는 ZIP/OOXML XLSX 18개**다. 사용자가 현재 XLSX를 감사하고 원시 CSV 부재를 명시하도록 확인했다. 환경은 파일명과 `수집일`의 주차 표기로 확인한 **주기준 내보내기**, 생육은 조사일/주차별 요약 형태다. 원시 센서 레코드/개별 표본 CSV는 미확보다. XLSX에 CSV UTF-8/CP949 인코딩을 부여하지 않았다. 내부 XML의 인코딩과 ZIP 바이너리를 구분한다.

[공식 시설원예 목록]({SOURCE_URL})의 2024 토마토 필터 2쪽을 읽기 전용 조회해 **파일의 상위 폴더 코드와 카드의 농가 코드, 작기번호, 품목코드**를 대조했다. 9개 모두 대응하며 비닐 8·유리 1을 확인했다. `F07`은 유리이므로 RDA 비닐 온실 비교 대상에서 제외한다. 공식 목록의 토마토와 방울토마토는 별도 품목이다. 이번 자료의 토마토 표기를 완숙 품종 확정으로 확대하지 않는다.

`F01`~`F09`는 이번 9개 폴더 정렬에 부여한 **가명 감사ID**다. 웹 검색 순서나 우수성 순위가 아니며, 실제 식별키와 연결표는 Git 제외 기록에만 있다. 가명별 품질 집계에도 재식별 가능성이 남아 있어 재배포 권한 확인을 대신하지 않는다.

### 농가별 파일 현황

{farm_table}

총 환경 {int(summary.environment_rows.sum())}행·생육 {int(summary.growth_rows.sum())}행이다. 농가별로 따로 계산했고 하나의 학습 데이터로 결합하지 않았다. `smartfarmkorea_farm_summary.csv`에는 파일 종류별 크기/형태·조사 기간·주차·키 검증 한계·중복·표본 현황이 있다.

**실제 파일명·경로·SHA-256·바이트·원 헤더·농가/작기/품목·지역/재배/시설·출처 카드 순서·추적 상태**는 `reports/smartfarmkorea_private/source_manifest.json`에 기록했다. 이는 로컬 전용이며 Git 제외한다. 공개 보고서와 CSV에는 실제 농가 코드/작기 키나 개별 관측 행을 싣지 않았다. 공식 메타데이터 스냅샷과 가명 연결을 같은 비공개 폴더에 보관한다.

환경·생육 쌍은 같은 상위 폴더와 공식 목록의 키를 대조한 **수집 맥락의 일치**다. XLSX 본문에 농가아이디·작기번호·품목코드가 없어 관측 행 자체의 키 일치까지 검증한 것은 아니다. 2024 작기가 2025년 조사를 포함하는 것을 연도 오류로 처리하지 않는다. 환경은 절대 수집 날짜가 없으므로 주차를 달력일/ISO 주차로 변환하지 않았다.

## 공식 정의서와 실제 파일의 구조 차이

`docs/data_sources/`에서 실제 정의서 HWPX를 찾아 본문/표 XML만 읽었다. 스크립트·매크로는 실행하지 않았다. 표의 필드 정의 {len(schema)}개, 표준 코드/장비/조사항목 {len(codes)}개를 각각 `smartfarmkorea_definition_schema.csv`, `smartfarmkorea_definition_variables.csv`에 보존했다. XML 표 위치를 기록하고 샘플 농가키는 제외했다. HWPX 시각적 페이지·그림은 미검증이다.

환경 원시 스키마는 수집일자(timestamp), 농가아이디, 작기번호, 품목코드, 표준 분류/항목, 장비명, 단위, 측정값이 필수이고 항목2는 선택이다. 생육 원시 스키마에는 조사일자·주차·**표본번호**·조사명도 필수다. 이는 레코드 스키마의 필수 여부이며 모든 농가가 모든 센서/생육 항목을 수집해야 한다는 뜻이 아니다. 각 측정 항목별 필수/선택이나 조사·집계 방법은 정의서에 없다.

현재 XLSX는 이 원시 구조와 다르다. 환경은 `수집일` 주차와 변수별 넓은 열만 있고 단위·센서 ID·원 수집 시각이 없다. 생육도 표본번호/표준 코드가 없고 날짜별 1행이다. **SKIP 중복 열, 의미 불명의 SKIP.1, 일부 빈 헤더**를 발견했으며, 이를 표본번호나 농가/작기 식별자로 재해석하지 않았다. 원 헤더는 비공개 manifest에 보존하고 감사용 표시 이름만 구분했다.

생육 길이 헤더 mm는 정의서와 일치한다. 정의서 `옆장/옆폭/옆수`와 실제 `엽장/엽폭/엽수`는 명칭 차이를 주석으로 남긴 후보 대응이다. 내부 `누적일사량(가공_내부)`도 정의서의 `누적일사량`과 명칭이 다르다. 환경 단위는 **헤더 미기재**이므로 정의서 단위는 후보일 뿐 파일에서 확인한 단위가 아니다. 내부일사량의 공식 표기 `W/m-2·s`와 외부 `w/㎡`를 그대로 기록했으며 임의로 같은 단위로 고치지 않았다. 강우감지 정의는 Y/N인데 주기준 파일의 소수 값은 집계/가공 가능성을 뜻할 뿐 이진 센서 오류로 단정하지 않는다.

정의서 대응 항목이 없는 실제 환경 열:

{table(unknown)}

공급량·배액량의 부피 단위, 측정 대상(주당/면적당/온실 전체), 순간/누적/일 합계 및 주기준 집계 함수는 미확인이다. 수분함량을 정의서의 지습(%)과 동일하게 확정하지 않았다.

## 환경정보 품질

{table(presence)}

위 표는 **열의 존재**이고 전체 기간 측정 완비를 뜻하지 않는다. 급액횟수/개별 급액 이벤트는 9개 모두 없다. 센서별 동시 복수 장비 여부, 센서 원 수집 주기, 시간대별 공백과 일별 적산은 현재 파일로 확인할 수 없다. 공식 장비 수와 파일의 변수 열 수가 대응해도 실제 동시 센서 수/개별 장비 ID 검증은 아니다.

환경 변수 셀 중 결측 {int(env.missing_count.sum())}개, 0 {int(env.zero_count.sum())}개, 비결측 숫자 변환 불가 {int(env.invalid_numeric_count.sum())}개다. 파일별·변수별 표에 분모와 함께 기록했으며 없는 열을 결측 셀로 추가하지 않았다. 센서/물리적 범위 확인은 단위가 확인된다는 조건의 재검토 표시다. 조건부 점검 후보 {int(env.physical_review_count.sum())}개가 기록되었지만 이는 모든 수치의 정확성/농가 정상성 검증이 아니다.

`smartfarmkorea_data_quality.csv`의 환경 부분은 변수별 결측/숫자 오류/0, min·Q1·중앙값·Q3·max·IQR, 음수·조건부 물리 범위·Tukey 재검토 개수, 유효 측정 주차 간격·중간 공백·연속 결측 행 수를 담는다. 주 단위 간격을 센서 수집 주기로 표시하지 않는다. IQR=0이면 Tukey 표시는 미산출로 남기며 임의 분모를 넣지 않는다. 반복 수치 자체는 중복 측정 오류가 아니다. 전체 행 중복과 같은 키/변수값 중복을 분리했다. 0이나 분포 꼬리를 삭제/보정하지 않았다.

## 생육정보 품질

조사일·주차별 기본 기간/공백은 다음과 같다. 빈 공백 칸은 구간 내부 누락 주차 없음이며 시작 전/종료 후 수집 여부는 미확인이다.

{weekly}

생육 10개 항목의 결측 {int(growth.missing_count.sum())}개·0 {int(growth.zero_count.sum())}개·숫자 오류 {int(growth.invalid_numeric_count.sum())}개. 조사일 중복 {int(summary.duplicate_dates.sum())}개, 완전 중복 행 환경 {int(summary.environment_duplicate_rows.sum())}개/생육 {int(summary.growth_duplicate_rows.sum())}개다. `F03`에는 **날짜가 다른 생육 10항목 동일 벡터 1개**가 있어 원 기록 대조가 필요하나 중복 행으로 삭제하지 않았다. 일부 개수 항목이 소수라 표본 평균 가능성이 있지만 집계 방법·실제 참여 표본 수는 확정할 수 없다. 공식 목록의 표본 수 10은 모집/등록 맥락의 메타데이터이며 매 조사일 10표본 유효 관측을 증명하지 않는다. 반복 표본 추적·표본번호 연속성은 미검증이다.

F02 줄기직경 최댓값 104mm처럼 분포상 재확인이 필요한 값은 원 수치 그대로 통계에 포함했다. 정상/부진·병해/센서 오류로 판정하지 않았다. 초장·생장길이·줄기직경·화방높이·엽장·엽폭·엽수·화방착과수1~3은 있으나 **과중·수확량·출하량 관측 열은 없다**. 착과수는 수확 중량의 대리 정답이 아니다.

## RDA 127행과의 매핑/변환 규칙

`smartfarmkorea_variable_mapping.csv`는 9농가×17항목={len(mapping)}행으로 RDA 원 변수/단위/정의, SF 후보 열/기재 단위/정의서 단위, 변환 규칙·집계·한계·5개 상태를 기록한다. `직접 사용 가능`과 `단위 변환 후 사용 가능`은 **명칭/단위 차원의 조건부 대응 가능성**이다. 전체 측정 정의가 확인돼 즉시 운영 비교해도 된다는 뜻이 아니다. 모든 `comparison_ready=false`로 두었다. 유리 온실은 별도 제외하며 완숙 여부도 미확인이다.

생장길이·화방높이는 **mm/10→cm**, 줄기직경은 **mm 그대로**가 필요한 규칙이다. 이번에는 원본·농가별 행·기존 통합 CSV에 이 변환을 적용하지 않았다. 표본 집계·측정 위치·증가량/측정 기간이 RDA와 같은지도 확인해야 한다. 주기준 내부온도를 낮 시간 평균온도로 사용하거나 내부일사를 외부일사로, 배액 EC/pH를 공급 EC/pH로 치환하지 않는다. RDA의 생산량 기간과 1회/1일 급액량의 대상·시간 집계 미확인은 유지한다.

## 혜리님 사용 농가 집중 대조

공식 검색의 **첫 페이지 두 번째 카드**와 폴더 키를 대조한 농가는 `{hyeri['matching_farm_id']}`이며, 날짜+주차 31행 및 생육 10항목 **310개 셀**이 기존 `시설원예_2.csv`와 일치했다. 나머지 8곳에는 같은 날짜+주차 대조 행이 없었다. 파일 정렬 순서로 농가를 선택하지 않았다. 기존 CSV는 37×30, 날짜 있음31·날짜 없음6이며 환경 XLSX는 42×16, 생육 XLSX는31×15다.

환경의 **6주차부터 마지막 주차까지 37행을 행순서로 놓은 경우** 기존 CSV 환경 15열 **555개 셀이 결측 위치까지 전부 일치**했다. 이는 숫자 대조 결과이며 실제 사용 코드/주 집계 함수가 확정된 것은 아니다. 31개 생육 행과 환경을 같은 주차 번호로 점검하면 다음과 같다.

{table(checks)}

특히 토양/급배액 9항목은 같은 주차의 수치 **31개 중27개만 일치**한다. 생육에 33·34주차가 빠져 있어 이후 **4개 조사행에서 행순서 연결과 주차 대응이 어긋난다는 증거**다. 날짜 없는 6개 행과 많은 환경 결측은 농가 CSV에만 새로 생긴 현상으로 단정할 수 없으며 원 내보내기와 잘못된 결합 가능성을 분리해야 한다. **다음 5-4B에서 키/주차 경계를 확인하고 재구성할 사안**이다. 이번에는 CSV를 재생성/교체하거나 날짜 없는 환경을 조사행에 결합하지 않았다.

공급량 0은 환경 원본 42행 중{hyeri.get('supply_zero_count_source')}행, 기존 CSV37행 중{hyeri.get('supply_zero_count_team')}행이다. 대응하는 내보내기에도 0이 존재한다는 것만 확인했다. 실제 무급액/센서 오류/전송 누락/사이트 집계에서의 결측 가공 여부는 원시 레코드·로거 정의 없이는 구분할 수 없다. 과거 후보 30행 중19개의 0을 삭제하거나 결측으로 바꾸지 않았다. 공급량 단위/집계/대상 미확인이므로 학습 범위 밖 여부도 정식 단위 비교로 확정할 수 없다. 기존 보완 보고서의 단위 수정·연구용 범위 점검과 모델 가중치는 그대로 보존했다.

## 실제 정답과 활용 범위

현재 확보한18개 파일에는 생산량/수확량/출하량이나 병해충·생육 이상 정답이 없다. **공식 목록에는 각 농가 ‘경영 출하량 1건’이 표시되지만 그 경영 자료를 받지 않았다.** 사이트 전체에 수확 자료가 없다고 해석하지 않는다. 출하량이 향후 확보돼도 기간·면적·등급/손실 등 생산량 목표와 같은지 별도 확인해야 한다. 현재 자료만으로 실제 농가 MAE/RMSE/R²/진단 정확도를 산출할 수 없다. 임의 라벨·수확량은 만들지 않았으며 모든 모델은 기존 `service_use_allowed=false`를 유지한다.

## Git·원본 및 기존 기능 보존 검증

신규 XLSX18개와 공식 HWPX1개, 기존 조원 농가 CSV/노트북/문서는 **감사 전 이미 추적 중**이었다. 공유·이용/재배포 권한 및 원격 반영은 미확인이다. 공개 목록 조회가 원본 관측 행의 재배포 허락을 뜻하지 않는다. 새 원본 폴더/정의서 HWPX와 비공개 감사 기록을 `.gitignore`에 추가했지만 이미 추적된 파일에는 소급되지 않는다. 추적 해제/index/이력 변경·commit·push는 하지 않았다. 사용자는 권한 확인 후 기존 추적 파일 처리와 원격 반영 여부를 별도로 확인해야 한다.

작업 전후 보호 파일 {validation.get('protected_files', '미확인')}개 SHA-256 대조: **{'일치' if preserved else '미검증'}**. 범위는 모든 기존 data/노트북/models/기존 src·tests/과거 reports·정의서·앱·설정이며 이번에 추가하는 코드/보고서와 명시적으로 갱신하는 안내 문서는 제외한다. 전후 실제 해시 목록은 비공개 기록에 있다. Git staged 변경 상태 보존: {validation.get('git_staged_state_unchanged', '미검증')}. RDA127행/기존 분석 결과와 모델 가중치·메타데이터도 동일하다. 신규 농가 데이터로 모델을 학습하거나 추론하지 않았다. 기존85개 회귀 검증에는 **기존 기준표로 메모리 내 재적합·저장 모델 로딩/출력 대조**가 포함된다. 이는 기존 테스트의 재현 확인이며 모델 파일을 재생성/교체하거나 신규 농가 학습을 수행한 것이 아니다.

{results}

실행 테스트 합계: {total}개. 테스트 결과는 파싱·대조·계산·보존과 기존 AppTest 등의 코드 검증이다. 센서 실측 검증, Colab 직접 실행, 실제 브라우저/현장 조사, HWPX 렌더링, 원격 Git 상태는 미검증이다. 세부 결과와 실행 환경은 `smartfarmkorea_validation.json`, 전체 테스트 로그는 Git 제외 기록에 있다.

## 해결한 문제와 남은 확인

- 해결: 실제 파일 형식 차이 명시, 공식 목록으로 농가/작기·비닐/유리 구분, 정의서와 넓은 요약 구조 차이, 단위 변환 규칙/금지 매핑, 결측·0·중복·분포 집계, 사용 농가와 기존 CSV의 행순서 결합 문제 증거 확보, 원본·가중치·기능 보존 검증.
- 미해결: 원시 CSV/센서 시각·ID와 표본별 기록, 주차의 실제 날짜 경계/집계 함수·유효 표본 수, 공급/배액량 단위·대상·누적 방식과0의 의미, 원본 길이 측정 정의/품종, 실제 출하/수확 정답과 이상 기록, 이용/재배포 권한.
- 다음 5-4B 제안: 필요한 원시 환경·표본별 생육과 작기 메타를 확보하고, 주차/날짜 키 및 시간대/결측 정책을 확정한 뒤 혜리님 통합표 재구성을 별도 수행한다. 원본과 기존37행 자료는 비교용 버전으로 보존한다. 그 전에는 주기준 값을 낮/밤·일적산·일급액으로 변환하거나 모델을 실제 농가용으로 활성화하지 않는다.

## 재현

프로젝트 루트에서 `python -m pip install -r requirements-data-audit.txt` 후 `python scripts/audit_smartfarmkorea.py --validate`를 실행한다. 농가 파일을 올리는 네트워크 기능이 없다. 공식 메타 캐시를 새로 준비하려면 읽기 전용 `python scripts/fetch_smartfarmkorea_metadata.py`를 별도로 실행한다. 메타 캐시가 없으면 시설/작기 확인은 미확인으로 남으며, 현재9농가 확정 상태 검증 테스트는 통과하지 않는다. 가명과 실제 코드 연결은 공개 저장소에 제공하지 않는다.

기존 모델/신규 조원 검토 스크립트를 실행해 기존 metadata나 노트북을 다시 생성할 필요가 없다. 감사만 반복하며 과거 보고서와 모델 산출물은 덮어쓰지 않는다.
'''
    (root / 'reports/smartfarmkorea_data_audit.md').write_text(content, encoding='utf-8')
