"""시나리오 전용 입력/상태. 현재 농가와 기존 예측·분류 테스트 세션을 복사하지 않는다."""
from dataclasses import asdict
import json
import streamlit as st
from .benchmark import LABELS,STAGES,STAGE_IDS
from .growth_research import VARIANTS
from .research_scenarios import (ScenarioDraft,SCENARIO_ASSUMPTION,fingerprint,session_context,
    scenario_signature,prepare_pair,compare_scenarios,result_is_current)
from .management_decisions_ui import select_scenario_for_management

PREFIX='ds_scenario_'

def remember_input(acknowledging=False,reset_height=None):
    st.session_state.pop('ds_management_selected',None)
    st.session_state['ds_use_for_management']=False
    if not acknowledging:st.session_state[PREFIX+'assumption']=False
    if reset_height:st.session_state[PREFIX+reset_height+'_inflorescence_height']=None
    draft=st.session_state.setdefault('ds_manual_draft',{})
    for key in list(st.session_state):
        if key.startswith(PREFIX):draft[key]=st.session_state[key]
    st.session_state.pop('ds_pair_result',None)

def reset_pair():
    for key in list(st.session_state):
        if key.startswith(PREFIX):del st.session_state[key]
    for key in ('ds_manual_draft','ds_pair_result','ds_last_signature','ds_management_selected','ds_use_for_management'):st.session_state.pop(key,None)

def restore(key):
    draft=st.session_state.get('ds_manual_draft',{})
    if key not in st.session_state and key in draft:st.session_state[key]=draft[key]

def select(label,options,key,**kwargs):
    restore(key)
    if st.session_state.get(key) not in options:st.session_state.pop(key,None)
    return st.selectbox(label,options,index=None,key=key,on_change=remember_input,**kwargs)

def render_scenarios(root,links,record,chosen_id):
    st.subheader('연구용 개선 시나리오 비교')
    result=None
    with st.expander('직접 지정한 두 테스트 입력의 연구 출력 비교',expanded=False):
        st.caption('현재 농가 입력·기존 테스트 결과를 자동으로 가져오지 않습니다. 모델은 출력 최대화를 위한 설정값을 탐색하지 않습니다.')
        model=select('시나리오 연구 모델',['yield','growth'],PREFIX+'model',
                     format_func=lambda k:'수확량 선형회귀' if k=='yield' else '생산량 순위 대리 RF')
        if model is None:
            st.session_state.pop('ds_pair_result',None)
            st.info('연구 모델을 명시적으로 선택하세요. 입력값은 자동 생성하지 않습니다.')
            return None
        bundle=links['yield_model' if model=='yield' else 'growth']
        if not bundle.ready:
            st.session_state.pop('ds_pair_result',None);st.info(bundle.message);return None
        variant=stage=condition=None
        if model=='growth':
            variant=select('시나리오 RF 전처리 방식',list(VARIANTS),PREFIX+'variant',format_func=lambda v:VARIANTS[v])
            stages=sorted(bundle.training.stage_id.unique(),key=STAGE_IDS.index)
            stage=select('두 테스트의 공통 생육 시기',stages,PREFIX+'stage',format_func=lambda s:STAGES[STAGE_IDS.index(s)])
            if variant=='original_condition_centering':
                conditions=bundle.training.loc[bundle.training.stage_id.eq(stage),'condition_id'].drop_duplicates().tolist()
                condition=select('두 테스트의 정확한 공통 저장 참조 조건',conditions,PREFIX+'condition',disabled=not conditions)
            elif variant=='fixed_stage_centering':st.caption('고정 시기 평균 방식은 선택한 시기만 참조합니다. 최근접 조건/임의 평균은 사용하지 않습니다.')
        else:st.caption('선형회귀는 생육 시기·기준 후보를 입력으로 사용하지 않습니다. 3개 입력과 관측 조합 범위를 검사합니다.')
        schemas=bundle.metadata['input_schema'];pairs=[];unit_pairs=[]
        for side,col in zip(('before','after'),st.columns(2)):
            with col:
                st.markdown('**'+('기존 테스트 조건' if side=='before' else '변경 테스트 조건')+'**')
                values={};units={s['name']:s['unit'] for s in schemas}
                if model=='yield':
                    key=PREFIX+side+'_height_unit';restore(key)
                    units['inflorescence_height']=st.selectbox('화방높이 입력 단위 · '+side,['cm','mm'],key=key,on_change=remember_input,args=(False,side))
                for spec in schemas:
                    variable=spec['name'];key=PREFIX+side+'_'+variable;restore(key)
                    values[variable]=st.number_input(LABELS[variable]+' ('+units[variable]+') · '+('기존 테스트' if side=='before' else '변경 테스트'),
                        value=None,step=.1,key=key,on_change=remember_input,help=spec['definition'])
                pairs.append(values);unit_pairs.append(units)
        draft=ScenarioDraft(model,pairs[0],pairs[1],unit_pairs[0],unit_pairs[1],variant,stage,condition)
        ctx=session_context(record,chosen_id,st.session_state.get('input_revision',0))
        signature=scenario_signature(draft,bundle,ctx)
        if st.session_state.get('ds_last_signature')!=signature:
            st.session_state.pop('ds_pair_result',None);st.session_state.pop('ds_management_selected',None)
            st.session_state['ds_use_for_management']=False
        st.session_state['ds_last_signature']=signature
        ready=False;requests=[]
        try:
            requests,checks=prepare_pair(bundle,draft)
            ready=all(c['status']=='within_domain' for c in checks)
            for check in checks:st.caption(check['case']+' · '+check['message'])
        except (ValueError,KeyError,TypeError) as exc:st.info(str(exc))
        st.caption('길이: 모델에 표시된 cm/mm 사용. 급액량 원 척도/0을 임의 환산·보정하지 않습니다. 생육값은 직접 제어 가능한 설정값이 아닙니다.')
        key=PREFIX+'assumption';restore(key)
        assumption=st.checkbox(SCENARIO_ASSUMPTION,key=key,on_change=remember_input,args=(True,))
        if not assumption:st.session_state.pop('ds_pair_result',None)
        st.button('시나리오 테스트 입력 초기화',key='ds_reset',on_click=reset_pair)
        if st.button('두 연구 시나리오 비교 실행',key='ds_run',type='primary',disabled=not(ready and assumption)):
            st.session_state['ds_pair_result']=dict(signature=signature,response=compare_scenarios(root,draft,assumptions_confirmed=assumption))
        saved=st.session_state.get('ds_pair_result')
        if result_is_current(saved,signature,assumption):
            response=saved['response']
            if response['status']!='research_pair_only':st.info('시나리오 보류 · '+response['message'])
            else:
                result=response['result'];st.write('**연구 테스트 출력 · 현재 농가의 결과가 아닙니다.**')
                st.checkbox('이 독립 연구 시나리오를 별도 관리 방향 검토에 연결',key='ds_use_for_management',
                    on_change=select_scenario_for_management,args=(signature,ctx))
                for label,col,key in zip(('기존 테스트','변경 테스트'),st.columns(2),('before','after')):
                    with col:
                        o=result[key]['output']
                        if model=='yield':st.metric(label+' · 모델 출력',f"{o['value']:.3f} {o['unit']}")
                        else:
                            st.write(label+' · 대리 클래스 '+str(o['predicted_class']))
                            st.write(o['class_meaning']);st.write('클래스 순서 '+str(o['class_order'])+' · 확률 '+str(o['class_probabilities']))
                            st.caption(o['probability_meaning'])
                if model=='yield':
                    st.write(f"모델 출력 차이(변경−기존): {result['difference']['model_output_difference']:+.6g} {result['difference']['unit']}")
                    st.caption('생산량 집계 기간 미확인. 실제 주별·누적 수확량/증가율이 아닙니다.')
                else:
                    st.write('대리 클래스 변경: '+str(result['difference']['class_changed']))
                    st.write('대리 클래스 확률 차이(변경−기존): '+str(result['difference']['class_probability_difference']))
                with st.expander('두 Pipeline에 실제 전달한 입력·검증·한계',expanded=False):
                    for key in ('before','after'):st.json(result[key])
                    st.write(result['control_interpretation']);st.write(result['limitations'])
                st.download_button('별도 연구 시나리오 JSON 다운로드',json.dumps(result,ensure_ascii=False,indent=2,allow_nan=False).encode('utf-8'),
                    'research_scenario_pair.json','application/json',key='ds_download')
    return result
