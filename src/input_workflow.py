"""단계 입력의 임시 자료. 분석에 적용된 FarmInput과 별개로 관리한다."""
from .benchmark import METRICS
from .web_service import INPUT_KINDS, normalize_stage, validate_numbers, validate_input

STEPS = ('농가 기본정보','외부 환경','온실 환경','생육 상태','급액 관리','최종 확인')
STEP_FIELDS = {1:('solar_radiation','outside_temperature'),2:tuple(METRICS[4:10]),
               3:tuple(METRICS[1:4]),4:tuple(METRICS[10:]),5:('yield',)}


def empty_draft():
    return dict(label='',stage=None,input_kind=INPUT_KINDS[0],solar_radiation=None,
                outside_temperature=None,values={k:None for k in METRICS},confirmed=[])


def validate_step(draft, step):
    if step == 0:
        normalize_stage(draft['stage'])
        if draft['input_kind'] not in INPUT_KINDS:
            raise ValueError('자료 구분을 선택해 주세요.')
    else:
        fields=STEP_FIELDS[step]
        values={k:draft[k] if k in draft else draft['values'].get(k) for k in fields}
        validate_numbers(values,required=fields if step==1 else ())


def draft_record(draft):
    return validate_input(draft['stage'],draft['solar_radiation'],draft['outside_temperature'],
                          draft['values'],input_kind=draft['input_kind'],label=draft['label'])
