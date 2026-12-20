"""세션 전용 연구 결과와 적용 테스트 자료의 연결. API 전송/자동 추론 없음."""
from dataclasses import asdict
from .research_scenarios import fingerprint
from .farm_research_bridge import source_identity,test_registered

def identity(state):
    return source_identity(state,state.get('farm_record'))

def save(state,kind,signature,payload,*,model,association=None):
    keys={'yield':['wf_y_'+k for k in ('irrigation_daily','stem_diameter','inflorescence_height','ack')],
          'rf':[k for k in state if k.startswith('wf_rf_') and k not in ('wf_rf_run','wf_rf_load','wf_rf_example','wf_rf_importance')],
          'rule':['wf_rule_'+k for k in ('growth_length','stem_diameter','inflorescence_height','stage')],
          'risk':['wf_risk_source','wf_risk_bridge','wf_risk_raw']}.get(kind,[])
    item=dict(signature=signature,payload=payload,model=model,association=association,
              controls={k:state.get(k) for k in keys},selected=False,scope='연구 참고 결과 · 실제 농가 성능 검증 아님')
    state.setdefault('flow_results',{})[kind]=item
    state.pop('wf_link_'+kind,None)
    if kind=='risk':state.pop('wf_risk_reference',None)
    return item

def current(state,kind,signature,model):
    item=state.get('flow_results',{}).get(kind)
    if not item or item['signature']!=signature or item['model']!=model:return None
    return item

def linked(state):
    record=state.get('farm_record')
    if not test_registered(record):return {}
    return {k:v for k,v in state.get('flow_results',{}).items()
            if v.get('selected') and v.get('association')==identity(state)
            and all(state.get(c)==value for c,value in v.get('controls',{}).items())}

def invalidate(state,kind):
    state.get('flow_results',{}).pop(kind,None)
    state.pop('wf_link_'+kind,None)

def validated_links(root,state,frame=None):
    from .yield_research import load_yield_bundle
    from .growth_research import load_growth_bundle
    out={}
    for kind,item in linked(state).items():
        if kind in ('yield','rf'):
            bundle=(load_yield_bundle if kind=='yield' else load_growth_bundle)(root)
            if bundle.ready and bundle.fingerprint==item['model']:out[kind]=item
        elif kind=='rule' and frame is not None and fingerprint(frame.to_csv(index=False))==item['model']:out[kind]=item
    return out

def study_references(state):
    import hashlib
    from pathlib import Path
    item=state.get('flow_results',{}).get('risk')
    if not item or not item.get('reference_selected') or not all(state.get(k)==v for k,v in item.get('controls',{}).items()):return {}
    if item['model']!=hashlib.sha256((Path(__file__).parent/'final_studies.py').read_bytes()).hexdigest():return {}
    data=item['payload'];h=data['hourly'];events=data['events']
    return {'risk':{'자료명':data['case'],'분석 시작':str(h.index.min()),'분석 종료':str(h.index.max()),'위험 환경 구간 수':len(events),'해석 범위':'독립 연구 사례 · 현재 농가의 발병 판정 아님'}}

def draft_from_farm(state,keys):
    record=state.get('farm_record')
    if not test_registered(record):raise ValueError('명시적으로 등록한 테스트 자료만 불러옵니다. 실제 농가 추론은 제한합니다.')
    if not state.get('units_confirmed') or set(keys)-set(state.get('confirmed_variables',())):
        raise ValueError('입력 페이지에서 필요한 항목의 단위·측정 정의를 먼저 확인하세요.')
    return {k:record.values.get(k) for k in keys}

def association(state,values,keys,*,stage=None,condition=None,conditions=None):
    record=state.get('farm_record')
    if not test_registered(record) or not state.get('units_confirmed'):return None
    if set(keys)-set(state.get('confirmed_variables',())):return None
    if any(values.get(k)!=record.values.get(k) for k in keys):return None
    if stage is not None and stage!=record.stage_id:return None
    if condition is not None and condition not in (conditions or ()):return None
    return identity(state)
