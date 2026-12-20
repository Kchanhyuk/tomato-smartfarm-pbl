"""5-5 전체 회귀 검증과 보호 파일/현재 실행의 Git 상태 점검. 모델 생성기는 실행하지 않는다."""
from __future__ import annotations

import argparse
from contextlib import redirect_stderr, redirect_stdout
from datetime import datetime, timezone
import hashlib
import json
import logging
from pathlib import Path
import platform
import subprocess
import sys
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from tests.preservation_history import AUTHORIZED_5_5

PRIVATE = ROOT/'reports/smartfarmkorea_private/web_5_5'
RECEIPT = ROOT/'reports/factor_research_change_history.json'
SUITES = ['test_benchmark', 'web_checks', 'dashboard_checks', 'visualization_checks', 'input_checks',
          'model_review_checks', 'model_artifact_checks', 'new_team_data_checks', 'smartfarmkorea_checks',
          'smartfarmkorea_integration_checks', 'smartfarmkorea_multiscale_checks', 'factor_research_checks']
AUTHORIZED_DOCUMENTS = {'AGENTS.md', 'README.md', 'docs/ui_roadmap.md'}


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def git_state():
    return {k: subprocess.check_output(['git', *v], cwd=ROOT, text=True, encoding='utf-8') for k, v in
            {'tracked':['ls-files'], 'index':['diff', '--cached', '--binary']}.items()}


def record_changes():
    """명시적 플래그가 있을 때만 승인 변경 이력을 고정한다. 원자료 예외 등록은 없다."""
    baseline = json.loads((PRIVATE/'baseline.json').read_text(encoding='utf-8'))
    changes = {}
    for relative in sorted(AUTHORIZED_5_5):
        archive = PRIVATE/'originals'/relative
        if digest(archive) != baseline[relative]:
            raise ValueError('승인 전 보관 원문 불일치')
        changes[relative] = {'before_sha256':digest(archive), 'after_sha256':digest(ROOT/relative)}
    RECEIPT.write_text(json.dumps({
        'stage':'5-5', 'reason':'stored_research_view_and_explicit_preservation_history',
        'historical_baselines_modified':False, 'tests_removed':False, 'tests_skipped':False,
        'protected_data_model_exceptions':[], 'changes':changes,
        'archive_root':'reports/smartfarmkorea_private/web_5_5/originals',
    }, ensure_ascii=False, indent=2)+'\n', encoding='utf-8')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--record-authorized-changes', action='store_true',
                        help='이번 승인 UI/문서/보호 검증 이력만 명시적으로 고정 (일반 재실행은 생략)')
    args = parser.parse_args()
    PRIVATE.mkdir(parents=True, exist_ok=True)
    if args.record_authorized_changes:
        record_changes()
    git_before = git_state()
    files = {p.relative_to(ROOT).as_posix():digest(p) for folder in ('data','models','notebooks','src')
             for p in (ROOT/folder).rglob('*') if p.is_file() and '__pycache__' not in p.parts}
    log_path = PRIVATE/'tests.log'
    records = []
    with log_path.open('w', encoding='utf-8') as log, redirect_stdout(log), redirect_stderr(log):
        handler = logging.StreamHandler(log)
        logging.getLogger().addHandler(handler)
        try:
            for name in SUITES:
                result = unittest.TextTestRunner(stream=log, verbosity=2).run(
                    unittest.defaultTestLoader.loadTestsFromName('tests.'+name))
                records.append(dict(suite=name, tests=result.testsRun, failures=len(result.failures),
                    errors=len(result.errors), skipped=len(result.skipped), passed=result.wasSuccessful()))
        finally:
            logging.getLogger().removeHandler(handler)
    unchanged = all((ROOT/p).is_file() and digest(ROOT/p) == h for p, h in files.items())
    baseline_path = PRIVATE/'baseline.json'
    historical = None
    if baseline_path.exists():
        baseline = json.loads(baseline_path.read_text(encoding='utf-8'))
        protected = {p:h for p,h in baseline.items() if p not in AUTHORIZED_5_5 | AUTHORIZED_DOCUMENTS}
        historical = dict(files=len(protected), unchanged=all((ROOT/p).is_file() and digest(ROOT/p)==h for p,h in protected.items()))
    start_path = PRIVATE/'git_start.json'
    initial_git_unchanged = (git_state()==json.loads(start_path.read_text(encoding='utf-8'))) if start_path.exists() else None
    summary = dict(stage='5-5', created_at=datetime.now(timezone.utc).isoformat(), python=platform.python_version(),
        tests=records, total=sum(r['tests'] for r in records),
        failures=sum(r['failures'] for r in records), errors=sum(r['errors'] for r in records),
        skipped=sum(r['skipped'] for r in records),
        current_run_preservation=dict(files=len(files), unchanged=unchanged),
        stage_start_preservation=historical, git_current_run_unchanged=git_before==git_state(),
        git_stage_start_unchanged=initial_git_unchanged,
        model_retrained=False, service_use_allowed=False,
        browser=dict(pc='unverified', mobile='unverified',
                     reason='Computer Use 초기화 실패: Node runtime not found. AppTest는 실제 브라우저 검증이 아님.'),
        source='stored_registered_analysis_only', private_rows_loaded_by_ui=False)
    summary['passed'] = all(r['passed'] and r['skipped']==0 for r in records) and unchanged and \
        git_before==git_state() and (historical is None or historical['unchanged']) and initial_git_unchanged is not False
    (ROOT/'reports/factor_research_web_validation.json').write_text(
        json.dumps(summary, ensure_ascii=False, indent=2)+'\n', encoding='utf-8')
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    return 0 if summary['passed'] else 1


if __name__ == '__main__':
    raise SystemExit(main())
