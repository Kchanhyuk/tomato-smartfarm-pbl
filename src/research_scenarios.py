"""명시적 연구 가정과 두 테스트 입력만 사용하는 시나리오 비교. 최적화/농가 추론 없음."""
from dataclasses import asdict,dataclass
import hashlib
import json
from .yield_research import (load_yield_bundle,prepare_test_input,input_domain,predict_research_test,
                             FEATURES,runtime_status)
from .growth_research import (load_growth_bundle,prepare_growth_input,growth_input_domain,predict_growth_test,VARIANTS)

SCENARIO_ASSUMPTION=('두 입력은 실제 농가 자료가 아닌 연구 테스트이며 학습 기준표와 동일한 측정 정의·숫자 척도를 따른다고 가정합니다. '
    '생육 측정값은 제어 설정값이 아닙니다. 출력 차이는 실제 수확량 증가나 관리 행동의 인과효과가 아니며 RF 확률은 질병·장해 확률이 아닙니다.')

@dataclass(frozen=True)
class ScenarioDraft:
    model:str
    before:dict
    after:dict
    before_units:dict
    after_units:dict
    variant:str|None=None
    stage_id:str|None=None
    condition_id:str|None=None
    input_kind:str='manual_research_pair'

def fingerprint(value):
    return hashlib.sha256(json.dumps(value,ensure_ascii=False,sort_keys=True,allow_nan=False).encode('utf-8')).hexdigest()

def session_context(record,chosen_id,revision):
    # 농가 입력은 상태 무효화에만 사용하며 모델 입력으로 전달하지 않는다.
    return fingerprint(dict(record=asdict(record) if record else None,chosen_id=chosen_id,revision=revision))

def scenario_signature(draft,bundle,context=''):
    return fingerprint(dict(draft=asdict(draft),artifact=bundle.fingerprint,context=context))

def prepare_pair(bundle,draft):
    if type(draft) is not ScenarioDraft or draft.input_kind!='manual_research_pair':raise ValueError('직접 지정한 연구용 테스트 입력 두 개만 허용합니다.')
    if not bundle.ready:raise ValueError(bundle.message)
    if draft.model=='yield':
        if any(v is not None for v in (draft.variant,draft.stage_id,draft.condition_id)):
            raise ValueError('수확량 모델은 생육 시기/조건/변형을 입력으로 받지 않습니다.')
        prepare=lambda values,units:prepare_test_input(values,units,bundle)
        domain=input_domain
    elif draft.model=='growth':
        prepare=lambda values,units:prepare_growth_input(bundle,draft.variant,draft.stage_id,draft.condition_id,values,units)
        domain=growth_input_domain
    else:raise ValueError('연구 모델을 명시적으로 선택하세요.')
    requests=[];checks=[]
    for label,values,units in [('기존 테스트 조건',draft.before,draft.before_units),('변경 테스트 조건',draft.after,draft.after_units)]:
        try:
            request=prepare(values,units);status,message=domain(bundle,request)
            requests.append(request);checks.append(dict(case=label,status=status,message=message))
        except (ValueError,TypeError,KeyError,OverflowError) as exc:
            requests.append(None);checks.append(dict(case=label,status='invalid_input',message=str(exc)))
    return requests,checks

def compare_scenarios(root,draft,*,assumptions_confirmed=False):
    if assumptions_confirmed is not True:return dict(status='assumption_required',message='연구 가정을 먼저 확인하세요.',result=None)
    if type(draft) is not ScenarioDraft or draft.input_kind!='manual_research_pair':
        return dict(status='invalid_input',message='농가 객체·기존 테스트 결과를 자동 입력하지 않습니다.',result=None)
    if draft.model not in ('yield','growth'):return dict(status='invalid_input',message='연구 모델을 선택하세요.',result=None)
    bundle=load_yield_bundle(root) if draft.model=='yield' else load_growth_bundle(root)
    try:
        requests,checks=prepare_pair(bundle,draft)
        if any(c['status']!='within_domain' for c in checks):
            return dict(status='withheld',message='두 테스트 조건을 모두 충족해야 실행합니다.',checks=checks,result=None)
        ready,message=runtime_status(bundle)
        if not ready:return dict(status='runtime_unavailable',message=message,checks=checks,result=None)
        predict=predict_research_test if draft.model=='yield' else predict_growth_test
        responses=[]
        for request in requests:
            response=predict(root,request,assumptions_confirmed=True)
            if response.status!='research_only':
                return dict(status='execution_withheld',message=response.message,checks=checks,result=None)
            if response.output['artifact_fingerprint']!=bundle.fingerprint:
                return dict(status='artifact_changed',message='실행 도중 모델 산출물이 변경되어 비교를 보류합니다.',result=None)
            responses.append(response)
        if draft.model=='yield':
            delta=dict(model_output_difference=responses[1].output['value']-responses[0].output['value'],
                       unit=responses[0].output['unit'],aggregation_period=None)
        else:
            delta=dict(before_class=responses[0].output['predicted_class'],after_class=responses[1].output['predicted_class'],
                class_changed=responses[0].output['predicted_class']!=responses[1].output['predicted_class'],
                class_probability_difference={str(k):responses[1].output['class_probabilities'][str(k)]-responses[0].output['class_probabilities'][str(k)] for k in (0,1)})
        result=dict(data_kind='independent_manual_research_scenario',model=draft.model,variant=draft.variant,
            stage_id=draft.stage_id,condition_id=draft.condition_id,assumption=SCENARIO_ASSUMPTION,
            before=asdict(responses[0]),after=asdict(responses[1]),difference=delta,
            artifact_fingerprint=bundle.fingerprint,service_use_allowed=False,actual_farm_inference=False,
            control_interpretation='측정값의 가상 변경이며 실제 장치 설정·생육 제어 명령이 아닙니다.',
            limitations=['수확량 기간·급액량 대상 미확인. 실제 농가 외부 성능 아님.',
                '생장길이·줄기굵기·화방높이는 관측값이며 즉시 제어 가능한 입력이 아닙니다.',
                '학습 범위 검사는 재배 적정성·안전성·시나리오 실현 가능성을 검증하지 않습니다.',
                '출력 최적화·목표 설정값 탐색·증가율·인과효과·병해 확률을 계산하지 않습니다.'])
        return dict(status='research_pair_only',message='연구용 출력 차이 · 실제 농가 분석과 별도',checks=checks,result=result)
    except (ValueError,KeyError,TypeError,OverflowError) as exc:
        return dict(status='invalid_input',message=str(exc),result=None)

def result_is_current(saved,signature,assumptions):
    return bool(saved and saved.get('signature')==signature and assumptions is True)
