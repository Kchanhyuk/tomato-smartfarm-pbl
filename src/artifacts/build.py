"""기준표에서 5-4 연구용 분석/모델 산출물을 생성한다. 웹 연결은 수행하지 않는다."""
from __future__ import annotations

import contextlib
from datetime import datetime,timezone
import importlib.metadata
import io
import json
from pathlib import Path
import platform
import tempfile
import unicodedata

import joblib
import numpy as np
import pandas as pd
from scipy import stats
from sklearn.ensemble import RandomForestClassifier
from sklearn.impute import SimpleImputer
from sklearn.linear_model import LinearRegression
from sklearn.pipeline import Pipeline

from ..benchmark import SPECS,preprocess
from ..team_model_audit import (FINAL_FEATURES,MODEL_FILES,team_table,run_original_cell,
                               prediction_audit,proxy_reference,proxy_cv_audit)
from .runtime import (ARTIFACT_VERSION,SCHEMA_VERSION,StrictNumericInput,
                      FixedReferenceCenterer,file_hash,load_internal_model)

CANONICAL={original.replace('₂','2'):key for original,key,_,_ in SPECS}
SPECS_BY_KEY={key:(original,unit,note) for original,key,unit,note in SPECS}
REVIEW_NOTEBOOKS={1:'01_environment_regression_review.ipynb',2:'02_yield_prediction_review.ipynb',
                  3:'03_proxy_classification_review.ipynb'}
GENERATED_FILES={
    'environmental_factors':('analysis.json','external_coefficients.csv','within_coefficients.csv','vif.csv',
                             'sensitivity.csv','loco_predictions.csv','training_reference.csv','metadata.json'),
    'yield_prediction':('training_reference.csv','model.joblib','coefficients.json','evaluation.json','metadata.json'),
    'growth_diagnosis':('training_reference.csv','stage_growth_reference_stats.csv','evaluation.json','metadata.json'),
    **{f'growth_diagnosis/{mode}':('model.joblib','reference_means.csv','global_mean.json','imputer_statistics.json','metadata.json')
       for mode in ('original_condition_centering','fixed_stage_centering')},
}
COMMON_LIMITATIONS=[
    '조건별 기준표 요약 행이며 독립적인 농가 관측 표본이 아님',
    '생산량 kg/3.3m²의 집계 기간 미확인',
    '급액량의 주당/면적당 대상과 집계 기준 미확인, 1회 급액량 명칭/단위 불일치',
    '추가 원본 Excel·농가 파일·현장 라벨 미확보',
    '저장/로딩 내부 일치 검증은 실제 농가 성능 평가가 아님',
]


def json_safe(value):
    if isinstance(value,dict):return {str(k):json_safe(v) for k,v in value.items()}
    if isinstance(value,(tuple,list)):return [json_safe(v) for v in value]
    if isinstance(value,np.generic):return json_safe(value.item())
    if isinstance(value,float) and not np.isfinite(value):return None
    return value


def write_json(path,value):
    path=Path(path)
    path.parent.mkdir(parents=True,exist_ok=True)
    path.write_text(json.dumps(json_safe(value),ensure_ascii=False,indent=2,allow_nan=False)+'\n',encoding='utf-8')


def write_csv(path,frame):
    Path(path).parent.mkdir(parents=True,exist_ok=True)
    frame.to_csv(path,index=False,encoding='utf-8-sig',float_format='%.17g')


def canonical(original):return CANONICAL[original.replace('₂','2')]


def input_schema(originals,*,nullable=False):
    return [dict(order=i+1,name=canonical(name),original_name=name,dtype='float64',
                 unit=SPECS_BY_KEY[canonical(name)][1],definition=SPECS_BY_KEY[canonical(name)][2],
                 required_column=True,nullable=nullable) for i,name in enumerate(originals)]


def features_frame(table,originals):
    return pd.DataFrame({canonical(c):table[c].to_numpy(dtype='float64') for c in originals},index=table.index)


def environmental_analysis(root):
    """검토된 공통 로더/원본 수치 셀을 재실행. 노트북 저장 출력을 읽어 숫자를 복사하지 않는다."""
    D=team_table(root)
    with tempfile.TemporaryDirectory(prefix='factor-analysis-') as temp:
        ns=dict(np=np,pd=pd,stats=stats,D=D,OUT=temp,display=lambda *a,**k:None)
        with contextlib.redirect_stdout(io.StringIO()):
            for index in (6,8,10,13):run_original_cell(root,1,index,ns)
    A=ns['A']
    external_names=['일사량_중앙','외기온_중앙']
    design=np.c_[np.ones(len(A)),ns['Z'],ns['S']]
    b,se,_,p,_=ns['ols'](A['생산량'],design,A['조건칸'])
    df=int(A['조건칸'].nunique())-1
    critical=stats.t.ppf(.975,df)
    terms=['intercept','solar_radiation_midpoint','outside_temperature_midpoint',*['stage:'+str(s) for s in ns['S'].columns]]
    external=[]
    for i,term in enumerate(terms):
        is_external=i in (1,2)
        external.append(dict(term=term,coefficient=float(b[i]),standard_error=float(se[i]),p_value=float(p[i]),
                             ci95_lower=float(b[i]-critical*se[i]),ci95_upper=float(b[i]+critical*se[i]),
                             ci_method='cluster_t_G_minus_1_new_export_extension',ci_degrees_of_freedom=df,
                             one_sd=float(A[external_names[i-1]].std()) if is_external else None,
                             input_unit=['J/cm²/day','°C'][i-1] if is_external else 'indicator',
                             coefficient_unit='kg/3.3m² per 1SD' if is_external else 'kg/3.3m²'))
    core=[]
    for name,row in ns['MB'].iterrows():
        core.append(dict(variable=canonical(name),original_name=name,coefficient=row.iloc[0],
                         standard_error=row['표준오차(군집)'],p_value=row['p값'],
                         ci95_lower=row['CI95_하한'],ci95_upper=row['CI95_상한'],ci_method='condition_bootstrap_2000_seed0',
                         sign_agreement=row['부호 일치율(부트스트랩)'],one_sd=row['1SD 크기'],
                         input_unit=SPECS_BY_KEY[canonical(name)][1],coefficient_unit='kg/3.3m² per within 1SD',
                         original_descriptive_flag=row['판정']))
    sensitivity=[]
    for name,variables in ns['SETS'].items():
        coefs,pvals,r2=ns['fe_fit'](variables)
        subset=D.dropna(subset=variables+['생산량']).groupby('조건칸').filter(lambda g:len(g)>=2)
        sensitivity.append(dict(name=name,within_r2=r2,rows=len(subset),cells=int(subset['조건칸'].nunique()),
                                coefficients=[dict(variable=canonical(c),original_name=c,coefficient=coefs[c],p_value=pvals[c]) for c in variables]))
    B=ns['B']
    result=dict(external_coefficients=external,within_coefficients=core,
                analysis_rows=len(B),analysis_cells=int(B['조건칸'].nunique()),
                source_rows=len(D),source_cells=int(D['조건칸'].nunique()),within_r2=float(ns['R2w']),
                loco=dict(within_r2=float(ns['loco']),held_out_cells=int(B['조건칸'].nunique()),
                          interpretation='보류 조건의 X/Y 평균과 전체 SD를 사용하는 조건 내 대비 검증. 신규 농가 절대 생산량 검증 아님'),
                vif=[dict(variable=canonical(c),value=v) for c,v in ns['VIF'].items()],sensitivity=sensitivity,
                methodology=dict(source_cells=[6,8,10,13],cell_index_base=0,standardization_ddof=1,
                                 covariance='원본 조건 군집 강건 표준오차와 n-k 보정 유지; 흡수 고정효과 자유도 별도 미차감',
                                 external_ci='원본 SE에서 G-1 자유도의 t 구간을 새로 계산. 원본 저장 CI로 주장하지 않음'),
                limitations=COMMON_LIMITATIONS+['회귀계수는 인과효과/개별 농가 수확량 증가량이 아님',
                    '조건 독립성과 요약 행 가중치 미검증, p-value와 CI는 농가 모집단 검증이 아님'])
    loco=pd.DataFrame({'reference_id':B['reference_id'].to_numpy(),'condition_id':B['조건칸'].to_numpy(),
                       'within_target':ns['Yd'].to_numpy(),'within_prediction':ns['pred']})
    return json_safe(result),D,loco


def environment():
    return dict(python=platform.python_version(),platform=platform.system(),
                packages={p:importlib.metadata.version(p) for p in ('numpy','pandas','scipy','scikit-learn','joblib')})


def source_provenance(root,number,training_ids):
    root=Path(root)
    original=next(p for p in (root/'notebooks/team_models').iterdir()
                  if unicodedata.normalize('NFC',p.name).casefold()==MODEL_FILES[number].casefold())
    revised=root/'notebooks/model_integration'/REVIEW_NOTEBOOKS[number]
    frame,_,_=preprocess(root/'data')
    files=frame[frame.reference_id.isin(training_ids)].source_file.unique()
    paths=[original,revised,*[root/'data'/p for p in files],root/'src/benchmark.py',
           root/'src/team_model_audit.py',root/'src/artifacts/build.py',root/'src/artifacts/runtime.py',
           root/'scripts/build_model_artifacts.py',root/'requirements.txt',root/'requirements-model-review.txt',
           root/'requirements-model-storage.txt']
    return dict(original_notebook=original.relative_to(root).as_posix(),
                revised_notebook=revised.relative_to(root).as_posix(),
                data_source='사용자 제공 농촌진흥청 생산성향상모델 완숙토마토 비닐 온실 CSV 전사본',
                data_source_url='https://adp.rda.go.kr/portal/pub/idc/tomatoModel.do',
                files=[dict(path=p.relative_to(root).as_posix(),sha256=file_hash(p)) for p in paths])


def metadata(root,number,model_id,algorithm,status,table,training_file,inputs,output,*,variant=None):
    root=Path(root)
    return dict(schema_version=SCHEMA_VERSION,model_id=model_id,model_version=ARTIFACT_VERSION,
                variant=variant,owner={1:'승현',2:'혜리',3:'민성'}[number],algorithm=algorithm,status=status,
                created_at=datetime.now(timezone.utc).isoformat(),generator='scripts/build_model_artifacts.py',
                service_use_allowed=False,technical_load_ready=True,
                status_vocabulary=['research_only','validation_pending','integration_ready'],
                provenance=source_provenance(root,number,table['reference_id']),environment=environment(),
                data=dict(training_file=training_file,training_data_sha256=file_hash(root/'models'/training_file),
                          rows=len(table),cells=int(table['조건칸'].nunique()),observation_unit='benchmark_summary_row',
                          independent_farm_observations=False,stage_ids=sorted(table.stage_id.unique())),
                input_schema=inputs,output=output,limitations=COMMON_LIMITATIONS.copy(),
                unknowns=['생산량 집계 기간','급액량 측정 대상/집계','원 Excel과의 전수 동일성','실제 농가 외부 성능'],
                files=[])


def file_entry(base,path,model_id,variant=None):
    return dict(path=path.relative_to(base).as_posix(),sha256=file_hash(path),model_id=model_id,
                variant=variant,model_version=ARTIFACT_VERSION,generator='scripts/build_model_artifacts.py')


def finish_metadata(base,directory,meta):
    names=GENERATED_FILES[directory.relative_to(base).as_posix()]
    meta['files']=[file_entry(base,directory/name,meta['model_id'],meta['variant']) for name in names if name!='metadata.json']
    write_json(directory/'metadata.json',meta)


def save_and_check(path,pipeline,X,*,classifier):
    # 검증 입력은 기존 기준표의 학습 행뿐이다. 업로드 파일을 로드하지 않는다.
    before=pipeline.predict(X)
    prob=pipeline.predict_proba(X) if classifier else None
    joblib.dump(pipeline,path,compress=3)
    digest=file_hash(path)
    loaded=joblib.load(path)  # 이 함수가 방금 생성한 신뢰하는 내부 파일만 읽는다.
    assert file_hash(path)==digest
    after=loaded.predict(X)
    np.testing.assert_allclose(before,after,rtol=0,atol=1e-12)
    probability_error=None
    if classifier:
        after_prob=loaded.predict_proba(X)
        np.testing.assert_allclose(prob,after_prob,rtol=0,atol=1e-12)
        probability_error=float(np.max(np.abs(prob-after_prob)))
    return dict(passed=True,reference_rows=len(X),prediction_max_absolute_error=float(np.max(np.abs(before-after))),
                probability_max_absolute_error=probability_error,tolerance=1e-12,
                purpose='연구용 저장/로딩 내부 일치. 실제 농가 성능 평가 아님')


def build_artifacts(root):
    root=Path(root).resolve()
    base=root/'models'
    base.mkdir(exist_ok=True)
    summaries={}
    # 모델1: 분석 결과만 저장. 새로운 회귀 수치를 하드코딩하지 않는다.
    folder=base/'environmental_factors'
    folder.mkdir(exist_ok=True)
    analysis,D,loco=environmental_analysis(root)
    write_json(folder/'analysis.json',analysis)
    for name,key in [('external_coefficients','external_coefficients'),('within_coefficients','within_coefficients'),('vif','vif')]:
        write_csv(folder/(name+'.csv'),pd.DataFrame(analysis[key]))
    flat=[dict(experiment=s['name'],rows=s['rows'],cells=s['cells'],within_r2=s['within_r2'],**c)
          for s in analysis['sensitivity'] for c in s['coefficients']]
    write_csv(folder/'sensitivity.csv',pd.DataFrame(flat))
    write_csv(folder/'loco_predictions.csv',loco)
    write_csv(folder/'training_reference.csv',D)
    m=metadata(root,1,'environmental_factors','원본 OLS/조건 고정효과·군집SE·부트스트랩',
               'validation_pending',D,'environmental_factors/training_reference.csv',
               input_schema(['주간 평균온도','야간 평균온도','주간 평균습도','잔존CO₂','급액 EC','급액 pH','급액횟수']),
               dict(kind='benchmark_population_analysis',farm_inference=False,
                    coefficient_unit='kg/3.3m² per specified 1SD',aggregation_period=None))
    m['external_input_schema']=[dict(name='solar_radiation_midpoint',dtype='float64',unit='J/cm²/day',definition='일사 구간 산술 중점'),
                                dict(name='outside_temperature_midpoint',dtype='float64',unit='°C',definition='외기기온 구간 산술 중점'),
                                dict(name='stage',dtype='category',unit=None,definition='원본의 시기 더미/기준 범주')]
    m['validation']={k:analysis[k] for k in ('analysis_rows','analysis_cells','source_rows','source_cells','within_r2','loco')}
    m['limitations']=analysis['limitations']
    finish_metadata(base,folder,m)
    summaries['environmental_factors']=dict(status=m['status'],within_r2=analysis['within_r2'],loco=analysis['loco']['within_r2'])

    # 모델2: 원래 최종 3변수/완전사례/선형회귀. 스케일링·대체·0 절단을 추가하지 않는다.
    folder=base/'yield_prediction'
    folder.mkdir(exist_ok=True)
    d=D.query("stage_id != 'early'").dropna(subset=FINAL_FEATURES+['생산량']).reset_index(drop=True)
    X=features_frame(d,FINAL_FEATURES)
    features=tuple(X.columns)
    train=X.assign(reference_id=d.reference_id,stage_id=d.stage_id,condition_id=d['조건칸'],target=d['생산량'])
    write_csv(folder/'training_reference.csv',train)
    pipeline=Pipeline([('input',StrictNumericInput(features)),('regression',LinearRegression())]).fit(X,d['생산량'])
    roundtrip=save_and_check(folder/'model.joblib',pipeline,X,classifier=False)
    # 원래 한국어 3변수 회귀와 계수/예측이 일치하는지도 별도로 확인한다.
    original=LinearRegression().fit(d[FINAL_FEATURES],d['생산량'])
    np.testing.assert_allclose(original.predict(d[FINAL_FEATURES]),pipeline.predict(X),rtol=0,atol=1e-12)
    model=pipeline.named_steps['regression']
    coefficients=dict(intercept=float(model.intercept_),feature_order=list(features),
                      coefficients=[dict(variable=k,coefficient=float(v),input_unit=SPECS_BY_KEY[k][1],
                                         coefficient_unit='target unit per input unit') for k,v in zip(features,model.coef_)],
                      equation='target = intercept + sum(coefficient_i * input_i)',postprocessing='none; no clipping')
    evaluation=prediction_audit(root)
    write_json(folder/'coefficients.json',coefficients)
    write_json(folder/'evaluation.json',evaluation)
    m=metadata(root,2,'yield_prediction','LinearRegression','research_only',d,'yield_prediction/training_reference.csv',
               input_schema(FINAL_FEATURES),dict(kind='benchmark_yield_regression',unit='kg/3.3m²',aggregation_period=None,
                                               farm_inference=False,postprocessing='none'))
    m['preprocessing']=dict(steps=['공통 원 CSV 파서','초기 제외/완전사례 학습','명시된 열 순서·수치 검증','LinearRegression'],
                            missing='필수 3변수 결측은 추론 거부. 학습 완전사례 선택',scaling='none',clipping='none',
                            physical_bounds='측정값 단위/정의는 입력 전 확인. 학습 관측 범위는 적정 범위가 아님')
    m['observed_ranges']={k:dict(min=float(X[k].min()),max=float(X[k].max()),unit=SPECS_BY_KEY[k][1]) for k in features}
    m['validation']=dict(roundtrip=roundtrip,original_feature_name_equivalence=True,
                         evaluation_file='evaluation.json',evaluation_scope='기준표 행 무작위/조건 그룹/중첩 그룹. 실제 농가 성능 아님')
    m['unknowns']+=['problem 원자료/생성 코드','운영 목표 기간/면적·급액 대상','0 절단 채택 여부']
    finish_metadata(base,folder,m)
    summaries['yield_prediction']=dict(status=m['status'],roundtrip=roundtrip,rows=len(d))

    # 모델3: 두 연구용 변형을 병렬 보관. 운영 기본값을 선택하지 않는다.
    parent=base/'growth_diagnosis'
    parent.mkdir(exist_ok=True)
    ref,num=proxy_reference(root)
    originals=[c for c in num if c!='생산량']
    X=features_frame(ref,originals)
    X['condition_id']=ref['조건']
    X['stage_id']=ref.stage_id
    y=ref['수준'].eq('하위').astype(int)
    write_csv(parent/'training_reference.csv',X.assign(reference_id=ref.reference_id,target=y))
    growth_stats=[]
    for stage,group in ref[ref['수준'].eq('상위')].groupby('stage_id'):
        for name in ('생장길이','줄기굵기','화방높이'):
            growth_stats.append(dict(stage_id=stage,variable=canonical(name),count=int(group[name].count()),
                                     mean=group[name].mean(),std=group[name].std(),unit=SPECS_BY_KEY[canonical(name)][1]))
    write_csv(parent/'stage_growth_reference_stats.csv',pd.DataFrame(growth_stats))
    evaluation=proxy_cv_audit(root)
    write_json(parent/'evaluation.json',evaluation)
    variants={}
    for mode in ('original_condition_centering','fixed_stage_centering'):
        folder=parent/mode
        folder.mkdir(exist_ok=True)
        pipeline=Pipeline([('center',FixedReferenceCenterer(tuple(canonical(c) for c in originals),mode)),
                           ('imputer',SimpleImputer(strategy='median')),
                           ('classifier',RandomForestClassifier(n_estimators=300,min_samples_leaf=3,
                                                               class_weight='balanced',random_state=42))]).fit(X,y)
        roundtrip=save_and_check(folder/'model.joblib',pipeline,X,classifier=True)
        center=pipeline.named_steps['center']
        write_csv(folder/'reference_means.csv',center.reference_means_.rename_axis('reference_key').reset_index())
        write_json(folder/'global_mean.json',center.global_mean_.to_dict())
        write_json(folder/'imputer_statistics.json',dict(feature_order=list(center.features),
                   training_medians=pipeline.named_steps['imputer'].statistics_.tolist()))
        # 독립적인 한 행 변환도 전체 배치에서 얻은 값과 동일해야 한다.
        pd.testing.assert_frame_equal(center.transform(X.iloc[[0]]),center.transform(X).iloc[[0]])
        m=metadata(root,3,'growth_diagnosis','RandomForestClassifier + fixed reference centering + median imputer',
                   'research_only',ref,'growth_diagnosis/training_reference.csv',input_schema(originals,nullable=True),
                   dict(kind='lower_yield_rank_proxy_classifier',unit=None,farm_inference=False,
                        classes={'0':'동일 조건 내 생산량 최하위가 아닌 기준 행','1':'동일 조건 내 생산량 최하위 기준 행'},
                        probability='학습한 생산량 순위 대리 클래스 1의 RF 확률. 현장 생육 이상 확률/보정 확률 아님'),variant=mode)
        m['required_context']=[dict(name='condition_id' if mode=='original_condition_centering' else 'stage_id',
                                    dtype='string',required=True,rule='저장된 참조 키를 명시. 기준 후보 자동 선택/월 추정/최근접 없음')]
        m['preprocessing']=dict(reference='reference_means.csv',missing='열은 필수; 개별 수치 결측은 학습 중앙값으로 대체',
                                imputer='imputer_statistics.json',scaling='none',
                                unseen_reference='거부; 서비스 미지원/초기 미지원',
                                operational_default=None)
        m['label_definition']=dict(target='생산량 순위 대리 라벨',rank='within condition yield rank descending, method=average',
                                   positive='rank == condition row count',negative='other ranks',
                                   filter='condition rows >= 2',real_growth_abnormality_labels=False)
        key='original_cohort_centering' if mode=='original_condition_centering' else 'train_only_stage_centering_sensitivity'
        m['validation']=dict(roundtrip=roundtrip,single_row_batch_invariant=True,
                             evaluation_file='../evaluation.json',evaluation_key=key,metrics=evaluation['experiments'][key]['random_forest'],
                             scope='CSV 재구성 대리 라벨 실험. 현장 생육 이상 성능 아님')
        m['limitations']+=['검증 행을 포함한 원 조건 중심화와 추론의 불일치',
                           '고정 시기 평균은 표현이 다른 추가 민감도 실험; 두 방식 중 운영용을 선택하지 않음',
                           '규칙 판정/병장해 위험/처방을 RF 출력과 혼합하지 않음']
        m['unknowns']+=['실제 정상/부진 라벨','운영 중심화 방식 및 유효 참조 선정 계약','중앙값 대체 허용 결측 패턴/최소 입력',
                        '시계열 기록·임계치 근거']
        m['auxiliary_reference_stats']='../stage_growth_reference_stats.csv (통계만 저장, 진단 규칙 미활성화)'
        m['inference_difference_from_cv']=('고정 시기 실험 CV의 미관측 시기 전역 평균 fallback을 저장 Pipeline에서는 사용하지 않고 미지원 시기/참조를 거부'
                                           if mode=='fixed_stage_centering' else '저장된 기준표 조건 평균만 사용. 원 검증의 보류 행 포함 문제는 그대로 한계로 기록')
        finish_metadata(base,folder,m)
        variants[mode]=dict(status='research_only',roundtrip=roundtrip)
    parent_meta=metadata(root,3,'growth_diagnosis','두 RF 중심화 방식의 연구용 산출물 모음','research_only',
                         ref,'growth_diagnosis/training_reference.csv',input_schema(originals,nullable=True),
                         dict(kind='proxy_classifier_collection',farm_inference=False,real_growth_diagnosis=False))
    parent_meta.update(default_variant=None,operational_choice='담당자/사용자 합의 대기',variants=variants,
                       auxiliary_stats_meaning='생산량 상위 기준 행의 시기별 생육 통계. 규칙 진단·병해 판정이 아님',
                       validation=dict(evaluation_file='evaluation.json',variant_metadata_files=[f'{v}/metadata.json' for v in variants]))
    finish_metadata(base,parent,parent_meta)
    summaries['growth_diagnosis']=dict(status='research_only',default_variant=None,variants=variants,rows=len(ref))

    # metadata 자체의 해시는 순환 참조를 피하기 위해 상위 카탈로그에 둔다.
    entries=[]
    for relative,names in GENERATED_FILES.items():
        model_id=relative.split('/')[0]
        variant=relative.split('/')[1] if '/' in relative else None
        entries.extend(file_entry(base,base/relative/name,model_id,variant) for name in names)
    write_json(base/'artifact_manifest.json',dict(schema_version=SCHEMA_VERSION,model_version=ARTIFACT_VERSION,
               created_at=datetime.now(timezone.utc).isoformat(),service_use_allowed=False,
               hash_note='해시는 파일 일치 검사이며 외부 파일 신뢰를 보장하지 않음. metadata 해시는 여기, 이 파일 해시는 reports/model_storage/build.json에 기록',files=entries))
    # 공개된 내부 로더 경로도 실제 호출해 카탈로그/환경 확인 후 로드가 되는지 확인한다.
    load_internal_model(root,'yield_prediction',allow_research=True)
    for mode in variants:load_internal_model(root,'growth_diagnosis',variant=mode,allow_research=True)
    return dict(schema_version=SCHEMA_VERSION,version=ARTIFACT_VERSION,environment=environment(),
                models=summaries,artifact_manifest_sha256=file_hash(base/'artifact_manifest.json'),
                files=len(entries),service_integration='not_implemented',colab='not_run; portable Python script provided')
