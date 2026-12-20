"""혜리님의 저장 모델 조회와 명시적인 테스트 전용 추론. 실제 농가 추론은 차단한다."""
from __future__ import annotations

from dataclasses import dataclass
from io import BytesIO
import hashlib
import importlib.metadata
import json
import math
from pathlib import Path
import platform

import numpy as np
import pandas as pd
import plotly.graph_objects as go

from .benchmark import LABELS, parse_number
from .model_contracts import ModelResponse

YIELD_MENU = '수확량 예측'
FEATURES = ('irrigation_daily', 'stem_diameter', 'inflorescence_height')
FILES = ('metadata.json', 'evaluation.json', 'coefficients.json', 'training_reference.csv', 'model.joblib')
ASSUMPTION = '실제 농가 자료가 아닌 테스트 입력이며 학습 기준표와 같은 측정 정의·숫자 척도를 따른다고 가정합니다. 급액량의 실제 측정 대상과 생산량 집계 기간은 미확인입니다.'


@dataclass(frozen=True)
class YieldBundle:
    status: str
    message: str
    metadata: dict | None = None
    evaluation: dict | None = None
    coefficients: dict | None = None
    training: pd.DataFrame | None = None
    fingerprint: str = ''

    @property
    def ready(self):
        return self.status == 'ready'


def finite(value):
    return isinstance(value, (int, float, np.number)) and not isinstance(value, (bool, np.bool_)) and math.isfinite(value)


def load_yield_bundle(root):
    """고정 내부 파일의 기존 카탈로그/정의/범위를 확인한다. 조회 중 역직렬화는 없다."""
    try:
        root = Path(root).resolve()
        base = (root/'models').resolve()
        if not base.is_relative_to(root):
            raise ValueError('모델 경로 오류')
        catalog = json.loads((base/'artifact_manifest.json').read_text(encoding='utf-8'))
        if catalog['schema_version'] != '1.0' or catalog['service_use_allowed'] is not False:
            raise ValueError('카탈로그 정책 오류')
        entries = catalog['files']
        if len({e['path'] for e in entries}) != len(entries):
            raise ValueError('카탈로그 중복')
        registry = {e['path']: e for e in entries}
        content = {}
        for name in FILES:
            rel = 'yield_prediction/'+name
            path = (base/rel).resolve()
            entry = registry[rel]
            if not path.is_relative_to(base) or entry['model_id'] != 'yield_prediction':
                raise ValueError('내부 산출물 경로/식별자 오류')
            raw = path.read_bytes()
            if hashlib.sha256(raw).hexdigest() != entry['sha256']:
                raise ValueError('해시 불일치')
            if name != 'model.joblib':
                content[name] = raw
        meta = json.loads(content['metadata.json'])
        evaluation = json.loads(content['evaluation.json'])
        coefficients = json.loads(content['coefficients.json'])
        data = pd.read_csv(BytesIO(content['training_reference.csv']))
        if (meta['schema_version'] != '1.0' or meta['model_id'] != 'yield_prediction'
                or meta['algorithm'] != 'LinearRegression' or meta['status'] != 'research_only'
                or meta['service_use_allowed'] is not False or meta['output']['farm_inference'] is not False
                or meta['output']['aggregation_period'] is not None or meta['output']['postprocessing'] != 'none'
                or meta['preprocessing']['scaling'] != 'none' or meta['preprocessing']['clipping'] != 'none'
                or meta['output']['unit'] != 'kg/3.3m²'):
            raise ValueError('연구 전용 정책/전처리 오류')
        if any(registry['yield_prediction/'+n]['model_version'] != meta['model_version'] for n in FILES):
            raise ValueError('버전 불일치')
        schema = meta['input_schema']
        if tuple(s['name'] for s in schema) != FEATURES or any(s['dtype'] != 'float64' or s['nullable'] is not False for s in schema):
            raise ValueError('입력 계약 오류')
        if tuple(s['unit'] for s in schema) != ('cc/day (원문)', 'mm', 'cm'):
            raise ValueError('단위 계약 오류')
        if (meta['data']['training_file'] != 'yield_prediction/training_reference.csv'
                or meta['data']['training_data_sha256'] != registry['yield_prediction/training_reference.csv']['sha256']
                or meta['data']['independent_farm_observations'] is not False
                or len(data) != meta['data']['rows'] or data.condition_id.nunique() != meta['data']['cells']
                or not data.reference_id.is_unique or data.stage_id.isna().any()
                or 'early' in set(data.stage_id)):
            raise ValueError('학습 자료/규모 오류')
        if not np.isfinite(data[[*FEATURES, 'target']].to_numpy(float)).all():
            raise ValueError('학습 기준표 수치 오류')
        for spec in schema:
            key = spec['name']
            bounds = meta['observed_ranges'][key]
            if (bounds['unit'] != spec['unit'] or not math.isclose(data[key].min(),bounds['min'],abs_tol=1e-12)
                    or not math.isclose(data[key].max(),bounds['max'],abs_tol=1e-12)):
                raise ValueError('저장 범위 불일치')
        if (coefficients['feature_order'] != list(FEATURES) or not finite(coefficients['intercept'])
                or [r['variable'] for r in coefficients['coefficients']] != list(FEATURES)
                or any(not finite(r['coefficient']) or r['input_unit'] != s['unit']
                       for r,s in zip(coefficients['coefficients'],schema))):
            raise ValueError('회귀식 오류')
        if evaluation['rows'] != len(data) or evaluation['cells'] != meta['data']['cells']:
            raise ValueError('평가 규모 불일치')
        for key in ('random_kfold','random_dummy','group_kfold','group_dummy'):
            if any(not finite(evaluation[key]['pooled'][k]) for k in ('mae','rmse','r2')):
                raise ValueError('평가 수치 오류')
            if len(evaluation[key]['folds']) != 5:
                raise ValueError('평가 분할 오류')
        if any(not finite(evaluation['random_kfold']['mean_fold'][k]) for k in ('mae','rmse','r2')):
            raise ValueError('폴드 평균 수치 오류')
        nested = evaluation['nested_group_cv']
        if (any(not finite(nested['pooled'][k]) for k in ('mae','rmse','r2'))
                or not isinstance(nested['caveat'],str)):
            raise ValueError('추가 검증 설명/수치 오류')
        for values in (meta['limitations'],meta['unknowns']):
            if not isinstance(values,list) or not all(isinstance(v,str) for v in values):
                raise ValueError('한계 정보 오류')
        for key in ('owner','algorithm','model_version'):
            if not isinstance(meta[key],str):
                raise ValueError('표시 정보 오류')
        if not isinstance(meta['provenance']['data_source'],str) or not isinstance(meta['environment'],dict):
            raise ValueError('출처/환경 정보 오류')
        fingerprint = hashlib.sha256(''.join(registry['yield_prediction/'+n]['sha256'] for n in FILES).encode()).hexdigest()
        return YieldBundle('ready','저장된 연구 결과 조회 가능',meta,evaluation,coefficients,data,fingerprint)
    except FileNotFoundError:
        return YieldBundle('missing','수확량 연구 산출물이 없습니다. 등록된 models/yield_prediction 파일을 확인하세요.')
    except (ValueError,TypeError,KeyError,OSError,AttributeError,pd.errors.ParserError):
        return YieldBundle('invalid','수확량 연구 산출물의 해시·형식·단위 또는 연구 전용 정책이 일치하지 않아 표시를 보류합니다.')


def runtime_status(bundle):
    if not bundle.ready:
        return False, bundle.message
    try:
        expected = bundle.metadata['environment']
        if platform.python_version_tuple()[:2] != tuple(expected['python'].split('.')[:2]):
            return False, '저장 환경과 같은 Python 주·부 버전이 필요합니다. 연구 결과 조회는 가능합니다.'
        for package in ('numpy','pandas','scikit-learn','joblib','scipy'):
            if importlib.metadata.version(package) != expected['packages'][package]:
                return False, f'{package} 버전 확인 필요 · requirements-yield-web.txt의 저장 환경을 사용하세요.'
        return True, '연구용 테스트 시연 가능 · 실제 농가 추론 제한'
    except (importlib.metadata.PackageNotFoundError,KeyError):
        return False, '연구용 추가 패키지가 필요합니다. 조회 결과는 계속 확인할 수 있습니다.'


def yield_dashboard_status(root):
    bundle = load_yield_bundle(root)
    if not bundle.ready:
        return '연구 결과 확인 필요', bundle.message
    ready, message = runtime_status(bundle)
    return ('연구용 테스트 시연 가능' if ready else '연구 결과 조회 가능'), message


@dataclass(frozen=True)
class TestInput:
    """직접 입력 연구 테스트만 표현한다. 적용 농가 객체/식별정보를 담지 않는다."""
    raw_values: tuple[float, ...]
    source_units: tuple[str, ...]
    values: tuple[float, ...]
    conversion_version: str = 'yield_test_length_v1'
    input_kind: str = 'test_only'


def prepare_test_input(values, units, bundle):
    if not bundle.ready:
        raise ValueError(bundle.message)
    canonical = tuple(s['unit'] for s in bundle.metadata['input_schema'])
    if isinstance(values, TestInput):
        if tuple(units.get(k) for k in FEATURES) != canonical:
            raise ValueError('변환 완료 입력은 모델의 최종 단위로만 재사용하세요. 중복 변환하지 않습니다.')
        checked = prepare_test_input(dict(zip(FEATURES, values.raw_values)),dict(zip(FEATURES,values.source_units)),bundle)
        if values != checked:
            raise ValueError('변환 버전/원값과 최종 입력값이 일치하지 않습니다.')
        return values
    if not isinstance(values,dict) or set(values) != set(FEATURES):
        raise ValueError('테스트 입력에는 필수3변수가 모두 필요합니다. 적용 농가 자료는 직접 전달할 수 없습니다.')
    raw, source, converted = [], [], []
    for key, unit in zip(FEATURES,canonical):
        try:
            value = parse_number(values[key])
        except (ValueError,TypeError,OverflowError):
            raise ValueError(f'{LABELS[key]}: 유한한 숫자를 입력하세요.') from None
        if not finite(value):
            raise ValueError(f'{LABELS[key]}: 필수값이 누락되었거나 유한한 숫자가 아닙니다.')
        if value < 0:
            raise ValueError(f'{LABELS[key]}: 음수 측정값은 허용하지 않습니다.')
        given_unit = units.get(key)
        if given_unit != unit and not (key == 'inflorescence_height' and given_unit == 'mm'):
            raise ValueError(f'{LABELS[key]}: 모델 입력 단위 {unit}를 확인하세요. 급액량의 임의 환산은 하지 않습니다.')
        raw.append(float(value)); source.append(given_unit)
        converted.append(float(value/10 if key == 'inflorescence_height' and given_unit == 'mm' else value))
    return TestInput(tuple(raw),tuple(source),tuple(converted))


def input_domain(bundle, request):
    """개별 관측 범위와 관측3변수 조합의 볼록껍질을 검사한다. 적정 범위/성능 보증이 아니다."""
    X = bundle.training[list(FEATURES)].to_numpy(float)
    low, high = X.min(axis=0), X.max(axis=0)
    values = np.asarray(request.values,float)
    outside = [LABELS[k] for i,k in enumerate(FEATURES) if not low[i] <= values[i] <= high[i]]
    if outside:
        return 'out_of_range', '학습 관측 범위 초과: '+', '.join(outside)+' · 자르거나 보정하지 않고 테스트를 보류합니다.'
    try:
        from scipy.spatial import ConvexHull
        if np.any(high==low):
            return 'combination_unverified','상수 변수로 입력 조합의 범위를 확인할 수 없어 보류합니다.'
        normalized = (X-low)/(high-low)
        point = (values-low)/(high-low)
        hull = ConvexHull(normalized)
        inside = np.all(hull.equations[:,:-1]@point+hull.equations[:,-1] <= 1e-9)
        return ('within_domain','개별 범위와 관측 조합의 볼록껍질 내부 · 연구용 보간 후보') if inside else \
               ('outside_combination','각 변수 범위 안이지만 학습 관측 조합의 볼록껍질 밖이므로 테스트를 보류합니다.')
    except (ImportError,ValueError,RuntimeError):
        return 'combination_unverified','입력 조합 범위를 계산할 수 없어 테스트를 보류합니다.'


class YieldServiceAdapter:
    """기존 ModelAdapter 계약의 실제 농가용 경로는 계속 차단한다."""
    required_variables = FEATURES
    units = {'irrigation_daily':'cc/day (원문)','stem_diameter':'mm','inflorescence_height':'cm'}
    aggregation = {'target':'미확인','irrigation_daily':'측정 대상·집계 미확인'}

    def analyse(self, farm_data):
        return ModelResponse('service_blocked','실제 농가 추론 제한 · service_use_allowed=false',output=None)


def predict_research_test(root, request, *, assumptions_confirmed=False):
    """별도 테스트 전용 경로. 농가 객체를 받지 않으며 서비스 허용 플래그를 변경하지 않는다."""
    if assumptions_confirmed is not True:
        return ModelResponse('assumption_required','연구 가정을 먼저 확인하세요.')
    if type(request) is not TestInput or request.input_kind != 'test_only':
        return ModelResponse('invalid_input','직접 입력한 연구용 테스트만 허용합니다. 농가 자료는 자동 추론하지 않습니다.')
    bundle = load_yield_bundle(root)
    if not bundle.ready:
        return ModelResponse(bundle.status,bundle.message)
    try:
        request = prepare_test_input(request,dict(zip(FEATURES,[s['unit'] for s in bundle.metadata['input_schema']])),bundle)
        domain, message = input_domain(bundle,request)
        if domain != 'within_domain':
            return ModelResponse(domain,message)
        ready, message = runtime_status(bundle)
        if not ready:
            return ModelResponse('runtime_unavailable',message)
        from .artifacts.runtime import load_internal_model
        model = load_internal_model(root,'yield_prediction',allow_research=True)
        regression = model.named_steps['regression']
        if (tuple(model.named_steps['input'].features) != FEATURES
                or not np.allclose(regression.coef_,[r['coefficient'] for r in bundle.coefficients['coefficients']],rtol=0,atol=1e-12)
                or not math.isclose(float(regression.intercept_),bundle.coefficients['intercept'],rel_tol=0,abs_tol=1e-12)):
            raise ValueError('모델과 저장 회귀식 불일치')
        value = float(model.predict(pd.DataFrame([request.values],columns=FEATURES))[0])
        if not finite(value):
            return ModelResponse('invalid_output','모델이 유한한 출력을 반환하지 않았습니다. 결과 표시를 보류합니다.')
        warnings = ['음수 모델 출력 · 0으로 자르지 않으며 실제 수확량으로 해석할 수 없습니다.'] if value < 0 else []
        target = bundle.training.target
        if not target.min() <= value <= target.max():
            warnings.append('출력이 학습 기준표의 생산량 관측 범위 밖입니다. 실제 가능성/성능이 확인된 결과가 아닙니다.')
        output = dict(value=value,unit=bundle.metadata['output']['unit'],aggregation_period=None,
            input_kind='research_test_only',inputs=dict(zip(FEATURES,request.values)),
            raw_inputs=dict(zip(FEATURES,request.raw_values)),source_units=dict(zip(FEATURES,request.source_units)),
            units={s['name']:s['unit'] for s in bundle.metadata['input_schema']},
            conversion_version=request.conversion_version,domain=domain,assumption=ASSUMPTION,
            service_use_allowed=False,actual_farm_inference=False,warnings=warnings,
            evaluation=bundle.evaluation['random_kfold']['pooled'],evaluation_scope='random_kfold_pooled_benchmark',
            artifact_fingerprint=bundle.fingerprint,limitations=bundle.metadata['limitations'])
        return ModelResponse('research_only','연구용 테스트 출력 · 실제 농가 예측이 아닙니다.',bundle.metadata['model_version'],output)
    except Exception:
        # 역직렬화/버전/입력 오류로 다른 메뉴나 적용 농가 상태를 중단시키지 않는다.
        return ModelResponse('load_error','내부 모델 로딩 또는 추론 오류입니다. 저장 환경·파일 무결성을 확인하세요. 자동 재학습하지 않습니다.')


def training_statistics(bundle):
    return pd.DataFrame([dict(variable=k,label=LABELS[k],unit=bundle.metadata['observed_ranges'][k]['unit'],
        minimum=float(bundle.training[k].min()),q1=float(bundle.training[k].quantile(.25)),
        median=float(bundle.training[k].median()),q3=float(bundle.training[k].quantile(.75)),
        maximum=float(bundle.training[k].max())) for k in FEATURES])


def distribution_figures(bundle, request=None):
    figures = []
    for i,row in training_statistics(bundle).iterrows():
        key = row.variable
        fig = go.Figure(go.Box(q1=[row.q1],median=[row['median']],q3=[row.q3],lowerfence=[row.minimum],
            upperfence=[row.maximum],y=['학습 기준표'],orientation='h',name='학습 기준표',boxpoints=False,
            marker_color='#21876C'))
        if request is not None:
            fig.add_trace(go.Scatter(x=[request.values[i]],y=['학습 기준표'],mode='markers',
                name='연구 테스트 입력',marker=dict(color='#537CB3',size=12,symbol='diamond'),
                hovertemplate='테스트 입력 %{x}<extra></extra>'))
        fig.update_layout(height=225,margin=dict(l=10,r=20,t=15,b=65),xaxis_title=LABELS[key]+' ('+row.unit+')',
            legend=dict(orientation='h',y=-.4),paper_bgcolor='white',plot_bgcolor='#F5F8F5')
        figures.append((key,fig))
    return figures


def evaluation_table(bundle, scheme='random'):
    keys = ('random_kfold','random_dummy') if scheme=='random' else ('group_kfold','group_dummy')
    return pd.DataFrame([{'모델':name,**bundle.evaluation[key]['pooled']}
                         for key,name in zip(keys,['3변수 LinearRegression','훈련 폴드 평균 예측'])])


def farm_readiness(record, bundle, *, units_confirmed=False, confirmed_variables=()):
    """적용 농가 값은 준비 상태만 읽는다. 단위/정의 확인이 있어도 실제 추론을 활성화하지 않는다."""
    rows=[]
    for spec in bundle.metadata['input_schema']:
        key = spec['name']
        value = record.values.get(key) if record else None
        valid = finite(value)
        low,high = bundle.metadata['observed_ranges'][key]['min'],bundle.metadata['observed_ranges'][key]['max']
        rows.append({'변수':LABELS[key],'현재 적용값':'미입력' if not valid else value,'모델 단위':spec['unit'],
            '단위 확인':'사용자 확인' if units_confirmed else '미확인',
            '측정 정의 확인':'사용자 확인' if key in confirmed_variables else '미확인',
            '관측 범위':'범위 내' if valid and low<=value<=high else '범위 밖' if valid else '확인 불가',
            '실제 추론':'제한 · 급액량 대상/생산량 기간 미확인'})
    return pd.DataFrame(rows)
