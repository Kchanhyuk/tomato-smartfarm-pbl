# 연구용 모델 및 분석 산출물 — 5-4

생성: `python scripts/build_model_artifacts.py --validate`. 버전은 `0.1.0-research`이다. 데이터는 기존 농촌진흥청 기준표이며 실제 농가 학습 자료가 아니다. 모든 산출물은 `service_use_allowed=false`, 모델3의 운영 기본 변형은 null이다. 실제 앱은 이 폴더를 자동으로 로드하지 않는다.

| 경로 | 내용 | 상태 |
|---|---|---|
| `environmental_factors/analysis.json` | 외부/조건 내 회귀계수·1SD·SE·p·CI·VIF·LOCO·민감도·방법/한계 | validation_pending |
| `environmental_factors/*.csv` | 전체 외부 계수, 조건 내 계수, VIF, 민감도, 조건 중심화 LOCO 값, 분석 입력 기준표 | 기준표 전체 분석, 농가별 인과효과/예측 아님 |
| `yield_prediction/model.joblib` | 수치 입력/순서 검증 + 원래 최종 3변수 LinearRegression | research_only |
| `yield_prediction/coefficients.json` | 절편/계수/식/변수 순서/단위, 절단 없음 | 연구용 회귀식 |
| `yield_prediction/evaluation.json` | 기존 무작위 평가·그룹·중첩 검증 및 기준선 분리 | 현장 성능 아님 |
| `growth_diagnosis/original_condition_centering/` | 기존 조건 평균 중심화 + 중앙값 대체 + RF Pipeline 및 고정 참조 통계 | research_only |
| `growth_diagnosis/fixed_stage_centering/` | 학습 시기 평균 고정 + 중앙값 대체 + RF Pipeline 및 고정 참조 통계 | research_only, 별도 민감도 실험 |
| `growth_diagnosis/stage_growth_reference_stats.csv` | 생산량 상위 기준 행의 시기별 생육 count/mean/std/단위 | 진단 규칙·적정 범위가 아님 |
| `growth_diagnosis/evaluation.json` | 원 전처리 대리 평가 및 추가 고정 평균 실험 | 실제 정상/부진 관측 성능 아님 |
| 각 `metadata.json` | 출처/원본·수정 노트북·코드·데이터 해시, 환경, 입력/출력, 상태, 제한, 파일 해시 | 운영 승인과 별개 |
| 각 `training_reference.csv` | 실제 사용한 기준표/선택 행 또는 대리 라벨 학습 입력 | 농가 자료 아님. reference_id는 기준 행 식별자 |
| `artifact_manifest.json` | 생성한 파일 27개의 버전/모델/변형/생성 방법/해시 카탈로그 | 임의 추가 파일은 자동 등록하지 않음 |

각 파일의 출처와 의미는 같은 모델/변형의 metadata에 연결된다. 공유 생육 CSV·평가는 상위 growth_diagnosis/metadata.json을 따른다. metadata 자체의 해시는 상위 카탈로그, 카탈로그의 해시는 `reports/model_storage/build.json`에 둔다. 순환 자기 해시를 만들지 않는다.

## 로드와 검증

프로젝트 루트에서 `src.artifacts.runtime.load_analysis`는 해시를 확인한 JSON만 읽는다. `load_internal_model`은 미리 등록한 내부 모델 식별자/변형만 받고 `allow_research=True`를 명시해야 한다. 모델3은 변형을 지정하지 않으면 거부한다. 사용자 업로드 모델이나 임의 파일 경로를 받는 기능은 없다.

joblib는 신뢰하는 프로젝트 내부 생성물만 읽는다. 카탈로그 해시는 파일 일치 확인용이며 외부 산출물의 신뢰를 증명하지 않는다. Python 주·부 버전과 scikit-learn/NumPy/pandas/joblib의 기록 버전이 다르면 로더가 거부한다. 다른 환경에서는 의존성을 맞추거나 해당 환경에서 생성 스크립트를 다시 실행한다.

모델2의 입력 열은 `irrigation_daily`, `stem_diameter`, `inflorescence_height` 순서로 내부에서 정렬된다. 쉼표 숫자는 기존 파서로 처리하고 필수 결측/무한 값은 거부한다. 임의 보간·0 대체·0 절단은 없다. 학습 관측 범위는 적정/허용 범위가 아니다.

모델3은 14개 수치 열(결측 값은 허용)과 명시적인 `condition_id` 또는 `stage_id`를 요구한다. 학습 시 저장한 평균만 적용하고 학습 중앙값으로 수치 결측을 대체한다. 미지원 참조는 거부하며 최근접/월 추정/다른 변형 자동 대체를 하지 않는다. 조건 평균 방식은 고정 참조로 단일 행 변환이 가능하지만 기존 검증의 보류 집단 정보 사용 문제를 해결한 것은 아니다. 고정 시기 실험도 다른 표현이므로 운영용으로 채택하지 않았다.

검증 기록: `reports/model_storage_validation.md`, `reports/model_storage/build.json`, `test_results.json/.txt`, `preserved_files.json`. 기존 데이터·노트북·과거 검증 결과는 보존한다. Colab 직접 실행/현장 검증/웹 연동은 미실행이다.
