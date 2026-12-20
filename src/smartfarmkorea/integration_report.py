"""5-4B 공개 보고서: 집계만 표시하고 개별 조사 날짜/측정값/식별키는 제외한다."""
from pathlib import Path
import pandas as pd

from .report import table


def write_integration_report(root, summary, validation):
    root = Path(root)
    replay = summary['row_order_reproduction']
    full = summary['row_order_without_trimming']
    candidate = summary['week_number_candidate']
    methods = pd.DataFrame([
        dict(방식='앞부분 제외 없는 행순서', 결과행=full['output_rows'], 대조행=full['existing_rows_compared'],
             환경일치행=full['environmental_equal_rows'], 환경불일치행=full['environmental_different_rows'],
             결측포함일치셀=full['environment_equal_including_missing'], 불일치셀=full['environment_different_cells'], 상태='재현 가설; 의미 확인 없음'),
        dict(방식='생육 첫 주차 이전 환경 제외+행순서', 결과행=replay['output_rows'], 대조행=replay['existing_rows_compared'],
             환경일치행=replay['environmental_equal_rows'], 환경불일치행=replay['environmental_different_rows'],
             결측포함일치셀=replay['environment_equal_including_missing'], 불일치셀=replay['environment_different_cells'], 상태='기존 CSV 수치/결측 재현; 타당성 미확정'),
        dict(방식='동일 주차 번호 연구 후보', 결과행=candidate['output_rows'], 대조행=candidate['existing_rows_compared'],
             환경일치행=candidate['environmental_equal_rows'], 환경불일치행=candidate['environmental_different_rows'],
             결측포함일치셀=candidate['environment_equal_including_missing'], 불일치셀=candidate['environment_different_cells'], 상태='동일 주차 정의 미확인 가설'),
        *[dict(방식=name, 결과행='미산출', 대조행='미산출', 환경일치행='미산출', 환경불일치행='미산출', 결측포함일치셀='미산출', 불일치셀='미산출', 상태=status)
          for name, status in [('동일 주차 검증 결합', summary['blocked_strategies']['same_week']),
             ('동일 날짜', summary['blocked_strategies']['same_date']), ('조사일 포함 환경 주간', summary['blocked_strategies']['survey_period']),
             ('확정 작기 기준 주차', summary['blocked_strategies']['cycle_week'])]]])
    variable = pd.DataFrame([dict(환경변수=k, 동일주차번호일치=v['equal_including_missing'],
                                  양쪽결측=v['both_missing'], 불일치=v['different'])
                              for k, v in candidate['per_variable'].items()])
    tests = validation.get('tests', [])
    test_table = table(pd.DataFrame(tests)) if tests else '자동 테스트 미실행 (--validate 필요)'
    model = summary['model_input_reviews']['research_week_number_candidate']
    input_table = table(pd.DataFrame(model['variables'])[['variable', 'rows', 'missing', 'zero_count',
                                                        'unit_status', 'below_training', 'above_training', 'outside_training']])
    protected = validation.get('protected_files', '미확인')
    text = f'''# 5-4B 환경·생육 통합 생성 과정 재현 및 검증

검토일: 2026-12-19. 5-4A에서 특정한 **검색 첫 페이지 두 번째 농가(가명 {summary['target']}) 한 곳만** 검토했다. 가명은 폴더 정렬 순서로 부여했으므로 F02가 ‘사이트 두 번째 농가’가 아니다. 다른8농가/유리 온실의 통합은 수행하지 않았다. 원본·기존 CSV·노트북·모델/metadata·UI 및 5-4A 기록을 보존한다.

## 원본·식별·시간 구조 재확인

환경 XLSX {summary['environment_rows']}행/16열, 생육 XLSX {summary['growth_rows']}행/15열, 기존 CSV {summary['existing_csv_rows']}행/{summary['existing_csv_columns']}열이다. 5-4A의 source manifest/원본 SHA-256와 공식 메타데이터 스냅샷 해시를 재검증하고, 두 파일의 폴더·공식 농가 코드·작기번호·품목코드를 같은 공식 두 번째 카드와 대조했다. 비닐/토마토 맥락은 확인했으나 완숙 품종 및 **본문 레코드 자체의 농가·작기 키**는 여전히 없다. 식별 검증 범위는 `official_metadata_and_folder_only`로 명시했다.

생육에는 조사일·주차가 있고 환경에는 `01주차`~`42주차`만 있다. **주차의 시작일/요일/산정 기준, 환경 집계 시작·종료일/집계 함수/시간대는 미확인**이다. 공식 HWPX의 원시 생육 스키마에 주차가 있다는 것만으로 환경 요약과 같은 정의라고 확정하지 않았다. 날짜 없는 환경 주차를 조사일이나 ISO 주차로 바꾸지 않고, 정식일/작기 시작일도 추정 생성하지 않았다. 2024작기가2025년 조사를 포함하는 것은 날짜 오류로 취급하지 않는다.

원 변수·기재 단위·공식 후보 단위는 5-4A 매핑/품질표와 동일하다. 생육 길이 mm는 헤더/공식 정의서가 일치하며, 환경 단위는 헤더 미기재다. 공급량·배액량·수분함량·양액수온의 단위/대상/집계는 확정하지 않는다. SKIP/중복/빈 헤더는 보조 열로 보존하고 의미를 재정의하지 않았다.

## 결합 방식별 실제 재현/대조

{table(methods)}

환경 셀 일치는 수치 일치와 **양쪽 결측 일치**를 포함한다. XLSX 빈 문자열과 CSV 읽기 결과의 NaN은 비교 시에만 같은 결측으로 판단했다. 원문/원 수치를 덮어쓰거나 결측을 채우지 않았다. ‘미산출’은 검증 자료가 없어 결합하지 않았다는 뜻으로, 일치0개라는 결과가 아니다.

- 제외 없는 행순서: 생육31과 환경42를 인덱스 순서로 놓아42행. 기존37행 위치 대조에서 환경 {full['environment_equal_observed']}개 관측값과{full['environment_both_missing']}개 양쪽 결측만 일치하며, 추가 환경5행이 남는다.
- 기존 방식 재현: 환경에서 **생육 첫 주차인6 이전5행을 제외**하고 남은37행과 생육31행을 인덱스 순서로 결합하면 **기존 CSV의30열·37행 전체가 일치**한다. 환경은 {replay['environment_equal_observed']}개 관측값과{replay['environment_both_missing']}개 양쪽 결측, 합계555개가 일치한다. 이름 없는 열/보조 열·원 CSV의 중복/빈 헤더도 재현본에 보존했다. 파일 바이트/인코딩의 완전 복제가 아니라 값/결측/헤더 수준 재현이다. 앞5행의 생육 대응이 없다는 이유만으로 실제 분석에서 버려야 한다고 판단하지 않는다.
- 같은 주차 번호 연구 후보: 생육31행이 환경과 일대일 연결되고 환경11행은 별도 남는다. 생육에 대응 없는 주차는1~5,33~34,39~42다. 주차 정의가 같다는 **가정만을 검사한 후보**로, 검증 완료 통합표나 운영 기본값으로 취급하지 않는다. 기존 CSV 중 날짜 없는6행은 조사 키 대조에서 제외하고 별도 보존했다.
- 동일 날짜/조사일이 속한 주간/작기 기준 주차: 환경 날짜·기간·주차 시작 기준이 없으므로 결합하지 않았다. 가상의 기간/날짜/정식일을 만들지 않았다. 공통 API는 기간 조인을 아직 지원하지 않으며 자료 확보 후 별도 구현/검증이 필요하다.

가장 비슷하게 기존 CSV를 재현한 방식이 올바른 결합 방식이라는 뜻은 아니다. 실제 작성 코드·환경 집계 과정은 미확보로, **“재현 가능한 동등 생성 절차”와 “실제 사용 절차 확인”을 구분**한다.

## 환경 불일치 조사4행의 원인 분석

생육의33·34주차가 빠져 있으나 환경에는 두 주차가 존재한다. 이후4개 조사행에서는 행순서 연결의 환경 주차 번호가 생육 주차보다 **2칸 작다**. 같은 주차 번호 후보와9개 토양/급배액 항목씩, 총36개 관측값이 다르다. 원본 측정값은 비교 전에 단위 변환하지 않았으므로 이번 차이는 **같은 열의 서로 다른 원본 행 선택**으로 재현되며 이름/단위 변환 차이가 원인이 아니다.

{table(variable)}

해당 날짜·주차·기존값/후보값·원 단위 차이·원본 행 번호는 Git 제외 `mismatched_investigations.csv`, `difference_cells.csv`에 있다. 원본 환경 집계 기간이 없어 실제 며칠/몇 주의 시간 차이인지, 어느 환경 기간이 해당 조사의 정답인지까지 확정할 수 없다. 같은 주차 번호에서도 양쪽 모두 결측인 항목은 같은 관측을 사용했다는 증거가 아니다. 원본 키의 중복 결합은 발생하지 않았다.

기존 날짜 없는6행은 **재현 절차에서는** 환경37행/생육31행의 길이 차이로 생긴 환경 전용 꼬리다. 원 환경 파일 자체에도 달력 날짜가 없으므로 이6행에 날짜를 채우지 않았다. 실제 담당자 코드가 이 절차였는지는 미확인이다.

## 공통 통합 함수와 상태

`src/smartfarmkorea/integration.py`는 식별 맥락·원본 행/해시/경로 추적, 날짜/양의 정수 주차 검증, 키 중복/다대다 차단, 결측 키 간 결합 금지, 미결합 자료 보존을 제공한다. `integrate_sources`의 기본 전략은None이다. 같은 주차의 두 정의 식별자와 확인 근거가 같아야 `same_week`를 허용하고, 작기 기준은 시작/경계 근거도 요구한다. 동일 날짜 역시 날짜 의미/시간대 근거와 실제 환경 날짜가 필요하다. 행순서 재현과 주차 번호 후보는 별도의 연구 API로 분리했다.

현재 확정 통합 상태는 **{summary['confirmed_status']}**, 확정 행0개다. `confirmed_integration.csv`는 상태와 함께 제공하는 헤더만 있는 파일이며 사용할 최종 통합표가 아니다. 원본 생육31/환경42행은 검토 대기로 모두 보존한다. 후보31행과 미결합 환경11행은 별도 파일이다. 모든 출력의 service_use_allowed는false다.

미래 예측에는 같은 주차 번호를 연결했다는 사실만으로 누출을 막을 수 없다. 주 전체 환경 평균에 조사일 이후 값이 들어갈 수 있으며, 측정 종료 후 집계 자료가 실제로 이용 가능해지는 시각도 필요하다. 코드의 예측용 검사는 **확인된 기간 근거·시간대·환경 집계 시작/종료·자료 이용 가능 시각·예측 시점**을 요구하고, 종료/이용 가능 시각이 예측 뒤이거나 시각 순서가 잘못되면 차단한다. 현재 실자료에는 이 정보가 없어 실제 누출 부재는 미검증이다. 합성 테스트로 차단 동작만 확인하며 이를 실제 예측/성능 검증으로 해석하지 않는다.

## 단위 변환과 모델 입력 검토

원 `growth__생장길이(mm)`·`growth__화방높이(mm)`·`growth__줄기직경(mm)`를 남기고 별도 변수로 각각 /10→cm, /10→cm, mm유지를 적용했다. `conversion_version=sfk_integration_mm_to_cm_v1`과 단위를 열로 기록하고 재호출/CSV 재읽기에서도 원값과 결과값을 대조해 중복 변환/변조를 차단한다. 공급량은 **원 수치/0 그대로** `supply_amount_unconfirmed`로 두며 irrigation_daily로 자동 매핑하지 않는다. 선택된 조사행을 임의 제외하거나 화방높이0을 결측으로 바꾸지 않았다.

수확량 모델 입력 순서는 `irrigation_daily → stem_diameter → inflorescence_height`다. 후보31행 전체의 검토:

{input_table}

화방높이는0을 포함한31행에서 학습 하한 밖1/상한 밖7로 총8개다. 과거 보완 보고서의7개는 **화방높이0을 제외한 담당자 규칙30행** 대상이므로 분석 대상 차이를 구분해야 한다. 이번에는0도 보존한다. 범위 초과는 수치적 외삽 주의이며 실제 생육 이상 판정이 아니다. 공급량 단위/집계가 없어 학습 급액량 범위 초과 개수는null로 남겼다. 기존 재현37행에서는 생육6행이 결측이며, 후보31행에서는 생육 필수값 결측은 없지만 공급량 기준/시간 의미가 미확인이라 입력 준비 완료가 아니다.

모델 metadata의 순서·범위·단위만 읽었다. **농가 예측/성능 지표/진단은 생성하지 않았고 모델 재학습·가중치/metadata 변경·서비스 활성화를 하지 않았다.** 기존102개 테스트에는 기존 기준표의 메모리 내 재적합/저장 모델 로딩·일치 검증이 포함되지만 새 농가 학습이나 모델 파일 재생성은 아니다.

## 파일·Git·검증

공개 추가 파일: `src/smartfarmkorea/integration.py`, `integration_review.py`, `integration_report.py`, `scripts/reproduce_smartfarmkorea_integration.py`, `tests/smartfarmkorea_integration_checks.py`, 이 보고서와JSON, `docs/smartfarmkorea_integration_guide.md`, Colab 호환 `notebooks/model_integration/05_environment_growth_integration.ipynb`. 기존 AGENTS/README/개발 로드맵에는 이번 단계 이력만 추가했다. 기존 `.gitignore`의 `reports/smartfarmkorea_private/` 제외 규칙을 재사용했다.

개별 행/식별키/원본 경로는 모두 `reports/smartfarmkorea_private/integration_5_4B/` 아래에 있다. 실제 파일 목록과 생성물 해시는 그 안의`artifacts.json`, 출처는`sources.json`을 본다. 원본은 이미 Git 추적 중인 상태를 그대로 유지하며 권한/원격 반영은 여전히 미확인이다. index·추적 파일 목록·기존 Git 이력/commit/push는 변경하지 않았다.

보호 파일 {protected}개 전후 해시: {validation.get('preserved_unchanged', '미검증')}. 모든 모델 서비스 허용false: {validation.get('service_use_allowed_all_false', '미검증')}. Git index/추적 상태 보존: {validation.get('git_state_unchanged', '미검증')}.

{test_table}

자동 테스트 합계 {sum(t['tests'] for t in tests)}개. 새 노트북 로컬 실행: {validation.get('notebook_execution', '미실행')}. 실제 Colab·브라우저/현장·원시 센서/표본 검증·실제 농가 예측 성능은 미검증이다. 과거 보고서·기존 분석/노트북·UI·기준 CSV·모델 가중치/metadata와 나머지 농가 원본은 해시로 보호했다.

## 실행 및 다음 확인

프로젝트 루트에서 `python -m pip install -r requirements-data-audit.txt` 후 `python scripts/reproduce_smartfarmkorea_integration.py --validate --execute-notebook`. 온라인 조회 없이5-4A의 비공개 출처 캐시와 대상 원본만 사용한다. 로컬/Colab 준비 절차는 `docs/smartfarmkorea_integration_guide.md` 참조.

주차/집계 시작·끝/시간대/표본 유효 수·집계 함수와 공급량 단위/분모·누적/0 의미, 실제 수확·출하 정답이 더 필요하다. 담당자에게 실제 생성 코드와 사이트의 주기준 집계 정의를 확인한 후 통합 전략을 승인해야 한다. **검증된 최종 통합 데이터는 아직 없으며 5-4C 이후·모델 연결·다른 농가 통합은 진행하지 않았다.**
'''
    (root / 'reports/smartfarmkorea_integration_validation.md').write_text(text, encoding='utf-8')
