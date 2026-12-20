"""농가용 종합 제안을 먼저, 연구 실행·수치·근거는 기본 접힘으로 제공."""
from dataclasses import asdict
import json
import streamlit as st
from .growth_research import VARIANTS
from .yield_research import ASSUMPTION
from .farm_research_bridge import (test_registered,load_registered_draft,source_identity,
    exact_conditions,prepare_registered,execute_registered,linked_results)
from .research_scenarios import fingerprint

def render_overview(result):
    st.subheader('종합 환경관리 제안')
    with st.container(border=True,key='farm_management_overview'):
        for label,key in [('현재 유지할 관리 방법','maintain'),('개선을 검토할 관리 방법','review'),
                          ('추가 확인이 필요한 사항','missing'),('관리 후 확인할 생육·환경 지표','followup')]:
            st.markdown('**'+label+'**')
            values=result['overview'][key]
            if not values:st.caption('현재 확인된 자료에서 해당 항목 없음')
            for value in values:st.write(value)
        st.caption('참고 기준의 높고 낮음은 좋고 나쁨을 뜻하지 않습니다. 조건이 확인된 문헌 방법만 검토하며 수치 처방·실제 농가 추론은 제공하지 않습니다.')
        st.write('**연구 활용 상태** · '+' / '.join(m['model']+': '+m['registered_test_research'] for m in result['model_status']))
        st.caption('저장 회귀 연구는 관계·불확실성 설명에 사용합니다. 예측·대리 분류는 조건을 통과한 등록 테스트의 명시적 실행 결과만 별도 연결하며 실제 농가 추론은 제한합니다.')
    with st.expander('종합 관리 제안의 사용 근거와 참고 전용 정보',expanded=False):
        for r in result['recommendations']:
            st.markdown('**'+r['label']+' · '+r['category']+'**')
            st.write('판단·행동·연구 해석에 사용: '+(', '.join(r['used_evidence']) or '확인된 근거 없음'))
            st.write('참고 전용: '+(', '.join(r['reference_only']) or '없음'))
            for note in r['research_notes']:st.caption(note)
            for identity in r['used_evidence']:
                evidence=result['evidence_catalog'][identity]
                if evidence['kind']=='공식 문헌':
                    p=evidence['payload'];st.markdown(f"[{p['citation']}]({p['url']})");st.caption(p['scope'])
        st.json({k:result[k] for k in ('schema_version','context','restrictions','model_status','linked_research')},expanded=False)

def invalidate_registered():
    st.session_state.pop('registered_test_results',None)
    st.session_state['registered_assumption']=False
    st.session_state.pop('registered_request_identity',None)

def load_draft():
    try:
        load_registered_draft(st.session_state);invalidate_registered()
        st.session_state.pop('registered_error',None)
    except ValueError as exc:st.session_state['registered_error']=str(exc)

def render_registered_research(root,frame,links):
    with st.expander('등록 테스트 자료로 연구 초안 불러오기·실행·결과 연결',expanded=False):
        record=st.session_state.get('farm_record')
        allowed=test_registered(record)
        st.caption('테스트로 등록한 자료만 명시적으로 불러옵니다. 실제 농가 자료는 차단합니다. 독립 가상 시나리오와 별개이며 적용 자료의 측정값·후보를 변경하지 않습니다.')
        st.button('현재 테스트 자료를 연구 초안으로 불러오기',key='registered_load',disabled=not allowed,on_click=load_draft)
        if not allowed:
            st.info('현재 자료는 미입력 또는 사용자 제공 농가 자료입니다. 등록 자료를 사용한 연구 실행은 제한합니다.')
            return
        draft=st.session_state.get('registered_test_draft')
        if not draft:return
        if draft['source']!=source_identity(st.session_state,record):
            st.info('적용 자료·재배 조건·단위 확인·참고 기준이 변경되어 이전 초안과 결과를 사용하지 않습니다. 다시 불러오세요.')
            st.session_state.pop('registered_test_results',None)
            return
        model=st.selectbox('연결할 연구 모델',['yield','growth'],index=None,
            format_func=lambda k:{'yield':'혜리 · 수확량 선형회귀','growth':'민성 · 생산량 순위 대리 RF'}[k],
            key='registered_model',on_change=invalidate_registered)
        variant=condition=None
        if model=='growth':
            variant=st.selectbox('명시적으로 선택할 RF 연구 방식',list(VARIANTS),index=None,
                format_func=lambda k:VARIANTS[k],key='registered_variant',on_change=invalidate_registered)
            if variant=='original_condition_centering':
                available=exact_conditions(frame,record)
                bundle=links['growth']
                options=[k for k in available if bundle.ready and k in set(bundle.training.condition_id)]
                condition=st.selectbox('등록 테스트와 정확히 일치하는 참조 조건',options,index=None,
                    key='registered_condition',on_change=invalidate_registered)
        if not model:return
        try:
            request,bundle=prepare_registered(st.session_state,links,frame,model,variant,condition)
        except ValueError as exc:
            st.info('연구 실행 보류: '+str(exc));return
        identity=fingerprint(dict(request=asdict(request),artifact=bundle.fingerprint,source=draft['source']))
        if st.session_state.get('registered_request_identity')!=identity:
            st.session_state['registered_assumption']=False
            st.session_state.pop('registered_test_results',None)
            st.session_state['registered_request_identity']=identity
        st.caption('단위·측정 정의의 테스트 확인 및 기존 모델 관측 범위 검사를 통과했습니다. 농가 적용 가능성/성능 보증을 뜻하지 않습니다.')
        st.json(asdict(request),expanded=False)
        ack=st.checkbox(ASSUMPTION+' 등록 테스트에만 연결하며 실제 농가 결과로 사용하지 않습니다.',key='registered_assumption',
            on_change=lambda:st.session_state.pop('registered_test_results',None))
        if st.button('연구 테스트 실행 또는 일치 결과 재사용·연결',key='registered_run',disabled=not ack):
            try:
                execute_registered(root,st.session_state,links,frame,model,assumptions_confirmed=ack,variant=variant,condition=condition)
                st.rerun()
            except ValueError as exc:st.error(str(exc))
        for key,result in linked_results(st.session_state,links,frame).items():
            st.success('등록 테스트에 일치하는 연구 결과 연결됨 · '+('기존 유효 결과 재사용' if result['reused'] else '명시적 연구 실행'))
            st.caption(result['origin']+' · 실제 농가 모델 출력이 아닙니다.')
            st.json(result['result'],expanded=False)
            st.download_button('연결한 연구 결과 JSON 다운로드',json.dumps(result,ensure_ascii=False,indent=2).encode('utf-8'),
                'registered_test_'+key+'.json','application/json',key='registered_download_'+key)
        st.button('등록 테스트 연구 연결 초기화',key='registered_reset',on_click=invalidate_registered)
