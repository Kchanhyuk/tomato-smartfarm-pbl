# Colab 테스트 원본 검색 호환성 수정

## 원인과 변경

`tests/test_benchmark.py`의 두 테스트는 `glob("*.CSV")`로 원본을 찾았다. 이 패턴은 Windows와 달리 Linux/Colab에서 소문자 `.csv` 또는 혼합 대소문자 `.CsV`를 찾지 못한다. glob 패턴 자체에는 한글이 없어 NFD만으로 이 검색이 실패하는 것은 아니지만, 후속 결과 대조에서도 실제 source_file의 NFC/NFD 표기 차이를 고려해야 한다.

- 테스트의 원본 경로 목록은 `preprocess`가 반환한 manifest의 실제 source_file에서 구성한다. 이 검색은 이미 NFC 판별 및 확장자 대소문자 독립 처리를 적용한다.
- 경로 목록이 6개인지, 실제 파일이 존재하는지 즉시 검사한다. 빈 목록을 무시하거나 테스트를 건너뛰지 않는다.
- 결과 대조용 source_file 키만 NFC와 소문자 확장자로 맞춘다. 실제 경로·파일명·manifest 및 저장 데이터는 변경하지 않는다. 나머지 모든 값과 원문·행 순서·ID·해시는 계속 대조한다.
- Unicode 파일명 테스트를 NFC/NFD/혼합 × `.CSV`/`.csv`/`.CsV`/혼합의 12가지 조합으로 확장했다. 테스트 메서드 19개는 유지했다.
- `scripts/audit_outputs.py`에도 남아 있던 같은 glob 검색을 manifest 기반 실제 경로로 변경했다.
- `src/` 분석 코드와 `.ipynb`는 수정하지 않았다.

## 실행 결과

로컬 기본 원본에서 기존 전체 테스트 **19개 통과**, 실패·오류·skip 없음.

`python -B scripts/verify_filename_compatibility.py`로 아래 각 환경을 임시 원본 프로젝트로 구성하고 **전체 19개 테스트**를 실행했다. 원본을 읽어 바이트 복사했고 실제 파일은 이름을 바꾸거나 수정하지 않았다. 상위 임시 프로젝트 폴더도 NFD 이름이다.

| 원본 파일명 환경 | 전체 테스트 수 | 실패 | 오류 |
|---|---:|---:|---:|
| NFC + `.CSV` | 19 | 0 | 0 |
| NFC + `.csv` | 19 | 0 | 0 |
| NFD + `.CSV` | 19 | 0 | 0 |
| NFD + `.csv` | 19 | 0 | 0 |
| NFD + 대소문자 혼합 확장자 | 19 | 0 | 0 |
| NFC/NFD 혼합 + 대소문자 혼합 확장자 | 19 | 0 | 0 |

검증 실행 환경은 Windows이다. `*.CSV` glob에 대소문자를 구분하는 검색을 적용해 Linux와 같은 조건을 확인했다. 특히 NFD+소문자 확장자 환경에서는 이 glob이 0개를 반환하는 조건에서도 수정된 전체 테스트가 통과했다. 실제 Google Drive/Colab 서비스 또는 Linux 커널에서 직접 실행한 것은 아니다.

실행 로그: `reports/filename_compatibility_tests.txt`. 환경별 결과와 원본 SHA-256: `reports/filename_compatibility_tests.json`.

## 데이터 보존과 회귀 검증

- 원본 6개와 기존 처리 CSV는 실행 전후 바이트가 동일하다.
- 임시 원본 및 기존 처리 결과의 복사본도 테스트 전후 바이트가 동일하다.
- 각 테스트 환경에서 127행, 결측 26셀, 2,159개 원문 셀/변환값/해시 대조를 포함한 기존 검증을 모두 실행했다.
- 기존 처리 결과를 새 함수로 재생성해 기대값으로 사용하지 않고 저장되어 있던 처리 CSV와 대조했다. 파일명의 Unicode 표현과 확장자 표기만 대조용 키에서 통일하며 데이터 값과 해시는 그대로 비교한다.
- 원본 데이터·기존 분석 결과·노트북·분석 함수 변경 없음. 테스트 삭제·skip·예외 무시 없음. 커밋·push 없음.

## Google Drive 교체

필수: `tests/test_benchmark.py`.

보조 도구를 동기화하려면 `scripts/audit_outputs.py`와 새 `scripts/verify_filename_compatibility.py`도 복사한다. 보고서 3개는 선택 사항이다. `src/benchmark.py`는 이전 NFC 수정 버전을 유지한다. 이번에 노트북·원본 CSV를 교체하거나 이름을 바꿀 필요는 없다.

Colab의 런타임/세션을 다시 시작한 후 `03_reference_comparison.ipynb`를 설정 셀부터 실행한다. 이전 단계에서 01/02를 완료했고 처리 결과가 존재한다면 원본 전처리와 EDA를 다시 실행할 필요는 없다.
