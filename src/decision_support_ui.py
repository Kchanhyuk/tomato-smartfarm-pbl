"""기존 농가용 카드에 실행 계획을 붙이는 표시 컴포넌트."""
import streamlit as st
from .benchmark import LABELS

def render_support_summary(support):
    st.subheader('종합 분석 요약 및 실행 계획')
    with st.container(border=True,key='decision_support_summary'):
        st.write('**현재 비교 상태** · '+support['summary'])
        st.markdown('**지금 실행할 확인 행동**')
        for action in support['timeline'][0]['actions']:st.markdown('- '+action)
        st.markdown('**함께 확인할 지표**')
        if not support['connections']:st.caption('검증된 연계 근거가 부족하여 관계 판단을 보류합니다.')
        for edge in support['connections'][:3]:
            st.write(edge['topic']+' · '+', '.join(LABELS[k] for k in edge['variables']))
        st.caption('지표를 함께 기록·대조하는 절차이며 원인 확정·위험도 산정·설정값 변경 지시가 아닙니다.')
        st.write('**활용 가능한 모델·자료** · '+' / '.join(m['model']+': '+m['status'] for m in support['models']))
        for m in support['models']:
            if 'application_summary' in m:
                st.write(m['model']+' · '+' / '.join(k+': '+str(v) for k,v in m['application_summary'].items()))
                st.caption('적용 제한: '+m['reason'])
        review=support.get('selected_scenario_review')
        if review:
            st.markdown('**사용자 선택 독립 연구 검토 · 현재 농가 결과와 별도**')
            for text in review['explanations']:st.write(text)
        st.write('**판단 제한** · '+support['limitations'][1])
    with st.expander('연계 점검 근거와 모델별 적용 조건',expanded=False):
        for edge in support['connections']:
            st.markdown('**'+edge['topic']+'**');st.write(edge['state']);st.write(edge['rationale'])
            st.caption(edge['applicability']+' · '+edge['limitations'])
            st.markdown(f"[{edge['source']}]({edge['url']})")
            for r in edge['research']:
                st.write(f"{r['label']} · {r['direction']} · 1SD 효과 {r['effect_1sd']} {r['unit']} · 95% CI {r['interval']}")
                st.caption(r['uncertainty']+' · '+r['scope'])
        for m in support['models']:
            st.markdown('**'+m['model']+' · '+m['status']+'**');st.write(m['reason'])
            if m['inputs']:st.table([{k:str(v) for k,v in row.items()} for row in m['inputs']])
        st.caption('사용자의 단위/정의 확인이나 범위 내 값은 실제 농가 추론 허용을 의미하지 않습니다. 모든 service_use_allowed=false.')

def render_execution_plan(plan):
    # 별도 컨테이너로 기존 카드의 짧은 현장 질문2~3개와 실행 계획을 구분한다.
    with st.container(border=True,key='execution_plan_'+plan['field']):
        st.markdown('**실행 행동**');st.write(plan['action'])
        st.write('**실행 전 확인** · '+plan['before'])
        st.write('**실행 후 기록** · '+plan['after'])
        decision=plan.get('decision')
        if decision:
            for r in decision['ranges']:st.caption(f"판단 참고: {r['value']:g} {r['unit']} / 문헌 {r['lower']:g}–{r['upper']:g} {r['unit']} · {r['scope']}")
        with st.expander(plan['label']+' 실행 계획의 연결 지표·근거·추가 자료',expanded=False):
            st.write('관련 지표: '+', '.join(LABELS[k] for k in plan['related_variables']))
            st.write(plan['rationale']);st.caption(plan['action_provenance'])
            for r in plan['research']:
                st.write(f"{r['label']} · {r['direction']} · 1SD 효과 {r['effect_1sd']} · 95% CI {r['interval']}")
                st.caption(r['uncertainty']+' · '+r['scope'])
            for source in plan['sources']:
                st.markdown(f"[{source['citation']}]({source['url']})");st.caption(source['applicability'])
            if not plan['sources']:st.caption('검증된 해당 재배 문헌 근거 부족 · 운영·측정 확인만 제공합니다.')
            st.write('추가 자료: '+' / '.join(plan['required_data']));st.caption(plan['conditional_method'])

def render_timeline(support):
    st.subheader('단계별 관리 계획')
    st.caption('자료 확인과 실행의 선행 조건에 따른 순서이며 편차로 계산한 관리 우선순위가 아닙니다.')
    for phase in support['timeline']:
        with st.expander(phase['phase'],expanded=False):
            for action in phase['actions']:st.write(action)
