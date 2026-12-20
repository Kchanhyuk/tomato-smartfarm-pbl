"""생성형 상담의 세션 동의와 농가용 짧은 답변. 연구/출처는 접어서 보존한다."""
import streamlit as st
from .chatbot_generation import (MODEL,consent_valid,grant_consent,revoke_consent)
from .chatbot_rights import rights_inventory
from .web_service import INPUT_KINDS

def change_consent(context,rights,settings,mode):
    if st.session_state.get('chat_gen_ack'):
        try:grant_consent(st.session_state,context,rights,settings,mode,include_test=mode=='farm')
        except ValueError:revoke_consent(st.session_state)
    else:revoke_consent(st.session_state)

def generation_controls(root,context,rights,settings,mode):
    if st.session_state.get('chat_gen_consent') and not consent_valid(st.session_state,context,rights,settings,mode):
        revoke_consent(st.session_state)
    if not st.session_state.get('chat_gen_consent'):st.session_state['chat_gen_ack']=False
    real=mode=='farm' and (context['record'] is None or context['record'].input_kind!=INPUT_KINDS[0])
    st.caption('Gemini 생성형은 Flash-Lite만 사용합니다. 무료 API 입력/출력은 Google 서비스 개선 및 사람 검토에 사용될 수 있습니다. 개인정보·비공개 자료를 입력하지 마세요.')
    with st.expander('이번 세션의 외부 전송 범위·문헌 이용 조건',expanded=False):
        st.write('허용: 비민감 일반 질문, 재검증한 이전 질문, 제1유형 정성 요약·출처. 테스트 맞춤 모드에서는 단위/정의를 확인한 등록 테스트 값만 추가합니다.')
        st.write('제외: 실제 농가/농가명, 기존 PDF·HWP 본문/가공본, 비공개 조원 연구/모델 출력, 기존 기준 비교 결과, 대화의 로컬 분석 답변, 파일/키.')
        st.write(rights['message']);st.table(rights_inventory(root,rights))
    if real:st.info('실제 농가 맞춤 상담은 로컬에서 처리합니다. Gemini 일반 질문은 일반 재배 상담 모드에서 이용하세요.')
    st.checkbox('이 세션의 비민감 일반 질문'+('·확인된 등록 테스트 값' if mode=='farm' else '')+
        '과 허용된 요약만 외부 전송하는 데 동의합니다. 범위를 벗어나면 전송을 차단합니다.',
        key='chat_gen_ack',disabled=not settings.available or settings.model!=MODEL or real,
        on_change=change_consent,args=(context,rights,settings,mode))
    return consent_valid(st.session_state,context,rights,settings,mode)

def show_natural(message,context,local_renderer=None):
    result=message['generation'];value=result['content']
    st.caption('Gemini 생성형 RAG · 검토된 공식 웹 요약 기반' if result['origin']=='gemini_rag' else 'Gemini 일반 안내 · 관련 문헌 근거 미제공')
    st.write(value['answer'])
    for label,key in [('관리 방법','actions'),('필요한 확인','before'),('이후 살펴볼 지표','after')]:
        if value[key]:
            st.markdown('**'+label+'**')
            for text in value[key]:st.write('• '+text)
    if local_renderer and message['answer'].get('consultation'):
        local_renderer(message['answer'],embedded=True)
    with st.expander('이 답변의 공식 출처·적용 조건',expanded=False):
        for ref in result['references']:
            st.link_button(ref['title']+' · '+ref['publisher']+' · '+str(ref['year']),ref['url'])
            st.caption(ref['location']+' · '+ref['conditions']+' · '+ref['limits'])
            st.caption('공공누리 제1유형 · 출처표시 · 원문 대신 새로 작성한 정성 요약 사용')
        if not result['references']:st.caption('이 답변에 외부 활용 가능한 문헌이 없어 일반 안내로 제공했습니다. 로컬 문헌과 구분하세요.')
        st.caption('수치/출처/금지 표현은 자동 검증했지만 문장 전체의 농업적 타당성을 보증하지 않습니다. 현장 적용 조건과 전문가 확인이 필요합니다.')
    if local_renderer and not message['answer'].get('consultation'):
        with st.expander('로컬 농가 분석·조원 연구·기존 PDF 상세 보기',expanded=False):
            st.caption('아래 분석·문헌 본문은 외부 Gemini에 전송하지 않았습니다.')
            local_renderer(message['answer'])
