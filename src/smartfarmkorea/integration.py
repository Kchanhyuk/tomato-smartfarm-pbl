"""5-4B 통합 계약/연구용 후보. 전략을 추정하거나 기본 결합을 선택하지 않는다."""
from dataclasses import dataclass, field
from pathlib import Path
import re

import numpy as np
import pandas as pd

from .audit import numeric_view, sha256, weeks

CONVERSION_VERSION = 'sfk_integration_mm_to_cm_v1'


@dataclass(frozen=True)
class SourceIdentity:
    farm: str
    cycle: str
    crop: str
    evidence: str
    scope: str = 'official_metadata_and_folder_only'


@dataclass(frozen=True)
class JoinContract:
    # None이면 결합 대기. 호출자가 근거와 함께 명시해야 한다.
    strategy: str | None = None
    growth_week_definition: str | None = None
    environment_week_definition: str | None = None
    week_evidence: str | None = None
    date_definition_confirmed: bool = False
    date_evidence: str | None = None
    periods_confirmed: bool = False
    period_evidence: str | None = None
    cycle_anchor_confirmed: bool = False
    cycle_evidence: str | None = None
    for_prediction: bool = False
    time_zone: str | None = None


@dataclass
class IntegrationResult:
    status: str
    data: pd.DataFrame
    pending_growth: pd.DataFrame
    pending_environment: pd.DataFrame
    diagnostics: dict = field(default_factory=dict)


class IntegrationError(ValueError):
    pass


def parse_dates(series):
    """관측 날짜만 엄격히 읽는다. 주차를 날짜로 바꾸지 않는다."""
    parsed = []
    for value in series:
        if pd.isna(value) or str(value).strip() == '':
            parsed.append(pd.NaT)
            continue
        if isinstance(value, (pd.Timestamp,)) or hasattr(value, 'isoformat'):
            ts = pd.Timestamp(value)
            if ts.tzinfo is not None or ts != ts.normalize():
                raise IntegrationError('조사일/환경일은 날짜만 허용합니다. 시간대별 집계는 별도 계약이 필요합니다.')
        else:
            text = str(value).strip()
            if not re.fullmatch(r'\d{4}-\d{2}-\d{2}|\d{8}', text):
                raise IntegrationError('날짜는 YYYY-MM-DD 또는 YYYYMMDD 형식이어야 합니다.')
            try:
                ts = pd.to_datetime(text, format='%Y-%m-%d' if '-' in text else '%Y%m%d', errors='raise')
            except (ValueError, TypeError) as exc:
                raise IntegrationError('유효하지 않은 날짜입니다.') from exc
        parsed.append(ts)
    return pd.Series(parsed, index=series.index, dtype='datetime64[ns]')


def parse_weeks(series):
    text = series.astype('string').str.strip()
    # CSV의 정수형 주차가 결측 때문에 6.0으로 읽힌 경우만 정수 표현으로 정리한다.
    if pd.api.types.is_numeric_dtype(series.dtype):
        values = pd.to_numeric(series, errors='coerce')
        invalid = series.notna() & (~np.isfinite(values) | values.le(0) | values.mod(1).ne(0))
        if invalid.any():
            raise IntegrationError('주차는 양의 정수여야 합니다.')
        return values.astype('Int64')
    values = weeks(series)
    missing = series.isna() | text.eq('')
    if ((~missing & values.isna()) | values.le(0)).any():
        raise IntegrationError('주차 형식/값을 확인하세요. 양의 정수 또는 NN주차만 허용합니다.')
    return values.astype('Int64')


def prepare_source(frame, kind, identity, *, source_path, source_hash):
    """원 헤더·원 수치와 행 번호를 보존하는 별도 사본. 식별정보는 비공개 저장용이다."""
    if kind not in ('growth', 'environment') or not frame.columns.is_unique:
        raise IntegrationError('자료 종류 또는 중복 열 이름을 확인하세요.')
    if not all(isinstance(v, str) and v.strip() for v in (identity.farm, identity.cycle, identity.crop, identity.evidence)):
        raise IntegrationError('농가/작기/품목과 식별 근거가 필요합니다.')
    if not source_path or not re.fullmatch(r'[0-9a-f]{64}', source_hash):
        raise IntegrationError('원본 경로와 SHA-256 추적 정보가 필요합니다.')
    # 본문 키가 있으면 선언한 맥락과 대조한다. 없는 키를 원본에 있었던 것으로 표시하지 않는다.
    for column, expected in [('농가아이디', identity.farm), ('작기번호', identity.cycle), ('품목코드', identity.crop)]:
        if column in frame:
            if frame[column].isna().any() or not frame[column].astype(str).eq(expected).all():
                raise IntegrationError('본문 농가/작기/품목 키와 출처 선언이 불일치합니다.')
    out = frame.copy(deep=True).reset_index(drop=True).add_prefix(kind + '__')
    out[kind + '_source_row'] = np.arange(len(out)) + 2
    out[kind + '_source_path'] = str(source_path)
    out[kind + '_source_sha256'] = source_hash
    out[kind + '_farm_key'] = identity.farm
    out[kind + '_cycle_key'] = identity.cycle
    out[kind + '_crop_key'] = identity.crop
    out[kind + '_identity_scope'] = identity.scope
    out[kind + '_identity_evidence'] = identity.evidence
    week_column = '주차' if kind == 'growth' else '수집일'
    out[kind + '_week'] = parse_weeks(frame[week_column].reset_index(drop=True)) if week_column in frame else pd.NA
    date_column = '조사일' if kind == 'growth' else '수집일자'
    out[kind + '_date'] = parse_dates(frame[date_column].reset_index(drop=True)) if date_column in frame else pd.NaT
    return out


def _check_identity(growth, environment):
    if growth.empty or environment.empty:
        raise IntegrationError('한쪽 원본이 비어 있습니다.')
    for frame, prefix in [(growth, 'growth'), (environment, 'environment')]:
        required = [prefix + '_' + s for s in ('farm_key', 'cycle_key', 'crop_key', 'source_row', 'source_sha256', 'source_path')]
        if any(c not in frame for c in required) or frame[required].isna().any().any():
            raise IntegrationError('출처/식별키/원본 행 정보가 없거나 결측입니다.')
        if frame[prefix + '_source_row'].duplicated().any():
            raise IntegrationError('원본 행 추적키가 중복됩니다.')
        parse_weeks(frame[prefix + '_week'])
        parse_dates(frame[prefix + '_date'])
        for key in ('farm_key', 'cycle_key', 'crop_key'):
            if frame[prefix + '_' + key].nunique() != 1:
                raise IntegrationError('한 호출에는 한 농가·작기·품목만 허용합니다.')
    if any(str(growth['growth_' + k].iloc[0]) != str(environment['environment_' + k].iloc[0])
           for k in ('farm_key', 'cycle_key', 'crop_key')):
        raise IntegrationError('농가/작기/품목이 서로 다릅니다.')


def _blocked(status, growth, environment, reason):
    return IntegrationResult(status, pd.DataFrame(), growth.copy(deep=True), environment.copy(deep=True),
                             dict(reason=reason, operational_default=None, service_use_allowed=False,
                                  matched_rows=0, pending_growth_rows=len(growth), pending_environment_rows=len(environment)))


def _key_merge(growth, environment, left_key, right_key, *, research=False):
    g_valid, e_valid = growth[left_key].notna(), environment[right_key].notna()
    if growth.loc[g_valid, left_key].duplicated().any() or environment.loc[e_valid, right_key].duplicated().any():
        raise IntegrationError('결합 키 중복: 일대일 결합만 허용합니다. 다대다/자동 집계 금지.')
    outer = growth[g_valid].merge(environment[e_valid], left_on=left_key, right_on=right_key,
                                  how='outer', validate='one_to_one', indicator=True, sort=False)
    matched = outer[outer['_merge'] == 'both'].drop(columns='_merge').copy()
    matched['join_status'] = 'research_week_number_candidate' if research else 'matched_confirmed_key'
    matched['service_use_allowed'] = False
    g_used = set(matched.growth_source_row)
    e_used = set(matched.environment_source_row)
    gp = growth[~growth.growth_source_row.isin(g_used)].copy()
    ep = environment[~environment.environment_source_row.isin(e_used)].copy()
    status = ('research_candidate_unverified_week_definition' if research else
              ('no_matching_records' if matched.empty else
               ('joined_with_unmatched_records' if len(gp) + len(ep) else 'joined_confirmed_key')))
    return IntegrationResult(status, matched.reset_index(drop=True), gp, ep,
                             dict(matched_rows=len(matched), pending_growth_rows=len(gp), pending_environment_rows=len(ep),
                                  duplicate_join_rows=0, service_use_allowed=False, operational_default=None,
                                  temporal_leakage='미확인: 별도 시각 검증 필요'))


def research_week_number_candidate(growth, environment):
    """명시적인 연구 가설만 생성한다. 주차 정의가 확인된 결합과 다른 API다."""
    _check_identity(growth, environment)
    return _key_merge(growth, environment, 'growth_week', 'environment_week', research=True)


def _prediction_guard(result, contract, growth, environment):
    if not contract.for_prediction:
        result.diagnostics['temporal_leakage'] = '미확인: 실제 예측에는 집계 종료/이용 가능 시각/예측 시점 확인 필요'
        return result
    columns = ['environment__period_start', 'environment__period_end', 'environment__available_at', 'growth__prediction_at']
    if not (contract.time_zone and contract.periods_confirmed and contract.period_evidence) or any(c not in result.data for c in columns):
        return _blocked('blocked_temporal_provenance_missing', growth, environment,
                        '미래 예측은 시간대·집계 시작/종료·자료 이용 가능 시각·예측 시점이 모두 필요합니다.')
    try:
        parsed = {}
        for col in columns:
            values = [pd.Timestamp(v) for v in result.data[col]]
            if any(pd.isna(v) or v.tzinfo is None for v in values):
                raise IntegrationError('시간대 없는 시각은 예측 누출 검사에 사용할 수 없습니다.')
            parsed[col] = pd.Series([v.tz_convert(contract.time_zone) for v in values], index=result.data.index)
        bad = ((parsed[columns[0]] >= parsed[columns[1]]) |
               (parsed[columns[1]] > parsed[columns[3]]) |
               (parsed[columns[2]] > parsed[columns[3]]) |
               (parsed[columns[2]] < parsed[columns[1]]))
        if bad.any():
            raise IntegrationError('집계 종료/이용 가능 시각이 예측 시점 뒤이거나 시각 순서가 잘못되었습니다.')
    except (ValueError, TypeError, KeyError) as exc:
        return _blocked('blocked_temporal_leakage_or_invalid_time', growth, environment, str(exc))
    result.diagnostics['temporal_leakage'] = '주어진 시각 계약에서 예측 시점 이후 환경 포함 없음; 성능 검증 아님'
    return result


def integrate_sources(growth, environment, contract=None):
    contract = contract or JoinContract()
    try:
        if growth.empty or environment.empty:
            return _blocked('blocked_empty_source', growth, environment, '빈 자료는 통합하지 않습니다.')
        _check_identity(growth, environment)
        if contract.strategy is None:
            return _blocked('blocked_strategy_not_selected', growth, environment, '근거 확인 전 기본 결합 전략을 지정하지 않습니다.')
        if contract.strategy in ('same_week', 'cycle_week'):
            if not (contract.growth_week_definition and contract.growth_week_definition == contract.environment_week_definition and contract.week_evidence):
                return _blocked('blocked_week_definition_unconfirmed', growth, environment, '두 자료의 동일 주차 정의와 확인 근거가 필요합니다.')
            if contract.strategy == 'cycle_week' and not (contract.cycle_anchor_confirmed and contract.cycle_evidence):
                return _blocked('blocked_cycle_anchor_unconfirmed', growth, environment, '정식/작기 시작과 주차 경계 근거가 필요합니다.')
            result = _key_merge(growth, environment, 'growth_week', 'environment_week')
        elif contract.strategy == 'same_date':
            if not (contract.date_definition_confirmed and contract.date_evidence):
                return _blocked('blocked_date_definition_unconfirmed', growth, environment, '환경 날짜와 조사 날짜의 의미/시간대 확인이 필요합니다.')
            if not environment.environment_date.notna().any():
                return _blocked('blocked_environment_dates_missing', growth, environment, '환경 원본에 날짜가 없습니다.')
            result = _key_merge(growth, environment, 'growth_date', 'environment_date')
        elif contract.strategy == 'survey_period':
            if not (contract.periods_confirmed and contract.period_evidence):
                return _blocked('blocked_period_definition_unconfirmed', growth, environment, '검증된 환경 집계 기간이 필요합니다.')
            # 현재 파일에는 기간이 없다. 미래 입력에도 모호한 구간의 직적 결합을 만들지 않는다.
            return _blocked('blocked_period_join_not_supported', growth, environment, '기간/이용 가능 시각 원자료 확보 후 구간 조인 구현과 검증이 필요합니다.')
        else:
            return _blocked('blocked_unsupported_strategy', growth, environment, '행순서 결합은 검증된 통합 전략으로 지원하지 않습니다.')
        result.diagnostics['strategy'] = contract.strategy
        return _prediction_guard(result, contract, growth, environment)
    except (IntegrationError, pd.errors.MergeError) as exc:
        return _blocked('failed_source_or_key_validation', growth, environment, str(exc))


def reproduce_row_order(growth, environment, *, trim_before_first_growth_week):
    """기존 생성 방식의 기술적 재현만 한다. 날짜/주차의 의미가 맞다는 주장이 아니다."""
    _check_identity(growth, environment)
    selected = environment
    if trim_before_first_growth_week:
        if growth.growth_week.dropna().empty:
            raise IntegrationError('생육 주차가 없어 앞부분 제외 가설을 만들 수 없습니다.')
        selected = environment[environment.environment_week >= growth.growth_week.min()]
    combined = pd.concat([growth.reset_index(drop=True), selected.reset_index(drop=True)], axis=1)
    combined['join_status'] = 'legacy_row_order_reproduction_only'
    combined['service_use_allowed'] = False
    return combined


def add_unit_views(joined):
    """원 mm 열을 남기고 별도 cm 열 생성. 재호출/CSV 재읽기 시 변환 내용까지 확인한다."""
    rules = {'growth_length': ('growth__생장길이(mm)', 10., 'cm'),
             'inflorescence_height': ('growth__화방높이(mm)', 10., 'cm'),
             'stem_diameter': ('growth__줄기직경(mm)', 1., 'mm'),
             'supply_amount_unconfirmed': ('environment__양액-(양액)공급량', 1., '미확인')}
    out = joined.copy(deep=True)
    if 'conversion_version' in out:
        if not out.conversion_version.eq(CONVERSION_VERSION).all():
            raise IntegrationError('알 수 없거나 누락된 변환 버전입니다.')
        already = True
    else:
        if any(name in out for name in rules):
            raise IntegrationError('변환 버전 없는 표준 변수는 재환산하지 않습니다.')
        already = False
    for name, (source, divisor, unit) in rules.items():
        if source not in out:
            raise IntegrationError('단위가 명시된 원본 열이 없습니다: ' + source)
        values, _, invalid = numeric_view(out[source])
        if invalid.any():
            raise IntegrationError('숫자 변환 불가 값은 임의 보정하지 않습니다: ' + source)
        expected = values / divisor
        if already:
            if name not in out or name + '_unit' not in out or not out[name + '_unit'].eq(unit).all():
                raise IntegrationError('기존 변환의 값/단위가 누락되거나 변경됐습니다.')
            actual, _, invalid = numeric_view(out[name])
            if invalid.any() or not np.allclose(actual, expected, equal_nan=True, rtol=0, atol=1e-10):
                raise IntegrationError('원값과 기존 변환값이 일치하지 않습니다.')
        else:
            out[name] = expected
            out[name + '_unit'] = unit
    out['conversion_version'] = CONVERSION_VERSION
    out['supply_definition_status'] = '단위/대상/집계/0 의미 미확인; irrigation_daily로 매핑 안 함'
    return out


def model_input_review(data, metadata):
    """메타데이터만 읽고 입력 적합성 검토. 예측/학습/미확인 공급량 환산은 하지 않는다."""
    features = sorted(metadata['input_schema'], key=lambda v: v['order'])
    review = []
    for spec in features:
        name = spec['name']
        if name == 'irrigation_daily':
            source = 'supply_amount_unconfirmed'
            values = data[source]
            review.append(dict(variable=name, required=True, source=source, rows=len(data),
                missing=int(values.isna().sum()), zero_count=int(values.eq(0).sum()),
                unit_status='미확인: 모델의 1일 급액량으로 매핑하지 않음', model_unit=spec['unit'],
                below_training=None, above_training=None, outside_training=None,
                status='blocked_unit_and_aggregation_unconfirmed'))
        else:
            values = data[name]
            bounds = metadata['observed_ranges'][name]
            review.append(dict(variable=name, required=True, source=name, rows=len(data),
                missing=int(values.isna().sum()), zero_count=int(values.eq(0).sum()),
                unit_status='표기 단위 일치; 조사 정의/시점 미확인', model_unit=spec['unit'],
                training_min=bounds['min'], training_max=bounds['max'],
                below_training=int(values.lt(bounds['min']).sum()), above_training=int(values.gt(bounds['max']).sum()),
                outside_training=int((values.lt(bounds['min']) | values.gt(bounds['max'])).sum()),
                status='numeric_range_review_only_not_a_diagnosis'))
    return dict(input_order=[s['name'] for s in features], variables=review,
                ready_for_model=False, temporal_join_verified=False, actual_yield_available=False,
                predictions_generated=False, metrics_computed=False, service_use_allowed=False)
