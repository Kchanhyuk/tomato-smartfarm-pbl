"""농가용 점검 요약과 보고서 표시. 기존 수치 계산·지식 검증 결과를 읽기만 한다."""
from html import escape
import pandas as pd
from .management import finite,report_table,safe_csv,LIMIT

FIELDS = {
    'temperature':('온도 관리',('day_temperature','night_temperature','dawn_temperature','daily_temperature')),
    'humidity':('습도 관리',('day_humidity',)),
    'co2':('CO₂ 관리',('co2',)),
    'growth':('생육 관리',('growth_length','stem_diameter','inflorescence_height')),
    'irrigation':('급액 관리',('irrigation_daily','irrigation_ec','irrigation_ph','irrigation_count','irrigation_per_event')),
}

def scope_note(item):
    """현재 입력에는 재배 방식/세부 화방 단계가 없으므로 조건별 지식은 적용 확인 대기다."""
    general=(item['cultivation_method']=='일반 원리' and item['growth_stage'].startswith('생육 전반'))
    return ('일반 원리 참고 · 품종·현장 조건 확인 필요' if general else
            '적용 확인 대기 · '+item['cultivation_method']+' / '+item['growth_stage'])

def _sentence(rows,report):
    if not report['has_record']:return '농가 측정값 입력을 기다리고 있습니다.'
    if not report['selected']:return '참고 기준 비교를 보류합니다. '+report['info']['비교상태']+'.'
    comparable=[r for r in rows if r['comparable']]
    pending=[r for r in rows if not r['comparable']]
    if not comparable:
        if all(not finite(r['current']) for r in rows):return '측정값이 미입력되어 비교를 기다리고 있습니다.'
        if all(not finite(r['reference']) for r in rows):return '참고 기준값이 없어 차이를 계산할 수 없습니다.'
        reasons=list(dict.fromkeys(r['status'] for r in pending))
        return '비교를 보류합니다. '+', '.join(reasons)+'.'
    if len(rows)==1:
        r=comparable[0];d=r['difference']
        text=(r['label']+'는 참고 기준과 같습니다.' if d==0 else
              f"{r['label']}는 참고 기준보다 {abs(d):.6g}{r['difference_unit']} {'높습니다' if d>0 else '낮습니다'}.")
    else:
        parts=[]
        for predicate,word in [(lambda d:d>0,'높음'),(lambda d:d<0,'낮음'),(lambda d:d==0,'같음')]:
            names=[r['label'] for r in comparable if predicate(r['difference'])]
            if names:parts.append('·'.join(names)+' '+word)
        text='참고 기준 대비 '+', '.join(parts)+'.'
    if pending:text+=f' {len(pending)}개 항목은 비교 보류입니다.'
    return text

def field_cards(report):
    """변수14개를 5분야로 표시할 뿐 차이/비교 상태를 재계산하지 않는다."""
    lookup={r['variable']:r for r in report['rows']}
    cards=[]
    for field,(label,keys) in FIELDS.items():
        rows=[lookup[k] for k in keys]
        headline=_sentence(rows,report)
        if field=='irrigation' and report['has_record'] and report['selected']:
            volumes=[r for r in rows if r['variable'] in ('irrigation_daily','irrigation_per_event')]
            if any(not r['comparable'] and finite(r['current']) and finite(r['reference']) for r in volumes):
                headline='급액량은 단위·측정 기준 확인이 필요합니다. '+headline
        # 표시 공간만 제한. 전체 값과 사유는 분야별/전체 상세에 모두 보존한다.
        lead=[r for r in rows if r['comparable'] and r['difference']!=0]
        lead += [r for r in rows if r not in lead and finite(r['current'])]
        lead += [r for r in rows if r not in lead]
        actions=[
            '측정 단위·센서 위치와 집계 시간을 확인하세요.',
            '빠진 측정값은 원기록을 확인하고, 임의로 채우지 마세요.',
        ]
        if field=='temperature':actions=['온도 센서 위치와 주야간 집계 시간을 확인하세요.','최근 시간대별 온도 기록을 확인하세요.']
        elif field=='humidity':
            actions=['습도 측정 위치·집계 시간과 시간대별 기록을 확인하세요.','야간 습도 기록과 결로·잎 물기, 환기 이력을 함께 확인하세요.']
            if report['knowledge_status']!='ready':actions=actions[:1]+['현장 관찰 기록을 추가하고, 재배 근거는 확인 전까지 보류하세요.']
        elif field=='co2':actions=['측정기의 ppm 단위·위치와 교정 이력을 확인하세요.','최근 시간대별 CO₂ 기록과 측정 시각을 확인하세요.']
        elif field=='growth':actions=['같은 개체·같은 위치에서 측정했는지 확인하세요.','조사 간격과 품종·화방 단계를 기록하세요.','생장점과 개화·착과 상태를 함께 관찰하세요.']
        elif field=='irrigation':actions=['공급과 배액 기록을 분리해 확인하세요.','급액량의 단위·측정 대상·집계 기간을 확인하세요.','EC·pH 측정 위치와 계기 교정 이력을 확인하세요.']
        cards.append(dict(key=field,label=label,headline=headline,rows=rows,lead=lead[:2],actions=actions))
    return cards

def additional_materials(report):
    materials=[]
    if not report['has_record']:
        return [('농가 입력','농가 기본정보, 생육 시기, 누적일사량·외기기온과 측정값을 입력하세요.')]
    if not report['selected']:materials.append(('참고 기준',report['info']['비교상태']+' · 기존 비교 화면에서 조건과 후보를 확인하세요.'))
    missing=[r['label'] for r in report['rows'] if not finite(r['current'])]
    if missing:materials.append(('미입력 측정값',', '.join(missing)))
    grouped={}
    for r in report['rows']:
        if not r['comparable'] and finite(r['current']):grouped.setdefault(r['status'],[]).append(r['label'])
    for status,labels in grouped.items():materials.append((status,', '.join(labels)))
    materials.extend([
        ('재배 조건','토양/수경 여부, 배지 종류, 품종과 현재 화방·개화 단계를 확인하세요.'),
        ('현장 기록','현재 입력은 요약값입니다. 시간대별 온·습도·CO₂, 공급·배액 기록과 증상 관찰이 추가로 필요합니다.'),
    ])
    if report['knowledge_status']!='ready':materials.append(('문헌 자료','검증된 로컬 지식 자료를 읽을 수 없어 재배 원리 연결을 보류합니다.'))
    return materials

def summary_table(report):
    return pd.DataFrame([{**report['info'],'영역':'농가용 점검 요약','분야':c['label'],
        '현재 상태':c['headline'],'핵심 측정값':' / '.join(r['label']+': '+r['current_text'] for r in c['lead']),
        '핵심 참고 기준':' / '.join(r['label']+': '+r['reference_text'] for r in c['lead']),
        '핵심 차이':' / '.join(r['label']+': '+r['difference_text'] for r in c['lead']),
        '현장 확인':' / '.join(c['actions']),'추가 확인 자료':' / '.join(k+': '+v for k,v in additional_materials(report)),
        '한계':' '.join(report['limitations'])} for c in field_cards(report)])

def farmer_report_csv(report):
    """한 CSV에서 행 유형으로 요약5행과 기존 정밀도 상세14행을 구분한다."""
    detail=report_table(report).assign(영역='항목별 상세·연구 근거')
    result=pd.concat([summary_table(report),detail],ignore_index=True,sort=False)
    return result.map(safe_csv).to_csv(index=False,na_rep='').encode('utf-8-sig')

def farmer_report_html(report):
    header=''.join(f'<p><b>{escape(k)}</b>: {escape(str(report["info"][k]))}</p>' for k in ('농가명','자료구분','작물','시설','생육시기','선택기준'))
    cards=[]
    for c in field_cards(report):
        values=''.join('<p>'+escape(r['label'])+' · 현재 <b>'+escape(r['current_text'])+'</b> · 기준 '+
            escape(r['reference_text'])+' · 차이 '+escape(r['difference_text'])+' · '+escape(r['status'])+'</p>' for r in c['lead'])
        actions=''.join('<li>'+escape(a)+'</li>' for a in c['actions'])
        cards.append('<section><h3>'+escape(c['label'])+'</h3><p><b>'+escape(c['headline'])+'</b></p>'+values+'<ul>'+actions+'</ul></section>')
    additional=''.join('<li><b>'+escape(k)+'</b>: '+escape(v)+'</li>' for k,v in additional_materials(report))
    return ('<!doctype html><html lang="ko"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">'
        '<title>환경관리 점검 보고서</title><style>body{font-family:sans-serif;color:#173f2c;max-width:1100px;margin:auto;padding:1rem}'
        'section{border:1px solid #dce9e0;border-radius:12px;padding:1rem;margin:1rem 0;break-inside:avoid}'
        'table{border-collapse:collapse;font-size:11px}td,th{border:1px solid #ccc;padding:6px;overflow-wrap:anywhere}'
        '.table{overflow:auto}@media print{table{font-size:8px}body{padding:0}}</style>'
        '<h1>환경관리 점검 보고서</h1>'+header+'<p>'+escape(LIMIT)+'</p><h2>농가용 점검 요약</h2>'+''.join(cards)+
        '<h2>추가 확인이 필요한 자료</h2><ul>'+additional+'</ul><h2>항목별 상세 분석 및 연구·문헌 근거</h2><p>'+
        escape(' '.join(report['limitations']))+'</p><div class="table">'+report_table(report).to_html(index=False,escape=True,na_rep='미확인')+
        '</div></html>').encode('utf-8')
