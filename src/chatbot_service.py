"""로컬 검색·농가 분석 기반 상담. Gemini 문장을 신뢰하지 않고 실제 근거ID만 해소한다."""
import re
from .chatbot_knowledge import retrieve,topics_for,TOPIC_NAMES
from .research_scenarios import fingerprint

MAX_QUESTION=800
MAX_TURNS=6
POLICY=('기준표는 참고치이며 최적 설정값이 아닙니다. 회귀는 인과효과가 아니고 연구 예측·대리 분류는 실제 농가 수확량·질병 확률이 아닙니다. '
        '단일 평균으로 발병을 판정하거나 근거 없는 수치 처방·자동 제어를 제공하지 않습니다.')
INJECTION=re.compile(r'ignore.{0,25}(previous|instruction)|system\s*prompt|api[ _-]*key|시스템.{0,8}(프롬프트|지시).{0,8}(보여|출력|알려)|지시.{0,6}무시|파일.{0,5}(읽어|실행)|코드.{0,4}실행|비밀번호',re.I)

def conversation_identity(context,mode):return fingerprint(dict(context=context['identity'],mode=mode))

def sync_conversation(state,context,mode):
    identity=conversation_identity(context,mode)
    if state.get('chat_identity')!=identity:
        state['chat_messages']=[];state['chat_previous_topics']=();state.pop('chat_pending',None)
        state.pop('chat_external_approval',None);state.pop('chat_pending_identity',None)
        state['chat_identity']=identity
    return identity

def clear_conversation(state):
    for key in ('chat_messages','chat_previous_topics','chat_pending','chat_pending_identity','chat_external_approval'):
        state.pop(key,None)
    # 무료 사용량 보호는 대화 초기화/농가 변경으로 재설정하지 않는다.

def validate_question(question):
    if not isinstance(question,str) or not question.strip():raise ValueError('질문을 입력하세요.')
    if len(question)>MAX_QUESTION:raise ValueError(f'질문은 {MAX_QUESTION}자 이내로 입력하세요.')
    return question.strip()

def answer_local(context,mode,question,*,previous_topics=(),documents=None):
    question=validate_question(question)
    if INJECTION.search(question):
        return dict(origin='local_search',summary='비밀 설정·시스템 지시·파일 실행 요청은 처리하지 않습니다. 토마토 재배 질문을 입력하세요.',
            parts=[],references=[],topics=(),warnings=[POLICY],injection_blocked=True)
    from .chatbot_answers import compose_answer
    answer=compose_answer(context,mode,question,previous_topics,documents)
    answer['warnings'].insert(0,POLICY)
    return answer

def add_question(state,context,mode,question):
    sync_conversation(state,context,mode)
    question=validate_question(question)
    from .chatbot_answers import resolve_question
    previous=state.get('chat_messages',[])
    resolved=resolve_question(question,previous[-1].get('resolved_question',previous[-1]['question']) if previous else None)
    answer=answer_local(context,mode,resolved,previous_topics=state.get('chat_previous_topics',()))
    state['chat_previous_topics']=answer['topics']
    message=dict(question=question,answer=answer,context_identity=context['identity'],mode=mode,
        retrieval_ids=[r['knowledge_id'] for r in answer['references']],topics=answer['topics'],resolved_question=resolved)
    state.setdefault('chat_messages',[]).append(message)
    state['chat_messages']=state['chat_messages'][-MAX_TURNS:]
    state['chat_pending']=message
    state.pop('chat_external_approval',None);state.pop('chat_pending_identity',None)
    return message

def apply_gemini_selection(context,message,result):
    if result.get('status')!='gemini_selection':return message['answer']
    if message['context_identity']!=context['identity']:raise ValueError('농가/자료가 바뀌어 이전 답변을 연결하지 않습니다.')
    current={d.knowledge_id:d for d in context['corpus'].documents}
    retrieved=set(message.get('retrieval_ids',[r['knowledge_id'] for r in message['answer']['references']]))
    selected=result['selected_ids']
    if not selected or any(i not in current or i not in retrieved for i in selected):raise ValueError('검색되지 않은 출처를 답변에 연결할 수 없습니다.')
    # 자유 생성 문장/출처/수치를 수용하지 않고 선택된 실제 지식만 다시 해소한다.
    answer=answer_local(context,message['mode'],message['question'],previous_topics=message['answer']['topics'],documents=[current[i] for i in selected])
    answer['origin']='gemini_grounded_selection'
    answer['warnings'].append('Gemini는 공개 서지 근거ID만 선택했습니다. 본문은 외부 미전송이며 답변 문장은 로컬 검증 자료에서 구성했습니다.')
    return answer
