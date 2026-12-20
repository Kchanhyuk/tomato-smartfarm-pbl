"""5-5 시각 보완 검증. 기존183개 및 신규 테스트를 실행하고 보호 파일을 대조한다."""
from contextlib import redirect_stdout, redirect_stderr
from datetime import datetime, timezone
import json
import logging
from pathlib import Path
import sys
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from scripts.validate_factor_research import SUITES, digest, git_state

PRIVATE = ROOT/'reports/smartfarmkorea_private/web_5_5_refinement'
CHANGED = {'src/factor_research.py', 'src/factor_research_ui.py',
           'reports/factor_research_web_validation.md', 'docs/factor_research_web_guide.md'}


def main():
    PRIVATE.mkdir(parents=True, exist_ok=True)
    git_before = git_state()
    files = {p.relative_to(ROOT).as_posix():digest(p) for folder in ('data','models','notebooks','src')
             for p in (ROOT/folder).rglob('*') if p.is_file() and '__pycache__' not in p.parts}
    records = []
    with (PRIVATE/'tests.log').open('w',encoding='utf-8') as log, redirect_stdout(log), redirect_stderr(log):
        handler = logging.StreamHandler(log)
        logging.getLogger().addHandler(handler)
        try:
            for name in [*SUITES, 'factor_research_refinement_checks']:
                result = unittest.TextTestRunner(stream=log,verbosity=2).run(
                    unittest.defaultTestLoader.loadTestsFromName('tests.'+name))
                records.append(dict(suite=name,tests=result.testsRun,failures=len(result.failures),
                    errors=len(result.errors),skipped=len(result.skipped),passed=result.wasSuccessful()))
        finally:
            logging.getLogger().removeHandler(handler)
    unchanged = all((ROOT/p).is_file() and digest(ROOT/p)==h for p,h in files.items())
    stage_start = None
    if (PRIVATE/'baseline.json').exists():
        baseline = json.loads((PRIVATE/'baseline.json').read_text(encoding='utf-8'))
        protected = {p:h for p,h in baseline.items() if p not in CHANGED}
        stage_start = dict(files=len(protected),unchanged=all((ROOT/p).is_file() and digest(ROOT/p)==h for p,h in protected.items()))
    initial_git = None
    if (PRIVATE/'git_start.json').exists():
        initial_git = git_state()==json.loads((PRIVATE/'git_start.json').read_text(encoding='utf-8'))
    report = dict(stage='5-5_visual_refinement',created_at=datetime.now(timezone.utc).isoformat(),tests=records,
        total=sum(r['tests'] for r in records),failures=sum(r['failures'] for r in records),
        errors=sum(r['errors'] for r in records),skipped=sum(r['skipped'] for r in records),
        current_run_preservation=dict(files=len(files),unchanged=unchanged),stage_start_preservation=stage_start,
        git_current_run_unchanged=git_before==git_state(),git_stage_start_unchanged=initial_git,
        service_use_allowed=False,model_artifacts_changed=False,
        browser=dict(before_refinement='user_confirmed_pc_metrics_chart_variable_cards',
                     after_refinement='unverified',mobile='unverified',
                     note='사용자 PC 확인과 AppTest 자동 검증을 구분한다. 이번 수정 후 실제 브라우저 검증은 수행하지 않음.'))
    report['passed'] = all(r['passed'] and r['skipped']==0 for r in records) and unchanged and \
        git_before==git_state() and initial_git is not False and (stage_start is None or stage_start['unchanged'])
    (ROOT/'reports/factor_research_refinement_validation.json').write_text(
        json.dumps(report,ensure_ascii=False,indent=2)+'\n',encoding='utf-8')
    print(json.dumps(report,ensure_ascii=False,indent=2))
    return 0 if report['passed'] else 1


if __name__=='__main__':
    raise SystemExit(main())
