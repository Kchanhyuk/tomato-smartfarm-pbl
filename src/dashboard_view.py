"""대시보드 표시 모델. 기준 선정·편차 계산은 기존 공통 함수에 맡긴다."""
import pandas as pd
from .benchmark import LABELS, UNITS
from .web_service import STATUS_LABELS

MANAGEMENT_KEYS = ('day_temperature','night_temperature','day_humidity','co2','irrigation_ec','irrigation_ph')
COMPARABLE_STATUSES = ('comparable','comparable_no_scale')


def value_text(value, unit):
    return '—' if value is None or pd.isna(value) else f'{value:g} {unit}'


def dashboard_summary(record, comparison, *, chosen_id=None, selection_status=None):
    """공통 비교 결과의 상태를 표시용으로 집계. 차이·정규화를 재계산하지 않는다."""
    has_reference = chosen_id is not None and not comparison.empty
    count = (int((comparison.variable.ne('yield') & comparison.status.isin(COMPARABLE_STATUSES)).sum())
             if has_reference else None)
    pending = ('데이터 입력 대기' if record is None else
               '기준 선택 대기' if selection_status in {'ambiguous_boundary','ambiguous_tie'} else '비교 불가')
    cards = []
    for key in MANAGEMENT_KEYS:
        row = comparison.loc[comparison.variable.eq(key)].iloc[0] if has_reference else None
        current = row.current if row is not None else record.values.get(key) if record is not None else None
        reference = row.reference if row is not None else None
        difference = row.difference if row is not None else None
        unit = UNITS[key]
        difference_unit = '%p' if key == 'day_humidity' else unit
        if difference is None or pd.isna(difference):
            difference_label = '—'
            direction = '방향 판단 보류'
        else:
            difference_label = f'{difference:+g} {difference_unit}'
            direction = '기준보다 높음' if difference > 0 else '기준보다 낮음' if difference < 0 else '기준과 같음'
        cards.append(dict(key=key,label=LABELS[key],current=value_text(current,unit),
                          reference=value_text(reference,unit),difference=difference_label,direction=direction,
                          status=STATUS_LABELS[row.status] if row is not None else pending))
    return dict(comparable_count=count,cards=cards)
