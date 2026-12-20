"""기존 비교·판단 결과를 통합하는 표시/근거 계층. 계산·학습·농가 추론은 수행하지 않는다."""
from dataclasses import asdict
from copy import deepcopy
from html import escape
from io import BytesIO
import json
import pandas as pd
from .benchmark import LABELS
from .management import finite,safe_csv
from .management_decisions import source_text
from .decision_support import decision_csv,decision_html
from .research_scenarios import fingerprint

def integrate_management(report,support,context,links,record,linked=None,scenario=None):
    """제안→실제 사용 근거와 참고 전용 근거를 연결. 독립 시나리오는 별도 범위로 유지."""
    linked=deepcopy(linked or {});catalog={};recommendations=[]
    def add(identity,kind,role,payload):
        catalog[identity]=dict(evidence_id=identity,kind=kind,role=role,payload=payload)
        return identity
    ctx_id=add('context','현장 조건','사용자 확인' if context.confirmed else '미확인',asdict(context))
    for p in support['plans']:
        d=p['decision'];used=[];reference=[];notes=[]
        rows=[r for r in report['rows'] if r['variable'] in p['related_variables']]
        for r in rows:
            identity='measurement:'+r['variable']
            add(identity,'측정·비교','현재 상태 확인',dict(variable=r['variable'],current=r['current'],reference=r['reference'],
                difference=r['difference'],unit=r['unit'],difference_unit=r['difference_unit'],status=r['status'],comparable=r['comparable']))
            (used if finite(r['current']) else reference).append(identity)
        for r in d['rules']:
            in_range=any(v['knowledge_id']==r['id'] for v in d['ranges'])
            conditional=bool(r['conditions']) and context.confirmed and d['category']=='조건부 개선 검토'
            active=in_range or conditional or (p['field']=='co2' and any(finite(row['current']) for row in rows))
            identity=add('literature:'+r['id'],'공식 문헌',
                '관리 판단/행동 근거' if active else '적용 조건·한계 참고',
                dict(citation=source_text(r),url=r['source_url'],source_sha256=r['source_sha256'],
                     scope=r['scope'],conditions=r['conditions'],limitations=r['limitations'],role=r['role']))
            (used if active else reference).append(identity)
            if active and r['conditions']:used.append(ctx_id)
        if context.confirmed and p['field']=='growth' and context.growth_balance=='balanced':used.append(ctx_id)
        for r in p['research']:
            identity=add('factor:'+r['variable'],'조건 내 회귀','연구 불확실성 설명',deepcopy(r))
            # 방향을 재배 지시로 바꾸지 않는다. CI가0을 포함하면 과도한 방향 해석을 막는 근거로 사용한다.
            lo,hi=r['ci_lower'],r['ci_upper']
            if lo is not None and hi is not None and lo<=0<=hi:
                used.append(identity)
                notes.append(r['label']+'의 연구 신뢰구간은 0을 포함합니다. 회귀 방향만으로 증감 관리 방법을 결정하지 않습니다.')
            else:
                reference.append(identity)
                notes.append(r['label']+'의 조건 내 '+r['direction']+'는 참고 정보이며 개별 농가의 인과효과가 아닙니다.')
        after=p['after']
        for model,entry in linked.items():
            identity=add('registered_research:'+model,'등록 테스트 연구 결과','연구 해석·사후 확인 근거 · 농가 판단 제외',entry)
            relevant=p['field'] in ('growth','irrigation') if model=='yield' else True
            if not relevant:reference.append(identity);continue
            used.append(identity);out=entry['result']['output']
            if model=='yield':
                notes.append(f"등록 테스트의 연구 출력 {out['value']:.3f} {out['unit']}을 연결했습니다. 실제 농가 수확량·관리 효과로 사용하지 않습니다.")
                after+=' / 연구 해석: 동일한 방식으로 줄기굵기·화방높이를 재측정하고 급액량의 대상·기간 정의를 확인하세요.'
            else:
                notes.append('등록 테스트의 생산량 순위 대리 클래스 '+str(out['predicted_class'])+'를 연결했습니다. 실제 장해·병해 판단 근거로 사용하지 않습니다.')
                after+=' / 연구 해석: 생육 반복 조사와 실제 증상 관찰을 별도로 남겨 대리 분류와 구분하세요.'
        recommendations.append(dict(recommendation_id='management:'+p['field'],field=p['field'],label=p['label'],
            category=d['category'],conclusion=d['reason'],current=p['current_state'],actions=deepcopy(d['actions']),
            after=after,before=p['before'],used_evidence=list(dict.fromkeys(used)),
            reference_only=list(dict.fromkeys(reference)),research_notes=list(dict.fromkeys(notes)),
            limitation=d['limitations']))
    overview=dict(
        maintain=[r['label']+'：'+r['conclusion']+' '+r['actions'][0]['text'] for r in recommendations if r['category']=='현 상태 유지'],
        review=[r['label']+'：'+r['conclusion']+' '+r['actions'][0]['text'] for r in recommendations if r['category'] in ('관리 상태 점검','조건부 개선 검토')],
        missing=[r['label']+'：'+r['conclusion'] for r in recommendations if r['category']=='추가 정보 필요'],
        followup=list(dict.fromkeys(r['label']+'：'+r['after'] for r in recommendations)))
    models=deepcopy(support['models'])
    for index,model in enumerate(models):
        key='yield' if index==1 else 'growth' if index==2 else 'factor'
        model['registered_test_research']='명시적으로 연결한 일치 연구 결과 있음' if key in linked else '미연결'
        model['actual_farm_output']=None
    return dict(schema_version='farm_management_v1',data_kind=report['info']['자료구분'],farm_info=deepcopy(report['info']),
        comparison=deepcopy(report['rows']),selection=dict(selected=report['selected'],candidates=report['candidates'],status=report['selection_status']),
        context=asdict(context),recommendations=recommendations,overview=overview,evidence_catalog=catalog,
        model_status=models,linked_research=linked,
        independent_scenario=deepcopy(scenario),
        restrictions=['연구 출력은 등록 테스트 해석과 사후 확인 항목에만 연결하며 실제 농가 판단·처방으로 전환하지 않습니다.',
            '독립 가상 시나리오는 현재 적용 자료의 모델 출력과 별도로 보관합니다.'],
        service_use_allowed=False,actual_farm_inference=False,default_rf_variant=None,
        identity=fingerprint(dict(record=asdict(record) if record else None,context=asdict(context),
            selected=report['selected'],linked=linked,scenario=scenario)))

def integrated_rows(result):
    info={k:result['farm_info'][k] for k in ('농가명','자료구분','작물','시설','생육시기')}
    rows=[]
    for section,key in [('현재 유지할 관리 방법','maintain'),('개선을 검토할 관리 방법','review'),('추가 확인이 필요한 사항','missing'),('관리 후 확인할 지표','followup')]:
        rows.append({**info,'영역':'농가 맞춤형 종합 개선안','분류':section,'내용':' / '.join(result['overview'][key]) or '현재 자료에서 해당 항목 없음'})
    rows.append({**info,'영역':'적용 재배 조건','내용':json.dumps(result['context'],ensure_ascii=False)})
    for r in result['recommendations']:
        rows.append({**info,'영역':'통합 판단 근거 추적','분야':r['label'],'판단':r['category'],'종합근거':r['conclusion'],
            '실행행동':' / '.join(a['kind']+': '+a['text'] for a in r['actions']),'실행후확인':r['after'],
            '사용근거ID':' / '.join(r['used_evidence']),'참고전용ID':' / '.join(r['reference_only']),
            '관련연구':' / '.join(r['research_notes']),'판단제한':r['limitation']})
    for e in result['evidence_catalog'].values():
        rows.append({**info,'영역':'통합 근거 목록','근거ID':e['evidence_id'],'역할':e['role'],
            '내용':json.dumps(e['payload'],ensure_ascii=False,default=str),'판단제한':'원값·원 척도 보존; 연구 결과는 인과효과/실제 농가 추론 아님'})
    for m in result['model_status']:
        rows.append({**info,'영역':'모델 미적용 사유','모델':m['model'],'내용':m['reason']})
    return rows

def integrated_csv(report,support,result,scenario=None):
    original=pd.read_csv(BytesIO(decision_csv(report,support,scenario)),dtype=object,keep_default_na=False)
    additions=pd.DataFrame(integrated_rows(result)).map(safe_csv)
    return pd.concat([original,additions],ignore_index=True,sort=False).to_csv(index=False,na_rep='').encode('utf-8-sig')

def integrated_html(report,support,result,scenario=None):
    original=decision_html(report,support,scenario).decode('utf-8')
    table=pd.DataFrame(integrated_rows(result)).fillna('').to_html(index=False,escape=True)
    summary='<h2>농가 맞춤형 종합 환경관리 제안</h2>'
    for label,key in [('현재 유지할 관리 방법','maintain'),('개선을 검토할 관리 방법','review'),('추가 확인이 필요한 사항','missing'),('관리 후 확인할 지표','followup')]:
        summary+='<h3>'+label+'</h3><ul>'+''.join('<li>'+escape(v)+'</li>' for v in result['overview'][key])+'</ul>'
    return original.replace('<h2>종합 분석 및 실행 계획</h2>',summary+'<details><summary>통합 판단·연구·문헌 근거</summary>'+table+'</details><h2>종합 분석 및 실행 계획</h2>',1).encode('utf-8')
