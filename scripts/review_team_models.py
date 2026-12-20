"""5-1~5-3 검토용 수정 노트북 생성·별도 커널 실행·원본 보존 검증. 모델 저장/웹 연동 없음."""
from pathlib import Path
import contextlib
import hashlib
import importlib.metadata
import io
import json
import os
import platform
import sys
import tempfile

import nbformat
from nbclient import NotebookClient

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from src.benchmark import preprocess
from src.team_model_audit import original_code, original_notebook, MODEL_FILES

DEST=ROOT/'notebooks/model_integration'
REPORT=ROOT/'reports/model_review'


def protected_hashes():
    paths=[ROOT/'app.py',ROOT/'requirements.txt',ROOT/'.streamlit/config.toml']
    paths += [p for p in (ROOT/'src').glob('*.py') if p.name!='team_model_audit.py']
    paths += [p for base in ('data','notebooks') for p in (ROOT/base).rglob('*')
              if p.is_file() and '__pycache__' not in p.parts and '.ipynb_checkpoints' not in p.parts
              and 'model_integration' not in p.parts]
    paths += [p for p in REPORT.parent.rglob('*') if p.is_file() and p.suffix.lower() in ('.csv','.png')
              and 'model_review' not in p.parts]
    return {p.relative_to(ROOT).as_posix():hashlib.sha256(p.read_bytes()).hexdigest() for p in paths}


SETUP='''from pathlib import Path
import sys, os, json
import numpy as np
import pandas as pd
import matplotlib.pyplot as plt
from matplotlib import font_manager as fm
from scipy import stats
from IPython.display import display

# Colab: Drive에 프로젝트 전체를 동일 구조로 올린 뒤 True로 바꾸세요.
MOUNT_GOOGLE_DRIVE = False
PROJECT_ROOT = Path(os.environ.get('SMARTFARM_PROJECT_ROOT', Path.cwd()))
if MOUNT_GOOGLE_DRIVE:
    from google.colab import drive
    drive.mount('/content/drive')
    PROJECT_ROOT = Path('/content/drive/MyDrive/smartfarm-data-science')  # 본인 폴더로 설정
if not (PROJECT_ROOT/'src/benchmark.py').is_file():
    PROJECT_ROOT = next((p for p in [Path.cwd(), *Path.cwd().parents] if (p/'src/benchmark.py').is_file()), PROJECT_ROOT)
if not (PROJECT_ROOT/'src/benchmark.py').is_file():
    raise FileNotFoundError('PROJECT_ROOT를 data/, src/, notebooks/가 있는 프로젝트 폴더로 설정하세요.')
sys.path.insert(0, str(PROJECT_ROOT))
from src.team_model_audit import team_table, prediction_audit, proxy_reference, proxy_cv_audit
names = {f.name for f in fm.fontManager.ttflist}
for font in ['Malgun Gothic','NanumGothic','Noto Sans CJK KR','AppleGothic']:
    if font in names:
        plt.rcParams['font.family']=font
        break
plt.rcParams['axes.unicode_minus']=False
'''


def md(text):return nbformat.v4.new_markdown_cell(text)
def code(text):return nbformat.v4.new_code_cell(text)


def notebooks():
    DEST.mkdir(parents=True,exist_ok=True)
    common='''
원본 `notebooks/team_models/`는 변경하지 않는다. 분석 대상은 원본 CSV 6개의 **조건별 기준표 요약 행**이며 독립적인 농가 표본이 아니다. 저장 출력, 이번 재실행 및 추가 민감도 검증을 구분한다. 실제 농가 예측·진단·처방·모델 배포를 수행하지 않는다.

Colab에서는 먼저 프로젝트의 `data/`, `src/`, `notebooks/team_models/`, `requirements.txt`, `requirements-model-review.txt`를 동일 구조로 올린다. 필요한 경우 별도 셀에서 `%pip install -r /content/drive/MyDrive/smartfarm-data-science/requirements.txt -r /content/drive/MyDrive/smartfarm-data-science/requirements-model-review.txt` 실행 후 커널을 재시작한다. 아래 `MOUNT_GOOGLE_DRIVE`와 `PROJECT_ROOT`를 설정하고 모든 셀을 순서대로 실행한다. 외부 글꼴 자동 설치는 하지 않는다. 실제 검증 버전은 `reports/model_review/execution.json` 참조.
'''
    cells=[md('# 모델 1 · 환경 요인 회귀 재현 검토\n'+common),code(SETUP),
           md('## 방법과 원본 대비 변경\n데이터 로더만 기존 NFC/NFD·확장자 호환 파서로 교체한다. 원본의 0부터 시작하는 셀 6/8/10/11/13/14/16 수치·표시 코드는 보존한다. `OUT`만 별도 검토 폴더로 설정한다. 회귀계수는 인과효과가 아니며 상·중·하는 원표 의미가 확정되지 않은 **생산량 순위 그룹**이다.'),
           code("D=team_table(PROJECT_ROOT)\nOUT=str(PROJECT_ROOT/'reports/model_review/model1')\nPath(OUT).mkdir(parents=True,exist_ok=True)\nC={'blue':'#257de0','orange':'#f47230','gray':'#9c9c9c','ink':'#191919','ink2':'#666666'}\nprint('행',len(D),'조건 칸',D['조건칸'].nunique())")]
    labels={6:'최소제곱 및 원본 군집 표준오차',8:'외부 환경 회귀',10:'핵심 고정효과·2000회 부트스트랩',11:'계수와 신뢰구간',13:'VIF·LOCO·민감도',14:'시기별 상관',16:'생산량 순위 그룹 비교'}
    for i,title in labels.items():cells.extend([md('## '+title+f' (원본 셀 {i})'),code(original_code(ROOT,1,i))])
    cells += [code("summary=dict(rows=len(D),cells=int(D['조건칸'].nunique()),analysis_rows=len(B),analysis_cells=int(B['조건칸'].nunique()),within_r2=float(R2w),loco_within_r2=float(loco))\nPath(OUT,'summary.json').write_text(json.dumps(summary,ensure_ascii=False,indent=2),encoding='utf-8')\ndisplay(summary)"),
              md('## 해석·한계·검증\n저장 결과의 117행/42조건, within R² 0.539, LOCO 0.429와 비교한다. 조건 평균과 SD는 전체에서 계산하며 LOCO는 보류 조건의 X/Y 평균을 사용하므로 새로운 농가의 절대 수확량 예측 성능이 아니다. 군집 표준오차의 소표본 보정은 원 코드의 n−k를 유지하며 고정효과 수를 별도로 차감하지 않는다. 조건의 독립성, 요약 행의 가중치, 모집단, 원본 Excel과의 동일성은 미확인이다. 자세한 검토는 docs/team_model_review.md 참조.')]
    write('01_environment_regression_review.ipynb',cells)

    cells=[md('# 모델 2 · 수확량 회귀 재현 및 그룹 검증\n'+common),code(SETUP),
           md('## 변경과 실행 가능 범위\n원본의 생육초기 제외 5시기·결측 완전사례·LinearRegression·최종 3변수를 유지한다. `problem` 생성 코드와 실제 자료가 없어 농가 추론 관련 셀 4/5/6/12/15/16은 실행 대상에서 분리한다. 셀 14에서 사용한 `train_data`는 먼저 정의한다. 셀 10의 MAE 표는 실제 MAE 순으로 정렬한다. 이는 전체 원본 노트북의 재현 성공이 아닌 **기준표 분석 부분의 재현**이다.'),
           code('\n'.join(l for l in original_code(ROOT,2,0).splitlines() if not l.startswith('!') and l.strip()!='import koreanize_matplotlib')),
           code("standard=team_table(PROJECT_ROOT).query(\"stage_id != 'early'\").copy()\nOUT=PROJECT_ROOT/'reports/model_review/model2'\nOUT.mkdir(parents=True,exist_ok=True)"),
           code(original_code(ROOT,2,3))]
    for i in (7,8,9,10,11,13):
        source=original_code(ROOT,2,i)
        if i==10:source=source.replace('print(result_df.head(10))','print(result_df.sort_values("MAE").head(10))')
        cells.extend([md(f'## 기준표 분석 (원본 셀 {i})'),code(source)])
    cells += [md('## 정의 순서 수정 후 기존 최종 교차검증 (셀 14)\n폴드 평균 R²와 모든 보류 예측을 합친 R²는 서로 다른 집계다.'),
              code("train_data=standard_clean.dropna(subset=['1일 급액량','줄기굵기','화방높이','생산량']).copy()"),code(original_code(ROOT,2,14)),
              md('## 추가 검증\n원래 3변수 모델의 GroupKFold와 평균 예측 기준선을 비교한다. 무작위 분할과 같은 조건의 중복 수를 기록한다. 6변수의 63부분집합은 외부 5겹/내부 3겹 그룹 중첩 검증으로 다시 확인한다. 원래 알고리즘/목적을 대체하지 않는 민감도 검증이다. 모든 평가는 기준표 재구성 실험이며 실제 농가 일반화 성능은 아니다. 원 예측과 0 절단 예측의 평가를 별도 기록한다.'),
              code("summary=prediction_audit(PROJECT_ROOT)\n(OUT/'summary.json').write_text(json.dumps(summary,ensure_ascii=False,indent=2),encoding='utf-8')\ndisplay(pd.DataFrame({name:summary[name]['pooled'] for name in ['random_kfold','random_dummy','group_kfold','group_dummy']}).T)\ndisplay(summary['nested_group_cv'])\ndisplay(summary['random_kfold']['mean_fold'])"),
              md('## 한계와 검증\n기준 생산량 단위는 kg/3.3㎡이며 기간은 미확인이다. 원 노트북의 kg 표시·주별 합산을 이어 쓰지 않는다. 1일 급액량 대상/집계도 미확인이다. 추가 농가 데이터·`problem` 생성/전처리 코드 없이는 실제 농가 예측, 합계 32.46kg 및 관측 성능을 재현할 수 없다. 기존 데이터로 선택한 변수에 대한 추가 중첩 검증도 독립 최종 테스트를 대체하지 않는다.')]
    write('02_yield_prediction_review.ipynb',cells)

    cells=[md('# 모델 3 · 생산량 하위 순위 대리 라벨 분류 검토\n'+common),code(SETUP),
           md('## 자료 대체와 적용 범위\n원본 Excel이 없어 기존 CSV를 사용한 별도 **재구성 실험**이다. 원본 Excel과 완전히 동일한 데이터로 실행했다고 주장하지 않는다. 숫자 쉼표는 검증된 파서로 처리한다. 그룹 내 최하위 생산량=1, 나머지=0이며 실제 정상/부진 라벨이 아니다. 미확인 자료를 생성하지 않으며 원본 셀 21 가상 농가는 실행하지 않는다.'),
           code("ref,NUM=proxy_reference(PROJECT_ROOT)\nGROWTH=['생장길이','줄기굵기','화방높이']\nCUT=1.5\nOUT=PROJECT_ROOT/'reports/model_review/model3'\nOUT.mkdir(parents=True,exist_ok=True)\nprint('행',len(ref),'조건',ref['조건'].nunique())"),
           md('## 기존 규칙의 기준표 내부 점검 (원본 셀 7 후반)\n임상적·현장 생육 이상 정확도가 아니다. CUT=1.5는 원 노트북의 팀 설정 값이며 근거가 확인되지 않았다.'),
           code(original_code(ROOT,3,7)[original_code(ROOT,3,7).index('top ='):]),
           md('## 원본 분류 코드 (셀 9)\n동일 조건의 검증 배치 전체를 사용해 중심화한 원래 평가를 재구성한다. 이 숫자를 운영 가능한 진단 성능으로 사용하지 않는다.'),code(original_code(ROOT,3,9)),
           md('## 공정한 추론 전처리 검토\n추가 실험은 폴드 학습 시기 평균만 고정하고, 같은 평균을 학습·검증 모두에 적용한다. 검증 행·동료 검증 행이 기준 평균에 들어가지 않는다. 원본 조건 평균 중심화와 표현이 다르므로 성능 개선이나 대체 모델 채택을 의미하지 않는다. 실제 서비스의 기준 선정과 연결하는 작업은 하지 않는다.'),
           code("summary=proxy_cv_audit(PROJECT_ROOT)\n(OUT/'summary.json').write_text(json.dumps(summary,ensure_ascii=False,indent=2),encoding='utf-8')\nfor mode,values in summary['experiments'].items():\n    print(mode)\n    display(pd.DataFrame({k:{m:v[m] for m in ['accuracy','precision','recall','f1']} for k,v in values.items()}).T)\nprint('라벨 수',summary['class_counts'])"),
           md('## 한계·추가 자료·검증\n`생산성향상모델_완숙토마토.xlsx`, `온실일지_환경.xlsx`, `재배학_생육_데이터_1.csv`가 없다. 시간별 위험·일별 위험·실제 병해 발생은 별개다. 기록 파일 분석/통합 리포트/가상 시연/처방은 재실행하지 않는다. 최근접 자동 기준·월에서 생육 시기 추정·단위 추정은 현재 웹서비스 정책과 충돌하므로 연동하지 않는다. 실제 정상/부진 관측 라벨과 기간·시설·품종 정의 및 검증이 필요하다.')]
    write('03_proxy_classification_review.ipynb',cells)


def write(name,cells):
    n=nbformat.v4.new_notebook(cells=cells,metadata={'kernelspec':{'name':'python3','display_name':'Python 3'},'language_info':{'name':'python'}})
    nbformat.validate(n)
    nbformat.write(n,DEST/name)


def original_probes():
    """설치/글꼴만 생략한 빈 namespace 순차 실행. 실패 셀 이후는 실행하지 않는다."""
    result=[]
    with tempfile.TemporaryDirectory(prefix='team-model-probe-') as tmp:
        import numpy as np
        import pandas as pd
        import matplotlib.pyplot as plt
        from scipy import stats
        for number in (1,2,3):
            ns=dict(np=np,pd=pd,plt=plt,stats=stats,os=os,sys=sys,DATA_DIR=str(ROOT/'data'),OUT=tmp,display=lambda *a,**k:None)
            skipped={1:{2},2:set(),3:{2}}[number]
            cells=original_notebook(ROOT,number)['cells']
            stdout=io.StringIO()
            with contextlib.redirect_stdout(stdout):
                for i,c in enumerate(cells):
                    if c['cell_type']!='code' or i in skipped:continue
                    source=''.join(c['source'])
                    if number==2 and i==0:
                        source='\n'.join(l for l in source.splitlines() if not l.startswith('!') and l.strip()!='import koreanize_matplotlib')
                    try:exec(compile(source,f'original{number}:cell{i}','exec'),ns)
                    except Exception as exc:
                        result.append(dict(model=number,status='blocked',first_failed_cell_index=i,
                                           error_type=type(exc).__name__,error=str(exc),
                                           bootstrap_note='원본 설치/폰트 설정만 생략·대체. 데이터 접근/분석 셀은 원문 실행. 전체 원본 무수정 실행 성공을 뜻하지 않음.'))
                        break
        # 모델2: CSV 로더만 현재 파일 경로로 고쳤을 때도 사라지지 않는 두 NameError를 실제 확인.
        f,_,_=preprocess(ROOT/'data')
        names={'mid_09_10':'standard_9_10','mid_11_12':'standard_11_12','mid_01_02':'standard_1_2','mid_03_06':'standard_3_6','late_07_08':'standard_7_8'}
        ns=dict(np=np,pd=pd)
        for stage,name in names.items():
            rows=f[f.stage_id.eq(stage)]
            ns[name]=pd.read_csv(ROOT/'data'/rows.source_file.iloc[0],encoding='utf-8-sig')
        for index in (2,3,4,14):
            with contextlib.redirect_stdout(io.StringIO()):
                try:exec(compile(original_code(ROOT,2,index),f'model2:path_fixed_cell{index}','exec'),ns)
                except Exception as exc:
                    result.append(dict(model=2,probe='CSV 경로만 조정한 별도 오류 재현',cell_index=index,
                                       error_type=type(exc).__name__,error=str(exc)))
    return result


def execute():
    results=[]
    with tempfile.TemporaryDirectory(prefix='model-review-kernel-') as temp:
        tmp=Path(temp)
        kernel=tmp/'kernels/review_python'
        kernel.mkdir(parents=True)
        (kernel/'kernel.json').write_text(json.dumps({'argv':[sys.executable,'-m','ipykernel_launcher','-f','{connection_file}'],
                                                    'display_name':'Review Python','language':'python'}),encoding='utf-8')
        with contextlib.ExitStack() as stack:
            env={'JUPYTER_PATH':str(tmp),'JUPYTER_RUNTIME_DIR':str(tmp/'runtime'),'JUPYTER_CONFIG_DIR':str(tmp/'config'),
                 'IPYTHONDIR':str(tmp/'ipython'),'MPLCONFIGDIR':str(tmp/'matplotlib')}
            old={k:os.environ.get(k) for k in env}
            os.environ.update(env)
            try:
                for path in sorted(DEST.glob('*.ipynb')):
                    n=nbformat.read(path,as_version=4)
                    NotebookClient(n,timeout=600,kernel_name='review_python',resources={'metadata':{'path':str(ROOT)}},allow_errors=False).execute()
                    nbformat.write(n,path)
                    outcome=dict(notebook=path.relative_to(ROOT).as_posix(),code_cells=sum(c.cell_type=='code' for c in n.cells),errors=0)
                    results.append(outcome)
                    print(json.dumps(outcome),flush=True)
            finally:
                for k,v in old.items():
                    if v is None:os.environ.pop(k,None)
                    else:os.environ[k]=v
    return results


def main():
    REPORT.mkdir(parents=True,exist_ok=True)
    baseline=protected_hashes()
    manifest_path=REPORT/'source_manifest.json'
    if manifest_path.exists():
        previous=json.loads(manifest_path.read_text(encoding='utf-8'))
        assert previous==baseline,'기존 보존 목록과 파일이 달라졌습니다. 원인을 검토하세요.'
    else:manifest_path.write_text(json.dumps(baseline,ensure_ascii=False,indent=2),encoding='utf-8')
    notebooks()
    probes=original_probes()
    (REPORT/'original_execution_blockers.json').write_text(json.dumps(probes,ensure_ascii=False,indent=2),encoding='utf-8')
    outcomes=execute()
    assert baseline==protected_hashes(),'원본 또는 기존 서비스/분석 산출물이 변경되었습니다.'
    result=dict(python=platform.python_version(),platform=platform.system(),
                packages={p:importlib.metadata.version(p) for p in ('numpy','pandas','scipy','scikit-learn','seaborn','openpyxl','nbformat','nbclient','ipykernel','matplotlib')},
                notebooks=outcomes,protected_files=len(baseline),protected_files_unchanged=True,
                colab='not_run; local independent Jupyter kernels only',web_integration='not_implemented',model_serialization='not_performed')
    (REPORT/'execution.json').write_text(json.dumps(result,ensure_ascii=False,indent=2),encoding='utf-8')


if __name__=='__main__':main()
