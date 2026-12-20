"""관리 판단에 필요한 선택적 현장 조건과 독립 연구 해석 표시."""
from dataclasses import asdict
import streamlit as st
from .management_decisions import ManagementContext
from .research_scenarios import fingerprint,session_context
from .management_decisions import decide_field
from .benchmark import LABELS as METRIC_LABELS,UNITS
from .management_ux import FIELDS
from .farm_context import OPTIONS,LABELS,applied_context,context_identity

def render_context(record,revision):
    identity=fingerprint(dict(record=asdict(record) if record else None,revision=revision))
    if st.session_state.get('mgmt_context_identity')!=identity:
        for key in list(st.session_state):
            if key.startswith('mgmt_ctx_'):del st.session_state[key]
        st.session_state['mgmt_context_identity']=identity
    values={}
    with st.expander('문헌 적용을 위한 재배·생육 조건 확인(선택)',expanded=False):
        st.caption('월별 기준표 생육 시기에서 아래 단계를 자동 추정하지 않습니다. 현장 자료로 확인한 조건만 선택하세요. 관찰값은 모델 진단이 아닙니다.')
        draft=st.session_state.get('mgmt_context_draft',{}) if draft_identity(st.session_state)==identity else asdict(applied_context(st.session_state,record))
        st.caption('농가 데이터 입력에서 적용한 조건을 불러옵니다. 이 패널의 변경은 현재 적용 자료의 조건에만 반영되며 입력 중인 초안을 바꾸지 않습니다.')
        for name,options in OPTIONS.items():
            key='mgmt_ctx_'+name
            if key not in st.session_state and name in draft:st.session_state[key]=draft[name]
            values[name]=st.selectbox(LABELS[name],list(options),index=None,format_func=lambda v,o=options:o[v],key=key)
        for name,label in [('ventilation_safe','외기·장치 조건상 환기 방법을 검토할 수 있음을 확인'),
            ('afternoon_heat_confirmed','고온·강광 발생이 오후 시간대임을 확인'),('work_safe','피복물 개폐·세척 등 작업 안전과 보온 손실을 확인'),
            ('soil_analysis_confirmed','토양분석·현재 시비 자료를 현장에서 확인'),
            ('nutrient_profile_confirmed','품종·배지·원수/급배액 자료가 해당 국내 수경 설명에 맞음을 현장에서 확인'),
            ('confirmed','선택한 조건을 현장 자료로 확인했으며 해당 범위에만 적용함을 확인')]:
            key='mgmt_ctx_'+name
            if key not in st.session_state and name in draft:st.session_state[key]=draft[name]
            values[name]=st.checkbox(label,key=key)
        st.session_state['mgmt_context_draft']=values.copy();st.session_state['mgmt_context_draft_identity']=identity
        if record is not None:
            st.session_state['applied_farm_context']=dict(identity=context_identity(record,revision),values=values.copy())
    return ManagementContext(**values)

def draft_identity(state):return state.get('mgmt_context_draft_identity')

def select_scenario_for_management(signature,context):
    saved=st.session_state.get('ds_pair_result')
    if st.session_state.get('ds_use_for_management') and saved and saved['response']['status']=='research_pair_only':
        result=saved['response']['result']
        st.session_state['ds_management_selected']=dict(signature=signature,context=context,result_sha=fingerprint(result),artifact=result['artifact_fingerprint'])
    else:st.session_state.pop('ds_management_selected',None)

def selected_scenario(state,links,record,chosen_id):
    selection=state.get('ds_management_selected');saved=state.get('ds_pair_result')
    if not selection or not saved or not state.get('ds_use_for_management') or not state.get('ds_scenario_assumption'):return None
    if saved.get('signature')!=selection.get('signature') or saved['response']['status']!='research_pair_only':return None
    if selection['context']!=session_context(record,chosen_id,state.get('input_revision',0)):return None
    result=saved['response']['result'];bundle=links['yield_model' if result['model']=='yield' else 'growth']
    if not bundle.ready or bundle.fingerprint!=selection['artifact'] or fingerprint(result)!=selection['result_sha']:return None
    return result

def scenario_review(result,evidence):
    """선택한 연구의 출력 차이를 설명. 현재 농가 판단이나 재배 명령으로 합치지 않는다."""
    if not result:return None
    text=['사용자가 선택한 독립 연구 시나리오 설명입니다. 현재 농가의 모델 출력이 아닙니다.']
    if result['model']=='yield':
        change=result['difference']['model_output_difference']
        text.append(f'모델 출력 차이는 {change:+.6g} {result["difference"]["unit"]}입니다. 생산량 기간·급액량 대상이 미확인인 학습 척도의 차이입니다.')
        text.append('줄기굵기·화방높이 변경은 생육 관측값의 가상 변경이며 실행 가능한 제어 설정을 뜻하지 않습니다. 출력 증가를 관리 효과로 채택하지 않습니다.')
    else:
        d=result['difference'];text.append(f'대리 클래스는 {d["before_class"]} → {d["after_class"]}, 클래스 확률 차이는 {d["class_probability_difference"]}입니다. 실제 장해/질병 감소가 아닙니다.')
        text.append('같은 연구 참조의 가상 입력 차이입니다. 조건별 실제 관리 방법은 재배 방식·단계를 별도로 확인해야 합니다.')
    text.append('모델 방향만으로 관수·EC·환경 설정을 변경하지 않고 공식 문헌 적용 조건과 함께 검토합니다.')
    virtual={}
    for side in ('before','after'):
        o=result[side]['output'];values=o['inputs'] if result['model']=='yield' else o['actual_pipeline_input']
        rows=[dict(variable=k,current=values.get(k),label=METRIC_LABELS[k],unit=UNITS[k]) for _,keys in FIELDS.values() for k in keys]
        virtual[side]={field:decide_field(field,dict(has_record=True,rows=rows),evidence,ManagementContext(),
            units_confirmed=True,confirmed_variables=values.keys()) for field in FIELDS}
    for field in FIELDS:
        before,after=virtual['before'][field],virtual['after'][field]
        if after['ranges']:
            text.append('가상 '+FIELDS[field][0]+': '+before['category']+' → '+after['category']+' · '+after['reason'])
    text.append('가상 판단도 학습 척도·측정 정의 가정에 한정됩니다. 현재 농가의 재배 조건을 복사하지 않았으며 조건별 방법은 추가 확인 전까지 적용하지 않습니다.')
    return dict(scope='사용자 선택 독립 연구 시나리오',explanations=text,model=result['model'],
        virtual_before=virtual['before'],virtual_after=virtual['after'],actual_farm_result=False)

def render_management_decision(decision):
    st.markdown('**관리 판단 · '+decision['category']+'**')
    st.write(decision['reason'])

def enrich_model_states(support,selection):
    for index,m in enumerate(support['models']):
        inputs=m['inputs'];missing=sum(r.get('현재 적용값')=='미입력' for r in inputs)
        definitions=sum(r.get('측정 정의 확인')=='사용자 확인' for r in inputs)
        units=sum(r.get('단위 확인')=='사용자 확인' for r in inputs)
        within=sum(r.get('관측 범위',r.get('전체 학습 관측 범위'))=='범위 내' for r in inputs)
        modelkey='yield' if index==1 else 'growth' if index==2 else 'factor'
        selected=bool(selection and selection['model']==modelkey)
        m['application_summary']=dict(입력충족=f'{len(inputs)-missing}/{len(inputs)}' if inputs else '연구 통계 조회',
            측정정의확인=f'{definitions}/{len(inputs)}' if inputs else '기준표 연구',
            단위확인=f'{units}/{len(inputs)}' if inputs else '기준표 연구',
            개별학습범위=f'{within}/{len(inputs)}' if inputs else '해당 없음',
            농가모델출력='미제공 · 실제 농가 추론 제한',독립연구출력='사용자가 선택한 결과 있음' if selected else '미선택/미실행')
    return support
