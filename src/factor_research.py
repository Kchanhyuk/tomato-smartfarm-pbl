"""저장된 환경 요인 연구 결과의 읽기 전용 표시 어댑터. 학습/추론을 하지 않는다."""
from __future__ import annotations

import hashlib
import json
import math
from dataclasses import dataclass
from pathlib import Path

import pandas as pd
import plotly.graph_objects as go

from .benchmark import LABELS, UNITS, select_reference
from .dashboard_view import value_text
from .web_service import analyse_input, STATUS_LABELS, SELECTION_LABELS

EFFECT_UNIT = 'kg/3.3m² per within 1SD'
FACTOR_MENU = '수확량 영향 요인 분석'
FILES = ('analysis.json', 'metadata.json', 'within_coefficients.csv',
         'external_coefficients.csv', 'vif.csv', 'sensitivity.csv', 'loco_predictions.csv')
NUMERIC_FIELDS = ('coefficient', 'standard_error', 'p_value', 'ci95_lower',
                  'ci95_upper', 'sign_agreement', 'one_sd')


@dataclass(frozen=True)
class ResearchResult:
    status: str
    message: str
    analysis: dict | None = None
    metadata: dict | None = None

    @property
    def ready(self):
        return self.status == 'ready'


def _number(value):
    return isinstance(value, (float, int)) and not isinstance(value, bool) and math.isfinite(value)


def _same(left, right):
    if left is None:
        return pd.isna(right)
    if _number(left):
        return _number(right) and math.isclose(left, right, rel_tol=1e-12, abs_tol=1e-12)
    return left == right


def _check_csv(records, table):
    if len(records) != len(table) or table.columns.duplicated().any():
        raise ValueError('JSON/CSV 구조 불일치')
    for record, saved in zip(records, table.to_dict('records')):
        if set(record) != set(saved) or any(not _same(v, saved[k]) for k, v in record.items()):
            raise ValueError('JSON/CSV 표시값 불일치')


def load_research(root: Path) -> ResearchResult:
    """내부 고정 경로 + 기존 해시 카탈로그를 검증한다. joblib/pickle은 열지 않는다.

    artifacts.runtime의 카탈로그 계약을 사용하되 sklearn/joblib 의존성 없는 조회 경로다.
    등록 해시는 내부 파일 일치 검사이며 외부 파일의 신뢰성 인증은 아니다.
    """
    try:
        base = (Path(root) / 'models').resolve()
        manifest = json.loads((base / 'artifact_manifest.json').read_text(encoding='utf-8'))
        if manifest['schema_version'] != '1.0' or manifest['service_use_allowed'] is not False:
            raise ValueError('카탈로그 정책 불일치')
        entries = manifest['files']
        paths = [e['path'] for e in entries]
        if len(paths) != len(set(paths)):
            raise ValueError('카탈로그 중복')
        registry = {e['path']: e for e in entries}
        contents = {}
        for name in FILES:
            relative = f'environmental_factors/{name}'
            path = (base / relative).resolve()
            if not path.is_relative_to(base):
                raise ValueError('내부 경로 오류')
            entry = registry[relative]
            if entry['model_id'] != 'environmental_factors':
                raise ValueError('산출물 식별자 불일치')
            raw = path.read_bytes()
            if hashlib.sha256(raw).hexdigest() != entry['sha256']:
                raise ValueError('산출물 해시 불일치')
            contents[name] = raw
        analysis = json.loads(contents['analysis.json'])
        meta = json.loads(contents['metadata.json'])
        if (meta['schema_version'] != '1.0' or meta['model_id'] != 'environmental_factors'
                or meta['service_use_allowed'] is not False or meta['output']['farm_inference'] is not False
                or meta['output']['kind'] != 'benchmark_population_analysis'):
            raise ValueError('연구 결과 조회 정책 불일치')
        if any(registry[f'environmental_factors/{n}']['model_version'] != meta['model_version'] for n in FILES):
            raise ValueError('버전 불일치')
        for field in ('owner', 'algorithm', 'status', 'model_version'):
            if not isinstance(meta[field], str) or not meta[field]:
                raise ValueError('표시 메타데이터 오류')
        for field in ('data_source', 'data_source_url'):
            if not isinstance(meta['provenance'][field], str) or not meta['provenance'][field]:
                raise ValueError('출처 오류')
        if not meta['provenance']['data_source_url'].startswith('https://'):
            raise ValueError('출처 링크 오류')
        for values in (meta['unknowns'], analysis['limitations']):
            if not isinstance(values, list) or not values or not all(isinstance(v, str) for v in values):
                raise ValueError('한계 정보 오류')
        for field in ('covariance', 'external_ci'):
            if not isinstance(analysis['methodology'][field], str):
                raise ValueError('계산 방법 오류')
        if analysis['methodology']['standardization_ddof'] != 1:
            raise ValueError('표준화 정의 오류')
        for key in ('source_rows', 'source_cells', 'analysis_rows', 'analysis_cells'):
            if type(analysis[key]) is not int or analysis[key] <= 0 or analysis[key] != meta['validation'][key]:
                raise ValueError('분석 규모 불일치')
        if not (analysis['analysis_cells'] <= analysis['analysis_rows'] <= analysis['source_rows']
                and analysis['analysis_cells'] <= analysis['source_cells'] <= analysis['source_rows']):
            raise ValueError('분석 규모 오류')
        if (analysis['source_rows'] != meta['data']['rows'] or analysis['source_cells'] != meta['data']['cells']
                or meta['data']['independent_farm_observations'] is not False):
            raise ValueError('관측 단위 불일치')
        if not _number(analysis['within_r2']) or not _same(analysis['within_r2'], meta['validation']['within_r2']):
            raise ValueError('within R² 오류')
        if analysis['loco'] != meta['validation']['loco'] or not _number(analysis['loco']['within_r2']):
            raise ValueError('LOCO 오류')
        rows = analysis['within_coefficients']
        schema = meta['input_schema']
        if not rows or [r['variable'] for r in rows] != [s['name'] for s in schema]:
            raise ValueError('변수 순서 불일치')
        if len({r['variable'] for r in rows}) != len(rows):
            raise ValueError('변수 중복')
        for row, spec in zip(rows, schema):
            if (row['coefficient_unit'] != EFFECT_UNIT or row['input_unit'] != spec['unit']
                    or row['original_name'] != spec['original_name'] or row['variable'] not in LABELS
                    or row['ci_method'] != 'condition_bootstrap_2000_seed0'):
                raise ValueError('효과/신뢰구간 척도 불일치')
            for field in NUMERIC_FIELDS:
                if row[field] is not None and not _number(row[field]):
                    raise ValueError('통계 수치 오류')
            for field in ('p_value', 'sign_agreement'):
                if row[field] is not None and not 0 <= row[field] <= 1:
                    raise ValueError('확률 값 오류')
            if row['one_sd'] is not None and row['one_sd'] <= 0:
                raise ValueError('SD 오류')
            if row['standard_error'] is not None and row['standard_error'] < 0:
                raise ValueError('표준오차 오류')
            if all(row[k] is not None for k in ('ci95_lower', 'ci95_upper')) and row['ci95_lower'] > row['ci95_upper']:
                raise ValueError('신뢰구간 순서 오류')
        from io import BytesIO
        for field in ('within_coefficients', 'external_coefficients', 'vif'):
            _check_csv(analysis[field], pd.read_csv(BytesIO(contents[f'{field}.csv'])))
        sensitivity = [dict(experiment=s['name'], rows=s['rows'], cells=s['cells'], within_r2=s['within_r2'], **r)
                       for s in analysis['sensitivity'] for r in s['coefficients']]
        _check_csv(sensitivity, pd.read_csv(BytesIO(contents['sensitivity.csv'])))
        loco = pd.read_csv(BytesIO(contents['loco_predictions.csv']))
        if len(loco) != analysis['analysis_rows'] or loco.condition_id.nunique() != analysis['loco']['held_out_cells']:
            raise ValueError('LOCO 검증 규모 불일치')
        return ResearchResult('ready', '연구 결과 조회 가능 · 농가별 모델 추론 미제공', analysis, meta)
    except FileNotFoundError:
        return ResearchResult('missing', '저장된 분석 산출물이 없습니다. 프로젝트의 models 폴더와 등록 파일을 확인하세요.')
    except (ValueError, KeyError, TypeError, OSError, AttributeError, pd.errors.ParserError):
        return ResearchResult('invalid', '분석 산출물의 형식·해시·척도 또는 메타데이터가 일치하지 않아 표시를 보류합니다. 기존 저장 검증 기록을 확인하세요.')


def number_text(value, *, signed=False):
    return '미확인' if value is None or not _number(value) else format(value, '+.6g' if signed else '.6g')


def fixed_text(value, *, decimals=3, signed=False):
    """그래프/카드 전용 반올림. 저장값·통계표·다운로드의 정밀도에는 관여하지 않는다."""
    return '미확인' if value is None or not _number(value) else format(value, f'{"+" if signed else ""}.{decimals}f')


def interval_text(row, *, decimals=None):
    if row['ci95_lower'] is None or row['ci95_upper'] is None:
        return '신뢰구간 미산출'
    formatter = number_text if decimals is None else lambda v: fixed_text(v, decimals=decimals)
    return f"[{formatter(row['ci95_lower'])}, {formatter(row['ci95_upper'])}]"


def review_text(row):
    lo, hi, p = row['ci95_lower'], row['ci95_upper'], row['p_value']
    if lo is None or hi is None:
        return '신뢰구간 미산출 · 불확실성 검토 필요'
    includes_zero = lo <= 0 <= hi
    text = '부트스트랩 95% 구간이 0 포함 · 방향 불확실' if includes_zero else '부트스트랩 95% 구간이 0 미포함 · 인과효과 아님'
    if p is None:
        return text + ' · p값 미확인'
    if (p < .05) == includes_zero:
        text += ' · p값과 구간의 판단 차이: 군집 SE와 부트스트랩 방법 차이 검토'
    return text


def statistics_table(analysis):
    vif = {r['variable']: r['value'] for r in analysis['vif']}
    return pd.DataFrame([{
        '변수 코드': r['variable'], '환경 변수': r['original_name'], '입력 단위': r['input_unit'],
        '회귀계수(표준화)': r['coefficient'], '1SD 효과': r['coefficient'],
        '1SD 크기(원 단위)': r['one_sd'], '효과 단위': r['coefficient_unit'],
        '표준오차(군집)': r['standard_error'], 'p값(군집)': r['p_value'],
        '95% CI 하한(부트스트랩)': r['ci95_lower'], '95% CI 상한(부트스트랩)': r['ci95_upper'],
        'VIF': vif.get(r['variable']), '관계 방향': '미확인' if r['coefficient'] is None else
        '양의 관계' if r['coefficient'] > 0 else '음의 관계' if r['coefficient'] < 0 else '0',
        '통계적 검토 사항': review_text(r), '신뢰구간 방법': r['ci_method'],
    } for r in analysis['within_coefficients']])


def download_csv(analysis):
    """농가 자료를 포함하지 않는 연구 통계표만 내려받는다. 정밀도 보존, UTF-8 BOM."""
    return statistics_table(analysis).to_csv(index=False, na_rep='미확인').encode('utf-8-sig')


def effect_figure(analysis, *, sort_absolute=True):
    rows = [r for r in analysis['within_coefficients'] if r['coefficient'] is not None]
    if sort_absolute:
        rows = sorted(rows, key=lambda r: abs(r['coefficient']), reverse=True)
    fig = go.Figure()
    for direction, color, predicate in [('양의 관계', '#21876C', lambda v: v > 0),
                                         ('음의 관계', '#537CB3', lambda v: v < 0),
                                         ('0', '#87998F', lambda v: v == 0)]:
        part = [r for r in rows if predicate(r['coefficient'])]
        if not part:
            continue
        custom = [[number_text(r['one_sd']), '%p' if r['variable'] == 'day_humidity' else r['input_unit'],
                   number_text(r['standard_error']), number_text(r['p_value']), interval_text(r, decimals=3), review_text(r)] for r in part]
        fig.add_trace(go.Bar(x=[r['coefficient'] for r in part], y=[r['original_name'] for r in part],
            orientation='h', name=direction, marker_color=color,
            width=.42, customdata=custom,
            hovertemplate='%{y}<br>1SD 효과 %{x:.3f} kg/3.3㎡<br>1SD 크기 %{customdata[0]} %{customdata[1]}'
                '<br>군집 표준오차 %{customdata[2]}<br>군집 p값 %{customdata[3]}'
                '<br>부트스트랩 95% CI %{customdata[4]}<br>%{customdata[5]}<extra>%{fullData.name}</extra>'))
    # 독립 선분: 부트스트랩 구간이 점추정값을 포함하지 않는 경우도 왜곡하지 않는다.
    x, y = [], []
    for r in rows:
        if r['ci95_lower'] is not None and r['ci95_upper'] is not None:
            x.extend([r['ci95_lower'], r['ci95_upper'], None])
            y.extend([r['original_name'], r['original_name'], None])
    if x:
        fig.add_trace(go.Scatter(x=x, y=y, mode='lines+markers', line=dict(color='#173F30', width=2),
            marker=dict(symbol='line-ns', size=10, color='#173F30', line=dict(color='#173F30', width=2)),
            name='95% CI (1SD 척도)', hoverinfo='skip'))
    for row in rows:
        # 같은 행 안에서 수치 라벨만 위로 옮겨 중앙의 CI/막대와 분리한다.
        fig.add_annotation(x=row['coefficient'], y=row['original_name'],
            text=fixed_text(row['coefficient'], signed=True), showarrow=False,
            yshift=20, font=dict(size=13, color='#173F30'), bgcolor='rgba(255,255,255,0.9)', borderpad=1)
    fig.add_vline(x=0, line_color='#173F30', line_width=2, line_dash='dash', layer='above')
    fig.update_layout(height=max(350, len(rows)*64+120), margin=dict(l=10, r=20, t=35, b=90),
        xaxis_title='조건 내 1SD 효과 (kg/3.3㎡)',
        yaxis=dict(categoryorder='array', categoryarray=[r['original_name'] for r in rows],
                   autorange='reversed', automargin=True), legend=dict(orientation='h', y=-.28,
                   entrywidth=.5, entrywidthmode='fraction', font=dict(size=12)),
        paper_bgcolor='white', plot_bgcolor='#F5F8F5', barmode='relative')
    return fig


def farm_context(frame, record, variable, *, candidate_id=None, confirmed_variables=(), units_confirmed=False):
    """농가 편차는 공통 비교 함수 출력만 사용하며 연구 계수와 곱하지 않는다."""
    result = dict(current='미입력', reference='—', difference='—', status='농가 데이터 입력 대기',
                  chosen=None, selection_status=None, comparison_status=None, difference_value=None)
    if record is None:
        return result
    result['current'] = value_text(record.values.get(variable), UNITS[variable])
    if result['current'] == '—':
        result['current'] = '미입력'
    if frame is None:
        result['status'] = '비교 기준 데이터 확인 필요'
        return result
    selection = select_reference(frame, record.stage_id, record.solar_radiation, record.outside_temperature)
    valid_id = candidate_id if candidate_id in set(selection.candidates.reference_id) else None
    selection, chosen, comparison = analyse_input(frame, record, candidate_id=valid_id,
        confirmed_variables=confirmed_variables, units_confirmed=units_confirmed)
    result.update(chosen=chosen, selection_status=selection.status)
    if chosen is None:
        result['status'] = SELECTION_LABELS[selection.status]
        return result
    row = comparison.loc[comparison.variable.eq(variable)].iloc[0]
    result['reference'] = value_text(row.reference, row.unit)
    result['status'] = STATUS_LABELS[row.status]
    result['comparison_status'] = row.status
    if row.status in ('comparable', 'comparable_no_scale'):
        unit = '%p' if variable == 'day_humidity' else row.unit
        result['difference'] = f'{row.difference:+g} {unit}'
        result['difference_value'] = float(row.difference)
    return result


def farm_difference_display(detail, variable):
    """이미 비교 허용된 공통 함수 결과만 표시한다. 상태 확인을 우회해 재계산하지 않는다."""
    if detail['comparison_status'] in ('comparable', 'comparable_no_scale') and _number(detail['difference_value']):
        unit = '%p' if variable == 'day_humidity' else UNITS[variable]
        decimals = 2 if variable in ('irrigation_ec', 'irrigation_ph') else 1
        return f"{fixed_text(detail['difference_value'], decimals=decimals, signed=True)} {unit}", detail['status']
    reasons = {
        'unit_unconfirmed_or_mismatch': '비교 보류 · 입력 화면에서 측정 단위 확인이 필요합니다.',
        'metadata_unconfirmed': '비교 보류 · 이 변수의 집계 기간·측정 정의 확인이 필요합니다.',
        'missing_current': '비교 보류 · 현재값이 미입력입니다.',
        'missing_reference': '비교 보류 · 기준값이 결측입니다.',
        'invalid_current': '비교 보류 · 현재값의 형식을 확인하세요.',
    }
    return '—', reasons.get(detail['comparison_status'], detail['status'])
