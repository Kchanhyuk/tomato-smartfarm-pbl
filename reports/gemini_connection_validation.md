# 7단계 Gemini 연결 오류 진단·요청 보완

## 확인한 사실과 미확인 원인

사용자는 전용 프로젝트 생성·API키·AI Studio Free등급·환경변수/외부 동의 버튼을 확인했고 두 모델 요청에서 같은 ‘모델/요청 미지원’ 문구를 보고했다. 이는 사용자 PC 확인 기록이다. Codex는 해당 계정/무료 설정·실패한 실제 HTTP 응답을 직접 확인하지 않았다.

코드상 **HTTP400과404를 같은 문구로 합치던 오류 분류 문제가 확인됐다.** 따라서 기존 화면만으로 모델 미지원과 잘못된 요청 형식을 구분할 수 없었다. 이 문제를 수정하고 실제 서버 오류를 안전하게 분리하는 단계별 진단을 추가했다. **실제 실패의 근본 원인이 특정 옵션/모델/키라고 확정하지 않는다.** 사용자 PC에서 아래 진단을 실행한 결과가 필요하다.

2026-12-20 [공식 모델3.5 Flash-Lite](https://aistudio.google.com/docs/models/gemini-3.5-flash-lite), [모델3.8 Flash](https://aistudio.google.com/docs/models/gemini-3.8-flash), [SDK generate_content 예](https://googleapis.github.io/python-genai/#generate-content), [구조화 출력](https://aistudio.google.com/docs/structured-output), [오류 안내](https://aistudio.google.com/docs/troubleshooting)를 확인했다. 정확한 ID는 기존의 `gemini-3.5-flash-lite`/`gemini-3.8-flash`이며 SDK에 `models.generate_content` 사용 예가 있다. 최신 시작 안내가 Interactions를 소개한다는 사실을 generateContent의 미지원 근거로 삼거나 API를 임의 교체하지 않았다.

설치 환경은 Python3.12.14 가상환경·google-genai2.34.0이다. SDK 생성자/JSON스키마/목록 조회·자동 continuation 설정을 확인했다. **네트워크를 차단한 MockTransport**로 기존 SDK 요청을 직렬화해 `/v1beta/models/gemini-3.5-flash-lite:generateContent` 경로와 요청 필드를 확인했다. 이 오프라인 검사는 실제 계정의 접근/요청 수락을 증명하지 않는다. 이 Codex 프로세스에는 사용자 PowerShell의 키/설정이 전달되어 있지 않았으며, 이를 사용자 PC 설정 부재로 해석하지 않는다.

## 수정 내용

- 오류를400 요청 형식/옵션,404 모델/엔드포인트,400 키 오류(API_KEY_INVALID/EXPIRED)·사전조건,401/403 인증·권한,429 한도,서버·네트워크·timeout,HTTP200 빈 응답으로 분리했다. SDK 요청 검증과 응답/출처 검증도 구분한다.
- SDK APIError의 code/status와 ErrorInfo/BadRequest에서 허용한 사유 코드·요청 필드명만 추출한다. 오류 message/description/metadata/헤더/URL/키/사용자 경로는 출력하지 않는다. CLI 잘못된 인자에 키를 붙여넣어도 argparse가 값을 재출력하지 않도록 했다.
- JSON Schema를 object/required/array/string enum의 최소 구성으로 줄였다.1~4개/중복/추가 필드/실제 근거ID 검증은 기존 로컬 validator에서 계속 엄격하게 수행한다. 불필요한 temperature0 강제를 제거했다. 이 옵션들을 실제400의 원인으로 확정하지 않는다.
- SDK2.34.0은 continuation이 기본 활성인 코드가 있어 별도 사용자 동의 없이 후속 요청이 발생하지 않도록 `automatic_continuation=False`를 명시했다. HTTP 재시도는 최초1회뿐이고 도구/자동 함수 호출은 계속 비활성이다. Developer API/고정 공식 호스트/v1beta를 유지하며 유료 검색/서비스·모델/API 자동 전환은 없다.
- 모델명 공백/`models/`접두사와 키의 주변 공백을 정규화하고 env가 secrets보다 우선하는 규칙을 유지했다. 다른 GOOGLE_API_KEY나 Vertex/Enterprise 환경변수가 있어도 명시적 Developer클라이언트/GEMINI키를 사용한다. 모델/요청 프로필·SDK/API방식과 최근 실제 요청 모델/성공·정제된 실패 상태를 화면에 표시한다.
- 요청 프로필 버전을 바꿔 이전 오류 캐시와 분리했다. 사용자 관찰RPM을 고려해 Flash13초/Lite6초의 로컬 간격을 사용한다. 이는 실제 프로젝트의 무료 한도 보장이 아니다. 사용자 화면의 Lite15RPM/250KTPM/500RPD,Flash5RPM/250KTPM/20RPD는 사용자 관찰로 기록하며 코드에 영구적인 Google 무료한도로 확정하지 않았다.
- SDK/HTTP 자식 디버그 로그를 호출 구간에 차단·복원하고 동시 로그 상태 변경을 잠금으로 보호했다. 키를 화면/결과/로그에 저장하지 않는다.

## 안전한 진단 도구

`scripts/diagnose_gemini.py` 기본 실행은 키 존재/설정 출처, 모델, 플래그,SDK/Python/가상환경·요청 방식만 검사하며 **외부0회**다. 프로젝트 `.streamlit/secrets.toml`만 읽고 사용자 홈의 Streamlit 전역secrets는 읽지 않는다는 점을 출력한다. 실제 값·키 지문/길이·프로젝트ID·개인 경로를 출력하지 않는다. 모델 값이 허용 목록 밖이면 그 값도 감춘다.

외부는 사용자의 `--allow-network`와 단계 선택, 키/활성/무료 확인을 모두 요구한다. 임의 농가·문헌 본문·채팅/연구를 읽거나 전송하지 않고 고정 비민감 테스트만 사용한다.

| 단계 | 수행/확인 | 출력하지 않는 내용 |
|---|---|---|
| models | base모델 카탈로그 첫 페이지·지원 기능; 선택 모델이 없으면 그 ID만 get | tuned모델 식별자/표시명/키/비공개 메타데이터 |
| text | 고정 일반 테스트 → 텍스트 유무 | 응답 원문 |
| json | 고정 `{ok:true}` 테스트 → JSON 검증 | 응답 원문 |
| chatbot | 동일 sdk_generate/프롬프트·스키마,공개 서지 fixture → 실제ID 검증 | 농가/문헌 본문/연구·응답 원문 |

목록에 보인다는 사실과 생성 권한은 다르므로 live_model_access_verified는 생성 단계 성공 때만true다. 무료 등급을 실제 확인했다는 플래그는 자동으로true로 바꾸지 않는다. `--model`은 해당 진단만 명시적으로 선택하며 두 허용 무료 모델 밖 생성은 차단한다. 목록에 다른 유료 base모델이 있어도 그것으로 생성하지 않는다. 인증/권한/429는 후속 단계를 보류하며 자동 모델 변경/결제 설정은 없다.

## 사용자 PC 실행 명령

키/플래그를 설정한 같은 PowerShell에서 실행한다. 실행 중이던 Streamlit은 종료 후 같은 터미널에서 재시작해야 변경 환경을 받는다. 기본 결과의 api_key_configured/api_enabled/free_tier_confirmed가true인지 확인하고 모델/SDK/API방식을 먼저 확인한다.

```powershell
# 로컬 확인: API 호출 없음
.\.venv\Scripts\python.exe -X utf8 scripts\diagnose_gemini.py

# 다음 명령은 각각 해당 외부 진단에 사용자가 동의하여 실행할 때만 사용
.\.venv\Scripts\python.exe -X utf8 scripts\diagnose_gemini.py --allow-network --stage models
.\.venv\Scripts\python.exe -X utf8 scripts\diagnose_gemini.py --allow-network --stage text
.\.venv\Scripts\python.exe -X utf8 scripts\diagnose_gemini.py --allow-network --stage json
.\.venv\Scripts\python.exe -X utf8 scripts\diagnose_gemini.py --allow-network --stage chatbot
```

위 단계를 한 번에 선택하려면 `--allow-network --all`로 대체한다. 메타데이터1~2회+생성3회이며 실패/한도에 따라 후속 요청이 보류될 수 있다. `--model gemini-3.8-flash`를 추가하면 이 진단에서만 모델을 바꾼다. 위 개별 단계와 --all을 불필요하게 중복 실행하지 않는다. SDK 환경이 다르면 먼저 `python -m pip install -r requirements-chatbot.txt`로 기존 고정 버전을 맞춘다. 키를 명령 인자/질문/보고서에 넣거나 환경변수 값을 출력하지 않는다.

text가404라면 정확한 모델/지원 기능·엔드포인트·접근을, text는 성공하고json만400이면 스키마/필드를, json도 성공하고chatbot만 실패하면 동일 챗봇 프로필을 확인한다. HTTP200/empty_response는 모델 미지원과 다르므로 finish_reason을 확인한다. 안전하게 반환된 stage/http_code/error_type/api_status/reason_codes/request_fields를 기준으로 다음 수정을 결정할 수 있다. 모델 목록/키 설정만으로 실제 생성 성공을 주장하지 않는다.

## 테스트·보존 및 미검증

신규22개는 실제SDK ClientError400/404/키·사전조건 구분/정보 정제,env·secrets·모델 prefix/공백·우선순위,기본/승인 없는 외부 차단·유료 모델 차단,4단계 성공/실패 mock,한도/인증 시 중단,JSON/빈 응답,CLI 비밀 오입력,네트워크 차단 MockTransport 경로/필드·continuation1회,SDK 로그,기존 strict응답 검사,UI 실제 요청 모델/HTTP표시를 검증한다. 최초 테스트 fixture의 continuation token을 SDK가 요구하는 base64로 고친 뒤 재실행했다. 제품/원본 자료의 값을 고치거나 기존386개를 수정/삭제/건너뛰지 않았다.

기존386개를 포함한 전체 실행은 `python scripts/validate_gemini_connection.py`다. 과거 baseline/검증JSON·원문·모델/가중치/지식·기존 분석과 Git index/추적 목록을 작업 전후 대조한다. 승인된 연결 코드/UI·안내만 별도 보관 원문/해시 이력에 기록한다. 기존 테스트의 기준표 검증용 재적합은 새 농가 모델 재학습과 다르며 저장 가중치를 변경하지 않는다. 결과는 [실행JSON](gemini_connection_validation.json)을 따른다.

**실제 API 연결은 수행하지 않았다.** 로컬 진단과 SDK/httpx.MockTransport/AppTest는 실제 사용자 계정의 성공 검증이 아니다. 사용자 PC의 수정 후 요청/화면,무료 계정 접근·할당량은 별도 확인이 필요하다. 비용/결제 변경·모델 학습·자유 생성RAG·배포·commit/push는 수행하지 않았다. 모든 service_use_allowed=false·RF 운영 기본null·실제 농가 추론/전송 제한을 유지했다.

## 변경 파일

- 수정: src/chatbot_gemini.py, src/chatbot_ui.py
- 추가: src/gemini_connection.py, src/gemini_diagnostics.py, scripts/diagnose_gemini.py
- 검증: tests/gemini_connection_checks.py, scripts/validate_gemini_connection.py, scripts/snapshot_gemini_fix.py
- 안내: AGENTS.md, README.md, docs/chatbot_guide.md, docs/ui_roadmap.md
- 기록: 이 문서, reports/gemini_connection_validation.json, reports/gemini_connection_change_history.json
- 작업 전 원문/해시·초기 오프라인wire검사·테스트 로그는 기존 Git 제외 reports/smartfarmkorea_private/gemini_connection_fix/에 보관했다. 키·실제 응답/관측은 저장하지 않았다.

## 최종 실행 결과

2026-12-20: **기존386개 + 신규22개 =408개 통과**, 실패/오류/건너뜀0. 보호1079개와 테스트 실행 범위280개 파일의 해시가 동일하고 Git index/추적 목록도 작업 전후 동일했다. 원본·분석/모델 가중치·지식·과거 기록·모든 service_use_allowed=false·RF 운영 기본null을 보존했다. 이 Codex 작업의 외부 API 호출은0회이며 사용자가 보고한 기존 실호출 실패와 구분한다. 실제 계정의 오류 원인/수정 후 성공은 사용자 진단 결과 전까지 미검증이다.
