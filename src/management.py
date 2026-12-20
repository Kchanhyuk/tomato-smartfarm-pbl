"""환경관리 점검 표시/내보내기. 기준 편차를 진단·처방으로 변환하지 않는다."""
from __future__ import annotations
from dataclasses import dataclass
from html import escape
import json
from pathlib import Path
import math
import pandas as pd
from .benchmark import LABELS,UNITS,STAGES,STAGE_IDS,SOURCE_URL
from .comparison_visuals import GROUPS
from .dashboard_view import COMPARABLE_STATUSES,value_text
from .web_service import analyse_input,STATUS_LABELS,SELECTION_LABELS
from .factor_research import load_research,interval_text,review_text,fixed_text
from .knowledge_documents import PRIVATE,sha

MANAGEMENT_MENU='환경관리 개선안'
CHECK_GROUPS={k:v for k,v in GROUPS.items() if k!='생산량'}
LIMIT='참고 기준은 최적 설정값이 아닙니다. 편차는 위험도·관리 우선순위·인과효과·생육 이상 판정이 아닙니다.'
METHOD_LIMIT='현재 입력에는 토양/수경·배지·품종 정보가 없습니다. 재배 방식과 생육 단계를 확인하기 전 수치 처방을 보류합니다.'

@dataclass(frozen=True)
class KnowledgeBundle:
    status:str
    message:str
    items:tuple=()
    withheld:tuple=()
    manifest:dict|None=None

def load_knowledge(root):
    """등록된 로컬 JSON만 읽는다. 누락/변조/미검증 항목은 점검에 채택하지 않는다."""
    try:
        root=Path(root);base=root/PRIVATE
        catalog=json.loads((base/'catalog.json').read_text(encoding='utf-8'))
        if catalog['schema_version']!='1.0' or catalog['redistribution_allowed'] is not False:raise ValueError('정책 오류')
        values={}
        for name in ('document_manifest.json','verified_knowledge.json'):
            path=base/name
            if sha(path)!=catalog['files'][name]:raise ValueError('가공본 해시 오류')
            values[name]=json.loads(path.read_text(encoding='utf-8'))
        source=(root/catalog['source_path']).resolve()
        if not source.is_relative_to((root/'docs/knowledge_base/official_sources').resolve()):raise ValueError('출처 경로 오류')
        if sha(source)!=catalog['source_sha256']:raise ValueError('공식 원문 변경')
        data=values['verified_knowledge.json'];manifest=values['document_manifest.json']
        if not data['items']:raise ValueError('검토 지식 없음')
        if (data['service_use_allowed'] is not False or data['actual_farm_inference'] is not False
                or data['redistribution_allowed'] is not False):raise ValueError('정책 오류')
        keys=set()
        for i in data['items']:
            if i['knowledge_id'] in keys:raise ValueError('중복 지식')
            keys.add(i['knowledge_id'])
            if (i['origin_verified'] is not True or i['numeric_rule_allowed'] is not False or
                    i['source_sha256']!=catalog['source_sha256'] or i['pdf_page']-3!=i['printed_page']):
                raise ValueError('지식 근거/위치 오류')
            for k in ('topic','variables','summary','field_checks','cultivation_method','growth_stage',
                      'source_document','source_url','section','applicability','limitations'):
                if not i[k]:raise ValueError('지식 메타데이터 누락')
        return KnowledgeBundle('ready','공식 원문 대조 정성 점검 자료 · 수치 처방 미제공',
            tuple(data['items']),tuple(data['withheld']),manifest)
    except FileNotFoundError:
        return KnowledgeBundle('missing','로컬 재배 지식 자료가 없습니다. 문서 전처리 스크립트 실행 전까지 문헌 점검 연결을 보류합니다.')
    except (ValueError,KeyError,TypeError,OSError):
        return KnowledgeBundle('invalid','재배 지식 자료의 해시·메타데이터를 확인할 수 없어 문헌 연결을 보류합니다.')

def citation(item):
    return f"{item['source_document']} · 제{item['chapter']}장 {item['section']} · 인쇄 {item['printed_page']}쪽 / PDF {item['pdf_page']}쪽"

def research_links(root):
    """추론 없이 저장 결과만 조회. RF 가중치 역직렬화는 UI에서 명시적 정보 조회 시에만 한다."""
    from .yield_research import load_yield_bundle
    from .growth_research import load_growth_bundle
    factor=load_research(root);yield_model=load_yield_bundle(root);growth=load_growth_bundle(root)
    return dict(factor=factor,yield_model=yield_model,growth=growth)

def effect_for(links,key):
    result=links.get('factor') if links else None
    row=next((r for r in result.analysis['within_coefficients'] if r['variable']==key),None) if result and result.ready else None
    parts=[(f"기준표 조건 내 1SD 효과 {fixed_text(row['coefficient'],signed=True)} {row['coefficient_unit']}; "
            f"95% CI {interval_text(row,decimals=3)}; {review_text(row)}. 개별 농가 효과가 아닙니다.") if row else
           '저장된 조건 내 회귀 결과에 이 변수가 없거나 산출물 확인 대기입니다.']
    if links:
        y=links.get('yield_model');g=links.get('growth')
        if y and y.ready and key in {s['name'] for s in y.metadata['input_schema']}:
            parts.append('수확량 예측 연구의 입력 변수입니다. 급액·생산량 정의 미확인으로 실제 농가 추론은 제한합니다.')
        if g and g.ready and key in g.features:
            parts.append('생산량 순위 대리 분류 연구의 입력 변수입니다. 모델별 중요도는 아래에서 명시적으로 선택해 조회하며 실제 이상 원인이 아닙니다.')
    return ' '.join(parts)

def finite(v):
    try:return not isinstance(v,(bool,str)) and v is not None and math.isfinite(float(v))
    except (TypeError,ValueError):return False

def build_check(frame,record,*,candidate_id=None,confirmed_variables=(),units_confirmed=False,knowledge=None,links=None):
    """매 실행 현재 입력에서 새 보고서를 생성. 테스트 추론/이전 점검 결과는 입력으로 받지 않는다."""
    selection=None;chosen=None;comparison=pd.DataFrame();notice='데이터 입력 대기'
    if record is not None:
        notice='비교 기준 데이터 확인 필요'
        if frame is not None:
            try:
                selection,chosen,comparison=analyse_input(frame,record,candidate_id=candidate_id,
                    confirmed_variables=confirmed_variables,units_confirmed=units_confirmed)
                notice=SELECTION_LABELS[selection.status]
            except ValueError:
                notice='이전 선택 후보가 현재 조건에 없어 비교 보류 · 상세 비교 화면에서 다시 확인하세요.'
    info=dict(농가명=record.label if record else '입력 대기',자료구분=record.input_kind if record else '데이터 입력 대기',
        작물='완숙토마토',시설='비닐 온실',재배방식='미확인',
        생육시기=STAGES[STAGE_IDS.index(record.stage_id)] if record else '입력 대기',
        누적일사량=value_text(record.solar_radiation,'J/cm²/day') if record else '미입력',
        외기기온=value_text(record.outside_temperature,'℃') if record else '미입력',선택기준=chosen or '미선정',비교상태=notice)
    rows=[]
    for group,keys in CHECK_GROUPS.items():
        for key in keys:
            matching=comparison.loc[comparison.variable.eq(key)] if not comparison.empty else pd.DataFrame()
            r=matching.iloc[0] if not matching.empty else None
            current=r.current if r is not None else record.values.get(key) if record else None
            reference=r.reference if r is not None else None
            comparable=r is not None and r.status in COMPARABLE_STATUSES and finite(r.difference)
            difference=float(r.difference) if comparable else None
            scale=float(r.scaled_difference) if comparable and finite(r.scaled_difference) else None
            unit='%p' if key=='day_humidity' else UNITS[key]
            status=STATUS_LABELS[r.status] if r is not None else notice
            related=[i for i in knowledge.items if key in i['variables']] if knowledge and knowledge.status=='ready' else []
            direction='기준보다 높음' if comparable and difference>0 else '기준보다 낮음' if comparable and difference<0 else '기준과 같음' if comparable else '비교 보류'
            checks='측정 단위·대상·위치와 집계 기간이 기준표와 일치하는지 확인하세요.'
            if not finite(current):checks='측정값을 확인하고 미입력 상태를 유지하세요. 결측을 0으로 바꾸지 않습니다. '+checks
            if key.startswith('irrigation_'):checks+=' 공급과 배액을 구분하고 급액량의 주당·면적당·온실 전체 기준을 확인하세요.'
            if key=='co2':checks+=' 문헌의 mg/L·ppm 혼용 수치는 검증 전이므로 제어 기준으로 사용하지 않습니다.'
            if related:checks+=' '+' '.join(dict.fromkeys(i['field_checks'] for i in related))
            rows.append(dict(variable=key,group=group,label=LABELS[key],current=current,reference=reference,
                unit=UNITS[key],difference=difference,difference_unit=unit,scaled_difference=scale,
                comparable=comparable,status=status,direction=direction,
                current_text=value_text(current,UNITS[key]) if finite(current) else '미입력',
                reference_text=value_text(reference,UNITS[key]) if finite(reference) else '기준 결측' if chosen else '기준 미선정',
                difference_text=f'{difference:+.2f} {unit}' if comparable else '계산 보류',
                research=effect_for(links,key),field_checks=checks,
                principles=related,source='; '.join(citation(i) for i in related) or '공식 재배 근거 확인 대기',
                reference_review=(str(r.reference_review_rules) if pd.notna(r.reference_review_rules) and str(r.reference_review_rules) else
                    '추가 검토 플래그 없음; 단위·집계 정의 별도 확인') if r is not None else '비교 기준 미선정'))
    counts=dict(comparable=sum(r['comparable'] for r in rows),above=sum(r['comparable'] and r['difference']>0 for r in rows),
        below=sum(r['comparable'] and r['difference']<0 for r in rows),pending=sum(not r['comparable'] for r in rows))
    return dict(info=info,rows=rows,counts=counts,selected=chosen,
        candidates=list(selection.candidates.reference_id) if selection is not None else [],
        selection_status=selection.status if selection is not None else None,
        knowledge_status=knowledge.status if knowledge else 'missing',
        limitations=[LIMIT,METHOD_LIMIT,'연구용 테스트 예측·분류 출력을 점검에 사용하지 않습니다.',
                     '생산량 집계 기간·급액량 대상 미확인; 실제 농가 추론 제한. 모든 service_use_allowed=false.'],
        source_url=SOURCE_URL,has_record=record is not None)

def safe_csv(value):
    if isinstance(value,str) and value.lstrip().startswith(('=','+','-','@','\t','\r')):return "'"+value
    return value

def report_table(report):
    records=[]
    for r in report['rows']:
        records.append({**report['info'],'항목':r['label'],'분류':r['group'],
            '현재값':r['current'] if finite(r['current']) else '미입력',
            '기준값':r['reference'] if finite(r['reference']) else '기준 미선정/결측',
            '단위':r['unit'],'차이':r['difference'] if r['comparable'] else '비교 불가',
            '차이단위':r['difference_unit'],'정규화편차':r['scaled_difference'],
            '비교상태':r['status'],'방향':r['direction'],'기준값검토':r['reference_review'],
            '점검의견':r['field_checks'],'관련연구':r['research'],
            '재배원리':' '.join(i['summary'] for i in r['principles']),
            '출처':r['source'],'원출처URL':'; '.join(dict.fromkeys(i['source_url'] for i in r['principles'])),
            '적용조건':' '.join(dict.fromkeys(i['cultivation_method']+' / '+i['growth_stage'] for i in r['principles'])),
            '한계':' '.join(report['limitations'])})
    return pd.DataFrame(records)

def report_csv(report):
    return report_table(report).map(safe_csv).to_csv(index=False,na_rep='미확인').encode('utf-8-sig')

def report_html(report):
    title='환경관리 점검 보고서'
    header=''.join(f'<p><b>{escape(k)}</b>: {escape(str(v))}</p>' for k,v in report['info'].items())
    # HTML 이스케이프, 외부 스크립트/자산·농가 원문 파일 링크 없음. 다운로드는 메모리에서만 수행.
    return ('<!doctype html><html lang="ko"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">'
        f'<title>{title}</title><style>body{{font-family:sans-serif;color:#173f2c;max-width:1200px;margin:2rem auto;padding:1rem}}'
        'table{border-collapse:collapse;font-size:11px}td,th{border:1px solid #ccc;padding:6px;overflow-wrap:anywhere}'
        '@media print{body{margin:0;padding:0}table{font-size:8px}}.table{overflow:auto}</style>'
        f'<h1>{title}</h1>'+header+'<p>'+escape(' '.join(report['limitations']))+'</p><div class="table">'+
        report_table(report).to_html(index=False,escape=True,na_rep='미확인')+'</div></html>').encode('utf-8')
