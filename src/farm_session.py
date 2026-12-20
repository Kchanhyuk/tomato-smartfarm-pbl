"""한 브라우저 세션의 적용 자료와 위젯 임시값을 분리한다. 디스크/DB 저장 없음."""
from copy import deepcopy

APPLIED_KEYS=('farm_record','confirmed_variables','units_confirmed','chosen_reference_id','input_revision','applied_farm_context')
CONTROL_KEYS=frozenset({'chat_mode','chat_engine','chat_gen_ack',
    'registered_model','registered_variant','registered_condition','registered_assumption',
    'ds_use_for_management','management_growth_variant','growth_variant','growth_stage','growth_condition','growth_assumption','growth_sample',
    'yield_test_height_unit','yield_test_assumption','yield_test_irrigation_daily','yield_test_stem_diameter','yield_test_inflorescence_height'})

def retain_controls(state):
    """이미 존재하는 선택만 위젯 정리에서 분리. 버튼/업로더·미입력 기본값은 저장 안 함."""
    for key in list(state):
        from .benchmark import METRICS
        flow_control=key.startswith('wf_') and not key.startswith('wf_json_') and (key.endswith(tuple('_'+k for k in METRICS)+('_ack','_stage','_variant','_condition','_source','_bridge','_reference')) or key.startswith('wf_link_'))
        if key in CONTROL_KEYS or key.startswith(('candidate_','growth_value_','ds_scenario_')) or flow_control:
            state[key]=state[key]

def checkpoint_farm(state):
    if state.get('farm_record') is not None:
        state['_applied_farm_session']=deepcopy({k:state[k] for k in APPLIED_KEYS if k in state})

def ensure_farm_session(state):
    saved=state.get('_applied_farm_session')
    if saved and state.get('_farm_session_managed') and 'farm_record' not in state:
        for key,value in saved.items():state.setdefault(key,deepcopy(value))
    elif 'farm_record' not in state:
        # 기존 호출자가 직접 넣고 삭제한 자료는 최종 적용 트랜잭션으로 간주하지 않는다.
        state.pop('_applied_farm_session',None)
    retain_controls(state)
    checkpoint_farm(state)

def apply_farm(state,record,confirmed,units_confirmed):
    """명시적인 최종 적용만 자료 교체. 관련 결과는 기존 지문 검증에 더해 즉시 해제."""
    state.update(farm_record=deepcopy(record),confirmed_variables=list(confirmed),units_confirmed=bool(units_confirmed),
        chosen_reference_id=None,input_revision=state.get('input_revision',0)+1)
    state['_farm_session_managed']=True
    for key in ('applied_farm_context','registered_test_draft','registered_test_results','registered_request_identity',
                'ds_management_selected','chat_gen_consent'):
        state.pop(key,None)
    state['chat_gen_ack']=False
    checkpoint_farm(state)

def clear_farm(state):
    for key in (*APPLIED_KEYS,'_applied_farm_session','_farm_session_managed','csv_applied_signature','registered_test_draft',
                'registered_test_results','registered_request_identity','ds_management_selected','chat_gen_consent'):
        if key!='input_revision':state.pop(key,None)
    state['input_revision']=state.get('input_revision',0)+1
    state['manual_applied']=False;state['chat_gen_ack']=False
