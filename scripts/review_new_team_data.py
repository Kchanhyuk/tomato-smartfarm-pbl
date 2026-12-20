"""5-4 보완 검토. 원본/가중치 보존, 제한된 노트북 재현, 단위 점검, 문서 텍스트/출처 추출."""
from pathlib import Path
import argparse
import json
import os
import shutil
import sys
import tempfile
import io
import unittest
import subprocess

import nbformat
from nbclient import NotebookClient

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from src.artifacts.build import write_json
from src.artifacts.runtime import file_hash,verified_file
from src.artifacts.team_data_review import (inventory,farm_quality,notebook_versions,range_review,
    extract_hwpx,resolve_source,TEAM_DOCUMENTS,replay_incoming_notebook,conditional_research_comparison)
from src.artifacts.team_data_metadata import append_review_metadata

REPORT=ROOT/'reports/new_team_data'
PRIVATE=ROOT/'reports/new_team_data_private'
NOTEBOOK=ROOT/'notebooks/model_integration/04_yield_new_team_data_review.ipynb'


def snapshot():
    paths=[]
    for directory in ('data','notebooks','src','tests','reports','models'):
        for p in (ROOT/directory).rglob('*'):
            if not p.is_file() or '__pycache__' in p.parts or '.ipynb_checkpoints' in p.parts:continue
            if 'new_team_data' in p.parts or 'new_team_data_private' in p.parts:continue
            if p==NOTEBOOK or p in (ROOT/'reports/new_team_data_validation.md',ROOT/'reports/model_reproducibility.md'):continue
            # metadata/catelog는 이 단계에서 이력 보존 후 갱신. 실제 가중치/표/기존 평가는 보호.
            if 'models' in p.parts and (p.name in ('metadata.json','artifact_manifest.json') or 'history' in p.parts or 'reviews' in p.parts):continue
            paths.append(p)
    paths.extend(ROOT/p for p in ['app.py','requirements.txt','requirements-model-review.txt','requirements-model-storage.txt',*TEAM_DOCUMENTS])
    return {p.relative_to(ROOT).as_posix():file_hash(p) for p in paths}


def document_review():
    catalog=json.loads((ROOT/'docs/knowledge_base/team_document_sources.json').read_text(encoding='utf-8'))
    documents=[]
    sources=[]
    for i,relative in enumerate(TEAM_DOCUMENTS,1):
        path=resolve_source(ROOT,relative)
        doc_id=f'D{i}'
        extracted=extract_hwpx(path)
        write_json(PRIVATE/'hwpx_texts'/f'{doc_id}.json',extracted)
        (PRIVATE/'hwpx_texts'/f'{doc_id}.txt').write_text('\n'.join(p['locator']+'\t'+p['text'] for p in extracted['paragraphs']),encoding='utf-8')
        for reference in extracted['references']:
            key=doc_id+':'+reference['reference']
            match=catalog['verified_matches'].get(key)
            sources.append(dict(document_id=doc_id,source_file=relative,**{
                **reference,'external_match':match,
                'verification':match['verification'] if match else '정확한 URL/판본/페이지 또는 이미지 라이선스 대조 미완료'}))
        arbitrary=[dict(locator=p['locator'],text=p['text']) for p in extracted['paragraphs'] if '임의로' in p['text']]
        documents.append(dict(document_id=doc_id,path=relative,sha256=extracted['source_sha256'],
                              paragraphs=len(extracted['paragraphs']),references=len(extracted['references']),
                              source_kind='team_compilation_with_references' if i==1 else 'team_case_analysis_and_exploratory_thresholds',
                              official_rda_publication=False,layout_images_verified=False,
                              arbitrary_threshold_declarations=arbitrary,case_raw_data_reproduced=False))
    write_json(REPORT/'document_index.json',dict(documents=documents,source_index=sources,
                review_scope='본문/표 텍스트와 참고문헌. 원 데이터/그림/페이지 배치/전체 임계치 검증은 아님',rules_implemented=False))
    return documents


def make_notebook():
    n=nbformat.v4.new_notebook(metadata={'kernelspec':{'name':'python3','display_name':'Python 3'},'language_info':{'name':'python'}})
    n.cells=[nbformat.v4.new_markdown_cell('''# 신규 수확량 노트북과 농가 CSV 단위 검토 — 5-4 보완

원본 두 노트북/CSV는 보존한다. 이 수정본은 개별 농가 자료를 처리하므로 Git 제외 대상으로 관리한다. 공유 권한 확인 전 공개/커밋하지 않는다.

데이터 출처는 조원이 전달한 `시설원예_2.csv`와 농촌진흥청 기준표다. 실제 수확량 정답이 없고 공급량 단위/대상·생산량 기간/면적이 미확인이다. 아래 비교 합계는 조건부 연구 수치이며 주별/누적 수확량 kg 또는 예측 정확도가 아니다.

Colab에서는 권한 있는 개인 Drive에 프로젝트 구조(data/, src/, models/, 원본/수정 노트북, requirements)를 유지한다. 필요한 패키지는 `%pip install -r requirements.txt -r requirements-model-storage.txt`로 준비한다. 저장 모델과 패키지 버전이 다르면 동일 환경을 사용하거나 해당 환경에서 내부 모델을 생성한 뒤 검토한다. 모델을 자동 재학습하지 않는다. 실제 Colab 실행은 미검증이다.'''),
    nbformat.v4.new_code_cell('''from pathlib import Path
import os,sys,json
MOUNT_GOOGLE_DRIVE=False
PROJECT_ROOT=Path(os.environ.get('SMARTFARM_PROJECT_ROOT',Path.cwd()))
if MOUNT_GOOGLE_DRIVE:
    from google.colab import drive
    drive.mount('/content/drive')
    PROJECT_ROOT=Path('/content/drive/MyDrive/smartfarm-data-science')
if not (PROJECT_ROOT/'src/benchmark.py').exists():
    PROJECT_ROOT=next((p for p in [Path.cwd(),*Path.cwd().parents] if (p/'src/benchmark.py').exists()),PROJECT_ROOT)
if not (PROJECT_ROOT/'src/benchmark.py').exists():raise FileNotFoundError('PROJECT_ROOT를 프로젝트 루트로 설정하세요.')
sys.path.insert(0,str(PROJECT_ROOT))
import pandas as pd
from IPython.display import display
from src.artifacts.team_data_review import (farm_quality,replay_incoming_notebook,notebook_versions,
                                           conditional_research_comparison,range_review,convert_growth_units)
'''),
    nbformat.v4.new_markdown_cell('''## 신규 원본의 수치 셀 재현
파일 접근 경로와 선택 폰트 설치/표시만 조정하고 17개 코드 셀을 빈 namespace에서 실행한다. 원본의 잘못된 단위/내부온도 매핑은 이 재현에서만 관찰하며 수정 입력 처리로 승계하지 않는다. 잘못된 kg 표/그림은 표시하지 않는다. 아래 CV는 농가 자료가 아닌 기준표 평가다.'''),
    nbformat.v4.new_code_cell('''replay,_private_console=replay_incoming_notebook(PROJECT_ROOT)
versions=notebook_versions(PROJECT_ROOT)
display(replay)
display({k:versions[k] for k in ['previous','incoming','changed_cells','corrected_review_version']})
'''),
    nbformat.v4.new_markdown_cell('''## 원 데이터 품질과 중복 없는 단위 변환
원 mm 열에서 생장길이/화방높이를 cm로 만든다. 줄기직경은 mm를 유지한다. 0과 날짜 없는 행은 보존/분리하며 임의 결합하지 않는다. 후보 30행은 담당자 화방높이 0 제외 규칙을 재현하기 위한 구분이고 0의 의미를 확정한 것이 아니다.'''),
    nbformat.v4.new_code_cell('''quality,prepared=farm_quality(PROJECT_ROOT)
display({k:v for k,v in quality.items() if k!='variables'})
display(pd.DataFrame(quality['variables']).T)
again=convert_growth_units(prepared)
pd.testing.assert_frame_equal(prepared,again)
display(range_review(PROJECT_ROOT,prepared))
'''),
    nbformat.v4.new_markdown_cell('''## 조건부 연구 수치 비교
기본 상태에서는 단위 미확인 공급량 때문에 비교를 보류한다. 아래 두 번째 호출만 수신 원본의 계산 차이를 분석하려고 공급량 원 수치를 학습 스케일로 넣는 가정을 명시한다. 실제 급액량 변수로 매핑한 것이 아니다. 학습 범위 밖 값을 자르지 않으며 정답 없는 농가 MAE/RMSE/R²를 계산하지 않는다.'''),
    nbformat.v4.new_code_cell('''blocked,_=conditional_research_comparison(PROJECT_ROOT,prepared)
assert blocked['status']=='blocked_unconfirmed_supply_unit'
comparison,_private_predictions=conditional_research_comparison(PROJECT_ROOT,prepared,assume_supply_scale=True)
display(comparison)
assert replay['model_retraining_required'] is False
assert not comparison['service_use_allowed']
'''),
    nbformat.v4.new_markdown_cell('''## 해석과 한계
같은 124개 기준 행·동일 LinearRegression/3변수/무작위 KFold라서 CV 결과가 같다. 잘못된 mm 화방높이 입력과 cm 수정의 합계 차이는 기존 높이 계수×단위 차이로 설명된다. 생장길이는 최종 모델 입력이 아니지만 별도로 단위를 바로잡았다. 모델 가중치 재생성은 필요 없으며 입력 검토 버전과 메타데이터만 구분한다.

시설/작물·단위/기간·0/결측 기록·현장 정답·동일 시점의 환경 기록이 더 필요하다. 문서의 방울토마토/다른 온실 사례는 이 CSV에 결합하지 않는다. 서비스/RAG/위험 규칙을 실행하지 않는다. 확인 방법과 정리: reports/new_team_data_validation.md.''')]
    nbformat.validate(n)
    nbformat.write(n,NOTEBOOK)


def execute_notebook():
    with tempfile.TemporaryDirectory(prefix='new-team-review-kernel-') as tmp:
        tmp=Path(tmp)
        k=tmp/'kernels/team_review'
        k.mkdir(parents=True)
        (k/'kernel.json').write_text(json.dumps({'argv':[sys.executable,'-m','ipykernel_launcher','-f','{connection_file}'],'display_name':'Team Review','language':'python'}),encoding='utf-8')
        env={'JUPYTER_PATH':str(tmp),'JUPYTER_RUNTIME_DIR':str(tmp/'runtime'),'JUPYTER_CONFIG_DIR':str(tmp/'config'),
             'IPYTHONDIR':str(tmp/'ipython'),'MPLCONFIGDIR':str(tmp/'matplotlib')}
        old={k:os.environ.get(k) for k in env};os.environ.update(env)
        try:
            n=nbformat.read(NOTEBOOK,as_version=4)
            NotebookClient(n,timeout=360,kernel_name='team_review',resources={'metadata':{'path':str(ROOT)}},allow_errors=False).execute()
            nbformat.write(n,NOTEBOOK)
            return dict(path=NOTEBOOK.relative_to(ROOT).as_posix(),code_cells=sum(c.cell_type=='code' for c in n.cells),errors=0,colab='not_run')
        finally:
            for k,v in old.items():
                if v is None:os.environ.pop(k,None)
                else:os.environ[k]=v


def validate():
    specs=[('benchmark',None),('web','tests.web_checks'),('dashboard','tests.dashboard_checks'),
           ('visualization','tests.visualization_checks'),('input','tests.input_checks'),('audit','tests.model_review_checks'),
           ('artifacts','tests.model_artifact_checks'),('new_team_data','tests.new_team_data_checks')]
    results=[];logs=[]
    for name,module in specs:
        suite=(unittest.defaultTestLoader.loadTestsFromName(module) if module else
               unittest.defaultTestLoader.discover(str(ROOT/'tests'),pattern='test_*.py',top_level_dir=str(ROOT)))
        output=io.StringIO();r=unittest.TextTestRunner(stream=output,verbosity=2).run(suite)
        result=dict(suite=name,tests=r.testsRun,failures=len(r.failures),errors=len(r.errors),skipped=len(r.skipped),passed=r.wasSuccessful())
        results.append(result);logs.append(name+'\n'+output.getvalue());print(json.dumps(result),flush=True)
    write_json(REPORT/'test_results.json',results)
    (REPORT/'test_results.txt').write_text('\n'.join(logs),encoding='utf-8')
    if sum(r['tests'] for r in results[:-1])!=73 or not all(r['passed'] and not r['skipped'] for r in results):
        raise RuntimeError('검증 실패: reports/new_team_data/test_results.txt 확인')
    return results


def main():
    parser=argparse.ArgumentParser(description=__doc__);parser.add_argument('--validate',action='store_true');args=parser.parse_args()
    REPORT.mkdir(parents=True,exist_ok=True);PRIVATE.mkdir(parents=True,exist_ok=True)
    staged_before=subprocess.run(['git','diff','--cached','--raw','-z'],cwd=ROOT,check=True,capture_output=True).stdout
    before=snapshot()
    write_json(REPORT/'preserved_files.json',before)
    old_report=REPORT/'history/model_reproducibility_before_supplement.md'
    if not old_report.exists():
        old_report.parent.mkdir(parents=True,exist_ok=True);shutil.copyfile(ROOT/'reports/model_reproducibility.md',old_report)
    sources=inventory(ROOT)
    quality,prepared=farm_quality(ROOT)
    prepared.to_csv(PRIVATE/'converted_growth.csv',index=False,encoding='utf-8-sig')
    prepared[prepared.date_missing].to_csv(PRIVATE/'undated_rows_separate.csv',index=False,encoding='utf-8-sig')
    versions=notebook_versions(ROOT)
    replay,console=replay_incoming_notebook(ROOT)
    (PRIVATE/'incoming_replay_console.txt').write_text(console,encoding='utf-8')
    comparison,rows=conditional_research_comparison(ROOT,prepared,assume_supply_scale=True)
    rows.to_csv(PRIVATE/'conditional_research_comparison_rows.csv',index=False,encoding='utf-8-sig')
    docs=document_review()
    make_notebook();notebook=execute_notebook()
    summary=dict(inventory=sources,quality=quality,notebook_versions=versions,replay=replay,
                 conditional_comparison=comparison,documents=docs,notebook_execution=notebook,
                 review_code_files=[dict(path=p.relative_to(ROOT).as_posix(),sha256=file_hash(p)) for p in
                    [ROOT/'src/artifacts/team_data_review.py',ROOT/'src/artifacts/team_data_metadata.py',
                     ROOT/'scripts/review_new_team_data.py',ROOT/'docs/knowledge_base/team_document_sources.json',NOTEBOOK]],
                 source_csv_unchanged=file_hash(resolve_source(ROOT,'data/team_data/model_2/시설원예_2.csv'))==sources[1]['sha256'],
                 sharing_permission='not_verified',raw_sources_already_tracked=all(s['git']['tracked'] for s in sources),
                 git_index_changed=False,web_integration=False,rules_implemented=False)
    write_json(REPORT/'summary.json',summary)
    summary['metadata_update']=append_review_metadata(ROOT,summary)
    write_json(REPORT/'summary.json',summary)
    if args.validate:summary['tests']=validate()
    after=snapshot()
    if before!=after:raise RuntimeError('보존 대상 원본/기존 코드/검증/가중치가 변경되었습니다.')
    staged_after=subprocess.run(['git','diff','--cached','--raw','-z'],cwd=ROOT,check=True,capture_output=True).stdout
    if staged_before!=staged_after:raise RuntimeError('Git의 staged 변경 상태가 달라졌습니다. 원인을 확인하세요.')
    summary['git_staged_state_unchanged']=True
    summary.update(preserved_files=len(before),preserved_unchanged=True)
    write_json(REPORT/'summary.json',summary)
    print(json.dumps(dict(replayed_code_cells=len(replay['executed_cells']),raw_sum=comparison['raw_mm_sum'],
                          corrected_sum=comparison['corrected_cm_sum'],model_retrained=False,preserved=len(before)),ensure_ascii=False),flush=True)


if __name__=='__main__':
    with tempfile.TemporaryDirectory(prefix='new-team-matplotlib-') as tmp:
        old=os.environ.get('MPLCONFIGDIR');os.environ['MPLCONFIGDIR']=tmp
        try:main()
        finally:
            if old is None:os.environ.pop('MPLCONFIGDIR',None)
            else:os.environ['MPLCONFIGDIR']=old
