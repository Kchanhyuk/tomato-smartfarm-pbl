"""5-4A 읽기 전용 감사/85개 기존 회귀 검증. 데이터 교체·학습·UI 연결 없음."""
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

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from src.smartfarmkorea.audit import execute_audit, sha256, json_write
from src.smartfarmkorea.report import write_report

PRIVATE = ROOT / 'reports/smartfarmkorea_private'
PUBLIC = ROOT / 'reports/smartfarmkorea_validation.json'
ALLOWED_DOCS = {'docs/ui_roadmap.md', 'docs/model_integration_guide.md', 'README.md', 'AGENTS.md'}


def establish_baseline():
    path = PRIVATE / 'baseline.json'
    if path.exists():
        return json.loads(path.read_text(encoding='utf-8'))
    files = {}
    for directory in ('data', 'notebooks', 'models', 'src', 'tests', 'reports', 'docs', '.streamlit'):
        for p in (ROOT / directory).rglob('*'):
            if not p.is_file() or '__pycache__' in p.parts or '.ipynb_checkpoints' in p.parts:
                continue
            relative = p.relative_to(ROOT).as_posix()
            if ('smartfarmkorea' in p.parts and directory == 'src') or 'smartfarmkorea_private' in p.parts:
                continue
            if relative in ALLOWED_DOCS or p.name.startswith('smartfarmkorea_') or relative == 'docs/smartfarmkorea_data_guide.md':
                continue
            files[relative] = sha256(p)
    for name in ('app.py', 'requirements.txt', 'requirements-model-review.txt', 'requirements-model-storage.txt'):
        files[name] = sha256(ROOT / name)
    json_write(path, files)
    return files


def preservation(baseline, staged):
    changed = [p for p, expected in baseline.items() if not (ROOT / p).is_file() or sha256(ROOT / p) != expected]
    if changed:
        json_write(PRIVATE / 'unexpected_changes.json', changed)
        raise RuntimeError('보호 파일이 변경됐습니다. 비공개 unexpected_changes.json을 확인하세요.')
    staged_after = subprocess.run(['git', 'diff', '--cached', '--raw', '-z'], cwd=ROOT, capture_output=True, check=True).stdout
    if staged_after != staged:
        raise RuntimeError('Git staged 변경 상태가 달라졌습니다.')
    # 모델은 읽기/학습하지 않고 기존 metadata의 서비스 허용 플래그만 검사한다.
    flags = []
    def visit(node):
        if isinstance(node, dict):
            for key, value in node.items():
                if key == 'service_use_allowed':
                    flags.append(value)
                visit(value)
        elif isinstance(node, list):
            for v in node:
                visit(v)
    for p in (ROOT / 'models').rglob('*.json'):
        visit(json.loads(p.read_text(encoding='utf-8')))
    if not flags or any(f is not False for f in flags):
        raise RuntimeError('모델의 service_use_allowed=false 조건이 충족되지 않습니다.')
    json_write(PRIVATE / 'hashes_after.json', {p: sha256(ROOT / p) for p in baseline})
    return dict(protected_files=len(baseline), preserved_unchanged=True,
                git_staged_state_unchanged=True, service_use_allowed_all_false=True, verified_service_flags=len(flags))


def run_tests():
    specs = [('benchmark', 'tests.test_benchmark'), ('web', 'tests.web_checks'),
             ('dashboard', 'tests.dashboard_checks'), ('visualization', 'tests.visualization_checks'),
             ('input', 'tests.input_checks'), ('model_review', 'tests.model_review_checks'),
             ('model_artifacts', 'tests.model_artifact_checks'), ('new_team_data', 'tests.new_team_data_checks'),
             ('smartfarmkorea', 'tests.smartfarmkorea_checks')]
    results, logs = [], []
    for name, module in specs:
        output = io.StringIO()
        suite = unittest.defaultTestLoader.loadTestsFromName(module)
        # AppTest/warnings가 개별 데이터를 콘솔로 노출하지 않도록 비공개 로그로 캡처한다.
        with contextlib.redirect_stdout(output), contextlib.redirect_stderr(output):
            result = unittest.TextTestRunner(stream=output, verbosity=2).run(suite)
        row = dict(suite=name, tests=result.testsRun, failures=len(result.failures), errors=len(result.errors),
                   skipped=len(result.skipped), passed=result.wasSuccessful())
        results.append(row)
        logs.append(name + '\n' + output.getvalue())
        print(json.dumps(row), flush=True)
    (PRIVATE / 'tests.log').write_text('\n'.join(logs), encoding='utf-8')
    return results


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--validate', action='store_true')
    args = parser.parse_args()
    PRIVATE.mkdir(parents=True, exist_ok=True)
    baseline = establish_baseline()
    # 최초 작업 전 staged 상태와 현재 실행 전 상태를 함께 검증한다.
    staged = subprocess.run(['git', 'diff', '--cached', '--raw', '-z'], cwd=ROOT, capture_output=True, check=True).stdout
    original_staged = PRIVATE / 'git_index_before.bin'
    if original_staged.exists() and original_staged.read_bytes() != staged:
        raise RuntimeError('최초 감사 이후 staged 상태가 달라졌습니다. 보존 기준을 검토하세요.')
    if not original_staged.exists():
        original_staged.write_bytes(staged)
    validation = dict(stage='5-4A', scope='weekly_XLSX_audit_only',
        user_confirmed_xlsx_instead_of_csv=True, source_csv_18_available=False,
        python=platform.python_version(), packages={n: version(n) for n in ['pandas', 'numpy', 'openpyxl']},
        source_rows_exported=False, new_farm_model_training=False, new_farm_model_inference=False,
        model_artifacts_regenerated=False, ui_changed=False,
        regression_tests_include_reference_refit_and_inference=args.validate,
        raw_sensor_cadence_verified=False, colab_verified=False, browser_verified=False,
        source_rights_verified=False, remote_git_verified=False,
        tests=[], **preservation(baseline, staged))
    summary, quality, mapping, hyeri, codes, schema = execute_audit(ROOT)
    validation.update(farms=len(summary), source_files=len(summary) * 2, quality_rows=len(quality), mapping_rows=len(mapping))
    validation['audit_version'] = '5-4A-weekly-xlsx-v1'
    validation['audit_code_sha256'] = {p: sha256(ROOT / p) for p in (
        'src/smartfarmkorea/audit.py', 'src/smartfarmkorea/report.py',
        'scripts/audit_smartfarmkorea.py', 'scripts/fetch_smartfarmkorea_metadata.py',
        'tests/smartfarmkorea_checks.py')}
    json_write(PUBLIC, validation)
    write_report(ROOT, summary, quality, mapping, hyeri, codes, schema, validation)
    if args.validate:
        validation['tests'] = run_tests()
    validation.update(preservation(baseline, staged))
    json_write(PUBLIC, validation)
    write_report(ROOT, summary, quality, mapping, hyeri, codes, schema, validation)
    if args.validate:
        tests = validation['tests']
        if sum(t['tests'] for t in tests[:-1]) != 85 or not all(t['passed'] and t['skipped'] == 0 for t in tests):
            raise RuntimeError('검증 실패: 비공개 tests.log 확인. 기존 85개와 신규 테스트를 모두 유지하세요.')
    print(json.dumps({k: validation[k] for k in ['farms', 'source_files', 'quality_rows', 'mapping_rows',
          'protected_files', 'preserved_unchanged', 'service_use_allowed_all_false']}, ensure_ascii=False), flush=True)


if __name__ == '__main__':
    with tempfile.TemporaryDirectory(prefix='smartfarmkorea-audit-') as tmp:
        previous = os.environ.get('MPLCONFIGDIR')
        os.environ['MPLCONFIGDIR'] = tmp
        try:
            main()
        finally:
            if previous is None:
                os.environ.pop('MPLCONFIGDIR', None)
            else:
                os.environ['MPLCONFIGDIR'] = previous
