"""5-4B 확장/5-4C 재현: 원본 보존, 다중 집계 가설, 과거 기간 통합, 실제 EDA."""
from pathlib import Path
import argparse
import contextlib
import io
import json
import os
import platform
import subprocess
import sys
import tempfile
import unittest
from importlib.metadata import version

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from src.smartfarmkorea.audit import sha256
from src.smartfarmkorea.multiscale_workflow import run_analysis,write_json
from src.smartfarmkorea.multiscale_reporting import write_reports
from src.smartfarmkorea.multiscale_notebooks import create_notebooks

PRIVATE=ROOT/'reports/smartfarmkorea_private/multiscale_5_4C'
PUBLIC=ROOT/'reports/smartfarmkorea_multiscale_execution.json'
OWN_NAMES={'multiscale.py','farm_analysis.py','farm_plots.py','multiscale_workflow.py','multiscale_reporting.py','multiscale_notebooks.py',
           'analyze_smartfarmkorea_multiscale.py','smartfarmkorea_multiscale_checks.py','farm_data_processing_guide.md',
           'smartfarmkorea_multiscale_validation.md','actual_farm_data_analysis.md','smartfarmkorea_multiscale_execution.json'}
ALLOWED={'AGENTS.md','README.md','docs/ui_roadmap.md','docs/model_integration_guide.md'}
RUN_GIT_STATE={}


def git(args):
    env=os.environ.copy();env['GIT_OPTIONAL_LOCKS']='0'
    p=subprocess.run(['git',*args],cwd=ROOT,capture_output=True,env=env)
    return p.stdout if p.returncode==0 else None


def baseline():
    path=PRIVATE/'baseline.json'
    if path.exists():return json.loads(path.read_text(encoding='utf-8'))
    files={}
    for directory in ('data','models','notebooks','src','scripts','tests','reports','docs','.streamlit'):
        for p in (ROOT/directory).rglob('*'):
            if p.is_file() and '__pycache__' not in p.parts and '.ipynb_checkpoints' not in p.parts and 'multiscale_5_4C' not in p.parts:
                relative=p.relative_to(ROOT).as_posix()
                if relative not in ALLOWED and p.name not in OWN_NAMES:files[relative]=sha256(p)
    for name in ('app.py','.gitignore','requirements.txt','requirements-data-audit.txt','requirements-model-review.txt','requirements-model-storage.txt'):
        files[name]=sha256(ROOT/name)
    write_json(path,files)
    for args,name in [(['ls-files','-z'],'tracked_before.bin'),(['ls-files','--stage','-z'],'index_before.bin')]:
        state=git(args)
        if state is not None:(PRIVATE/name).write_bytes(state)
    return files


def preserve(files):
    changed=[p for p,h in files.items() if not (ROOT/p).is_file() or sha256(ROOT/p)!=h]
    if changed:
        write_json(PRIVATE/'unexpected_changes.json',changed)
        raise RuntimeError('보호 파일 변경. 비공개 unexpected_changes.json 확인')
    checked=True
    for args,name in [(['ls-files','-z'],'tracked_before.bin'),(['ls-files','--stage','-z'],'index_before.bin')]:
        state=git(args);path=PRIVATE/name
        prior=RUN_GIT_STATE.get(name,path.read_bytes() if path.exists() else None)
        if state is None or prior is None:checked=False
        elif state!=prior:raise RuntimeError('Git index/추적 상태가 실행 시작과 다릅니다.')
    flags=[]
    def visit(obj):
        if isinstance(obj,dict):
            for k,v in obj.items():
                if k=='service_use_allowed':flags.append(v)
                visit(v)
        elif isinstance(obj,list):
            for v in obj:visit(v)
    for path in (ROOT/'models').rglob('*.json'):visit(json.loads(path.read_text(encoding='utf-8')))
    if not flags or any(v is not False for v in flags):raise RuntimeError('모델 서비스 허용 상태 위반')
    maintenance=PRIVATE/'test_maintenance.json'
    if maintenance.exists():
        m=json.loads(maintenance.read_text(encoding='utf-8'))
        if sha256(ROOT/m['file'])!=m['after_sha256'] or sha256(PRIVATE/'history/smartfarmkorea_integration_checks_before_run_scoped_git.py')!=m['before_sha256']:
            raise RuntimeError('명시적인 테스트 정비 이력과 실제 해시가 다릅니다.')
    write_json(PRIVATE/'hashes_after.json',{p:sha256(ROOT/p) for p in files})
    return dict(protected_files=len(files),preserved_unchanged=True,git_state_unchanged=True if checked else '미검증: Git 없음',
                service_use_allowed_all_false=True,test_maintenance_files=1 if maintenance.exists() else 0)


def execute_notebooks(paths):
    import nbformat
    from nbclient import NotebookClient
    results=[]
    for path in paths:
        with tempfile.TemporaryDirectory(prefix='farm-analysis-kernel-') as directory:
            tmp=Path(directory);kernel=tmp/'kernels/farm_analysis';kernel.mkdir(parents=True)
            (kernel/'kernel.json').write_text(json.dumps(dict(argv=[sys.executable,'-m','ipykernel_launcher','-f','{connection_file}'],
                display_name='Farm Analysis',language='python')),encoding='utf-8')
            env={'JUPYTER_PATH':str(tmp),'JUPYTER_RUNTIME_DIR':str(tmp/'runtime'),
                 'JUPYTER_CONFIG_DIR':str(tmp/'config'),'IPYTHONDIR':str(tmp/'ipython')}
            old={k:os.environ.get(k) for k in env};os.environ.update(env)
            try:
                nb=nbformat.read(path,as_version=4)
                print('노트북 실행 시작: '+path.name,flush=True)
                client=NotebookClient(nb,timeout=900,kernel_name='farm_analysis',allow_errors=False,
                                     resources={'metadata':{'path':str(ROOT)}})
                client.on_cell_executed=lambda cell_index,**kwargs: print(f'노트북 셀 완료: {cell_index}',flush=True)
                client.execute();nbformat.write(nb,path)
                results.append(dict(name=path.name,local_executed=True,code_cells=sum(c.cell_type=='code' for c in nb.cells),errors=0,colab_executed=False))
            finally:
                for k,v in old.items():
                    if v is None:os.environ.pop(k,None)
                    else:os.environ[k]=v
    return results


def run_tests():
    modules=['test_benchmark','web_checks','dashboard_checks','visualization_checks','input_checks',
             'model_review_checks','model_artifact_checks','new_team_data_checks','smartfarmkorea_checks',
             'smartfarmkorea_integration_checks','smartfarmkorea_multiscale_checks']
    records=[];logs=[]
    for module in modules:
        stream=io.StringIO()
        with contextlib.redirect_stdout(stream),contextlib.redirect_stderr(stream):
            suite=unittest.defaultTestLoader.loadTestsFromName('tests.'+module)
            result=unittest.TextTestRunner(stream=stream,verbosity=2).run(suite)
        record=dict(suite=module,tests=result.testsRun,failures=len(result.failures),errors=len(result.errors),skipped=len(result.skipped),passed=result.wasSuccessful())
        records.append(record);logs.append(module+'\n'+stream.getvalue());print(json.dumps(record),flush=True)
    (PRIVATE/'tests.log').write_text('\n'.join(logs),encoding='utf-8')
    return records


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--validate',action='store_true');parser.add_argument('--execute-notebooks',action='store_true')
    parser.add_argument('--validate-only',action='store_true',help='원본/기존 산출물 해시를 확인하고 테스트만 재실행. 분석/그림은 재생성하지 않음')
    args=parser.parse_args();PRIVATE.mkdir(parents=True,exist_ok=True)
    for command,name in [(['ls-files','-z'],'tracked_before.bin'),(['ls-files','--stage','-z'],'index_before.bin')]:
        RUN_GIT_STATE[name]=git(command)
    files=baseline();preserve(files)
    previous={}
    if args.validate_only:
        if not PUBLIC.exists() or not (PRIVATE/'artifact_manifest.json').exists():
            raise RuntimeError('먼저 전체 분석을 실행하세요.')
        previous=json.loads(PUBLIC.read_text(encoding='utf-8'))['validation']
        manifest=json.loads((PRIVATE/'artifact_manifest.json').read_text(encoding='utf-8'))
        verified=0
        for relative,expected in manifest.items():
            p=PRIVATE/relative
            if p.suffix in ('.csv','.png','.ipynb') or p.name in ('analysis_summary.json','model_readiness.json','benchmark_readiness.json','sources.json','figure_index.json'):
                if not p.exists() or sha256(p)!=expected:raise RuntimeError('기존 분석 산출물이 달라졌습니다. 전체 재분석이 필요합니다.')
                verified+=1
        summary=json.loads((PRIVATE/'analysis_summary.json').read_text(encoding='utf-8'))
    else:
        summary=run_analysis(ROOT,PRIVATE,create_plots=True)
    paths=create_notebooks(ROOT,PRIVATE)
    validation=dict(stage='5-4B_extension_5-4C',python=platform.python_version(),
        packages={p:version(p) for p in ('pandas','numpy','openpyxl','matplotlib','nbclient')},
        tests=[],notebook_execution=previous.get('notebook_execution','미실행'),new_farm_model_training=False,new_farm_model_inference=False,
        validation_mode='existing_artifact_tests_only' if args.validate_only else 'full_analysis',
        reused_analysis_artifacts=verified if args.validate_only else 0,
        notebook_execution_from_previous_full_run=bool(args.validate_only and not args.execute_notebooks),
        actual_colab_verified=False,regression_tests_include_reference_refit=args.validate or args.validate_only,**preserve(files))
    if args.execute_notebooks:validation['notebook_execution']=execute_notebooks(paths)
    # 공개에는 원시 값/농가별 기간표/그림/실제 식별키를 내보내지 않는다.
    public_summary={k:summary[k] for k in ('stage','farms','plastic_farms','glass_farms','new_hour_daily_files',
        'hourly_records','daily_records','invalid_timestamps','duplicate_timestamps','absent_hourly_records',
        'primary_7d_rows','official_integrated_rows','figures','benchmark_selected_rows','service_use_allowed','assumptions')}
    write_json(PUBLIC,dict(summary=public_summary,validation=validation))
    write_reports(ROOT,PRIVATE,summary,validation)
    if args.validate or args.validate_only:validation['tests']=run_tests()
    validation.update(preserve(files))
    code=[p for directory in ('src/smartfarmkorea','scripts','tests') for p in (ROOT/directory).glob('*.py') if p.name in OWN_NAMES or p.name=='smartfarmkorea_integration_checks.py']
    validation['code_sha256']={p.relative_to(ROOT).as_posix():sha256(p) for p in code}
    write_json(PRIVATE/'artifact_manifest.json',{p.relative_to(PRIVATE).as_posix():sha256(p)
        for p in PRIVATE.rglob('*') if p.is_file() and p.name!='artifact_manifest.json' and 'mpl_cache' not in p.parts})
    write_json(PUBLIC,dict(summary=public_summary,validation=validation));write_reports(ROOT,PRIVATE,summary,validation)
    if (args.validate or args.validate_only) and (sum(t['tests'] for t in validation['tests'][:-1])!=128 or not all(t['passed'] and not t['skipped'] for t in validation['tests'])):
        raise RuntimeError('기존128개/신규 검증 실패: 비공개 tests.log 확인')
    print(json.dumps(dict(rows=summary['primary_7d_rows'],figures=summary['figures'],protected=len(files),service_use_allowed=False),ensure_ascii=False),flush=True)


if __name__=='__main__':
    with tempfile.TemporaryDirectory(prefix='farm-analysis-mpl-') as directory:
        old=os.environ.get('MPLCONFIGDIR');os.environ['MPLCONFIGDIR']=directory
        try:main()
        finally:
            if old is None:os.environ.pop('MPLCONFIGDIR',None)
            else:os.environ['MPLCONFIGDIR']=old
