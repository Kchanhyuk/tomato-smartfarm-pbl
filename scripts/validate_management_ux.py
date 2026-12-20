"""기존259개+농가용UX 검증. 이전 보고서/보호 스냅샷은 덮어쓰지 않는다."""
from contextlib import redirect_stdout,redirect_stderr
from datetime import datetime,timezone
import json
import logging
from pathlib import Path
import sys
import unittest
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from scripts.validate_factor_research import SUITES,digest,git_state
from src.knowledge_documents import write_json

PRIVATE=ROOT/'reports/smartfarmkorea_private/management_ux6'
AUTHORIZED=frozenset({'src/management_ui.py','AGENTS.md','README.md','docs/ui_roadmap.md',
                     'docs/environment_management_guide.md','reports/environment_management_validation.md'})

def main():
    baseline=json.loads((PRIVATE/'baseline.json').read_text(encoding='utf-8'))
    before=git_state();initial=json.loads((PRIVATE/'git_start.json').read_text(encoding='utf-8'))
    changes={}
    for name in sorted(AUTHORIZED):
        archive=PRIVATE/'originals'/name
        if digest(archive)!=baseline[name]:raise ValueError('승인 전 보관 원문 불일치: '+name)
        changes[name]=dict(before_sha256=baseline[name],after_sha256=digest(ROOT/name))
    write_json(ROOT/'reports/environment_management_ux_change_history.json',dict(stage='6-UX',
        reason='farmer_summary_and_collapsed_research_view',changes=changes,
        archive_root='reports/smartfarmkorea_private/management_ux6/originals',
        historical_baselines_modified=False,tests_removed=False,tests_skipped=False,protected_data_model_exceptions=[]))
    current={p.relative_to(ROOT).as_posix():digest(p) for folder in ('data','models','notebooks','src','tests')
        for p in (ROOT/folder).rglob('*') if p.is_file() and '__pycache__' not in p.parts}
    records=[]
    with (PRIVATE/'tests.log').open('w',encoding='utf-8') as log,redirect_stdout(log),redirect_stderr(log):
        handler=logging.StreamHandler(log);logging.getLogger().addHandler(handler)
        try:
            for name in [*SUITES,'factor_research_refinement_checks','yield_research_checks','growth_research_checks',
                         'knowledge_checks','management_checks','management_ux_checks']:
                result=unittest.TextTestRunner(stream=log,verbosity=2).run(unittest.defaultTestLoader.loadTestsFromName('tests.'+name))
                records.append(dict(suite=name,tests=result.testsRun,failures=len(result.failures),errors=len(result.errors),
                    skipped=len(result.skipped),passed=result.wasSuccessful()))
        finally:logging.getLogger().removeHandler(handler)
    protected={p:h for p,h in baseline.items() if p not in AUTHORIZED}
    changed=[p for p,h in protected.items() if not (ROOT/p).is_file() or digest(ROOT/p)!=h]
    run_changes=[p for p,h in current.items() if not (ROOT/p).is_file() or digest(ROOT/p)!=h]
    write_json(PRIVATE/'preservation_detail.json',dict(protected_changes=changed,current_run_changes=run_changes))
    result=dict(stage='6-UX',created_at=datetime.now(timezone.utc).isoformat(),tests=records,
        existing_tests=259,new_tests=18,total=sum(r['tests'] for r in records),
        failures=sum(r['failures'] for r in records),errors=sum(r['errors'] for r in records),skipped=sum(r['skipped'] for r in records),
        protected_files=len(protected),protected_unchanged=not changed,current_run_files=len(current),current_run_unchanged=not run_changes,
        git_index_tracking_unchanged=before==git_state()==initial,
        service_use_allowed=False,actual_farm_inference=False,knowledge_policy_changed=False,
        browser=dict(new_ux_pc='unverified',download_interaction='unverified',mobile='unverified'),
        user_reported_previous_pc=['상세 연구 정보 표시','공식 출처 링크 구현'],
        verification_scope='user_reported_previous_screen_not_new_ux_browser_validation')
    result['passed']=all(r['passed'] and not r['skipped'] for r in records) and not changed and not run_changes and result['git_index_tracking_unchanged']
    write_json(ROOT/'reports/environment_management_ux_validation.json',result)
    print(json.dumps(result,ensure_ascii=False,indent=2));return 0 if result['passed'] else 1
if __name__=='__main__':raise SystemExit(main())
