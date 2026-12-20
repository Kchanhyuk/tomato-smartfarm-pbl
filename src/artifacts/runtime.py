"""프로젝트 내부 모델의 입력 변환 및 명시적인 연구용 로드. 업로드 파일 경로는 받지 않는다."""
from __future__ import annotations

import hashlib
import importlib.metadata
import json
from pathlib import Path
import platform

import joblib
import numpy as np
import pandas as pd
from sklearn.base import BaseEstimator, TransformerMixin
from sklearn.utils.validation import check_is_fitted

from ..benchmark import parse_number

SCHEMA_VERSION = '1.0'
ARTIFACT_VERSION = '0.1.0-research'
MODEL_DIRS = {
    ('yield_prediction',None):'yield_prediction',
    ('growth_diagnosis','original_condition_centering'):'growth_diagnosis/original_condition_centering',
    ('growth_diagnosis','fixed_stage_centering'):'growth_diagnosis/fixed_stage_centering',
}


def file_hash(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def numeric_frame(X,features,*,allow_missing):
    if not isinstance(X,pd.DataFrame):
        raise ValueError('변수명을 가진 pandas DataFrame이 필요합니다.')
    if X.columns.duplicated().any():
        raise ValueError('중복된 입력 변수명이 있습니다.')
    missing=set(features)-set(X.columns)
    if missing:
        raise ValueError('필수 입력 열 누락: '+', '.join(sorted(missing)))
    columns={}
    for name in features:
        try:
            values=np.array([parse_number(v) for v in X[name]],dtype='float64')
        except (ValueError,TypeError,OverflowError):
            raise ValueError(f'{name}: 숫자 또는 명시적인 결측값이 필요합니다.') from None
        if np.isinf(values).any() or (not allow_missing and np.isnan(values).any()):
            raise ValueError(f'{name}: 결측 또는 무한 값으로 분석할 수 없습니다.')
        columns[name]=values
    return pd.DataFrame(columns,index=X.index)


class StrictNumericInput(TransformerMixin,BaseEstimator):
    """모델2 입력 순서를 고정하며 결측을 채우지 않는다. 원 단위/범위는 바꾸지 않는다."""
    def __init__(self,features):
        self.features=features

    def fit(self,X,y=None):
        numeric_frame(X,self.features,allow_missing=False)
        self.n_features_in_=len(self.features)
        self.feature_names_in_=np.array(self.features,dtype=object)
        return self

    def transform(self,X):
        check_is_fitted(self,'feature_names_in_')
        return numeric_frame(X,self.features,allow_missing=False)


class FixedReferenceCenterer(TransformerMixin,BaseEstimator):
    """학습 시 고정한 참조 평균. 후보를 자동 선정하지 않고 지정한 참조 키만 사용한다."""
    def __init__(self,features,mode):
        self.features=features
        self.mode=mode

    def _keys(self,X):
        key='condition_id' if self.mode=='original_condition_centering' else 'stage_id'
        if self.mode not in ('original_condition_centering','fixed_stage_centering'):
            raise ValueError('등록되지 않은 중심화 방식입니다.')
        if key not in X or X[key].isna().any():
            raise ValueError(f'{key}: 명시적인 참조 키가 필요합니다.')
        return X[key]

    def fit(self,X,y=None):
        values=numeric_frame(X,self.features,allow_missing=True)
        keys=self._keys(X)
        self.reference_means_=values.groupby(keys).mean()
        self.global_mean_=values.mean()
        self.n_features_in_=len(self.features)
        self.feature_names_in_=np.array(self.features,dtype=object)
        return self

    def transform(self,X):
        check_is_fitted(self,'reference_means_')
        values=numeric_frame(X,self.features,allow_missing=True)
        keys=self._keys(X)
        unknown=set(keys)-set(self.reference_means_.index)
        if unknown:
            raise ValueError('학습 참조에 없는 조건/시기입니다. 최근접·월 추정·외삽은 적용하지 않습니다.')
        means=self.reference_means_.reindex(keys).set_axis(values.index)
        if self.mode=='fixed_stage_centering':
            means=means.fillna(self.global_mean_)
        return values-means


def internal_path(root,relative):
    root=Path(root).resolve()
    base=(root/'models').resolve()
    path=(base/relative).resolve()
    if not base.is_relative_to(root) or not path.is_relative_to(base):
        raise ValueError('프로젝트 models/ 내부 경로만 허용합니다.')
    return path


def verified_file(root,relative):
    """고정된 내부 카탈로그와 바이트 일치 확인. 임의 파일을 모델로 등록하지 않는다."""
    catalog_path=internal_path(root,'artifact_manifest.json')
    catalog=json.loads(catalog_path.read_text(encoding='utf-8'))
    if catalog.get('schema_version')!=SCHEMA_VERSION:
        raise ValueError('지원하지 않는 산출물 스키마입니다.')
    entries={item['path']:item for item in catalog['files']}
    if relative not in entries:
        raise ValueError('내부 산출물 목록에 등록되지 않은 파일입니다.')
    path=internal_path(root,relative)
    if file_hash(path)!=entries[relative]['sha256']:
        raise ValueError('산출물 해시가 일치하지 않습니다. 내부 생성 스크립트로 다시 확인하세요.')
    return path


def load_analysis(root):
    """농가 추론 없이 표준 JSON 분석 결과만 읽는다."""
    path=verified_file(root,'environmental_factors/analysis.json')
    return json.loads(path.read_text(encoding='utf-8'))


def load_internal_model(root,model_id,*,variant=None,allow_research=False):
    """신뢰하는 프로젝트 내부 파일만 명시적으로 연구용 로드. 웹 업로드 연결 없음."""
    if (model_id,variant) not in MODEL_DIRS:
        raise ValueError('모델 식별자와 연구용 변형을 명시하세요. 운영 기본 모델은 없습니다.')
    if not allow_research:
        raise PermissionError('연구용 모델입니다. 실제 서비스 추론은 활성화되지 않았습니다.')
    directory=MODEL_DIRS[(model_id,variant)]
    metadata=json.loads(verified_file(root,directory+'/metadata.json').read_text(encoding='utf-8'))
    if metadata['service_use_allowed'] or metadata['status']!='research_only':
        raise ValueError('연구용 저장 규격과 다른 상태입니다. 별도 검토가 필요합니다.')
    expected=metadata['environment']
    if platform.python_version_tuple()[:2]!=tuple(expected['python'].split('.')[:2]):
        raise ValueError('Python 주·부 버전이 다릅니다. 현재 환경에서 내부 산출물을 재생성하세요.')
    for package in ('scikit-learn','numpy','pandas','joblib'):
        if importlib.metadata.version(package)!=expected['packages'][package]:
            raise ValueError(f'{package} 버전 불일치. 기록된 환경을 사용하거나 산출물을 재생성하세요.')
    return joblib.load(verified_file(root,directory+'/model.joblib'))
