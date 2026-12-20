"""5-4 보완: 신규 농가 자료 품질/표기 단위와 수신 노트북을 검토한다. 서비스 연결 없음."""
from __future__ import annotations

import contextlib
import csv
import difflib
import io
import json
from pathlib import Path
import re
import subprocess
import unicodedata
import xml.etree.ElementTree as ET
import zipfile

import numpy as np
import pandas as pd
from sklearn.linear_model import LinearRegression

from ..benchmark import preprocess
from ..team_model_audit import team_table,FINAL_FEATURES
from .runtime import file_hash,load_internal_model

INCOMING_NOTEBOOK='notebooks/team_models/데싸_수확량예측모델.ipynb'
PREVIOUS_NOTEBOOK='notebooks/team_models/데싸_수확량_예측모델.ipynb'
FARM_CSV='data/team_data/model_2/시설원예_2.csv'
TEAM_DOCUMENTS=['docs/knowledge_base/team_documents/온실토마토_주요_병과_장해.hwpx',
                'docs/knowledge_base/team_documents/토마토_생육장해_위험_정리_급배액포함 (1).hwpx']
CONVERSION_VERSION='facility_mm_to_cm_v1'
NOTEBOOK_REVIEW_VERSION='received_v2_units_review_v1'
SOURCE_COLUMNS=['생장길이(mm)','줄기직경(mm)','화방높이(mm)','양액-(양액)공급량']


def resolve_source(root,relative):
    path=Path(root)/relative
    if path.is_file():return path
    parent=path.parent
    # 파일명 문자열만 정규화한다. 실제 파일명/경로는 변경하지 않는다.
    wanted=unicodedata.normalize('NFC',path.name).casefold()
    matches=[p for p in parent.iterdir() if unicodedata.normalize('NFC',p.name).casefold()==wanted]
    if len(matches)!=1:raise FileNotFoundError(relative)
    return matches[0]


def git_tracking(root,path):
    relative=Path(path).relative_to(Path(root)).as_posix()
    tracked=subprocess.run(['git','ls-files','--error-unmatch','--',relative],cwd=root,capture_output=True).returncode==0
    ignored=subprocess.run(['git','check-ignore','--no-index','--quiet','--',relative],cwd=root,capture_output=True).returncode==0
    return dict(tracked=tracked,ignore_rule_matches=ignored,sharing_permission='not_verified',
                remote_publication='not_checked',index_modified=False)


def inventory(root):
    root=Path(root).resolve()
    return [dict(path=resolve_source(root,relative).relative_to(root).as_posix(),
                 sha256=file_hash(resolve_source(root,relative)),bytes=resolve_source(root,relative).stat().st_size,
                 source='사용자가 조원에게 전달받은 자료; 원 농가/수집/문서 발행 권한은 별도 확인 필요',
                 git=git_tracking(root,resolve_source(root,relative)))
            for relative in [INCOMING_NOTEBOOK,FARM_CSV,*TEAM_DOCUMENTS]]


def read_team_farm(root):
    path=resolve_source(root,FARM_CSV)
    for encoding in ('utf-8-sig','cp949'):
        try:text=path.read_text(encoding=encoding);break
        except UnicodeDecodeError:continue
    else:raise ValueError('CSV 인코딩을 확인하세요.')
    header=next(csv.reader(io.StringIO(text)))
    for key in ['조사일','주차',*SOURCE_COLUMNS]:
        if header.count(key)!=1:raise ValueError('필수 의미 열이 없거나 중복됩니다: '+key)
    raw=pd.read_csv(io.StringIO(text))
    raw.attrs['source_sha256']=file_hash(path)
    raw.attrs['source_path']=path.relative_to(Path(root)).as_posix()
    return raw,header,encoding


def mm_to_cm(values):
    return pd.to_numeric(values,errors='raise')/10.0


def convert_growth_units(raw):
    """mm가 명시된 원 열에서 새 cm 열을 만든다. 0/원 열을 수정하지 않고 이중 변환을 막는다."""
    required={'growth_length','stem_diameter','inflorescence_height'}
    if 'conversion_version' in raw:
        if set(raw['conversion_version'].dropna())!={CONVERSION_VERSION} or not required.issubset(raw.columns):
            raise ValueError('이미 변환된 자료의 단위/버전을 확인하세요.')
        return raw.copy(deep=True)
    if required & set(raw.columns):
        raise ValueError('원 단위/변환 버전이 없는 표준 변수는 다시 환산하지 않습니다.')
    for name in ['조사일','주차',*SOURCE_COLUMNS]:
        if name not in raw:raise ValueError('원 열 누락: '+name)
    out=pd.DataFrame(index=raw.index)
    out['source_row']=np.arange(len(raw))+2
    out['survey_date']=pd.to_datetime(raw['조사일'],errors='coerce')
    out['week']=pd.to_numeric(raw['주차'],errors='raise')
    out['source_growth_length_mm']=pd.to_numeric(raw['생장길이(mm)'],errors='raise')
    out['source_inflorescence_height_mm']=pd.to_numeric(raw['화방높이(mm)'],errors='raise')
    out['growth_length']=mm_to_cm(raw['생장길이(mm)'])
    out['inflorescence_height']=mm_to_cm(raw['화방높이(mm)'])
    out['stem_diameter']=pd.to_numeric(raw['줄기직경(mm)'],errors='raise')
    # 이 열은 단위/측정 대상 미확인이다. irrigation_daily로 자동 매핑하지 않는다.
    out['supply_amount_unconfirmed']=pd.to_numeric(raw['양액-(양액)공급량'],errors='raise')
    out['conversion_version']=CONVERSION_VERSION
    out['growth_length_unit']='cm'
    out['inflorescence_height_unit']='cm'
    out['stem_diameter_unit']='mm'
    out['supply_unit_status']='unknown'
    out['date_missing']=out['survey_date'].isna()
    out['height_zero_unconfirmed']=out['inflorescence_height'].eq(0)
    # 비교 재현을 위한 담당자 원 규칙의 후보 마스크. 0을 결측으로 바꾸거나 이상으로 확정하지 않는다.
    out['author_comparison_candidate']=(~out['date_missing'] & out[['stem_diameter','inflorescence_height','supply_amount_unconfirmed']].notna().all(axis=1)
                                        & ~out['height_zero_unconfirmed'])
    out.attrs['conversion_version']=CONVERSION_VERSION
    return out


def farm_quality(root):
    raw,header,encoding=read_team_farm(root)
    prepared=convert_growth_units(raw)
    dates=prepared['survey_date']
    candidates=prepared[prepared.author_comparison_candidate]
    summaries={}
    for column in raw.columns:
        numeric=pd.to_numeric(raw[column],errors='coerce')
        summaries[column]=dict(dtype=str(raw[column].dtype),missing=int(raw[column].isna().sum()),
                               numeric_values=int(numeric.notna().sum()),zeros=int(numeric.eq(0).sum()),
                               numeric_nonparseable=int((raw[column].notna() & numeric.isna()).sum()),
                               distribution=numeric.describe().to_dict() if numeric.notna().any() else None,
                               dated_nonmissing=int(raw.loc[~prepared.date_missing,column].notna().sum()),
                               undated_nonmissing=int(raw.loc[prepared.date_missing,column].notna().sum()))
    weeks=prepared.week.dropna()
    stats=dict(rows=len(raw),columns=len(header),encoding=encoding,duplicate_rows=int(raw.duplicated().sum()),
               duplicate_header_names={c:header.count(c) for c in dict.fromkeys(header) if c and header.count(c)>1},
               blank_header_indices=[i for i,c in enumerate(header) if not c],pandas_columns=list(raw.columns),
               dated_rows=int(dates.notna().sum()),undated_rows=int(dates.isna().sum()),
               invalid_date_strings=int((raw['조사일'].notna() & dates.isna()).sum()),
               date_start=dates.min().date().isoformat(),date_end=dates.max().date().isoformat(),
               duplicate_dates=int(dates.dropna().duplicated().sum()),date_ordered=bool(dates.dropna().is_monotonic_increasing),
               interval_days=dates.dropna().diff().dt.days.value_counts().astype(int).to_dict(),
               duplicate_weeks=int(weeks.duplicated().sum()),week_min=float(weeks.min()),week_max=float(weeks.max()),
               missing_week_numbers=sorted(set(range(int(weeks.min()),int(weeks.max())+1))-set(weeks.astype(int))),
               complete_feature_rows=int((~prepared.date_missing & prepared[['stem_diameter','inflorescence_height','supply_amount_unconfirmed']].notna().all(axis=1)).sum()),
               author_rule_candidate_rows=len(candidates),candidate_supply_zero_rows=int(candidates.supply_amount_unconfirmed.eq(0).sum()),
               all_supply_zero_rows=int(prepared.supply_amount_unconfirmed.eq(0).sum()),
               height_zero_rows=int(prepared.height_zero_unconfirmed.sum()),zero_interpretation='실제 0·결측 대체·센서 오류의 구분은 미확인. 원래 숫자는 유지.',
               crop='not_identified_in_file',facility='not_identified_in_file',actual_yield_columns=[],
               farm_prediction_metrics_computed=False,supply_unit='unknown',supply_target='unknown',aggregation_period='unknown',
               undated_environment_rows_joined=False,variables=summaries)
    return stats,prepared


def range_review(root,prepared,*,assume_supply_scale=False):
    meta=json.loads((Path(root)/'models/yield_prediction/metadata.json').read_text(encoding='utf-8'))
    d=prepared[prepared.author_comparison_candidate]
    result={}
    for name in ('stem_diameter','inflorescence_height','irrigation_daily'):
        bounds=meta['observed_ranges'][name]
        if name=='irrigation_daily' and not assume_supply_scale:
            result[name]=dict(status='unit_unconfirmed',outside_count=None,clipped=False)
            continue
        values=d['supply_amount_unconfirmed'] if name=='irrigation_daily' else d[name]
        outside=values.lt(bounds['min'])|values.gt(bounds['max'])
        result[name]=dict(status='conditional_raw_supply_scale_only' if name=='irrigation_daily' else 'header_unit_aligned_measurement_definition_unconfirmed',
                          outside_count=int(outside.sum()),below=int(values.lt(bounds['min']).sum()),above=int(values.gt(bounds['max']).sum()),
                          observed_min=float(values.min()),observed_max=float(values.max()),training_min=bounds['min'],training_max=bounds['max'],
                          clipped=False,interpretation='학습 관측 범위와의 수치 비교이며 비정상 판정이 아님')
    return result


def conditional_research_comparison(root,prepared,*,assume_supply_scale=False):
    if not assume_supply_scale:
        return dict(status='blocked_unconfirmed_supply_unit',service_use_allowed=False,predictions=None),None
    model=load_internal_model(root,'yield_prediction',allow_research=True)
    d=prepared[prepared.author_comparison_candidate].copy()
    X=pd.DataFrame({'irrigation_daily':d.supply_amount_unconfirmed,'stem_diameter':d.stem_diameter,
                    'inflorescence_height':d.inflorescence_height})
    wrong=X.copy();wrong['inflorescence_height']=d.source_inflorescence_height_mm
    raw_pred=model.predict(wrong);cm_pred=model.predict(X)
    coef=float(model.named_steps['regression'].coef_[2])
    delta=float(coef*(wrong.inflorescence_height-X.inflorescence_height).sum())
    np.testing.assert_allclose((raw_pred-cm_pred).sum(),delta,rtol=0,atol=1e-10)
    private=d[['source_row','survey_date','week']].copy()
    private['raw_mm_unconfirmed_scale_output']=raw_pred
    private['corrected_cm_unconfirmed_scale_output']=cm_pred
    summary=dict(status='conditional_research_only',service_use_allowed=False,
                 assumption='단위/대상이 확인되지 않은 공급량 수치를 기존 학습 입력 스케일로 그대로 넣는 가정. 실측 단위 일치를 의미하지 않음',
                 rows=len(d),raw_mm_sum=float(raw_pred.sum()),raw_mm_legacy_clipped_sum=float(np.maximum(raw_pred,0).sum()),
                 corrected_cm_sum=float(cm_pred.sum()),corrected_cm_legacy_clipped_sum=float(np.maximum(cm_pred,0).sum()),
                 difference=float((raw_pred-cm_pred).sum()),height_linear_component=delta,
                 growth_length_used_by_final_model=False,actual_yield_observed=False,
                 quantities_are_weekly_or_total_kg=False,range_review=range_review(root,prepared,assume_supply_scale=True))
    return summary,private


def notebook_versions(root):
    root=Path(root)
    old_path=resolve_source(root,PREVIOUS_NOTEBOOK);new_path=resolve_source(root,INCOMING_NOTEBOOK)
    old=json.loads(old_path.read_text(encoding='utf-8-sig'));new=json.loads(new_path.read_text(encoding='utf-8-sig'))
    changes=[]
    for i,(a,b) in enumerate(zip(old['cells'],new['cells'])):
        a=''.join(a['source']);b=''.join(b['source'])
        if a!=b:changes.append(dict(cell_index=i,diff='\n'.join(difflib.unified_diff(a.splitlines(),b.splitlines(),fromfile='previous',tofile='incoming'))))
    def saved(n):
        text14='\n'.join(''.join(o.get('text',[])) for o in n['cells'][14].get('outputs',[]))
        text15='\n'.join(''.join(o.get('text',[])) for o in n['cells'][15].get('outputs',[]))
        def value(pattern,text):
            m=re.search(pattern,text)
            return float(m.group(1)) if m else None
        return dict(mae=value(r'MAE:\s*([\d.eE+-]+)',text14),r2=value(r'R2:\s*([\d.eE+-]+)',text14),
                    displayed_sum=value(r'예측 생산량 합계:\s*([\d.eE+-]+)',text15))
    return dict(previous=dict(path=old_path.relative_to(root).as_posix(),sha256=file_hash(old_path),version='previous_team_notebook',saved=saved(old)),
                incoming=dict(path=new_path.relative_to(root).as_posix(),sha256=file_hash(new_path),version='received_team_notebook_v2',saved=saved(new)),
                training_cells_unchanged={str(i):old['cells'][i]['source']==new['cells'][i]['source'] for i in (1,2,3,8,10)},
                changed_cells=[c['cell_index'] for c in changes],changes=changes,corrected_review_version=NOTEBOOK_REVIEW_VERSION)


def replay_incoming_notebook(root):
    """원본은 보존. 경로/선택 폰트 설치/출력 표시만 조정해 17개 코드 셀을 빈 namespace에서 실행."""
    import matplotlib
    matplotlib.use('Agg')  # 로컬 Tk 창 없이 수치/그림 코드를 실행한다. 계산 방법은 바꾸지 않는다.
    import matplotlib.pyplot as plt
    from matplotlib import font_manager as fm
    names={f.name for f in fm.fontManager.ttflist}
    for font in ('Malgun Gothic','NanumGothic','Noto Sans CJK KR','AppleGothic'):
        if font in names:
            plt.rcParams['font.family']=font
            break
    root=Path(root)
    path=resolve_source(root,INCOMING_NOTEBOOK)
    n=json.loads(path.read_text(encoding='utf-8-sig'))
    ns={}
    capture=io.StringIO()
    executed=[]
    evaluation=None
    show=plt.show
    plt.show=lambda *a,**k:None
    try:
        with contextlib.redirect_stdout(capture):
            for i,c in enumerate(n['cells']):
                if c['cell_type']!='code':continue
                code=''.join(c['source'])
                if i==0:
                    code='\n'.join(s for s in code.splitlines() if not s.lstrip().startswith('!') and s.strip()!='import koreanize_matplotlib')
                if i in (1,4):
                    for name in re.findall(r'pd\.read_csv\("([^"]+)"',code):
                        target=resolve_source(root,FARM_CSV) if i==4 else resolve_source(root,'data/'+name)
                        code=code.replace('pd.read_csv("'+name+'"','pd.read_csv('+repr(str(target)))
                exec(compile(code,f'incoming_notebook:cell{i}','exec'),ns)
                executed.append(i)
                if i==14:
                    evaluation=dict(mae=float(ns['mean_absolute_error'](ns['y'],ns['pred'])),r2=float(ns['r2_score'](ns['y'],ns['pred'])))
        reference=team_table(root).query("stage_id != 'early'").dropna(subset=FINAL_FEATURES+['생산량'])
        saved=load_internal_model(root,'yield_prediction',allow_research=True)
        X=pd.DataFrame({canonical:reference[original] for canonical,original in
                        [('irrigation_daily','1일 급액량'),('stem_diameter','줄기굵기'),('inflorescence_height','화방높이')]})
        error=float(np.max(np.abs(ns['model'].predict(reference[FINAL_FEATURES])-saved.predict(X))))
        np.testing.assert_allclose(ns['model'].coef_,saved.named_steps['regression'].coef_,rtol=0,atol=1e-12)
        return dict(executed_cells=executed,errors=0,path_adjusted=True,optional_font_install_skipped=True,plot_backend='Agg',
                    stdout_and_plot_display_captured=True,evaluation=evaluation,training_rows=len(ns['train_data']),
                    incoming_author_candidate_rows=len(ns['valid']),
                    incoming_displayed_sum=float(ns['valid']['예측 생산량(kg)'].sum()),
                    old_unit_branch_ran='생장길이(mm)' in ns['problem'].columns,
                    trained_model_prediction_max_difference=error,model_retraining_required=False,
                    weight_version_unchanged='0.1.0-research',operational_use_allowed=False),capture.getvalue()
    finally:
        plt.show=show
        plt.close('all')


def extract_hwpx(path):
    """XML 텍스트만 추출. 원본/이미지를 변경하지 않으며 페이지/도표 렌더링 검증을 주장하지 않는다."""
    paragraphs=[]
    refs=[]
    with zipfile.ZipFile(path) as archive:
        members=archive.namelist()
        for name in sorted(m for m in members if re.fullmatch(r'Contents/section\d+\.xml',m)):
            tree=ET.fromstring(archive.read(name))
            nodes=[n for n in tree.iter() if n.tag.rsplit('}',1)[-1]=='p']
            for index,node in enumerate(nodes):
                def texts(el):
                    local=el.tag.rsplit('}',1)[-1]
                    if el is not node and local=='p':return []
                    if local=='t':return [''.join(el.itertext())]
                    return [t for child in el for t in texts(child)]
                text=''.join(texts(node)).strip()
                if not text:continue
                item=dict(locator=f'{name}:paragraph[{index}]',xml_id=node.get('id'),text=text)
                paragraphs.append(item)
                match=re.match(r'^\[(\d+|사진)\]\s*(.+)',text)
                if match:refs.append(dict(reference=match.group(1),declaration=match.group(2),locator=item['locator'],verification='not_yet_matched'))
    return dict(source_sha256=file_hash(path),format='HWPX ZIP/XML',zip_members=members,paragraphs=paragraphs,references=refs,
                team_authored_document=True,official_rda_publication=False,layout_images_verified=False,
                original_case_time_series_available=False)
