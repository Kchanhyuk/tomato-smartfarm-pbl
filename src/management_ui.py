"""농가에게 요약·현장 질문을 먼저 보여주고 연구/문헌은 접어서 보존한다."""
import pandas as pd
import streamlit as st
from .benchmark import LABELS
from .management import load_knowledge,research_links,build_check,CHECK_GROUPS,LIMIT,METHOD_LIMIT,citation
from .management_ux import field_cards,additional_materials,scope_note,farmer_report_csv,farmer_report_html
from .growth_research import VARIANTS,inspect_growth_model
from .decision_support import build_support,decision_csv,decision_html
from .decision_support_ui import render_support_summary,render_execution_plan,render_timeline
from .research_scenarios_ui import render_scenarios
from .management_evidence import load_evidence
from .management_decisions import refine_support
from .management_decisions_ui import render_context,selected_scenario,scenario_review,enrich_model_states,OPTIONS
from .farm_research_bridge import linked_results
from .farm_management_integration import integrate_management,integrated_csv,integrated_html
from .farm_management_ui import render_overview,render_registered_research


def current_importance(links):
    bundle=links['growth'];variant=st.session_state.get('management_growth_variant')
    stored=st.session_state.get('management_importance_info')
    if bundle.ready and stored and stored[:2]==(variant,bundle.fingerprint) and stored[2].status=='research_info':
        return stored[2].output
    return None


def load_importance(root,variant,fingerprint):
    st.session_state['management_importance_info']=(variant,fingerprint,inspect_growth_model(root,variant))


def render_item(row,growth_info):
    st.markdown('**'+row['label']+'**')
    a,b=st.columns(2);a.metric('현재 측정값',row['current_text']);b.metric('참고 기준값',row['reference_text'])
    st.write('**차이** · '+row['difference_text']+' · '+row['status'])
    scaled=row['scaled_difference']
    st.caption('IQR 척도 편차: '+(f'{scaled:+.3f}' if scaled is not None else '계산 보류')+' · 위험도/관리 우선순위가 아닙니다.')
    st.caption('기준값 검토: '+row['reference_review'])
    st.write('**현장 확인** · '+row['field_checks'])
    st.write('**관련 연구** · '+row['research'])
    st.caption('저장 회귀의 표준화 계수는 1SD 효과와 같은 척도입니다. 개별 농가의 수확량 증감이 아닙니다.')
    importance=next((v['importance'] for v in growth_info['importances'] if v['variable']==row['variable']),None) if growth_info else None
    if importance is not None:st.write(f'**선택 연구 모델 변수 중요도** · {importance:.6g} · '+VARIANTS[growth_info['variant']])
    else:st.caption('분류 변수 중요도: 관련 연구 영역에서 모델을 명시적으로 선택·조회하면 표시합니다.')
    if not row['principles']:st.caption('해당 항목의 검증된 재배 원리는 연결 보류입니다.')
    for item in row['principles']:
        st.write('**재배 원리** · '+item['summary'])
        st.caption(scope_note(item)+' · '+item['limitations'])
        st.markdown(f"[{citation(item)}]({item['source_url']})")


def render_research(root,links,go_to,knowledge):
    st.subheader('관련 연구 결과 및 공식 문헌 근거')
    with st.expander('조원 연구 결과 자세히',expanded=False):
        st.subheader('관련 연구 결과')
        st.caption('전체 기준표 연구와 개별 농가의 편차는 다른 정보입니다. 연구 테스트 출력은 점검에 사용하지 않습니다.')
        factor=links['factor']
        st.markdown('**승현 · 수확량 영향 요인 연구**')
        if factor.ready:st.write(f"기준표 {factor.analysis['source_rows']}행 중 {factor.analysis['analysis_rows']}행의 동일 조건 내 관계입니다. 인과관계·개별 농가 효과가 아닙니다.")
        else:st.info(factor.message)
        st.button('수확량 영향 요인 분석으로 이동',key='management_factor',on_click=go_to,args=('수확량 영향 요인 분석',))
        st.markdown('**혜리 · 수확량 예측 연구**')
        bundle=links['yield_model']
        if bundle.ready:st.write('모델 입력: '+', '.join(LABELS[s['name']] for s in bundle.metadata['input_schema']))
        else:st.info(bundle.message)
        st.caption('급액량 측정 대상·단위와 생산량 집계 기간 미확인으로 실제 농가 추론은 제한합니다.')
        st.button('수확량 예측 연구로 이동',key='management_yield',on_click=go_to,args=('수확량 예측',))
        st.markdown('**민성 · 생산량 순위 대리 분류 연구**')
        bundle=links['growth']
        if bundle.ready:
            st.write('입력 변수: '+', '.join(LABELS[k] for k in bundle.features))
            variant=st.selectbox('변수 중요도를 확인할 연구 모델',[None,*VARIANTS],
                format_func=lambda k:VARIANTS.get(k,'명시적으로 선택하세요'),key='management_growth_variant')
            st.button('저장 모델의 변수 중요도 조회',key='management_importance',disabled=variant is None,
                on_click=load_importance,args=(root,variant,bundle.fingerprint))
            growth_info=current_importance(links)
            if growth_info:
                table=pd.DataFrame(growth_info['importances']);table['변수']=table.variable.map(LABELS)
                st.dataframe(table[['변수','importance']].rename(columns={'importance':'불순도 감소 중요도'}),hide_index=True,width='stretch')
            stored=st.session_state.get('management_importance_info')
            if stored and stored[:2]==(variant,bundle.fingerprint) and stored[2].status!='research_info':st.info(stored[2].message)
        else:st.info(bundle.message)
        st.caption('생산량 하위 순위 대리 라벨이며 실제 생육 이상·질병 정답이 아닙니다. 중요도는 인과관계·위험 원인이 아닙니다. 운영 기본 모델은 선택하지 않습니다.')
        st.button('생육 이상 분류 연구로 이동',key='management_growth',on_click=go_to,args=('생육 이상 진단',))
    with st.expander('공식 문헌 출처·적용 조건 및 검증 상태',expanded=False):
        st.write(knowledge.message)
        for item in knowledge.items:
            st.markdown(f"[{item['topic']} · {citation(item)}]({item['source_url']})")
            st.caption(scope_note(item)+' · '+item['limitations'])
        st.write('공식 PDF는 2020년 개정9판입니다. HWP 중복, 조원 정리·개별 사례·임의 기준은 구분해 보관합니다.')
        st.write('CO₂ mg/L·ppm 혼용은 수치 검증 전입니다. 옛 농약 등록 정보, 약제·급액량·환경 설정 처방은 사용하지 않습니다.')
        st.caption('원문·검색 가공 자료는 공개·재배포 검토 전 로컬 보관 중입니다. RAG/LLM은 연결하지 않았습니다.')


def render_management(root,frame,go_to):
    st.title('환경관리 개선안')
    from .research_flow_ui import management_results
    management_results(root,frame)
    with st.expander('최종 연구 확장 · 병해 예방과 센서·환경 기록 관리'):
        st.write('시간대별 고습·결로가 확인되면 환기·제습·순환팬 운전과 실제 잎 젖음, 배수 상태를 함께 점검하세요. '
                 '병해 증상 확인 없이 환경 기록만으로 발병을 확정하거나 약제를 처방하지 않습니다.')
        st.write('온도가 이슬점보다 낮게 기록되거나 습도가 장기간 고정되면 센서 점검 전 수치 처방을 보류하세요. '
                 '연구 보고서의 센서 필터·지속시간·등급은 임의 탐색 기준을 포함하며 공식 경보 기준이 아닙니다.')
        st.button('규칙·시간 기록 연구 분석으로 이동',key='final_management_growth',on_click=go_to,args=('생육 이상 진단',))
        st.button('조사 시점별 생산량 연구 재현으로 이동',key='final_management_yield',on_click=go_to,args=('수확량 예측',))
    st.caption('현재 측정값·재배 조건과 공식 문헌을 함께 검토하여 유지할 관리와 조건부 개선 방법을 확인하세요.')
    record=st.session_state.get('farm_record');knowledge=load_knowledge(root);links=research_links(root)
    evidence=load_evidence(root)
    report=build_check(frame,record,candidate_id=st.session_state.get('chosen_reference_id'),
        confirmed_variables=st.session_state.get('confirmed_variables',[]),
        units_confirmed=st.session_state.get('units_confirmed',False),knowledge=knowledge,links=links)
    cards=field_cards(report);growth_info=current_importance(links)
    support=build_support(report,knowledge,links,record,
        units_confirmed=st.session_state.get('units_confirmed',False),
        confirmed_variables=st.session_state.get('confirmed_variables',[]))
    st.subheader('현재 농가 기본정보')
    with st.container(border=True):
        st.markdown('**'+report['info']['농가명']+'**')
        st.write(' · '.join(report['info'][k] for k in ('작물','시설','생육시기')))
        st.caption(report['info']['자료구분'])
        with st.expander('기준 선정 근거 및 후보',expanded=False):
            for key in ('누적일사량','외기기온','선택기준','비교상태','재배방식'):st.write(f"**{key}** · {report['info'][key]}")
            st.write('같은 생육 시기에서 누적일사량·외기기온을 모두 포함하는 구간별 최대 생산량 행을 참고합니다. 경계·동률 후보를 보존합니다.')
            st.write('현재 후보: '+(', '.join(report['candidates']) or '없음'))
            st.button('비교 기준 확인·변경',key='management_comparison',on_click=go_to,args=('우수농가 환경 비교',))
        context=render_context(record,st.session_state.get('input_revision',0))
    if context.confirmed:
        report['info']={**report['info'],
            '재배방식':'사용자 현장 확인: '+OPTIONS['cultivation'].get(context.cultivation,'미확인'),
            '문헌적용생육단계':OPTIONS['phase'].get(context.phase,'미확인')}
        report['limitations']=[('문헌 적용 조건은 사용자가 별도로 현장 확인한 범위에만 적용합니다. 원 농가 입력·모델 추론 정책은 변경하지 않았습니다.' if s==METHOD_LIMIT else s) for s in report['limitations']]
    support=refine_support(support,report,evidence,context,
        units_confirmed=st.session_state.get('units_confirmed',False),
        confirmed_variables=st.session_state.get('confirmed_variables',[]))
    selected=selected_scenario(st.session_state,links,record,st.session_state.get('chosen_reference_id'))
    enrich_model_states(support,selected)
    support['selected_scenario_review']=scenario_review(selected,evidence)
    linked=linked_results(st.session_state,links,frame)
    integrated=integrate_management(report,support,context,links,record,linked,selected)
    if record is None:
        st.info('농가 데이터를 입력하면 비교 가능한 항목과 점검 내용을 표시합니다.')
        st.button('농가 데이터 입력으로 이동',key='management_input',on_click=go_to,args=('농가 데이터 입력',))
    elif '테스트' in record.input_kind:st.warning('테스트 입력 · 실제 농가 자료가 아닙니다.')
    render_overview(integrated)
    st.subheader('환경관리 점검 요약')
    for columns,keys in [(st.columns(2),[('comparable','비교 가능한 항목 수'),('above','참고 기준보다 높은 항목 수')]),
                         (st.columns(2),[('below','참고 기준보다 낮은 항목 수'),('pending','추가 확인이 필요한 항목 수')])]:
        for col,(key,label) in zip(columns,keys):col.metric(label,f"{report['counts'][key]}개" if record else '데이터 입력 대기')
    st.caption(LIMIT)
    with st.expander('관련 연구 결과·모델 적용 상태 및 종합 분석 상세',expanded=False):
        render_support_summary(support)
    render_registered_research(root,frame,links)
    st.subheader('분야별 환경관리 점검 및 개선 제안')
    for card in cards:
        with st.container(border=True,key='management_field_'+card['key']):
            st.markdown('### '+card['label'])
            decision=support['decisions'][card['key']]
            st.markdown('**'+decision['category']+'** · '+decision['reason'])
            st.markdown('**'+card['headline']+'**')
            for row in card['lead']:
                st.markdown('**'+row['label']+'** · 현재 **'+row['current_text']+'** · 기준 '+row['reference_text']+' · 차이 **'+row['difference_text']+'**')
                if not row['comparable']:st.caption(row['status'])
            st.markdown('**현장에서 확인할 사항**')
            for action in decision['actions']:st.markdown('- 【'+action['kind']+'】'+action['text'])
            render_execution_plan(next(p for p in support['plans'] if p['field']==card['key']))
            with st.expander(card['label']+' 상세 분석 및 재배 근거 보기',expanded=False):
                recommendation=next(r for r in integrated['recommendations'] if r['field']==card['key'])
                for note in recommendation['research_notes']:st.write(note)
                for row in card['rows']:render_item(row,growth_info)
    render_timeline(support)
    st.subheader('추가 확인이 필요한 자료')
    for label,detail in additional_materials(report):st.write('**'+label+'** · '+detail)
    st.subheader('병해 및 생리장해 참고 정보')
    st.caption('요약 환경값만으로 발생 여부를 판단할 수 없습니다. 증상과 환경 지속 기록을 확인하세요.')
    for item in knowledge.items:
        if item['disease_reference']:
            with st.expander(item['topic']+' · 공식 문헌 참고',expanded=False):
                st.write(item['summary']);st.write(item['field_checks'])
                st.caption(scope_note(item)+' · '+item['limitations'])
                st.markdown(f"[{citation(item)}]({item['source_url']})")
    st.subheader('전체 항목 상세 분석')
    with st.expander('14개 항목의 측정값·비교 상태·연구 근거 전체 보기',expanded=False):
        sorting=st.toggle('정규화 편차 절댓값으로 탐색 정렬',value=False,key='management_sort',
            help='탐색 순서이며 위험도나 관리 우선순위가 아닙니다.')
        for group in CHECK_GROUPS:
            st.subheader(group+' 점검')
            rows=[r for r in report['rows'] if r['group']==group]
            if sorting:rows=sorted(rows,key=lambda r:(r['scaled_difference'] is None,-abs(r['scaled_difference'] or 0)))
            for row in rows:render_item(row,growth_info)
    render_research(root,links,go_to,knowledge)
    scenario=render_scenarios(root,links,record,st.session_state.get('chosen_reference_id'))
    if scenario and selected:
        scenario={**scenario,'management_review':support['selected_scenario_review']}
    growth_info=current_importance(links)
    st.subheader('환경관리 점검 보고서 다운로드')
    st.caption('CSV·인쇄용 HTML에 농가용 요약과 상세 연구 근거를 구분해 담습니다. 현재 세션에서만 생성하며 서버에 농가 자료를 저장하지 않습니다.')
    if growth_info:
        report['limitations'].append('선택 RF 연구 모델: '+growth_info['variant']+'; 저장 모델 불순도 감소 중요도: '+json_importances(growth_info)+'; 실제 농가 진단 아님.')
    report['limitations'].append('예측 연구 입력: 1일 급액량/줄기굵기/화방높이. 분류 연구는 14개 환경·생육·급액 변수 사용; 실제 농가 추론 제한.')
    st.download_button('점검 보고서 CSV 다운로드',integrated_csv(report,support,integrated,scenario),'environment_management_check.csv','text/csv',key='management_csv',disabled=record is None)
    st.download_button('인쇄용 점검 보고서 HTML 다운로드',integrated_html(report,support,integrated,scenario),'environment_management_check.html','text/html',key='management_html',disabled=record is None)


def json_importances(info):
    return '; '.join(LABELS[r['variable']]+'='+format(r['importance'],'.6g') for r in info['importances'])
