"""명시적으로 등록된 테스트 자료만 연구 초안/정확한 결과 재사용에 연결한다."""
from dataclasses import asdict
from .web_service import INPUT_KINDS
from .benchmark import UNITS,select_reference
from .farm_context import context_identity
from .research_scenarios import fingerprint
from .yield_research import FEATURES,prepare_test_input,input_domain,predict_research_test,runtime_status
from .growth_research import prepare_growth_input,growth_input_domain,predict_growth_test
from .model_contracts import ModelResponse

def test_registered(record):return record is not None and record.input_kind==INPUT_KINDS[0]

def source_identity(state,record):
    return fingerprint(dict(record=context_identity(record,state.get('input_revision',0)),
        candidate=state.get('chosen_reference_id'),units=state.get('units_confirmed',False),
        definitions=sorted(state.get('confirmed_variables',[])),context=state.get('applied_farm_context')))

def load_registered_draft(state):
    record=state.get('farm_record')
    if not test_registered(record):raise ValueError('명시적으로 테스트 입력으로 등록한 자료만 불러올 수 있습니다. 실제 농가 자료는 사용할 수 없습니다.')
    state['registered_test_draft']={'source':source_identity(state,record),'values':dict(record.values),
                                    'stage_id':record.stage_id,'input_kind':'registered_test_draft'}
    state.pop('registered_test_results',None)

def exact_conditions(frame,record):
    if frame is None or record is None:return []
    rows=select_reference(frame,record.stage_id,record.solar_radiation,record.outside_temperature).matched
    # 기존 proxy_reference의 조건 키(조건칸+'℃')와 동일한 표기만 사용한다.
    return list(dict.fromkeys(row.stage.replace(' ','')+' | 일사 '+row.raw_solar_radiation+' | 외기 '+row.raw_outside_temperature+'℃'
                             for row in rows.itertuples()))

def prepare_registered(state,links,frame,model,variant=None,condition=None):
    record=state.get('farm_record');draft=state.get('registered_test_draft')
    if not test_registered(record):raise ValueError('실제 농가 자료의 추론은 제한합니다.')
    if not draft or draft['source']!=source_identity(state,record):raise ValueError('등록 자료나 확인 조건이 바뀌었습니다. 연구 초안을 다시 불러오세요.')
    if draft.get('values')!=record.values or draft.get('stage_id')!=record.stage_id:
        raise ValueError('연구 초안과 등록 테스트 입력이 일치하지 않습니다. 다른 값으로 대체하지 않습니다.')
    if model not in ('yield','growth'):raise ValueError('연구 모델을 명시적으로 선택하세요.')
    bundle=links['yield_model' if model=='yield' else 'growth']
    if not bundle.ready:raise ValueError(bundle.message)
    ready,message=runtime_status(bundle)
    if not ready:raise ValueError(message)
    keys=FEATURES if model=='yield' else bundle.features
    missing=[k for k in keys if draft['values'].get(k) is None]
    if missing:raise ValueError('필수값 미입력: '+', '.join(missing)+' · 대체하지 않습니다.')
    if not state.get('units_confirmed') or set(keys)-set(state.get('confirmed_variables',[])):
        raise ValueError('모든 모델 입력의 단위·측정 정의를 테스트 가정으로 확인해야 합니다. 미확인 값을 환산하지 않습니다.')
    values={k:draft['values'][k] for k in keys};units={k:UNITS[k] for k in keys}
    if model=='yield':
        request=prepare_test_input(values,units,bundle);status,message=input_domain(bundle,request)
    else:
        if variant=='original_condition_centering' and condition not in exact_conditions(frame,record):
            raise ValueError('등록 테스트의 생육 시기·일사·외기에 정확히 대응하는 참조 조건을 선택하세요. 최근접은 적용하지 않습니다.')
        request=prepare_growth_input(bundle,variant,draft['stage_id'],condition,values,units)
        status,message=growth_input_domain(bundle,request)
    if status!='within_domain':raise ValueError(message)
    return request,bundle

def result_matches(saved,request,bundle,model):
    if not isinstance(saved,(tuple,list)) or len(saved)!=3 or saved[0]!=request or saved[1]!=bundle.fingerprint:return False
    response=saved[2]
    if not isinstance(response,ModelResponse):return False
    output=response.output
    version=bundle.metadata['model_version'] if model=='yield' else bundle.variants[request.variant]['metadata']['model_version']
    if response.status!='research_only' or response.model_version!=version or not isinstance(output,dict):return False
    if (output.get('artifact_fingerprint')!=bundle.fingerprint or output.get('service_use_allowed') is not False
        or output.get('actual_farm_inference') is not False or output.get('input_kind')!='research_test_only'):return False
    keys=FEATURES if model=='yield' else bundle.features
    expected=dict(zip(keys,request.values))
    if model=='yield':actual=output.get('inputs')
    else:
        actual=output.get('actual_pipeline_input',{})
        if output.get('variant')!=request.variant or output.get('stage_id')!=request.stage_id or output.get('condition_id')!=request.condition_id:return False
        expected={**expected,'stage_id':request.stage_id}
        if request.condition_id is not None:expected['condition_id']=request.condition_id
    units=dict(zip(keys,request.units)) if model=='growth' else {s['name']:s['unit'] for s in bundle.metadata['input_schema']}
    return actual==expected and output.get('units')==units

def execute_registered(root,state,links,frame,model,*,assumptions_confirmed=False,variant=None,condition=None):
    if assumptions_confirmed is not True:raise ValueError('연구 가정을 명시적으로 확인하세요.')
    request,bundle=prepare_registered(state,links,frame,model,variant,condition)
    # 이미 실행한 독립 테스트도 정확히 일치할 때만 명시적 실행 버튼으로 재사용한다.
    saved=state.get('yield_test_result' if model=='yield' else 'growth_test_result')
    previous=state.get('registered_test_results',{}).get(model)
    reused=False;origin='등록 테스트 자료에서 명시적으로 실행'
    if previous and previous['source']==source_identity(state,state['farm_record']):
        candidate=(previous['request'],previous['artifact'],previous['response'])
        if fingerprint(asdict(previous['response']))==previous['response_sha'] and result_matches(candidate,request,bundle,model):
            saved=candidate;origin=previous['origin']
    if result_matches(saved,request,bundle,model):
        response=saved[2];reused=True
        if not previous:origin='입력·단위·모델·참조가 일치하는 기존 독립 연구 테스트를 명시적으로 연결'
    else:
        response=(predict_research_test if model=='yield' else predict_growth_test)(root,request,assumptions_confirmed=True)
    if response.status!='research_only':raise ValueError(response.message)
    result=dict(source=source_identity(state,state['farm_record']),request=request,artifact=bundle.fingerprint,
        response=response,response_sha=fingerprint(asdict(response)),origin=origin,reused=reused,
        scope='등록 테스트에 일치하는 연구 결과 · 실제 농가 추론 아님',selected=True)
    state.setdefault('registered_test_results',{})[model]=result
    return result

def linked_results(state,links,frame):
    """현재 자료/정의/모델/참조와 맞는 명시적 결과만 반환. 변경·초기화된 결과는 제외."""
    result={}
    for model,saved in state.get('registered_test_results',{}).items():
        if not saved.get('selected'):continue
        try:
            req=saved['request'];variant=getattr(req,'variant',None);condition=getattr(req,'condition_id',None)
            request,bundle=prepare_registered(state,links,frame,model,variant,condition)
            if saved['source']!=source_identity(state,state['farm_record']):continue
            if fingerprint(asdict(saved['response']))!=saved['response_sha']:continue
            if not result_matches((req,saved['artifact'],saved['response']),request,bundle,model):continue
        except (ValueError,KeyError,TypeError,AttributeError):continue
        result[model]=dict(scope=saved['scope'],origin=saved['origin'],reused=saved['reused'],
            result=asdict(saved['response']),request=asdict(req),source=saved['source'],
            artifact=saved['artifact'],actual_farm_result=False)
    return result
