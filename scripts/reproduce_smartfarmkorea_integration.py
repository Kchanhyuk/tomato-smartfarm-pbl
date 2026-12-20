"""5-4B 한 농가의 통합 재현·안전한 결합 계약·원본 보존/회귀 검증."""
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

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from src.smartfarmkorea.audit import sha256, json_write
from src.smartfarmkorea.integration_review import run_integration_review
from src.smartfarmkorea.integration_report import write_integration_report

PRIVATE = ROOT / 'reports/smartfarmkorea_private/integration_5_4B'
PUBLIC = ROOT / 'reports/smartfarmkorea_integration_validation.json'
NOTEBOOK = ROOT / 'notebooks/model_integration/05_environment_growth_integration.ipynb'
ALLOWED_DOCS = {'AGENTS.md', 'README.md', 'docs/ui_roadmap.md'}
OWN_FILES = {'src/smartfarmkorea/integration.py', 'src/smartfarmkorea/integration_review.py',
             'src/smartfarmkorea/integration_report.py', 'scripts/reproduce_smartfarmkorea_integration.py',
             'tests/smartfarmkorea_integration_checks.py', 'docs/smartfarmkorea_integration_guide.md',
             'reports/smartfarmkorea_integration_validation.md', 'reports/smartfarmkorea_integration_validation.json',
             'notebooks/model_integration/05_environment_growth_integration.ipynb'}


def git_bytes(args):
    env = os.environ.copy()
    env['GIT_OPTIONAL_LOCKS'] = '0'
    result = subprocess.run(['git', *args], cwd=ROOT, env=env, capture_output=True)
    return result.stdout if result.returncode == 0 else None


def baseline():
    path = PRIVATE / 'baseline.json'
    if path.exists():
        return json.loads(path.read_text(encoding='utf-8'))
    files = {}
    for directory in ('data', 'notebooks', 'models', 'src', 'tests', 'reports', 'docs', 'scripts', '.streamlit'):
        for p in (ROOT / directory).rglob('*'):
            if not p.is_file() or '__pycache__' in p.parts or '.ipynb_checkpoints' in p.parts or 'integration_5_4B' in p.parts:
                continue
            rel = p.relative_to(ROOT).as_posix()
            if rel not in OWN_FILES | ALLOWED_DOCS:
                files[rel] = sha256(p)
    for name in ('app.py', '.gitignore', 'requirements.txt', 'requirements-data-audit.txt', 'requirements-model-review.txt', 'requirements-model-storage.txt'):
        files[name] = sha256(ROOT / name)
    json_write(path, files)
    for args, name in [(['ls-files', '-z'], 'tracked_before.bin'), (['diff', '--cached', '--raw', '-z'], 'index_before.bin')]:
        state = git_bytes(args)
        if state is not None:
            (PRIVATE / name).write_bytes(state)
    return files


def preserve(files):
    changed = [p for p, expected in files.items() if not (ROOT / p).is_file() or sha256(ROOT / p) != expected]
    if changed:
        json_write(PRIVATE / 'unexpected_changes.json', changed)
        raise RuntimeError('보호 파일 변경: 비공개 unexpected_changes.json 확인')
    git_checked = True
    for args, name in [(['ls-files', '-z'], 'tracked_before.bin'), (['diff', '--cached', '--raw', '-z'], 'index_before.bin')]:
        state, prior = git_bytes(args), PRIVATE / name
        if state is None or not prior.exists():
            git_checked = False
        elif state != prior.read_bytes():
            raise RuntimeError('Git index 또는 추적 목록이 작업 시작 상태와 다릅니다.')
    flags = []
    def visit(obj):
        if isinstance(obj, dict):
            for k, v in obj.items():
                if k == 'service_use_allowed':
                    flags.append(v)
                visit(v)
        elif isinstance(obj, list):
            for v in obj:
                visit(v)
    for p in (ROOT / 'models').rglob('*.json'):
        visit(json.loads(p.read_text(encoding='utf-8')))
    if not flags or any(v is not False for v in flags):
        raise RuntimeError('모델 서비스 허용false 조건 위반')
    json_write(PRIVATE / 'hashes_after.json', {p: sha256(ROOT / p) for p in files})
    return dict(protected_files=len(files), preserved_unchanged=True,
                git_state_unchanged=True if git_checked else '미검증: Git 환경 없음', service_use_allowed_all_false=True)


def create_notebook():
    import nbformat as nbf
    if NOTEBOOK.exists():
        return
    nb = nbf.v4.new_notebook()
    nb.metadata.kernelspec = dict(display_name='Python 3', language='python', name='python3')
    nb.cells = [
        nbf.v4.new_markdown_cell('''# 5-4B 환경·생육 통합 과정 재현
목적: 기존 한 농가 CSV의 생성 절차를 재현하고, 미확인 주차 결합을 연구 후보로 구분한다.
출처: 스마트팜코리아 2024 토마토 환경/생육 XLSX, 공식 정의서, 5-4A 출처 manifest/공식 목록 스냅샷, 조원 CSV.
모델 학습·농가 추론·다른 농가 통합은 하지 않는다. 개별 관측 행을 노트북 출력에 표시하지 않는다.

Colab: 필요한 권한을 확인한 개인 Drive에 원본·models의 metadata·src·5-4A 비공개 캐시를 같은 구조로 준비한다. 필요하면 별도 셀에서 `%pip install -r /content/drive/MyDrive/smartfarm-data-science/requirements-data-audit.txt`를 실행한다. 아래 Drive 연결과 PROJECT_ROOT를 본인 환경에 맞춘다. 실제 Colab 직접 실행은 미검증이다.'''),
        nbf.v4.new_code_cell('''from pathlib import Path
import sys
MOUNT_GOOGLE_DRIVE = False
if MOUNT_GOOGLE_DRIVE:
    from google.colab import drive
    drive.mount('/content/drive')
PROJECT_ROOT = Path('/content/drive/MyDrive/smartfarm-data-science') if MOUNT_GOOGLE_DRIVE else None
if PROJECT_ROOT is None:
    PROJECT_ROOT = next((p for p in [Path.cwd(), *Path.cwd().parents] if (p/'src/smartfarmkorea/integration.py').exists()), None)
if PROJECT_ROOT is None:
    raise FileNotFoundError('프로젝트 루트를 지정하세요.')
sys.path.insert(0, str(PROJECT_ROOT))
from src.smartfarmkorea.audit import sha256
from src.smartfarmkorea.integration_review import run_integration_review
protected = [p for d in ('data', 'models', 'notebooks/team_models') for p in (PROJECT_ROOT/d).rglob('*') if p.is_file()]
before = {p: sha256(p) for p in protected}
print('원본/모델 보호 해시 준비 완료')'''),
        nbf.v4.new_markdown_cell('''## 재현과 연구 후보 생성
환경 첫 주차 제외+행순서 재현과 동일 주차 번호 가설을 별도 저장한다. 주차 정의가 미확인이므로 확정 결합은 차단된다. 단위는 원 mm 열을 유지하고 별도 cm 열로 변환하며 공급량은 환산하지 않는다. 개별 행 파일은 기존 Git 제외 경로의 notebook_run에만 저장한다.'''),
        nbf.v4.new_code_cell('''private = PROJECT_ROOT/'reports/smartfarmkorea_private/integration_5_4B/notebook_run'
summary = run_integration_review(PROJECT_ROOT, private)
print({k: summary[k] for k in ('growth_rows','environment_rows','mismatch_rows','mismatch_cells','confirmed_status','confirmed_rows')})'''),
        nbf.v4.new_markdown_cell('''## 실행 결과와 해석
아래 표는 집계/검토 상태이다. 재현이 일치해도 실제 작성 코드나 올바른 결합 방식이 확정된 것은 아니다. 환경 날짜·주차 경계/집계 기간·시간대가 없어 미래 예측 누출 부재를 검증할 수 없다. 공급량 기준과 실제 수확 정답도 미확인이다.'''),
        nbf.v4.new_code_cell('''import pandas as pd
from IPython.display import display
display(pd.DataFrame([{k:v for k,v in summary[name].items() if k in ('mode','output_rows','existing_rows_compared','environmental_equal_rows','environmental_different_rows','environment_different_cells')} for name in ('row_order_without_trimming','row_order_reproduction','week_number_candidate')]))
display(pd.DataFrame(summary['model_input_reviews']['research_week_number_candidate']['variables']))'''),
        nbf.v4.new_markdown_cell('''## 검증과 한계
기존 CSV 전체 수치/결측 재현, 4행·36개 값 차이, 후보/확정 상태 분리 및 원본 해시 보존을 점검한다. 단위와0의 의미를 임의 확정하지 않고 농가 정확도·MAE/RMSE/R²를 계산하지 않는다. 전체102개+신규 회귀 테스트는 로컬 저장소에서 `python scripts/reproduce_smartfarmkorea_integration.py --validate`로 별도 실행한다. 센서 원자료·실제 Colab/브라우저·현장 성능은 미검증이다.'''),
        nbf.v4.new_code_cell('''assert summary['row_order_reproduction']['all_columns_equal_rows'] == 37
assert summary['mismatch_rows'] == 4 and summary['mismatch_cells'] == 36
assert summary['confirmed_rows'] == 0 and not summary['service_use_allowed']
assert before == {p: sha256(p) for p in protected}
print('재현/후보 구분과 보호 해시 검증 통과. 최종 통합/농가 성능 검증은 아님.')''')]
    nbf.validate(nb)
    nbf.write(nb, NOTEBOOK)


def execute_notebook():
    import nbformat
    from nbclient import NotebookClient
    with tempfile.TemporaryDirectory(prefix='sfk-integration-kernel-') as folder:
        tmp = Path(folder)
        kernel = tmp / 'kernels/integration_review'
        kernel.mkdir(parents=True)
        (kernel / 'kernel.json').write_text(json.dumps(dict(argv=[sys.executable, '-m', 'ipykernel_launcher', '-f', '{connection_file}'],
            display_name='Integration Review', language='python')), encoding='utf-8')
        env = {'JUPYTER_PATH': str(tmp), 'JUPYTER_RUNTIME_DIR': str(tmp/'runtime'),
               'JUPYTER_CONFIG_DIR': str(tmp/'config'), 'IPYTHONDIR': str(tmp/'ipython')}
        previous = {k: os.environ.get(k) for k in env}
        os.environ.update(env)
        try:
            nb = nbformat.read(NOTEBOOK, as_version=4)
            NotebookClient(nb, timeout=180, kernel_name='integration_review', allow_errors=False,
                           resources={'metadata': {'path': str(ROOT)}}).execute()
            nbformat.write(nb, NOTEBOOK)
            return dict(local_executed=True, code_cells=sum(c.cell_type == 'code' for c in nb.cells), errors=0, colab_executed=False)
        finally:
            for k, v in previous.items():
                if v is None:
                    os.environ.pop(k, None)
                else:
                    os.environ[k] = v


def run_tests():
    names = ['test_benchmark', 'web_checks', 'dashboard_checks', 'visualization_checks', 'input_checks',
             'model_review_checks', 'model_artifact_checks', 'new_team_data_checks', 'smartfarmkorea_checks',
             'smartfarmkorea_integration_checks']
    results, logs = [], []
    for name in names:
        output = io.StringIO()
        with contextlib.redirect_stdout(output), contextlib.redirect_stderr(output):
            suite = unittest.defaultTestLoader.loadTestsFromName('tests.' + name)
            r = unittest.TextTestRunner(stream=output, verbosity=2).run(suite)
        row = dict(suite=name, tests=r.testsRun, failures=len(r.failures), errors=len(r.errors), skipped=len(r.skipped), passed=r.wasSuccessful())
        results.append(row)
        logs.append(name + '\n' + output.getvalue())
        print(json.dumps(row), flush=True)
    (PRIVATE / 'tests.log').write_text('\n'.join(logs), encoding='utf-8')
    return results


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--validate', action='store_true')
    parser.add_argument('--execute-notebook', action='store_true')
    args = parser.parse_args()
    PRIVATE.mkdir(parents=True, exist_ok=True)
    files = baseline()
    preserve(files)
    create_notebook()
    summary = run_integration_review(ROOT, PRIVATE)
    validation = dict(stage='5-4B', version='sfk_integration_review_v1', python=platform.python_version(),
                      tests=[], notebook_execution='미실행', regression_tests_use_reference_refit=args.validate,
                      **preserve(files))
    if args.execute_notebook:
        validation['notebook_execution'] = execute_notebook()
    json_write(PUBLIC, dict(summary=summary, validation=validation))
    write_integration_report(ROOT, summary, validation)
    if args.validate:
        validation['tests'] = run_tests()
    validation.update(preserve(files))
    json_write(PRIVATE / 'artifacts.json', {p.relative_to(PRIVATE).as_posix():sha256(p)
               for p in PRIVATE.rglob('*') if p.is_file() and p.name not in ('artifacts.json', 'baseline.json', 'hashes_after.json')})
    validation['code_sha256'] = {p:sha256(ROOT/p) for p in sorted(OWN_FILES) if p.endswith('.py')}
    json_write(PUBLIC, dict(summary=summary, validation=validation))
    write_integration_report(ROOT, summary, validation)
    if args.validate and (sum(r['tests'] for r in validation['tests'][:-1]) != 102 or
                          not all(r['passed'] and not r['skipped'] for r in validation['tests'])):
        raise RuntimeError('회귀 검증 실패: 비공개 tests.log 확인')
    print(json.dumps(dict(stage='5-4B', replay_rows=summary['row_order_reproduction']['output_rows'],
          candidate_rows=summary['week_number_candidate']['output_rows'], confirmed_rows=summary['confirmed_rows'],
          mismatch_rows=summary['mismatch_rows'], preserved=validation['preserved_unchanged']), ensure_ascii=False))


if __name__ == '__main__':
    with tempfile.TemporaryDirectory(prefix='sfk-integration-mpl-') as tmp:
        previous = os.environ.get('MPLCONFIGDIR')
        os.environ['MPLCONFIGDIR'] = tmp
        try:
            main()
        finally:
            if previous is None:
                os.environ.pop('MPLCONFIGDIR', None)
            else:
                os.environ['MPLCONFIGDIR'] = previous
