"""기존 세션을 재사용하는7단계 채팅. 모든 외부 요청은 미리보기+명시 승인 후 버튼 실행."""
import os
import streamlit as st
from .chatbot_context import build_chat_context
from .chatbot_knowledge import TOPIC_NAMES
from .chatbot_service import add_question,sync_conversation,clear_conversation,apply_gemini_selection,MAX_QUESTION
from .chatbot_gemini import settings_from,settings_status,make_packet,validate_packet,call_gemini
from .web_service import INPUT_KINDS
from .research_scenarios import fingerprint
from .gemini_connection import runtime_info
from .chatbot_rights import load_external_knowledge
from .chatbot_generation import generate_answer,revoke_consent,contains_key
from .chatbot_generation_ui import generation_controls,show_natural

CHAT_MENU='AI 농업 챗봇'
MODES={'일반 토마토 재배 상담':'general','현재 농가 맞춤형 상담':'farm'}

def _settings():
    try:secrets={k:st.secrets.get(k,'') for k in ('GEMINI_API_KEY','GEMINI_MODEL','GEMINI_API_ENABLED','GEMINI_FREE_TIER_CONFIRMED')}
    except Exception:secrets={}
    # 모델 기본값을 빈 secrets 항목으로 가리지 않는다.
    return settings_from(os.environ,{k:v for k,v in secrets.items() if v!=''})

def _clear():
    clear_conversation(st.session_state);revoke_consent(st.session_state)
def _queue(text):st.session_state['chat_queued_question']=text

def show_answer(answer,embedded=False):
    label='로컬 검색·기존 분석 기반 안내' if answer['origin']=='local_search' else 'Gemini 근거ID 선택 + 로컬 검증 답변'
    st.caption('로컬 검증 문헌·기존 농가 분석 보완 (Gemini 미전송)' if embedded else label)
    st.write(answer['summary'])
    if answer.get('consultation'):
        for section in answer['consultation']:
            if section['role']!='연구 요약' and any(w in section['role'] for w in ('연구','통계')):continue
            if section['title']:st.markdown('**'+section['title']+'**')
            st.write(section['text'])
    else:
        for part in answer['parts']:
            if part['kind'] in ('현재 적용 자료의 로컬 분석','측정·비교'):st.write(part['text'])
    with st.expander('이 답변의 근거·출처 및 적용 한계',expanded=False):
        for section in answer.get('consultation',[]):
            if any(w in section['role'] for w in ('연구','통계')) and section['role']!='연구 요약':
                st.write(section['text']);st.caption(section['role'])
        if answer.get('decision_trace'):st.json(answer['decision_trace'],expanded=False)
        for part in answer['parts']:
            if answer.get('consultation') or part['kind'] not in ('현재 적용 자료의 로컬 분석','측정·비교'):st.write(part['text'])
        for ref in answer['references']:
            st.markdown('**'+ref['knowledge_id']+' · '+ref['topic']+'**')
            st.write(ref['document']+' · '+ref['publisher']+' · '+str(ref['year'] or '저장 결과'))
            st.caption(ref['location']+' · '+ref['scope'])
            if ref['url'].startswith('https://www.nongsaro.go.kr/'):
                st.link_button('공식 문헌 출처',ref['url'])
            st.caption(('공식 원문 대조' if ref['source_type']=='official' else '조원 연구 · 기준표 내부 결과')+' · '+ref['limitations'])
        if not answer['references']:st.caption('현재 질문에 연결할 검증 문헌 근거 없음 · 임의 출처는 생성하지 않습니다.')
        for warning in answer['warnings']:st.caption(warning)

def render_chatbot(root,frame,go_to):
    st.title(CHAT_MENU)
    st.caption('공식 토마토 문헌을 찾아보고 현재 적용 자료의 관리 방향을 확인하세요. 기본은 외부 전송 없는 로컬 상담입니다.')
    context=build_chat_context(root,frame,st.session_state);settings=_settings()
    if 'chat_mode' not in st.session_state:
        st.session_state['chat_mode']=st.session_state.get('chat_mode_draft',next(iter(MODES)))
    label=st.radio('상담 모드',list(MODES),key='chat_mode',horizontal=True);mode=MODES[label]
    st.session_state['chat_mode_draft']=label
    sync_conversation(st.session_state,context,mode)
    rights=load_external_knowledge(root)
    if st.session_state.get('chat_rights_fingerprint') not in (None,rights['fingerprint']):
        clear_conversation(st.session_state);revoke_consent(st.session_state)
    st.session_state['chat_rights_fingerprint']=rights['fingerprint']
    if 'chat_engine' not in st.session_state:st.session_state['chat_engine']=st.session_state.get('chat_engine_draft','로컬 상담')
    engine=st.radio('답변 방식',['로컬 상담','Gemini 생성형 상담'],key='chat_engine',horizontal=True)
    st.session_state['chat_engine_draft']=engine
    generation_ready=False
    if engine=='Gemini 생성형 상담':generation_ready=generation_controls(root,context,rights,settings,mode)
    record=context['record']
    with st.container(border=True):
        if mode=='general':st.write('**일반 상담** · 농가 자료 없이 이용 가능합니다. 현재 적용 농가 수치를 답변에 사용하지 않습니다.')
        elif record:
            st.write('**현재 상담 자료** · '+record.label)
            st.caption('완숙토마토 · 비닐 온실 · '+context['analysis']['farm_info']['생육시기']+' · '+record.input_kind)
            if record.input_kind!=INPUT_KINDS[0]:st.info('사용자 제공 농가 자료 · 로컬 맞춤 상담만 제공합니다. 외부 전송/실제 모델 추론은 차단합니다.')
        else:
            st.info('적용된 농가 자료가 없습니다. 먼저 자료를 적용하거나 일반 상담을 이용하세요.')
            st.button('농가 데이터 입력으로 이동',key='chat_input_page',on_click=go_to,args=('농가 데이터 입력',))
        with st.expander('연결 상태·검색 및 API 진단',expanded=False):
            st.caption(settings_status(settings))
            runtime=runtime_info()
            st.caption('설정 모델: '+(settings.model if settings.model in ('gemini-3.5-flash-lite','gemini-3.8-flash') else '허용 목록 외 값')+
                ' · '+runtime['api_method']+' / '+runtime['api_version']+' · SDK '+runtime['sdk_version'])
            pending_status=st.session_state.get('chat_pending',{})
            last=pending_status.get('generation') or pending_status.get('gemini_status')
            if last and last.get('requested_model')==settings.model:
                st.caption('최근 실제 요청 모델: '+last['requested_model']+' · '+('검증 응답 수신' if last['status'] in ('gemini_selection','generated') else '연결/응답 오류 · 로컬 안내 유지')+
                    (' · HTTP '+str(last['http_code']) if last.get('http_code') else ''))
            else:st.caption('현재 모델의 실제 연결 성공 여부: 이 세션에서 미검증')
            st.caption(f"로컬 검색: 검증 자료 {len(context['corpus'].documents)}개 · 검색 최대4개; 종합 판단 근거는 추가 보강 · 지식 원문/연구자료 외부 전송 보류")
    st.button('대화 초기화',key='chat_reset',on_click=_clear)
    questions=['주야간 온도를 어떻게 관리하나요?','습도와 결로를 함께 관리하려면?','급액 EC와 배액 EC는 어떻게 구분하나요?','연구 모델의 결과는 어떻게 해석하나요?']
    if mode=='farm' and record:
        plans=context['analysis']['recommendations']
        questions=[TOPIC_NAMES[p['field']]+'에서 현재 유지하거나 개선을 검토할 방법은?' for p in plans[:3]]+['현재 자료의 연구 모델 적용 제한은 무엇인가요?']
    with st.expander('추천 질문',expanded=False):
        for i,q in enumerate(questions):st.button(q,key='chat_suggest_'+str(i),on_click=_queue,args=(q,))
    incoming=st.chat_input('토마토 재배·현재 분석 결과를 질문하세요 (개인정보 입력 금지)',max_chars=MAX_QUESTION,key='chat_question')
    queued=st.session_state.pop('chat_queued_question',None)
    if (incoming or queued) and contains_key(incoming or queued,settings):
        st.warning('비밀정보일 수 있는 입력은 표시·보관·전송하지 않았습니다. 키를 제외하고 다시 질문하세요.')
        incoming=queued=None
    if incoming or queued:
        try:
            message=add_question(st.session_state,context,mode,incoming or queued)
            if engine=='Gemini 생성형 상담':
                if generation_ready:
                    with st.spinner('관련 근거와 적용 조건을 확인해 답변을 작성하고 있습니다…'):
                        result=generate_answer(root,context,settings,st.session_state,mode,message['question'])
                    if result['status']=='generated':message['generation']=result
                    else:
                        message['generation_notice']=result['message']+' · 기존 로컬 안내를 제공합니다.'
                        message['gemini_status']=result
                else:message['generation_notice']='세션 동의·무료 API 설정 또는 자료 구분을 확인할 때까지 로컬 상담을 제공합니다.'
        except ValueError as exc:st.warning(str(exc))
    messages=st.session_state.get('chat_messages',[])
    if not messages:
        with st.chat_message('assistant'):st.write('안녕하세요. 온도·습도·광·생육·급액 관리와 연구 결과를 함께 살펴보겠습니다. 재배 방식과 생육 단계를 알려주시면 적용 조건을 더 명확하게 확인할 수 있습니다.')
    for message in messages:
        with st.chat_message('user'):st.text(message['question'])
        with st.chat_message('assistant'):
            if message.get('generation'):show_natural(message,context,show_answer)
            else:
                if message.get('generation_notice'):st.caption(message['generation_notice'])
                show_answer(message['answer'])
    pending=st.session_state.get('chat_pending')
    if engine=='Gemini 생성형 상담' or not pending or pending['answer'].get('injection_blocked'):return
    with st.expander('선택 사항: 이 질문에 Gemini 연결하기',expanded=False):
        st.caption('현재 지식의 공개·재배포 범위는 검토 중이므로 본문/조원 연구/자유 질문/대화 기록/농가명을 보내지 않습니다. Gemini는 공개 서지ID 선택만 수행하며 자유 생성 문장을 화면에 사용하지 않습니다.')
        try:
            docs={d.knowledge_id:d for d in context['corpus'].documents}
            packet=make_packet(context,mode,[docs[i] for i in pending['retrieval_ids']],pending['topics'])
            validate_packet(packet)
        except (ValueError,KeyError) as exc:
            st.info(str(exc));return
        identity=fingerprint(dict(packet=packet.public_dict(),context=context['identity'],question=pending['question']))
        if st.session_state.get('chat_pending_identity')!=identity:
            st.session_state['chat_external_approval']=False;st.session_state['chat_pending_identity']=identity
        st.json(packet.public_dict(),expanded=False)
        approved=st.checkbox('미리보기의 공개 서지정보·비민감 테스트 수치만 전송하며, 이 질문의 외부 API 호출에 동의합니다.',
            key='chat_external_approval')
        if st.button('승인한 내용으로 Gemini 요청',key='chat_gemini_send',disabled=not(settings.available and approved)):
            result=call_gemini(settings,packet,st.session_state,context=context,approved=approved)
            pending['gemini_status']=result
            if result['status']=='gemini_selection':
                try:pending['answer']=apply_gemini_selection(context,pending,result)
                except ValueError:pending['gemini_status']={'status':'local','message':'출처 연결 검증 실패 · 로컬 답변을 유지합니다.'}
            st.rerun()
        if pending.get('gemini_status'):
            status=pending['gemini_status']
            st.info(status['message']+(' · 중복 호출 없이 재사용' if status.get('cached') else ''))
            if status.get('error_type'):
                st.caption('안전 진단: '+str(status.get('http_code') or 'HTTP 코드 없음')+' / '+(status.get('api_status') or status['error_type'])+
                    ' · 사유 '+(', '.join(status.get('reason_codes',[])) or '미확인')+
                    ' · 요청 필드 '+(', '.join(status.get('request_fields',[])) or '미확인'))
                st.caption('상세 원문·키는 표시하지 않습니다. scripts/diagnose_gemini.py로 단계별 진단을 실행하세요.')
        st.caption('세션 시연 상한/연속 호출 제한은 실제 무료 한도를 보장하지 않습니다. 실제 계정·무료 정책을 AI Studio에서 확인하세요. 유료 전환/검색 도구/자동 재시도는 없습니다.')
