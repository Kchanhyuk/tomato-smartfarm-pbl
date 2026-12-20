"""조원 노트북 재현성 감사 전용. 웹서비스에서 가져오거나 모델을 배포하지 않는다."""
from __future__ import annotations

import json
from itertools import combinations
from pathlib import Path

import numpy as np
import pandas as pd
from sklearn.base import clone
from sklearn.dummy import DummyRegressor
from sklearn.ensemble import RandomForestClassifier
from sklearn.impute import SimpleImputer
from sklearn.linear_model import LinearRegression, LogisticRegression
from sklearn.metrics import (accuracy_score, confusion_matrix, f1_score,
                             mean_absolute_error, mean_squared_error,
                             precision_score, r2_score, recall_score)
from sklearn.model_selection import GroupKFold, KFold
from sklearn.pipeline import make_pipeline
from sklearn.preprocessing import StandardScaler

from .benchmark import SPECS, preprocess

FINAL_FEATURES = ['1일 급액량', '줄기굵기', '화방높이']
SEARCH_FEATURES = ['주간 평균온도', '주간 평균습도', '1일 급액량', '급액 pH', '줄기굵기', '화방높이']
MODEL_FILES = {1:'토마토_환경요인_회귀모델.ipynb', 2:'데싸_수확량_예측모델.ipynb', 3:'토마토_통합진단.ipynb'}


def original_notebook(root, number):
    import unicodedata
    wanted = unicodedata.normalize('NFC', MODEL_FILES[number])
    matches = [p for p in (Path(root)/'notebooks/team_models').iterdir()
               if unicodedata.normalize('NFC', p.name).casefold() == wanted.casefold()]
    if len(matches) != 1:
        raise ValueError(f'원본 노트북을 유일하게 찾을 수 없습니다: {wanted}')
    return json.loads(matches[0].read_text(encoding='utf-8-sig'))


def original_code(root, number, index):
    return ''.join(original_notebook(root,number)['cells'][index]['source'])


def team_table(root):
    """원본 CSV 6개를 기존 검증된 파서로 읽고 원 변수명으로 표시. 원본 수정 없음."""
    f,_,_ = preprocess(Path(root)/'data')
    d = pd.DataFrame({original:f[key].copy() for original,key,_,_ in SPECS[2:]})
    d['누적일사량'] = f.raw_solar_radiation
    d['외기기온'] = f.raw_outside_temperature
    d['시기'] = f.stage.str.replace(' ','',regex=False)
    d['stage_id'] = f.stage_id
    d['reference_id'] = f.reference_id
    d['조건칸'] = d['시기']+' | 일사 '+d['누적일사량']+' | 외기 '+d['외기기온']
    d['일사량_중앙'] = (f.solar_radiation_lower+f.solar_radiation_upper)/2
    d['외기온_중앙'] = (f.outside_temperature_lower+f.outside_temperature_upper)/2
    d['그룹'] = d.groupby('조건칸')['생산량'].rank(ascending=False,method='first').astype(int)
    return d


def run_original_cell(root,number,index,namespace):
    """검토한 수치 분석 셀만 호출한다. 설치·가상 농가 생성·처방·외부 I/O 셀은 호출하지 않는다."""
    exec(compile(original_code(root,number,index),f'model{number}:cell{index}','exec'),namespace)


def regression_metrics(y,p):
    return dict(mae=float(mean_absolute_error(y,p)),rmse=float(np.sqrt(mean_squared_error(y,p))),
                r2=float(r2_score(y,p)))


def regression_cv(data,features,splitter,*,groups=None,estimator=None):
    """모든 행의 보류 예측. 전처리 없는 원래 LinearRegression 유지."""
    X,y = data[features],data['생산량'].to_numpy(float)
    pred=np.full(len(data),np.nan)
    folds=[]
    for fold,(tr,te) in enumerate(splitter.split(X,y,groups)):
        model=clone(estimator if estimator is not None else LinearRegression()).fit(X.iloc[tr],y[tr])
        pred[te]=model.predict(X.iloc[te])
        overlap=len(set(data.iloc[tr]['조건칸']) & set(data.iloc[te]['조건칸']))
        if groups is not None:
            assert overlap==0
        folds.append(dict(fold=fold,train_rows=len(tr),test_rows=len(te),overlapping_cells=overlap,
                          **regression_metrics(y[te],pred[te])))
    assert np.isfinite(pred).all()
    return dict(pooled=regression_metrics(y,pred),
                mean_fold={k:float(np.mean([f[k] for f in folds])) for k in ('mae','rmse','r2')},
                negative_predictions=int((pred<0).sum()),
                clipped_at_zero=regression_metrics(y,np.maximum(pred,0)),folds=folds),pred


def nested_group_selection(data):
    """원래 6변수의 63부분집합을 내부 그룹 CV로만 선택. 원래 최종 모델 교체용이 아님."""
    choices=[list(c) for size in range(1,7) for c in combinations(SEARCH_FEATURES,size)]
    pred=np.full(len(data),np.nan)
    selected=[]
    outer=GroupKFold(5)
    for fold,(tr,te) in enumerate(outer.split(data,groups=data['조건칸'])):
        train=data.iloc[tr].reset_index(drop=True)
        assert not set(train['조건칸']) & set(data.iloc[te]['조건칸'])
        candidates=[]
        for cols in choices:
            score,_=regression_cv(train,cols,GroupKFold(3),groups=train['조건칸'])
            candidates.append((score['mean_fold']['mae'],len(cols),tuple(cols)))
        inner_mae,_,cols=min(candidates)
        model=LinearRegression().fit(train[list(cols)],train['생산량'])
        pred[te]=model.predict(data.iloc[te][list(cols)])
        selected.append(dict(fold=fold,features=list(cols),inner_mean_mae=inner_mae,
                             train_rows=len(tr),test_rows=len(te),overlapping_cells=0))
    return dict(pooled=regression_metrics(data['생산량'],pred),selections=selected,
                candidates_per_inner_search=len(choices),
                caveat='기존 데이터 전체를 본 뒤 수행한 추가 검증. 독립적인 최종 테스트가 아니며 실제 농가 성능을 뜻하지 않음.'),pred


def prediction_audit(root):
    # 원본 노트북과 같은 5시기 순서. 생육초기 1행은 학습 대상에서 제외한다.
    d=team_table(root).query("stage_id != 'early'").copy()
    d=d.dropna(subset=FINAL_FEATURES+['생산량']).reset_index(drop=True)
    stats=dict(rows=len(d),cells=int(d['조건칸'].nunique()))
    stats['random_kfold'],_=regression_cv(d,FINAL_FEATURES,KFold(5,shuffle=True,random_state=42))
    stats['random_dummy'],_=regression_cv(d,FINAL_FEATURES,KFold(5,shuffle=True,random_state=42),
                                         estimator=DummyRegressor(strategy='mean'))
    stats['group_kfold'],_=regression_cv(d,FINAL_FEATURES,GroupKFold(5),groups=d['조건칸'])
    stats['group_dummy'],_=regression_cv(d,FINAL_FEATURES,GroupKFold(5),groups=d['조건칸'],
                                        estimator=DummyRegressor(strategy='mean'))
    nested_data=d.dropna(subset=SEARCH_FEATURES).reset_index(drop=True)
    stats['nested_rows']=len(nested_data)
    stats['nested_group_cv'],_=nested_group_selection(nested_data)
    return stats


def proxy_reference(root):
    """추가 Excel 대신 CSV로 재구성한 대리 라벨 실험. Excel 동일성은 미확인."""
    d=team_table(root)
    # NUM 순서는 원본 Excel 헤더의 알려진 변수 순서를 따른다. CO₂ 표기는 원본 모델처럼 CO2로.
    num=[original.replace('₂','2') for original,_,_,_ in SPECS[2:]]
    ref=d.rename(columns={'잔존CO₂':'잔존CO2'}).copy()
    ref['조건']=ref['조건칸']+'℃'
    ref['순위']=ref.groupby('조건')['생산량'].rank(ascending=False)
    ref['행수']=ref.groupby('조건')['생산량'].transform('size')
    ref=ref[ref['행수']>=2].reset_index(drop=True)
    ref['수준']=np.where(ref['순위']==1,'상위',np.where(ref['순위']==ref['행수'],'하위','중간'))
    return ref,num


def classification_metrics(y,p):
    return dict(accuracy=float(accuracy_score(y,p)),recall=float(recall_score(y,p,zero_division=0)),
                precision=float(precision_score(y,p,zero_division=0)),f1=float(f1_score(y,p,zero_division=0)),
                confusion_matrix=confusion_matrix(y,p,labels=[0,1]).tolist())


def stage_baseline(train,features):
    return train.groupby('시기')[features].mean(),train[features].mean()


def center_with_baseline(part,features,baseline,fallback):
    """새 입력의 다른 행/배치에 영향을 받지 않는 학습 평균 변환."""
    means=baseline.reindex(part['시기']).set_axis(part.index).fillna(fallback)
    return part[features]-means


def proxy_cv_audit(root):
    """기존 cohort 중심화와 학습 폴드 시기 평균만 쓰는 민감도 실험을 분리한다."""
    ref,num=proxy_reference(root)
    features=[c for c in num if c!='생산량']
    y=(ref['수준']=='하위').astype(int).to_numpy()
    cohort=ref[features]-ref.groupby('조건')[features].transform('mean')
    models={
        'logistic':make_pipeline(SimpleImputer(strategy='median'),StandardScaler(),LogisticRegression(class_weight='balanced')),
        'random_forest':make_pipeline(SimpleImputer(strategy='median'),RandomForestClassifier(
            n_estimators=300,min_samples_leaf=3,class_weight='balanced',random_state=42)),
    }
    result=dict(rows=len(ref),cells=int(ref['조건'].nunique()),features=features,
                class_counts={'not_lower':int((y==0).sum()),'lower':int((y==1).sum())},experiments={})
    for mode in ('original_cohort_centering','train_only_stage_centering_sensitivity'):
        scores={}
        for name,estimator in models.items():
            pred=np.full(len(ref),-1,dtype=int)
            fold_info=[]
            for fold,(tr,te) in enumerate(GroupKFold(5).split(ref,y,ref['조건'])):
                assert not set(ref.iloc[tr]['조건']) & set(ref.iloc[te]['조건'])
                if mode=='original_cohort_centering':
                    train,test=cohort.iloc[tr],cohort.iloc[te]
                else:
                    # 학습 시기 평균과 학습 전체 평균만 고정. 검증 배치/행은 평균 계산에 쓰지 않는다.
                    baseline,fallback=stage_baseline(ref.iloc[tr],features)
                    train=center_with_baseline(ref.iloc[tr],features,baseline,fallback)
                    test=center_with_baseline(ref.iloc[te],features,baseline,fallback)
                model=clone(estimator).fit(train,y[tr])
                pred[te]=model.predict(test)
                fold_info.append(dict(fold=fold,train_rows=len(tr),test_rows=len(te),overlapping_cells=0))
            assert (pred>=0).all()
            scores[name]={**classification_metrics(y,pred),'folds':fold_info}
        result['experiments'][mode]=scores
    result['dummy']=classification_metrics(y,np.zeros(len(y),dtype=int))
    return result
