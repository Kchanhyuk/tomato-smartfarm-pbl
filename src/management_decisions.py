"""문헌 참고 범위·적용 조건에 따른 관리 판단. 기존 비교값/모델 추론 정책은 바꾸지 않는다."""
from copy import deepcopy
from dataclasses import dataclass
from .management import finite

CATEGORIES=('현 상태 유지','관리 상태 점검','조건부 개선 검토','추가 정보 필요')

@dataclass(frozen=True)
class ManagementContext:
    cultivation:str|None=None
    phase:str|None=None
    season:str|None=None
    growth_balance:str|None=None
    root_moisture:str|None=None
    light:str|None=None
    condensation:str|None=None
    ventilation_safe:bool=False
    afternoon_heat_confirmed:bool=False
    work_safe:bool=False
    soil_analysis_confirmed:bool=False
    nutrient_profile_confirmed:bool=False
    confirmed:bool=False

def applicable(rule,context):
    conditions=rule['conditions']
    return (not conditions or (context.confirmed and all(getattr(context,k,None)==v for k,v in conditions.items())))

def source_text(rule):
    return rule['source_document']+' · '+', '.join(f"제{p['chapter']}장 {p['section']} 인쇄{p['printed_page']}쪽/PDF{p['pdf_page']}쪽" for p in rule['locations'])

def decide_field(field,report,evidence,context,*,units_confirmed=False,confirmed_variables=()):
    rows={r['variable']:r for r in report['rows']}
    rules={r['id']:r for r in evidence.items} if evidence.status=='ready' else {}
    used=[];ranges=[]
    def use(key):
        r=rules.get(key)
        if r and applicable(r,context):
            if key not in used:used.append(key)
            return r
        return None
    def measured(key):return finite(rows[key]['current']) and units_confirmed and key in confirmed_variables
    def evaluate(ruleid,key):
        r=use(ruleid)
        if not r or not measured(key):return None
        value=rows[key]['current'];lo,hi=r['bounds'];status='within' if lo<=value<=hi else 'low' if value<lo else 'high'
        ranges.append(dict(variable=key,value=value,lower=lo,upper=hi,unit=r['unit'],relation=status,
            knowledge_id=ruleid,scope=r['scope'],kind='문헌 참고 범위 · 제어 목표/정상 판정 아님'))
        return status
    category='추가 정보 필요';reason='측정값·단위·집계 정의와 해당 재배 조건을 확인해야 합니다.'
    actions=[('점검','해당 항목의 미입력값과 단위·측정 정의를 확인하세요.'),('점검','확인되지 않은 값을 임의로 채우거나 기준 편차만으로 환경을 변경하지 마세요.')]
    if not report['has_record']:reason='농가 데이터 입력 전으로 현재 농가의 관리 방향을 판단할 수 없습니다.'
    elif evidence.status!='ready':reason=evidence.message
    elif field=='humidity':
        state=evaluate('air_humidity','day_humidity')
        if state:
            value=rows['day_humidity']['current'];r=rules['air_humidity'];lo,hi=r['bounds']
            reason=f"주간 평균습도 {value:g}%는 일반 공기습도 참고 {lo:g}–{hi:g}% {'안' if state=='within' else '밖'}입니다. "
            if state=='within':
                category='현 상태 유지';reason+='기준표와의 차이만으로 습도를 높일 근거는 없습니다. 주간 요약값에 한정한 유지 검토입니다.'
                actions=[('유지관리','기준값에 맞추기 위한 추가 가습·환기 축소보다 현재 주간 습도 관리 유지를 검토하세요.'),('사후확인','야간 결로·잎 물기와 습도 지속 기록도 함께 관찰하세요.')]
            else:
                category='관리 상태 점검';reason+='주간 평균만으로 발생 시간·원인이나 필요한 증감을 확정하지 않습니다.'
                actions=[('점검','범위를 벗어나는 시간대의 습도·온도와 결로·근권수분을 대조하세요.'),('점검','추가 가습이나 환기 변경 전에 외기와 작물의 수분 상태를 확인하세요.')]
            if context.confirmed and context.condensation=='yes':
                category='관리 상태 점검';reason+=' 주간 평균이 범위 안이어도 결로 관찰은 별도 관리 대상입니다.'
                if use('wet_ventilation'):
                    category='조건부 개선 검토';reason+=' 결로와 환기 가능한 외기 조건이 확인되어 저온·다습을 피하는 온도·환기 운전을 검토할 수 있습니다.'
                    actions=[('재배관리','저온·다습을 피하도록 현재 온도·환기 운전계획의 조정을 검토하세요.'),('재배관리','결로가 지속되는 시간대의 환기 방법을 외기 조건에 맞춰 검토하세요. 자동 설정값은 생성하지 않습니다.'),('사후확인','조정 후 온도 하강 여부·야간 결로·잎 물기 지속을 다시 관찰하세요.')]
            elif state=='low' and use('water_calcium'):
                category='조건부 개선 검토';reason+=' 토양 과실비대기의 건조 관찰이 확인되어 습도만 높이기보다 근권 수분 변동 완화를 검토합니다.'
                actions=[('재배관리','관수 간격·분할을 검토하여 토양의 급격한 건습 변화를 줄이는 방법을 검토하세요.'),('사후확인','근권 수분 추이와 과실 상태를 확인하세요. 급액량 수치·칼슘 처방은 산출하지 않습니다.')]
    elif field=='temperature':
        states=[evaluate('day_temperature','day_temperature'),evaluate('night_temperature','night_temperature')]
        known=[s for s in states if s]
        if known:
            if all(s=='within' for s in known):
                category='현 상태 유지';reason='확인된 주야간 평균은 문헌의 일반 온도 참고 범위 안입니다. 기준표 편차만으로 가온·환기 설정 변경을 권하지 않습니다.'
                actions=[('유지관리','현재 주야간 운전 유지를 검토하고 급격한 온도 변화는 피하세요.'),('사후확인','최저·최고온도와 개화·착과 상태를 함께 확인하세요. 평균이 범위 안이라는 사실이 극값을 보증하지 않습니다.')]
            else:
                category='관리 상태 점검';reason='일부 주야간 평균이 일반 온도 참고 범위 밖입니다. 오전·오후·야간 변온 목표와 품종을 구분해 관리 방법을 검토해야 합니다.'
                actions=[('점검','평균과 시간별 최고·최저온도를 구분하여 난방·환기 운전 및 일사 조건을 대조하세요.'),('점검','생육 단계·작형에 해당하는 온도관리 방법을 선택한 뒤 가온·환기 변경을 검토하세요.')]
            if states[0]=='high' and use('soil_temperature') and context.afternoon_heat_confirmed:
                category='조건부 개선 검토';reason='일반 주간 참고 범위 초과와 토양 억제재배의 오후 고온·강광이 확인되어 일시 차광 방법을 검토합니다.'
                actions=[('재배관리','억제재배의 오후 고온 시간대에 일시 차광하는 방법을 검토하세요. 차광률·설정값은 임의 지정하지 않습니다.'),('사후확인','차광 후 온실·수관 온도와 수광·개화 상태를 확인하여 지속 차광에 따른 광 부족을 피하세요.')]
    elif field=='growth':
        known=[k for k in ('growth_length','stem_diameter','inflorescence_height') if measured(k)]
        if known:
            category='관리 상태 점검';reason='생육 측정값의 기준 편차는 과번무·생장 약화의 정답이 아닙니다. 화방·개화·초세 관찰로 관리 방향을 구분합니다.'
            actions=[('점검','화방 개화·착과와 잎·줄기 신장을 함께 살펴 영양·생식생장 균형을 기록하세요.'),('사후확인','같은 개체·방법으로 생육을 재측정하여 변화 추이를 확인하세요.')]
            if context.confirmed and context.growth_balance=='balanced':
                category='현 상태 유지';reason='현장에서 생장 균형을 확인했고 생육 측정값이 확보되어 현재 관리 유지를 검토합니다. 모델의 정상 판정은 아닙니다.'
                actions=[('유지관리','현재 생장 균형을 유지하는 관수·시비 및 유인 관리의 지속을 검토하세요.'),('사후확인','다음 조사에서 줄기 신장과 화방·착과 상태가 함께 유지되는지 확인하세요.')]
            elif use('growth_balance') and context.soil_analysis_confirmed:
                category='조건부 개선 검토';reason='토양재배 개화·착과기의 과번무 관찰과 토양분석 확인을 바탕으로 화방과 경엽의 균형 회복 방법을 검토합니다.'
                actions=[('재배관리','토양분석과 현재 추비 이력을 기준으로 추비 시기·공급 분할의 조정을 검토하세요. 비료량은 생성하지 않습니다.'),('재배관리','측지 제거·유인·노화엽 정리의 적기를 화방 발달에 맞춰 검토하세요.'),('사후확인','경엽 신장과 개화·착과가 함께 변하는지 다음 조사에서 확인하세요.')]
    elif field=='irrigation':
        state=evaluate('hydro_ec_early','irrigation_ec') or evaluate('hydro_ec_peak','irrigation_ec')
        if state:
            use('hydro_ec_conditions');use('hydro_drainage')
            if state=='within':
                category='현 상태 유지';reason='확인된 수경 생육 단계·배지/품종 조건에서 급액 EC가 해당 문헌 참고 범위 안입니다. EC 관리의 유지를 검토합니다.'
                actions=[('유지관리','해당 단계의 EC 운전을 유지하는 방법을 검토하고 일률적인 농도 증가는 피하세요.'),('사후확인','공급·배액 EC와 배지수분 추이를 함께 확인하세요. 급액량의 단위는 별도 확인 대상입니다.')]
            else:
                category='조건부 개선 검토';reason='확인된 수경 재배·생육 단계 및 배지/품종/급배액 자료에서 급액 EC가 해당 문헌 참고 범위 밖입니다.'
                direction='높이는' if state=='low' else '낮추는'
                actions=[('재배관리',f'원수·공급·배액과 배지 상태를 대조하여 해당 단계에 맞게 배양액 농도를 {direction} 운전을 검토하세요.'),('재배관리','배지수분과 공급·배액을 함께 보며 공급 시기·분할 방법을 검토하세요. 급액량·농도 목표를 자동 지정하지 않습니다.'),('사후확인','조정 후 공급·배액 EC와 뿌리·생육 상태가 어떻게 변하는지 기록하세요.')]
        elif report['has_record'] and use('water_calcium'):
            category='조건부 개선 검토';reason='토양재배 과실비대기의 건조가 현장에서 확인되어 급격한 건습 변화를 줄이는 물관리 방법을 검토합니다.'
            actions=[('재배관리','관수 간격과 공급 분할을 검토해 과실비대기의 급격한 건조·과습 변동을 완화하세요.'),('사후확인','근권 수분과 과실 상태를 확인하세요. 기준표 급액량으로 환산하거나 장해 발생을 판정하지 않습니다.')]
        elif any(measured(k) for k in ('irrigation_ec','irrigation_ph','irrigation_daily')):
            category='추가 정보 필요';reason='급액 수치는 확보됐지만 토양/수경·생육 단계·배지와 양액 자료가 미확인입니다. 재배 방식에 따라 방법이 달라 범위나 증감을 일률 적용하지 않습니다.'
            actions=[('점검','토양/수경과 생육 단계, 배지·품종·원수/급배액 자료의 적용 조건을 확인하세요.'),('점검','급액량 원 척도와 공급·근권·배액 EC/pH를 구분하세요. 임의 환산·산/알칼리 투입은 하지 않습니다.')]
        ph=use('ph_scope')
        if ph and measured('irrigation_ph'):
            lo,hi=ph['bounds']
            if not lo<=rows['irrigation_ph']['current']<=hi:
                category='관리 상태 점검';reason+=' 공급 pH는 일반 배양액 참고와 차이가 있으나 근권·공급 정의를 구분해야 하므로 투입량·직접 목표는 제안하지 않습니다.'
                actions=[('점검','공급/근권/배액 시료를 구분하여 원수와 pH 측정·조제 이력을 확인하세요.'),('사후확인','시료별 pH 추세를 다시 확인하고 산·알칼리 투입은 별도 근거 검토 후 결정하세요.')]
    elif field=='co2':
        use('co2_qualitative')
        if measured('co2'):
            category='관리 상태 점검';reason='CO₂는 기준표 편차를 조회할 수 있으나 문헌 mg/L·ppm 혼용으로 농도 목표·증시 방향을 결정하지 않습니다.'
            actions=[('점검','CO₂ 증시를 늘리기 전에 광·환기 조건과 측정 단위를 함께 검토하세요.'),('사후확인','같은 위치·시간의 CO₂와 수광 상태를 확인하세요. 혼용 단위 수치는 제어에 쓰지 않습니다.')]
        if report['has_record'] and use('winter_light') and context.work_safe:
            category='조건부 개선 검토';reason='개화·착과기의 광 부족 관찰이 확인되어 CO₂ 증시보다 수광 조건 개선 방법을 검토합니다. CO₂ 농도 처방이 아닙니다.'
            actions=[('재배관리','보온 손실·작업 안전을 확인한 뒤 피복물 개폐 시기와 외피복재 세척으로 수광을 확보하는 방법을 검토하세요.'),('재배관리','화방과 잎 상태에 맞춰 노화엽 정리의 적기를 검토하세요. 적엽 수를 임의 지정하지 않습니다.'),('사후확인','수광·온도와 개화·착과 상태를 확인하고 CO₂ 농도 변경은 별도로 검토하세요.')]
    refs=[rules[k] for k in used]
    return dict(category=category,headline=category+' · '+reason,reason=reason,
        actions=[dict(kind=k,text=t) for k,t in actions],ranges=ranges,rules=refs,
        limitations='문헌 범위는 일반/조건별 참고이며 농가 최적값·건강/위험 점수·인과효과가 아닙니다.')

def refine_support(support,report,evidence,context,*,units_confirmed=False,confirmed_variables=()):
    refined=deepcopy(support);decisions={}
    for plan in refined['plans']:
        d=decide_field(plan['field'],report,evidence,context,units_confirmed=units_confirmed,confirmed_variables=confirmed_variables)
        decisions[plan['field']]=d;plan['decision']=d
        plan['rationale']=d['reason'];plan['action']=' / '.join(a['kind']+': '+a['text'] for a in d['actions'])
        if d['category']=='조건부 개선 검토':
            plan['before']='해당 문헌의 재배 방식·생육 단계·현장 관찰·안전 조건을 확인한 범위에서 방법만 검토합니다. 수치 처방/자동 제어는 제공하지 않습니다.'
        elif d['category']=='현 상태 유지':
            plan['before']='확인된 요약 측정값·현장 관찰에 한정한 유지 검토입니다. 시간별 극값·야간 환경을 별도 확인합니다.'
        after=[a['text'] for a in d['actions'] if a['kind']=='사후확인']
        if after:plan['after']=' / '.join(after)
        plan['conditional_method']=d['category']+' · '+d['reason']
        plan['sources'] += [dict(citation=source_text(r),url=r['source_url'],applicability=r['scope']+' · '+r['limitations']) for r in d['rules']]
        for research in plan['research']:
            research['management_role']='연구 방향과 CI를 함께 참고하되 공식 적용 조건을 대신하거나 제어 증감량을 결정하지 않습니다.'
    refined['decisions']=decisions
    if context.confirmed:
        refined['limitations'][1]='문헌 적용용 현장 조건은 사용자가 별도 확인했습니다. 해당 재배 방식/생육 단계 범위에서만 검토하며 실제 농가 모델 추론은 제한됩니다.'
    refined['summary']+=' 관리 판단: '+' / '.join(c+' '+str(sum(d['category']==c for d in decisions.values()))+'분야' for c in CATEGORIES)
    return refined
