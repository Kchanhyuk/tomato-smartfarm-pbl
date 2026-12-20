"""외부 전송 없는 질문별 답변 구성. 검증 문헌/기존 관리 판단/저장 연구만 재사용."""
from .chatbot_knowledge import topics_for,normalize,TOPIC_NAMES
from .chatbot_retrieval import retrieve_focused

FIELDS=('temperature','humidity','co2','growth','irrigation')

def comprehensive(question):
    q=normalize(question).replace(' ','')
    return any(w in q for w in ('환경관리개선안','종합관리','전체관리','전반적인관리','종합개선','환경관리제안'))

def resolve_question(question,previous_question=None):
    if previous_question and not topics_for(question) and not comprehensive(question):return previous_question+' '+question
    return question

def compose_answer(context,mode,question,previous_topics=(),documents=None):
    topics=topics_for(question) or tuple(t for t in previous_topics if t in TOPIC_NAMES)
    total=comprehensive(question)
    if total:topics=tuple(dict.fromkeys((*FIELDS,*topics)))
    docs=list(documents) if documents is not None else retrieve_focused(context['corpus'],question,previous_topics=topics)
    if not topics and not total:docs=[]
    analysis=context['analysis'];parts=[];sections=[];trace=[]
    lookup={d.knowledge_id:d for d in context['corpus'].documents}
    references={d.knowledge_id:d for d in docs}
    def attach(ids):
        for identity in ids:
            if identity in lookup:references[identity]=lookup[identity]
    def section(title,text,ids=(),role='로컬 검증 문헌'):
        if text and text not in [s['text'] for s in sections]:
            sections.append(dict(title=title,text=text,evidence_ids=list(ids),role=role))

    if mode=='farm' and context['record'] is None:
        summary='현재 적용된 농가 자료가 없습니다. 농가 데이터를 먼저 적용하거나 일반 재배 상담을 이용하세요.'
    elif mode=='farm':
        wanted=FIELDS if total or ('research' in topics and not any(t in FIELDS for t in topics)) else tuple(t for t in topics if t in FIELDS)
        plans=[r for r in analysis['recommendations'] if r['field'] in wanted]
        summary=('수확량 관련 연구를 현재 자료와 구분해 검토합니다. ' if 'research' in topics else '')+(' / '.join(p['label']+' · '+p['category'] for p in plans) or '질문과 관련된 연구 결과와 현재 자료의 적용 제한을 구분해 설명합니다.')
        for p in plans:
            ids=[v.replace('literature:','management:') for v in p['used_evidence'] if v.startswith('literature:')]
            attach(ids)
            actions='\n'.join('• '+a['text'] for a in p['actions'][:3])
            body=p['conclusion']+'\n'+actions
            section(p['label'],body,ids,'현재 농가 · 기존 환경관리 판단')
            parts.append(dict(kind='현재 적용 자료의 로컬 분석',text=p['conclusion']+'\n'+p['current']+'\n'+actions+'\n관리 후: '+p['after'],evidence_ids=ids))
            trace.append(dict(field=p['field'],used=p['used_evidence'],reference_only=p['reference_only']))
            relevant=next((row['variable'] for row in analysis['comparison'] if row['variable'] in
                {'temperature':('day_temperature','night_temperature'),'humidity':('day_humidity',),'co2':('co2',),
                 'growth':('growth_length','stem_diameter','inflorescence_height'),'irrigation':('irrigation_ec','irrigation_ph','irrigation_daily')}[p['field']]),None)
            rows=[r for r in analysis['comparison'] if r['variable']==relevant] if relevant else []
            if p['field']=='temperature':rows=[r for r in analysis['comparison'] if r['variable'] in ('day_temperature','night_temperature')]
            for row in rows:
                text=row['label']+' · 현재 '+row['current_text']+' / 참고 '+row['reference_text']+' / 차이 '+row['difference_text']+' · '+row['status']
                section('',text,ids,'기존 비교 함수 · 수치 원본');parts.append(dict(kind='측정·비교',text=text,evidence_ids=ids))
        if not plans and 'research' not in topics and not docs:section('','질문에서 확인할 관리 분야를 알려주시면 현재 입력값을 다시 요구하지 않고 연결하겠습니다.',role='로컬 안내')
    else:
        if not docs:summary='질문에 맞는 검증 자료가 부족합니다. 답할 수 없는 수치나 출처를 만들어 안내하지 않습니다.'
        elif '배꼽썩음' in normalize(question):summary='배꼽썩음과는 칼슘 이동과 수분 변동·염류 상태를 함께 살펴야 합니다. 증상만으로 병해를 확정하거나 칼슘 투입량부터 정하지 않습니다.'
        elif 'temperature' in topics and 'humidity' in topics:summary='주간·야간 온도를 구분하고, 습도는 결로·잎 물기와 근권 수분을 함께 보면서 관리하세요.'
        elif any(w in normalize(question) for w in ('야간','새벽','밤')):summary='야간 평균과 새벽 최저온도를 구분해 관리하세요. 낮 온도나 일반 밤 온도 범위를 새벽 설정값으로 그대로 쓰지 않습니다.'
        elif 'research' in topics:summary='수확량 관련 연구는 환경 요인의 관계, 연구용 예측, 생산량 순위 대리 분류를 구분해 봐야 합니다. 기준표 연구만으로 농가의 수확량 증가를 보장할 수 없습니다.'
        elif docs:summary=docs[0].body.split(' · 적용 조건')[0]
        else:summary='현재 확인할 수 있는 검증 자료를 설명합니다.'

    # 문헌 본문/수치는 로컬 전용. 첫 화면은 주제에 맞는 부분만, 전체 근거는 상세에 남긴다.
    official=[d for d in docs if d.source_type=='official']
    for doc in official[:3 if total or len(topics)>1 else 2]:
        text=doc.body
        scope=doc.scope.split(' · 적용 조건 ')[0]
        if doc.knowledge_id.startswith('management:'):
            marker=' 문헌의 조건별 참고: '
            text=scope+('\n문헌 참고 범위: '+doc.body.split(marker,1)[1] if marker in doc.body else '')
            if doc.knowledge_id=='management:night_temperature':text+='\n'+doc.limitations
        else:text+='\n적용 범위: '+scope
        section(doc.topic,text,[doc.knowledge_id],'공식 문헌 · 로컬 제공')
    if 'research' in topics:
        research=[d for d in context['corpus'].documents if d.source_type=='team_research']
        factors=[d for d in research if d.knowledge_id.startswith('research:factor:')]
        available=[]
        if factors:available.append('환경 요인 회귀는 같은 조건 구간 안에서 변수와 생산량의 관계·불확실성을 설명합니다. 개별 농가의 증감 처방은 아닙니다.')
        if any(d.knowledge_id=='research:yield' for d in research):available.append('수확량 선형회귀의 입력은 1일 급액량·줄기굵기·화방높이입니다. 급액량 측정 대상과 생산량 집계 기간이 미확인이라 실제 농가 추론은 제한합니다.')
        if any(d.knowledge_id=='research:growth' for d in research):available.append('RF는 생산량 하위 순위의 대리 분류입니다. 생육 관측 정답이나 실제 병해 발생 확률을 예측한 결과로 쓰지 않습니다.')
        section('수확량 관련 연구를 활용하는 방법','\n'.join(available),role='연구 요약')
        for doc in [*factors[:2],*[d for d in research if d.knowledge_id in ('research:yield','research:growth')]]:
            references[doc.knowledge_id]=doc
            role='연구 해석 참고 · 관리 처방 근거 아님'
            variable=doc.variables[0] if len(doc.variables)==1 else None
            if variable and any('factor:'+variable in p['used_evidence'] for p in analysis['recommendations']):role='기존 관리 제안의 통계적 불확실성 설명에 사용'
            section(doc.topic,doc.body,[doc.knowledge_id],role)
        if mode=='farm':
            for model in analysis['model_status']:
                text=model['model']+' · '+model['reason'];parts.append(dict(text=text,evidence_ids=[],kind='모델 적용 제한'))
                section('',text,role='현재 자료 · 모델 적용 상태')
            if analysis['linked_research']:
                for key,entry in analysis['linked_research'].items():
                    output=entry['result']['output']
                    text=(f"등록 테스트의 연구 출력 {output['value']:.3f} {output['unit']} · 생산량 집계 기간 미확인" if key=='yield' else
                        '등록 테스트의 생산량 순위 대리 클래스 '+str(output['predicted_class'])+' · RF 대리 클래스 확률 '+str(output['class_probabilities'])+' · 실제 병해/장해 판정·발생 확률 아님')
                    section('',text+' · '+entry['origin'],role='명시적으로 연결한 일치 등록 테스트 연구')
                    parts.append(dict(text=text,evidence_ids=[],kind='정확히 연결된 등록 테스트 연구'))
            else:
                text='현재 자료와 정확히 일치하여 연결된 연구 출력이 없습니다. 모델을 자동 실행하거나 이전 가상 시나리오 결과로 채우지 않습니다.'
                parts.append(dict(text=text,evidence_ids=[],kind='미연결'))
    for doc in references.values():
        parts.append(dict(text=doc.body+'\n적용 조건: '+doc.scope+'\n한계: '+doc.limitations,
            evidence_ids=[doc.knowledge_id],kind='공식 문헌' if doc.source_type=='official' else '조원 연구'))
    if any(word in question for word in ('주별','조사 시점','위험 환경','생육 유형')):
        parts.append(dict(text='조사 시점별 생산량 재현은 수확량 예측 페이지에서 원 코드와 단위 교정 결과를 분리해 확인할 수 있습니다. '
            '생육 유형은 생육 이상 진단 페이지의 ±1.5 SD 연구 규칙이며 RF 대리 분류와 다릅니다. '
            '병·장해 위험 환경은 시간 기록의 연속구간 분석이 필요하며 평균값으로 발생 여부나 지속시간을 계산하지 않습니다. '
            '이 별도 연구 사례를 현재 농가의 실제 수확량·병해 판정으로 자동 연결하지 않습니다.',evidence_ids=[],kind='연구 기능 안내'))
    if mode!='general':
        for kind,item in context.get('local_flow_results',{}).items():
            parts.append(dict(text='현재 테스트 자료에 명시적으로 연결된 '+kind+' 연구 참고 결과: '+str(item['payload'])+
                ' · 실제 수확량/병해 발생 검증 아님. 외부 API 전송 없이 로컬에서 표시합니다.',evidence_ids=[],kind='유효한 로컬 연구'))
    if any(word in question for word in ('병','장해','위험','시간')):
        for item in context.get('local_study_references',{}).values():
            parts.append(dict(text='사용자가 별도로 선택한 독립 연구 참고: '+str(item)+' · 현재 농가의 결과로 혼합하지 않습니다.',evidence_ids=[],kind='독립 시간 기록 연구'))
    warnings=list(context['corpus'].notices)
    if mode=='general':warnings.append('일반 상담의 문헌 참고 범위이며 현재 농가의 최적 설정값·정상 판정이 아닙니다.')
    return dict(origin='local_search',summary=summary,parts=parts,references=[d.metadata() for d in references.values()],
        topics=topics,warnings=warnings,injection_blocked=False,consultation=sections,decision_trace=trace)
