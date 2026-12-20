"""농가 입력 초안의 선택적 재배 조건. 최종 적용 이전에는 분석에 전달하지 않는다."""
from dataclasses import asdict
import streamlit as st
from .farm_context import OPTIONS,LABELS,CHECKS,validate_context,context_rows

def remember_context():
    st.session_state['manual_context_draft']={k:st.session_state.get('manual_ctx_'+k) for k in (*OPTIONS,*CHECKS)}
    st.session_state['manual_review']=False
    st.session_state['manual_applied']=False

def render_context_input():
    context=validate_context(st.session_state.get('manual_context_draft'))
    with st.expander('재배 조건·현장 관찰 입력 (선택)',expanded=False):
        st.caption('미입력은 미확인으로 유지합니다. 월별 기준표 시기에서 문헌 생육 단계나 관찰 상태를 추정하지 않습니다. 최종 적용 후에만 개선안에 반영됩니다.')
        for name,options in OPTIONS.items():
            key='manual_ctx_'+name
            if key not in st.session_state:st.session_state[key]=getattr(context,name)
            st.selectbox(LABELS[name],list(options),index=None,format_func=lambda v,o=options:o[v],key=key,
                         on_change=remember_context)
        for name,label in CHECKS.items():
            key='manual_ctx_'+name
            if key not in st.session_state:st.session_state[key]=getattr(context,name)
            st.checkbox(label,key=key,on_change=remember_context)

def preview_context(context):
    with st.expander('재배 조건·현장 관찰 최종 확인',expanded=False):
        st.table(context_rows(context))
        st.caption('선택한 조건의 현장 확인 상태: '+('확인' if context.confirmed else '미확인 · 조건부 재배 방법 적용 보류'))
