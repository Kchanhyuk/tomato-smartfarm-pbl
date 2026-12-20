"""선택적 재배 조건. 측정/비교 계약은 그대로 두고 적용 자료의 식별자에 결합한다."""
import csv
from dataclasses import asdict,fields
from io import StringIO
import unicodedata
from .management_decisions import ManagementContext
from .research_scenarios import fingerprint
from .web_service import read_farm_csv,csv_template

OPTIONS={
 'cultivation':{'soil':'토양재배','hydro':'수경재배'},
 'phase':{'early':'수경 생육 초기(문헌 정의)','peak':'수경 생육 최성기(문헌 정의)','late':'생육 말기','flower_fruit':'개화·착과기','fruit_fill':'과실비대기'},
 'season':{'hot_retarding':'고온기 억제재배','other':'그 외 작형'},
 'growth_balance':{'balanced':'현장 관찰상 생장 균형 유지','vegetative_excess':'현장 관찰상 과번무','unknown':'미확인'},
 'root_moisture':{'dry':'현장 자료상 건조','adequate':'현장 자료상 수분 확보','wet':'현장 자료상 과습'},
 'light':{'insufficient':'현장 관찰상 광 부족','sufficient':'광 부족 관찰 없음','excessive':'강광·고온 관찰'},
 'condensation':{'yes':'결로·잎 물기 관찰','no':'현재 관찰 없음'},
}
LABELS={'cultivation':'재배 방식','phase':'문헌 적용 생육 단계','season':'재배 작형','growth_balance':'생육 균형 관찰',
 'root_moisture':'근권 수분 관찰','light':'광 조건 관찰','condensation':'결로 관찰'}
CHECKS={'ventilation_safe':'외기·장치 조건상 환기 방법을 검토할 수 있음을 확인',
 'afternoon_heat_confirmed':'고온·강광 발생이 오후 시간대임을 확인','work_safe':'피복물 개폐·세척 등 작업 안전과 보온 손실을 확인',
 'soil_analysis_confirmed':'토양분석·현재 시비 자료를 현장에서 확인',
 'nutrient_profile_confirmed':'품종·배지·원수/급배액 자료가 해당 국내 수경 설명에 맞음을 현장에서 확인',
 'confirmed':'선택한 조건을 현장 자료로 확인했으며 해당 범위에만 적용함을 확인'}

def validate_context(values=None):
    values=values or {}
    if set(values)-{f.name for f in fields(ManagementContext)}:raise ValueError('지원하지 않는 재배 조건입니다.')
    result={}
    for name,options in OPTIONS.items():
        value=values.get(name)
        if value not in (None,'') and value not in options:raise ValueError(LABELS[name]+'의 선택값을 확인하세요.')
        result[name]=value or None
    for name in CHECKS:
        value=values.get(name,False)
        if not isinstance(value,bool):raise ValueError('재배 조건 확인 항목은 참/거짓이어야 합니다.')
        result[name]=value
    return ManagementContext(**result)

def context_identity(record,revision):
    return fingerprint(dict(record=asdict(record) if record else None,revision=revision))

def bind_context(state,record,values):
    context=validate_context(values)
    state['applied_farm_context']={'identity':context_identity(record,state.get('input_revision',0)),
                                 'values':asdict(context)}
    for key in list(state):
        if key.startswith('mgmt_ctx_') or key in ('mgmt_context_identity','mgmt_context_draft','mgmt_context_draft_identity'):
            del state[key]
    return context

def applied_context(state,record):
    saved=state.get('applied_farm_context',{})
    if saved.get('identity')!=context_identity(record,state.get('input_revision',0)):return ManagementContext()
    return validate_context(saved.get('values'))

def context_rows(context):
    return [{'항목':label,'입력값':OPTIONS[k].get(getattr(context,k),'미입력')} for k,label in LABELS.items()]+[
        {'항목':label,'입력값':'확인' if getattr(context,k) else '미확인'} for k,label in CHECKS.items()]

def extended_template():
    base=next(csv.reader(StringIO(csv_template().decode('utf-8-sig'))))
    out=StringIO();csv.writer(out).writerow(base+['context_'+f.name for f in fields(ManagementContext)])
    return out.getvalue().encode('utf-8-sig')

def read_context_csv(content,*,input_kind):
    """구 양식은 기존 리더에 그대로 전달. 선택 열만 분리하고 같은 리더로 측정을 검증한다."""
    if len(content)>5*1024*1024:raise ValueError('CSV는 5MB 이하로 업로드해 주세요.')
    for encoding in ('utf-8-sig','cp949'):
        try:text=content.decode(encoding);break
        except UnicodeDecodeError:continue
    else:raise ValueError('UTF-8 또는 CP949 인코딩 CSV가 필요합니다.')
    try:rows=[r for r in csv.reader(StringIO(text),strict=True) if any(c.strip() for c in r)]
    except csv.Error:raise ValueError('CSV 구분자와 따옴표 형식을 확인해 주세요.') from None
    if not rows:return read_farm_csv(content,input_kind=input_kind),[]
    headers=[unicodedata.normalize('NFC',s.strip()) for s in rows[0]]
    optional={'context_'+f.name:f.name for f in fields(ManagementContext)}
    if len(headers)!=len(set(headers)):raise ValueError('정규화 후 중복되는 열 이름이 있습니다.')
    indices={i:optional[h] for i,h in enumerate(headers) if h in optional}
    if not indices:
        records=read_farm_csv(content,input_kind=input_kind)
        return records,[ManagementContext() for _ in records]
    out=StringIO();writer=csv.writer(out);contexts=[]
    for line,row in enumerate(rows):
        if len(row)!=len(headers):raise ValueError(f'{line+1}행: 헤더와 열 개수가 다릅니다.')
        writer.writerow([v for i,v in enumerate(row) if i not in indices])
        if line:
            values={}
            for i,name in indices.items():
                value=unicodedata.normalize('NFC',row[i].strip())
                if name in CHECKS:
                    if value.lower() not in ('','true','false','1','0'):raise ValueError(f'{line+1}행: context_{name}은 true/false입니다.')
                    values[name]=value.lower() in ('true','1')
                else:
                    options=OPTIONS[name];aliases={v:k for k,v in options.items()}
                    values[name]=aliases.get(value,value) or None
            contexts.append(validate_context(values))
    return read_farm_csv(out.getvalue().encode('utf-8-sig'),input_kind=input_kind),contexts
