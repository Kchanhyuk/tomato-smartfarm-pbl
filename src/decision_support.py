"""근거 연결·실행 순서의 의사결정 지원. 점수/처방/농가 추론을 생성하지 않는다."""
from html import escape
import json
from io import BytesIO
import pandas as pd
from .benchmark import LABELS
from .management import citation,finite,safe_csv
from .management_ux import FIELDS,field_cards,scope_note,farmer_report_csv,farmer_report_html
from .factor_research import interval_text,review_text
from .yield_research import farm_readiness

OPERATIONS={
 'temperature':('설치된 난방·보온·환기 장치가 있다면 설정·작동 시각과 실제 온도 기록을 대조하세요.',
                '장치 종류·구역, 설정 이력과 센서 위치·시간 동기화 확인. 안전한 점검만 수행하고 설정 변경은 보류.',
                '같은 위치의 시간대별 온도, 주야간 평균과 장치 작동 기록'),
 'humidity':('환기 장치 작동 이력과 시간대별 습도, 결로·잎 물기 관찰을 같은 시각으로 대조하세요.',
             '공기 습도와 실제 잎 물기를 구분하고 환기 장치 설치 여부·집계 시간 확인.',
             '야간 습도 지속 기록, 결로·잎 물기와 개화·착과 관찰'),
 'co2':('CO₂ 계기의 단위·교정 이력을 확인하고 측정 시각과 위치를 맞춰 기록을 대조하세요.',
        'ppm 표기·측정 위치·교정 절차 확인. mg/L 혼용 문헌 수치의 환산·제어 사용은 보류.',
        '같은 위치·시간대의 CO₂ 측정값과 교정·환기 작동 기록'),
 'growth':('같은 개체·측정 위치·방법으로 생육을 다시 측정하고 화방·개화·착과 상태를 기록하세요.',
           '품종, 개체 번호, 조사 간격 및 cm/mm 단위 확인. 생육값을 제어 설정값으로 바꾸지 않음.',
           '생장길이·줄기굵기·화방높이, 조사일·개체·화방과 개화·착과 기록'),
 'irrigation':('공급·배액 기록을 구분하고 EC·pH 계기 교정 및 기록된 공급량의 측정 대상을 대조하세요.',
               '토양/수경·배지·순환 여부와 공급량 단위·분모·기간 확인. 0을 결측/무급액으로 확정하지 않음.',
               '같은 기간의 공급·배액량 및 EC·pH, 측정 위치·단위와 계기 점검 기록'),
}

def research_evidence(links,keys):
    factor=links['factor'];rows=[]
    if not factor.ready:return rows
    for r in factor.analysis['within_coefficients']:
        if r['variable'] in keys:
            rows.append(dict(variable=r['variable'],label=LABELS[r['variable']],effect_1sd=r['coefficient'],
                unit=r['coefficient_unit'],ci_lower=r['ci95_lower'],ci_upper=r['ci95_upper'],
                interval=interval_text(r,decimals=3),uncertainty=review_text(r),
                direction='미확인' if r['coefficient'] is None else '양의 관계' if r['coefficient']>0 else '음의 관계' if r['coefficient']<0 else '0',
                scope='기준표 동일 조건 내 관계; 개별 농가 인과효과 아님'))
    return rows

def model_readiness(links,record,*,units_confirmed=False,confirmed_variables=()):
    factor,y,g=links['factor'],links['yield_model'],links['growth']
    models=[dict(model='환경 요인 회귀',status='연구 결과 조회 가능' if factor.ready else '산출물 확인 필요',
        reason='조건 내 1SD 효과와 신뢰구간을 함께 참고. 농가별 인과효과·증감량 계산은 미제공.',inputs=[],service_use_allowed=False)]
    rows=farm_readiness(record,y,units_confirmed=units_confirmed,confirmed_variables=confirmed_variables).to_dict('records') if y.ready else []
    models.append(dict(model='수확량 선형회귀',status='입력 준비 상태 확인 · 실제 농가 추론 제한' if y.ready else '산출물 확인 필요',
        reason='급액량 측정 대상·생산량 기간 미확인. 개별 범위 안이어도 실제 적용 가능성/입력 조합·외부 성능은 미확인.',
        inputs=rows,service_use_allowed=False))
    grow=[]
    if g.ready:
        for spec in g.metadata['input_schema']:
            key=spec['name'];value=record.values.get(key) if record else None
            valid=finite(value);column=g.training[key].dropna();low,high=column.min(),column.max()
            grow.append({'변수':LABELS[key],'현재 적용값':value if valid else '미입력','모델 단위':spec['unit'],
                '단위 확인':'사용자 확인' if units_confirmed else '미확인',
                '측정 정의 확인':'사용자 확인' if key in confirmed_variables else '미확인',
                '전체 학습 관측 범위':'범위 내' if valid and low<=value<=high else '범위 밖' if valid else '확인 불가',
                '참조 조건 범위':'명시적 모델·시기·참조 선택 후 연구용 경로에서 별도 검사'})
    models.append(dict(model='생산량 순위 대리 RF',status='입력 준비 상태 확인 · 실제 진단 제한' if g.ready else '산출물 확인 필요',
        reason='생산량 하위 순위 대리 라벨이며 실제 병해·장해 정답이 아님. 운영 기본 RF 없음; 모델·시기·정확한 참조/완전 입력·범위 확인 필요.',
        inputs=grow,service_use_allowed=False))
    if g.ready and record and record.stage_id not in set(g.training.stage_id):
        models[-1]['reason']+=' 현재 생육 시기는 저장된 분류 학습 시기에 없어 연구용 테스트도 지원하지 않습니다.'
    for model,bundle in zip(models,[factor,y,g]):
        if not bundle.ready:model['reason']=bundle.message
    return models

def build_support(report,knowledge,links,record,*,units_confirmed=False,confirmed_variables=()):
    """검증 지식에 실제 함께 등장하는 변수만 연결. 다수 연구 등장을 인과 근거로 합산하지 않는다."""
    lookup={r['variable']:r for r in report['rows']};edges=[]
    if knowledge.status=='ready':
        for item in knowledge.items:
            keys=[k for k in item['variables'] if k in lookup]
            fields=[key for key,(_,values) in FIELDS.items() if any(k in values for k in keys)]
            if len(fields)<2:continue
            edges.append(dict(knowledge_id=item['knowledge_id'],topic=item['topic'],variables=keys,fields=fields,
                state=' / '.join(lookup[k]['label']+': '+lookup[k]['direction'] for k in keys),
                observed=[dict(variable=k,current=lookup[k]['current'],reference=lookup[k]['reference'],
                    difference=lookup[k]['difference'],status=lookup[k]['status']) for k in keys],
                rationale=item['summary'],checks=item['field_checks'],source=citation(item),url=item['source_url'],
                applicability=scope_note(item),limitations=item['limitations'],
                research=research_evidence(links,keys),causal_claim=False,diagnosis=False))
    plans=[]
    for c in field_cards(report):
        action,before,after=OPERATIONS[c['key']]
        related=[e for e in edges if c['key'] in e['fields']]
        sources=list({i['knowledge_id']:i for row in c['rows'] for i in row['principles']}.values())
        plans.append(dict(field=c['key'],label=c['label'],current_state=c['headline'],
            related_variables=list(dict.fromkeys([r['variable'] for r in c['rows']]+[k for e in related for k in e['variables']])),
            linked_evidence=related,research=research_evidence(links,[r['variable'] for r in c['rows']]),
            rationale='검증된 재배 원리와 현재 비교 상태를 함께 검토하며 원인이나 최적 설정값은 확정하지 않습니다.' if sources else
                      '비교·측정 조건 점검이며 공식 재배 원리 연결은 보류합니다.',
            action=action,before=before,after=after,
            action_provenance='사용자 요청에 따른 운영·측정 확인 절차. 공식 문헌의 장치 운전 처방이 아닙니다.',
            sources=[dict(citation=citation(i),url=i['source_url'],applicability=scope_note(i)) for i in sources],
            required_data=['재배 방식·품종·세부 생육 단계','설정/장치 작동/센서 기록의 같은 시각 대조','동일 조건의 재측정'],
            conditional_method='보류 · 현재 입력은 재배 방식·세부 생육 단계 미확인. 수치 설정/급액량 증감은 제안하지 않습니다.'))
    # 실행의 선행 조건에 따른 순서이며 편차로 산정한 우선순위가 아니다.
    timeline=[dict(phase='지금 확인할 사항',actions=['비교 조건·단위·측정 위치와 설정/장치 작동 기록을 확인하세요.','교정 이력·누락된 조사값과 재배 방식/품종을 확인하세요.']),
        dict(phase='지속적으로 기록할 사항',actions=['같은 시간 기준으로 온도·습도·CO₂와 설치 장치 작동 이력을 기록하세요.','공급·배액·결로/잎 물기와 현장 관찰을 구분해 기록하세요.']),
        dict(phase='다음 생육 조사에서 확인할 사항',actions=['같은 개체·측정 위치·간격으로 생육을 재측정하세요.','개화·착과 상태와 직전 기간의 환경·급배액 기록을 함께 대조하세요.']),
        dict(phase='추가 자료 확보 후 검토할 관리 방법',actions=['재배 방식·생육 단계·측정 정의가 확인되면 해당 공식 문헌과 현장 담당자 검토를 진행하세요.','설정 변경·급액 증감은 근거와 적용 조건이 충분해질 때까지 보류하세요.'])]
    counts=report['counts']
    summary=(f"비교 가능한 {counts['comparable']}개 중 기준보다 높은 항목 {counts['above']}개, 낮은 항목 {counts['below']}개입니다. "
             f"{counts['pending']}개는 추가 확인이 필요합니다." if report['has_record'] else '농가 입력 대기 · 현재 농가의 종합 판단은 보류합니다.')
    return dict(summary=summary,plans=plans,connections=edges,timeline=timeline,
        models=model_readiness(links,record,units_confirmed=units_confirmed,confirmed_variables=confirmed_variables),
        limitations=['연계 점검은 인과관계·위험도·우선순위·발병 판단이 아닙니다.',
            '현재 자료는 요약 측정값이며 설정값·장치 상태·재배 방식·품종·세부 생육 단계는 미확인입니다.',
            '조원 연구용 테스트 출력은 현재 농가의 수확량·생육 이상으로 전달하지 않습니다.'],
        service_use_allowed=False,actual_farm_inference=False)

def support_rows(support,scenario=None):
    rows=[dict(영역='종합 분석 요약',내용=support['summary'],판단제한=' '.join(support['limitations']))]
    for p in support['plans']:
        rows.append(dict(영역='분야별 실행 계획',분야=p['label'],현재상태=p['current_state'],
            관련지표=', '.join(LABELS[k] for k in p['related_variables']),종합근거=p['rationale'],실행행동=p['action'],
            실행전조건=p['before'],실행후확인=p['after'],행동출처=p['action_provenance'],
            공식출처='; '.join(s['citation'] for s in p['sources']),원출처URL='; '.join(dict.fromkeys(s['url'] for s in p['sources'])),
            적용조건='; '.join(dict.fromkeys(s['applicability'] for s in p['sources'])),
            추가자료=' / '.join(p['required_data']),조건부관리=p['conditional_method'],
            관련연구=json.dumps(p['research'],ensure_ascii=False)))
    rows += [dict(영역='연계 점검 근거',내용=e['rationale'],관련지표=', '.join(LABELS[k] for k in e['variables']),
        공식출처=e['source'],원출처URL=e['url'],적용조건=e['applicability'],판단제한=e['limitations']) for e in support['connections']]
    rows += [dict(영역='모델 적용 상태',모델=m['model'],상태=m['status'],판단제한=m['reason'],입력준비=json.dumps(m['inputs'],ensure_ascii=False)) for m in support['models']]
    rows += [dict(영역='단계별 관리 계획',단계=t['phase'],실행행동=' / '.join(t['actions'])) for t in support['timeline']]
    if scenario is not None:
        rows.append(dict(영역='연구용 시나리오 · 실제 농가와 별도',자료구분='직접 지정한 두 테스트 입력; 실제 농가 분석 아님',
            내용=json.dumps(scenario,ensure_ascii=False,allow_nan=False),판단제한='출력 차이는 실제 수확량 증가/인과효과/질병 확률이 아님'))
    return rows

def decision_csv(report,support,scenario=None):
    original=pd.read_csv(BytesIO(farmer_report_csv(report)),dtype=object,keep_default_na=False)
    additions=pd.DataFrame(support_rows(support,scenario)).map(safe_csv)
    return pd.concat([original,additions],ignore_index=True,sort=False).to_csv(index=False,na_rep='').encode('utf-8-sig')

def decision_html(report,support,scenario=None):
    base=farmer_report_html(report).decode('utf-8')
    extra='<h2>종합 분석 및 실행 계획</h2><p>'+escape(support['summary'])+'</p><p>'+escape(' '.join(support['limitations']))+'</p>'
    for p in support['plans']:
        extra+='<article><h3>'+escape(p['label'])+'</h3>'
        for label,key in [('현재 상태','current_state'),('실행 행동','action'),('실행 전 확인','before'),('실행 후 확인','after'),('근거','rationale'),('조건부 관리','conditional_method')]:
            extra+='<p><b>'+label+'</b>: '+escape(p[key])+'</p>'
        extra+='<p>관련 지표: '+escape(', '.join(LABELS[k] for k in p['related_variables']))+'</p>'
        extra+='<p>추가 자료: '+escape(' / '.join(p['required_data']))+'</p>'
        extra+=''.join('<p>'+escape(s['citation']+' · '+s['url']+' · '+s['applicability'])+'</p>' for s in p['sources'])+'</article>'
    extra+='<h3>연구 및 자료 적용 상태</h3>'+pd.DataFrame(support_rows(support,None)).to_html(index=False,escape=True,na_rep='')
    if scenario is not None:extra+='<h2>별도 연구용 시나리오 결과 · 실제 농가 분석 아님</h2><pre style="white-space:pre-wrap;overflow-wrap:anywhere">'+escape(json.dumps(scenario,ensure_ascii=False,indent=2,allow_nan=False))+'</pre>'
    return base.replace('<h2>농가용 점검 요약</h2>',extra+'<h2>농가용 점검 요약</h2>',1).encode('utf-8')
