"""저장된 생산량 순위 대리 분류 연구의 조회/테스트. 실제 농가 진단은 차단한다."""
from dataclasses import dataclass
from io import BytesIO
import hashlib
import json
import math
from pathlib import Path

import numpy as np
import pandas as pd
import plotly.graph_objects as go

from .benchmark import LABELS, UNITS, STAGE_IDS, parse_number, select_reference
from .model_contracts import ModelResponse
from .web_service import analyse_input, STATUS_LABELS, SELECTION_LABELS
from .yield_research import finite, runtime_status

GROWTH_MENU = '생육 이상 진단'
VARIANTS = {'original_condition_centering':'기존 조건 평균 방식',
            'fixed_stage_centering':'학습 시기 평균 고정 방식'}
EVALUATION_KEYS = {'original_condition_centering':'original_cohort_centering',
                   'fixed_stage_centering':'train_only_stage_centering_sensitivity'}
ROOT_FILES = ('metadata.json','evaluation.json','training_reference.csv','stage_growth_reference_stats.csv')
VARIANT_FILES = ('metadata.json','model.joblib','reference_means.csv','global_mean.json','imputer_statistics.json')
ASSUMPTION = ('실제 농가 진단이 아닌 테스트입니다. 학습 기준표와 같은 단위·측정 정의/숫자 척도 및 명시한 참조 조건을 '
              '따른다고 가정하며, 결과는 생산량 순위 대리 라벨의 분류입니다.')


@dataclass(frozen=True)
class GrowthBundle:
    status: str
    message: str
    metadata: dict | None = None
    evaluation: dict | None = None
    training: pd.DataFrame | None = None
    variants: dict | None = None
    fingerprint: str = ''

    @property
    def ready(self): return self.status == 'ready'

    @property
    def features(self): return tuple(s['name'] for s in self.metadata['input_schema'])


def _validate_metrics(metrics, counts):
    cm = np.asarray(metrics['confusion_matrix'])
    if cm.shape != (2,2) or not np.issubdtype(cm.dtype,np.integer) or np.any(cm<0):
        raise ValueError('혼동행렬 형식 오류')
    if not np.array_equal(cm.sum(axis=1),counts): raise ValueError('클래스 순서/표본 수 오류')
    tn,fp,fn,tp = cm.ravel()
    expected = dict(accuracy=(tn+tp)/cm.sum(),precision=tp/(tp+fp) if tp+fp else 0,
                    recall=tp/(tp+fn) if tp+fn else 0,f1=2*tp/(2*tp+fp+fn) if 2*tp+fp+fn else 0)
    for key,value in expected.items():
        if not finite(metrics[key]) or not math.isclose(metrics[key],value,rel_tol=0,abs_tol=1e-12):
            raise ValueError('저장 지표/혼동행렬 불일치')


def load_growth_bundle(root):
    """고정 내부 카탈로그·스키마·평가/참조 통계 검증. 역직렬화/학습은 하지 않는다."""
    try:
        root = Path(root).resolve(); base = (root/'models').resolve()
        if not base.is_relative_to(root): raise ValueError('내부 경로 오류')
        catalog = json.loads((base/'artifact_manifest.json').read_text(encoding='utf-8'))
        if catalog['schema_version']!='1.0' or catalog['service_use_allowed'] is not False:
            raise ValueError('카탈로그 정책 오류')
        entries = catalog['files']
        if len({e['path'] for e in entries})!=len(entries): raise ValueError('등록 중복')
        registry = {e['path']:e for e in entries}
        names = [*ROOT_FILES,*[v+'/'+n for v in VARIANTS for n in VARIANT_FILES]]
        contents={}
        for name in names:
            relative='growth_diagnosis/'+name; path=(base/relative).resolve(); entry=registry[relative]
            if not path.is_relative_to(base) or entry['model_id']!='growth_diagnosis': raise ValueError('등록 경로 오류')
            raw=path.read_bytes()
            if hashlib.sha256(raw).hexdigest()!=entry['sha256']: raise ValueError('해시 불일치')
            if not name.endswith('.joblib'): contents[name]=raw
        meta=json.loads(contents['metadata.json']); evaluation=json.loads(contents['evaluation.json'])
        train=pd.read_csv(BytesIO(contents['training_reference.csv']))
        schema=meta['input_schema']; features=tuple(s['name'] for s in schema)
        if len(features)!=14 or len(set(features))!=14 or not set(features).issubset(LABELS): raise ValueError('입력 순서 오류')
        if any(s['dtype']!='float64' or not s['required_column'] or not s['nullable'] or s['unit']!=UNITS[s['name']] for s in schema):
            raise ValueError('입력 스키마 오류')
        if (meta['schema_version']!='1.0' or meta['model_id']!='growth_diagnosis' or meta['status']!='research_only'
                or meta['service_use_allowed'] is not False or meta['default_variant'] is not None
                or meta['output']['farm_inference'] is not False or meta['output']['real_growth_diagnosis'] is not False):
            raise ValueError('대리 라벨/운영 정책 오류')
        env=meta['environment']
        if (not isinstance(env['python'],str) or not isinstance(meta['provenance']['data_source'],str)
                or any(not isinstance(env['packages'][p],str) for p in ('numpy','pandas','scikit-learn','joblib','scipy'))):
            raise ValueError('저장 환경/출처 오류')
        if (meta['data']['independent_farm_observations'] is not False or len(train)!=meta['data']['rows']
                or train.condition_id.nunique()!=meta['data']['cells'] or not train.reference_id.is_unique
                or train[['condition_id','stage_id','target']].isna().any().any()
                or not set(train.stage_id).issubset(set(STAGE_IDS)-{'early'}) or not set(train.target).issubset({0,1})):
            raise ValueError('학습 기준표 오류')
        if np.isinf(train[list(features)].to_numpy(float)).any(): raise ValueError('기준표 유한값 오류')
        if meta['data']['training_data_sha256']!=registry['growth_diagnosis/training_reference.csv']['sha256']:
            raise ValueError('학습 자료 해시 오류')
        if evaluation['rows']!=len(train) or evaluation['cells']!=train.condition_id.nunique(): raise ValueError('평가 규모 오류')
        counts=[int(train.target.eq(i).sum()) for i in (0,1)]
        if counts!=[evaluation['class_counts']['not_lower'],evaluation['class_counts']['lower']]: raise ValueError('라벨 수 오류')
        variants={}
        for variant,key in EVALUATION_KEYS.items():
            vm=json.loads(contents[variant+'/metadata.json'])
            if (vm['schema_version']!='1.0' or vm['model_id']!='growth_diagnosis' or vm['variant']!=variant
                    or vm['status']!='research_only' or vm['service_use_allowed'] is not False
                    or vm['output']['farm_inference'] is not False or vm['input_schema']!=schema
                    or vm['label_definition']['real_growth_abnormality_labels'] is not False
                    or vm['preprocessing']['operational_default'] is not None
                    or vm['environment']!=meta['environment']): raise ValueError('변형 계약 오류')
            if (vm['output']['kind']!='lower_yield_rank_proxy_classifier'
                    or not isinstance(vm['output']['probability'],str)
                    or not isinstance(vm['inference_difference_from_cv'],str)
                    or not isinstance(vm['validation']['scope'],str)
                    or not isinstance(vm['limitations'],list)):
                raise ValueError('클래스 설명/검증 범위 오류')
            classes=vm['output']['classes']
            if set(classes)!={'0','1'} or '최하위가 아닌' not in classes['0'] or '최하위 기준 행' not in classes['1']:
                raise ValueError('클래스 의미 오류')
            context='condition_id' if variant=='original_condition_centering' else 'stage_id'
            if vm['required_context'][0]['name']!=context or vm['validation']['evaluation_key']!=key:
                raise ValueError('참조/평가 연결 오류')
            metrics=evaluation['experiments'][key]['random_forest']
            if vm['validation']['metrics']!=metrics: raise ValueError('저장 평가 불일치')
            _validate_metrics(metrics,counts)
            folds=metrics['folds']
            if len(folds)!=5 or sum(f['test_rows'] for f in folds)!=len(train) or any(f['overlapping_cells']!=0 for f in folds):
                raise ValueError('조건 분할 오류')
            means=pd.read_csv(BytesIO(contents[variant+'/reference_means.csv'])).set_index('reference_key')
            expected=train.groupby(context)[list(features)].mean()
            if (means.index.has_duplicates or set(means.index)!=set(expected.index) or list(means.columns)!=list(features)
                    or not np.allclose(means.reindex(expected.index),expected,rtol=0,atol=1e-12,equal_nan=True)):
                raise ValueError('참조 평균 불일치')
            global_mean=json.loads(contents[variant+'/global_mean.json'])
            imputer=json.loads(contents[variant+'/imputer_statistics.json'])
            if set(global_mean)!=set(features) or not np.allclose([global_mean[f] for f in features],train[list(features)].mean(),rtol=0,atol=1e-12):
                raise ValueError('고정 학습 통계 오류')
            if imputer['feature_order']!=list(features) or len(imputer['training_medians'])!=len(features) or not np.isfinite(imputer['training_medians']).all():
                raise ValueError('대체 통계 오류')
            variants[variant]=dict(metadata=vm,means=means,global_mean=global_mean,imputer=imputer,metrics=metrics)
        if any(registry['growth_diagnosis/'+n]['model_version']!=meta['model_version'] for n in names):
            raise ValueError('버전 불일치')
        for value in (meta['limitations'],meta['unknowns']):
            if not isinstance(value,list) or not all(isinstance(v,str) for v in value): raise ValueError('설명 오류')
        fingerprint=hashlib.sha256(''.join(registry['growth_diagnosis/'+n]['sha256'] for n in names).encode()).hexdigest()
        return GrowthBundle('ready','대리 분류 연구 결과 조회 가능',meta,evaluation,train,variants,fingerprint)
    except FileNotFoundError:
        return GrowthBundle('missing','분류 연구 산출물이 없습니다. 등록된 models/growth_diagnosis 파일을 확인하세요.')
    except (ValueError,KeyError,TypeError,OSError,AttributeError,IndexError,pd.errors.ParserError):
        return GrowthBundle('invalid','분류 연구 산출물의 해시·전처리·대리 클래스·평가 규격이 일치하지 않아 표시를 보류합니다.')


def growth_dashboard_status(root):
    bundle=load_growth_bundle(root)
    if not bundle.ready: return '연구 결과 확인 필요',bundle.message
    ready,message=runtime_status(bundle)
    return ('연구 모델 선택 후 테스트' if ready else '연구 결과 조회 가능'), '실제 농가 진단 제한 · '+message


def _load_verified_model(root,bundle,variant):
    if not bundle.ready or variant not in VARIANTS: raise ValueError('연구 모델을 명시적으로 선택하세요.')
    ready,message=runtime_status(bundle)
    if not ready: raise ValueError(message)
    from .artifacts.runtime import load_internal_model
    model=load_internal_model(root,'growth_diagnosis',variant=variant,allow_research=True)
    if list(model.named_steps)!=['center','imputer','classifier']: raise ValueError('Pipeline 단계 오류')
    center,imputer,classifier=(model.named_steps[n] for n in ('center','imputer','classifier'))
    stored=bundle.variants[variant]
    if center.mode!=variant or tuple(center.features)!=bundle.features: raise ValueError('중심화 입력 순서 오류')
    means=stored['means']
    if (set(center.reference_means_.index)!=set(means.index) or
            not np.allclose(center.reference_means_.reindex(means.index),means,rtol=0,atol=1e-12,equal_nan=True)
            or not np.allclose(center.global_mean_.reindex(bundle.features),[stored['global_mean'][k] for k in bundle.features],rtol=0,atol=1e-12)
            or imputer.strategy!='median' or not np.allclose(imputer.statistics_,stored['imputer']['training_medians'],rtol=0,atol=1e-12)):
        raise ValueError('Pipeline 고정 통계 불일치')
    if (list(classifier.classes_)!=[0,1] or classifier.n_features_in_!=len(bundle.features)
            or len(classifier.feature_importances_)!=len(bundle.features)):
        raise ValueError('클래스 순서/변수 중요도 규격 오류')
    return model


def inspect_growth_model(root,variant):
    bundle=load_growth_bundle(root)
    if not bundle.ready: return ModelResponse(bundle.status,bundle.message)
    try:
        model=_load_verified_model(root,bundle,variant)
        importance=model.named_steps['classifier'].feature_importances_
        if not np.isfinite(importance).all() or np.any(importance<0) or not math.isclose(float(importance.sum()),1.,abs_tol=1e-9):
            raise ValueError('중요도 수치 오류')
        return ModelResponse('research_info','저장된 전체 학습 RF의 불순도 감소 중요도 · CV 중요도/인과효과 아님',
            bundle.metadata['model_version'],dict(variant=variant,classes=[0,1],artifact_fingerprint=bundle.fingerprint,
                importances=[dict(variable=k,importance=float(v)) for k,v in zip(bundle.features,importance)]))
    except Exception:
        return ModelResponse('load_error','연구 모델 정보 로딩 오류 · 저장 환경/파일/클래스 순서를 확인하세요. 자동 재학습하지 않습니다.')


@dataclass(frozen=True)
class GrowthTestInput:
    variant: str
    stage_id: str
    condition_id: str | None
    values: tuple[float,...]
    units: tuple[str,...]
    input_kind: str = 'test_only'


def prepare_growth_input(bundle,variant,stage_id,condition_id,values,units):
    if not bundle.ready: raise ValueError(bundle.message)
    if variant not in VARIANTS: raise ValueError('연구 모델을 명시적으로 선택하세요. 운영 기본 모델은 없습니다.')
    if stage_id not in set(bundle.training.stage_id): raise ValueError('학습에 있는 생육 시기를 명시하세요. 초기/월 추정은 지원하지 않습니다.')
    if variant=='original_condition_centering':
        valid=set(bundle.training.loc[bundle.training.stage_id.eq(stage_id),'condition_id'])
        if condition_id not in valid: raise ValueError('해당 생육 시기의 저장된 정확한 조건 키를 선택하세요. 최근접 조건은 적용하지 않습니다.')
    elif condition_id is not None: raise ValueError('고정 시기 방식에는 이전 조건 키를 전달하지 않습니다. 모델 선택을 확인하세요.')
    if not isinstance(values,dict) or set(values)!=set(bundle.features): raise ValueError('모델의14개 입력 열이 모두 필요합니다.')
    converted=[]
    for spec in bundle.metadata['input_schema']:
        key=spec['name']
        if units.get(key)!=spec['unit']: raise ValueError(LABELS[key]+': 모델 단위 '+spec['unit']+'를 확인하세요. 임의 환산은 하지 않습니다.')
        try: value=parse_number(values[key])
        except (ValueError,TypeError,OverflowError): raise ValueError(LABELS[key]+': 유한한 숫자를 입력하세요.') from None
        if not finite(value): raise ValueError(LABELS[key]+': 미입력입니다. 허용 결측 패턴이 미확정이라 웹 테스트는 완전 입력만 허용합니다.')
        if (key=='day_humidity' and not 0<=value<=100) or (key=='irrigation_ph' and not 0<=value<=14) or ('temperature' not in key and value<0):
            raise ValueError(LABELS[key]+': 물리적으로 허용되지 않는 입력값입니다.')
        converted.append(float(value))
    return GrowthTestInput(variant,stage_id,condition_id,tuple(converted),tuple(s['unit'] for s in bundle.metadata['input_schema']))


def growth_input_domain(bundle,request):
    variant=request.variant; reference=request.condition_id if variant=='original_condition_centering' else request.stage_id
    means=bundle.variants[variant]['means'].loc[reference]
    missing=[LABELS[k] for k in bundle.features if pd.isna(means[k])]
    if missing: return 'missing_reference','참조 평균 미확보: '+', '.join(missing)+' · 임의/전체 평균으로 대체하지 않고 테스트를 보류합니다.'
    subset=bundle.training.loc[bundle.training.condition_id.eq(reference) if variant=='original_condition_centering' else bundle.training.stage_id.eq(reference)]
    outside=[LABELS[k] for k,value in zip(bundle.features,request.values) if not subset[k].min()<=value<=subset[k].max()]
    if outside: return 'out_of_range','선택한 조건/시기의 관측 범위 초과: '+', '.join(outside)+' · 값 보정 없이 보류합니다.'
    return 'within_domain','선택한 참조 평균과14개 변수의 관측 범위 확인 · 조합의 성능/재배 적정성을 보증하지 않습니다.'


class GrowthServiceAdapter:
    def __init__(self,bundle=None):
        self.required_variables=bundle.features if bundle and bundle.ready else ()
        self.units={s['name']:s['unit'] for s in bundle.metadata['input_schema']} if bundle and bundle.ready else {}
        self.aggregation={'target':'생산량 순위 대리 라벨 · 실제 진단 정의 미확정'}

    def analyse(self,farm_data):
        return ModelResponse('service_blocked','실제 농가 진단 제한 · 대리 라벨 모델 · service_use_allowed=false',output=None)


def predict_growth_test(root,request,*,assumptions_confirmed=False):
    if assumptions_confirmed is not True: return ModelResponse('assumption_required','연구 가정을 먼저 확인하세요.')
    if type(request) is not GrowthTestInput or request.input_kind!='test_only':
        return ModelResponse('invalid_input','직접 구성한 연구용 테스트만 허용합니다. 실제 농가 자료는 자동 분류하지 않습니다.')
    bundle=load_growth_bundle(root)
    if not bundle.ready: return ModelResponse(bundle.status,bundle.message)
    try:
        checked=prepare_growth_input(bundle,request.variant,request.stage_id,request.condition_id,
            dict(zip(bundle.features,request.values)),dict(zip(bundle.features,request.units)))
        if checked!=request: return ModelResponse('invalid_input','입력 순서/단위가 변경되었습니다. 테스트를 다시 확인하세요.')
        status,message=growth_input_domain(bundle,request)
        if status!='within_domain': return ModelResponse(status,message)
        ready,message=runtime_status(bundle)
        if not ready: return ModelResponse('runtime_unavailable',message)
        model=_load_verified_model(root,bundle,request.variant)
        row={**dict(zip(bundle.features,request.values)),'stage_id':request.stage_id}
        if request.condition_id is not None: row['condition_id']=request.condition_id
        X=pd.DataFrame([row]); centered=model.named_steps['center'].transform(X)
        transformed=model.named_steps['imputer'].transform(centered)
        probabilities=np.asarray(model.predict_proba(X)[0],float); predicted=int(model.predict(X)[0])
        if (predicted not in (0,1) or probabilities.shape!=(2,) or not np.isfinite(probabilities).all()
                or np.any((probabilities<0)|(probabilities>1)) or not math.isclose(float(probabilities.sum()),1.,abs_tol=1e-9)):
            return ModelResponse('invalid_output','대리 클래스/확률 출력 규격이 일치하지 않아 보류합니다.')
        vm=bundle.variants[request.variant]['metadata']
        return ModelResponse('research_only','생산량 순위 대리 라벨의 연구용 테스트 결과 · 실제 진단 아님',vm['model_version'],dict(
            variant=request.variant,stage_id=request.stage_id,condition_id=request.condition_id,
            predicted_class=predicted,class_meaning=vm['output']['classes'][str(predicted)],
            class_order=[0,1],class_probabilities={str(i):float(probabilities[i]) for i in (0,1)},
            probability_meaning=vm['output']['probability'],actual_pipeline_input=row,input_order=list(X.columns),
            units=dict(zip(bundle.features,request.units)),centered_values=centered.iloc[0].to_dict(),
            transformed_values=dict(zip(bundle.features,map(float,transformed[0]))),imputed_variables=[],
            assumption=ASSUMPTION,input_kind='research_test_only',domain=status,
            artifact_fingerprint=bundle.fingerprint,service_use_allowed=False,actual_farm_inference=False,
            evaluation=bundle.variants[request.variant]['metrics'],evaluation_scope=vm['validation']['scope'],limitations=vm['limitations']))
    except ValueError as exc:
        return ModelResponse('invalid_input',str(exc))
    except Exception:
        return ModelResponse('load_error','분류 Pipeline 로딩/실행 오류입니다. 저장 환경·모델·고정 통계를 확인하세요. 재학습/임의 대체하지 않습니다.')


def metrics_table(bundle):
    return pd.DataFrame([{'연구 방식':VARIANTS[v],**{k:bundle.variants[v]['metrics'][k] for k in ('accuracy','precision','recall','f1')}} for v in VARIANTS])


def confusion_figure(bundle,variant):
    cm=bundle.variants[variant]['metrics']['confusion_matrix']; labels=['0 · 비최하위 기준 행','1 · 최하위 기준 행']
    fig=go.Figure(go.Heatmap(z=cm,x=labels,y=labels,text=cm,texttemplate='%{text}',
        colorscale=[[0,'#F5F8F5'],[1,'#21876C']],showscale=False,
        hovertemplate='대리 정답 %{y}<br>CV 예측 %{x}<br>%{z}행<extra></extra>'))
    fig.update_layout(height=350,margin=dict(l=10,r=15,t=20,b=60),xaxis_title='교차검증 예측 대리 클래스',
        yaxis=dict(title='기준표 대리 정답',autorange='reversed',automargin=True))
    return fig


def importance_figure(info):
    rows=sorted(info['importances'],key=lambda r:r['importance'],reverse=True)
    fig=go.Figure(go.Bar(x=[r['importance'] for r in rows],y=[LABELS[r['variable']] for r in rows],
        orientation='h',marker_color='#21876C',hovertemplate='%{y}<br>저장 RF 중요도 %{x:.6f}<extra></extra>'))
    fig.update_layout(height=max(350,len(rows)*32+100),margin=dict(l=10,r=20,t=15,b=50),
        yaxis=dict(autorange='reversed',automargin=True),xaxis_title='불순도 감소 중요도 · 전 학습 기준표 적합 모델',
        paper_bgcolor='white',plot_bgcolor='#F5F8F5')
    return fig


def applied_growth_readiness(bundle,frame,record,*,chosen_id=None,units_confirmed=False,confirmed_variables=()):
    comparison=None; selected=None; selection_status='농가 입력 대기'
    if record is not None and frame is not None:
        selection=select_reference(frame,record.stage_id,record.solar_radiation,record.outside_temperature)
        valid=chosen_id if chosen_id in set(selection.candidates.reference_id) else None
        selection,selected,comparison=analyse_input(frame,record,candidate_id=valid,units_confirmed=units_confirmed,
                                                  confirmed_variables=confirmed_variables)
        selection_status=SELECTION_LABELS[selection.status]
    rows=[]
    for spec in bundle.metadata['input_schema']:
        key=spec['name']; value=record.values.get(key) if record else None
        state=selection_status if frame is not None or record is None else '기준표 확인 필요'
        if comparison is not None and not comparison.empty:
            state=STATUS_LABELS[comparison.loc[comparison.variable.eq(key),'status'].iloc[0]]
        rows.append({'변수':LABELS[key],'적용값':value if finite(value) else '미입력','모델 단위':spec['unit'],
            '단위 확인':'사용자 확인' if units_confirmed else '미확인',
            '집계·측정 정의':'사용자 확인' if key in confirmed_variables else '미확인',
            '기준표 비교 상태':state,'실제 진단':'제한 · 실제 정답/측정 정의·운영 전처리 미확정'})
    return pd.DataFrame(rows),selected
