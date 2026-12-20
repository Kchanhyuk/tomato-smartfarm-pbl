# 7단계 AI 농업 챗봇 구현·검증

## 구현 범위와 제한

기존 AI 농업 챗봇 메뉴에 일반 재배/현재 농가 맞춤 로컬 상담을 구현하고, 선택적인 Google Gemini Developer API 연계 경계를 추가했다. 농가 입력·비교·회귀 연구·예측/대리 분류·종합 관리·공식 지식 검증 API를 재사용한다. 새로운 모델/학습/농가 추론·제어·배포는 수행하지 않았다.

**현재 Gemini 기능은 공개 서지 근거ID 선택이다. 문헌 본문을 전송하는 자유 생성형RAG 전체를 활성화한 것은 아니다.** 기존 문헌/가공본의 공개/재배포 보류와 비공개 연구자료 정책을 지키기 위해 본문·요약·조원 연구는 로컬에 남긴다. 외부에 보내는 것은 공개 서지정보·고정 주제명, 명시 승인한 비민감 테스트 측정값뿐이다. 선택된 실제ID를 다시 로컬 근거로 해소해 한국어 답변을 구성하고 이 동작을 화면에 명확히 표시한다.

이 제한으로 Gemini의 자유로운 후속 문장 생성·문헌 본문 요약은 제공하지 않는다. 후속 문맥과 농가 맞춤 답변은 로컬에서 처리한다. 권한이 확인되지 않은 자료를 API에 보내는 방식으로 제한을 우회하지 않았다. 원문/비공개 연구의 외부 이용 범위 확인 후 별도 단계에서 확장해야 한다.

## 기존 모듈 재사용과 데이터 흐름

`chatbot_context.build_chat_context` → 기존 load_knowledge/load_evidence/research_links → build_check/build_support/refine_support → linked_results/integrate_management 순서다. 기존 계산 결과와 유효한 등록 테스트 연구만 읽는다. 예측/RF Pipeline을 자동 로드·실행하지 않는다. 실제 농가 추론 제한, service_use_allowed=false·운영 기본RF null을 유지한다.

- 로컬 검색은 기존 검증 공식27항목(정성12+추가관리15)과 저장 연구9개, 총36개를 사용한다. 원문 파일을 복제/재추출하지 않고 검증 로더와 해시/메타데이터를 재사용한다. HWP 중복/조원 미검증 위험 임계값은 새로 채택하지 않았다.
- 검색은 무료 scikit-learn TF-IDF 문자 n-gram2~4/코사인 유사도와 한국어 농업 용어 확장이다. 급액·관수·양액/초세/착과/결로/배꼽썩음/CO₂ 등을 다루고 질문별 최대4개 근거를 사용한다. 같은 본문/동일 문맥 중복을 줄인다. 농가 관리 판단의 실제 사용 문헌도 로컬 근거로 연결해 출처가 빠지지 않도록 한다.
- 현재 농가 답변에는6단계 관리 판단/구체적 행동·사후 확인과 실제 공통 비교 상태를 사용한다. 현재 값이 없어도 임의로 채우지 않는다. 농가·시기·단위/정의·기준 후보·관찰/재배 조건·연구 결과/카탈로그 변경 시 대화와 승인을 분리한다. 실제 결과와 다른 가상 시나리오를 가져오지 않는다.
- 조원 연구는 공식 문헌과 별도 표기하고 기준표 내부 관계/불확실성·평가 범위를 보존한다. 회귀계수×편차·질병 확률·실제 농가 예측 성능/처방은 생성하지 않는다. 유효 연구 출력이 없으면 미연결 사유를 안내하며 모델을 새로 실행하지 않는다.

## 무료/설정/외부 전송 경계

2026-12-20에 [공식 요금표](https://aistudio.google.com/docs/pricing), [키](https://aistudio.google.com/docs/api-key), [한도](https://aistudio.google.com/docs/rate-limits), [Python SDK](https://googleapis.github.io/python-genai/)를 확인했다. Standard 무료 후보 gemini-3.5-flash-lite/gemini-3.8-flash만 허용하고 `GEMINI_MODEL`로 선택한다. 실제 계정의 무료 등급·모델 접근/할당량은 미검증이며 앱이 키만으로 결제 등급을 보증하지 않는다. 사용자 확인 없이 계정·결제·키를 생성/변경하지 않았다.

google-genai2.34.0을 PyPI에서 설치했다. 첫 sandbox 설치는 네트워크 제한으로 실패했고 승인된 설치 재시도로 성공했다. 기존 모델 핵심 의존성/requirements/가중치는 변경하지 않았다. 새 requirements-chatbot.txt는 기존 모델 환경과SDK버전을 명시한다. SDK Client 시그니처/HTTP 및 구조 출력 설정을 설치된 SDK 타입으로 확인했으며 실제 API 호출은 하지 않았다.

기본 외부 호출 비활성, 키는 GEMINI_API_KEY 또는 서버secrets, GEMINI_API_ENABLED/GEMINI_FREE_TIER_CONFIRMED를 별도 요구한다. 설정 상태는 확인 플래그이며 실제 무료 프로젝트 증명이 아니다. 서버 설정 후에도 전송 미리보기·질문별 동의·요청 버튼이 있어야 호출한다. 계정 설정과 실제 테스트는 사용자가 이후 별도로 수행한다. [설정 안내](../docs/chatbot_guide.md)를 참고한다.

외부 payload는 허용된 공개 문헌명·기관·연도·페이지·링크·ID/고정 주제, 테스트에서 단위/정의를 확인한 유한 수치만 가진다. 실제 농가 맞춤 자료는 backend에서 차단하고 일반 상담에는 농가 값을 포함하지 않는다. 질문/대화 원문·농가명/개인정보·파일/경로·비공개 지식 본문·연구 모델 결과는 보내지 않는다. 현재 컨텍스트와 다시 생성한 payload의 동일성도 대조해 변조·자료 변경 시 차단한다.

## 출처·프롬프트·오류 보호

자유 질문/문헌 데이터를 명령으로 실행하지 않는다. 키/시스템 지시·파일/코드 실행 요청은 로컬에서 거부한다. 질문 원문은 외부 프롬프트에 넣지 않는다. 외부는 도구/자동 함수 호출 없이 구조 응답의 `selected_ids`만 받는다. 제공되지 않은ID·추가 답변 필드/가짜 페이지/링크·중복/잘못된JSON은 거부한다. 실제 지식 객체에서만 출처/내용을 해소하므로 자유 생성 수치·출처가 화면에 들어오지 않는다. API 키는 repr/로그·응답에 포함하지 않고 원 예외도 표시하지 않는다.

질문800자·세션6왕복·검색4개·출력256토큰·HTTP15초·최초1회 요청/자동 재시도 없음·6초 간격·세션 시연10회 상한을 사용한다. 이 숫자는 실제 무료 할당량이 아니다. 같은 payload는 성공600초/오류60초 캐시하며 키 변경 시 인증 오류 캐시를 분리한다. 만료 후에도 사용자 버튼 없이 재호출하지 않는다. 대화 초기화/농가 변경으로 호출 예산을 우회하지 않는다.429/인증/모델 미지원/네트워크·timeout/출처 오류에도 로컬 안내를 유지하고 유료·다른 모델·검색 서비스로 전환하지 않는다.

## 테스트·실행 확인

새29개 테스트는 API 키 부재·일반/맞춤·현재 관리/연구 연계·결과 미연결/변경·한국어 검색·출처ID·가짜 출처·실제 농가 외부 전송 차단·비공개/질문 원문 제외·동의/무료/모델 허용 목록·429/인증/미지원/시간 초과·중복/예산·SDK설정·화면/상태·디스크 미저장 등을 포함한다. SDK/전송은 mock으로 대체하여 실제 Gemini API 비용·호출 없이 검증한다. 첫 신규 검증에서 메뉴 왕복 시 위젯 정리에 따라 상담 모드가 초기화되는 문제를 발견해 위젯과 별도의 모드 상태를 보관하도록 수정했다. 테스트를 삭제/건너뛰지 않았다.

기존357개도 전체 실행하며 과거 baseline/검증JSON을 수정하지 않는다. 승인된 app 라우팅/ignore/안내/검증 이력 변경의 원문과 전후 해시만 별도 보관한다. 나머지 원자료·모델/metadata·공식 문헌/지식·기존 분석/6단계 코드와 Git index/추적 상태는 엄격 대조한다. 기존 테스트 내부의 기준표 재적합 검사는 새 모델 학습이나 저장 가중치 변경과 구분한다. 상세 결과는 [실행JSON](chatbot_validation.json), 변경 해시는 [별도 이력](chatbot_change_history.json)이다.

확인용 localhost:8527 서버 HTTP200과 `/_stcore/health`의 `ok`를 확인했다. 실제 브라우저 연결은 browser access host/native pipe가 없어 불가능했다. **실제 Gemini 연결/계정 무료 설정/PC·모바일 실화면은 미검증**이다. AppTest를 실제 브라우저 검증으로 표시하지 않는다. 사용자의 과거1~6단계 화면 확인도 새 챗봇 화면 확인으로 확대하지 않는다.

## 변경 파일·실행 방법

- 추가 처리/UI: src/chatbot_knowledge.py, src/chatbot_context.py, src/chatbot_service.py, src/chatbot_gemini.py, src/chatbot_ui.py
- 라우팅/보안: app.py, .gitignore; 비밀 없는 .env.example과 requirements-chatbot.txt 추가
- 검증: tests/chatbot_checks.py, scripts/validate_chatbot.py, scripts/snapshot_chatbot7.py; tests/preservation_history.py의 승인 해시 이력만 추가
- 문서: AGENTS.md, README.md, docs/ui_roadmap.md, docs/model_integration_guide.md, 새 docs/chatbot_guide.md
- 결과: 이 문서, reports/chatbot_validation.json, reports/chatbot_change_history.json; 작업 전 원문·해시/실행 로그는 기존 Git 제외 reports/smartfarmkorea_private/chatbot_stage7/

```sh
python -m pip install -r requirements-chatbot.txt
streamlit run app.py
python scripts/validate_chatbot.py
```

현재 로컬 상담은 키 없이 이용할 수 있다. Gemini 이용은 사용자가 무료 프로젝트·권한을 확인하고 설정/질문별 호출을 승인한 후 별도 검증한다. 문헌 본문 외부 이용/자유 생성형RAG와 실제 농가 외부 추론·정답 성능은 여전히 제한이다. 배포8단계·제어·재학습·Git index/기존 추적 변경·commit/push는 수행하지 않았다.

## 최종 실행 결과

2026-12-20: **기존357개 + 신규29개 =386개 통과**, 실패/오류/건너뜀0. 보호1052개/테스트 실행 범위274개 파일 해시와 작업 전후 Git index/추적 목록이 동일했다. 기존1~6단계 코드·원본 자료·문헌/지식·모델 가중치/metadata를 보존했다. 모든 service_use_allowed=false·RF 기본null 유지. 실제 외부 API 호출0회이며 유료 서비스/계정 설정은 수행하지 않았다. 실제 Gemini·PC·모바일은 미검증이다. 확인용 서버는 HTTP 점검 후 종료했다.
