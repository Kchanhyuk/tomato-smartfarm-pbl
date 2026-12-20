"""기존277개와 종합 지원 검증. 과거 기록·원본은 덮어쓰지 않고 새 기록을 만든다."""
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

PRIVATE=ROOT/'reports/smartfarmkorea_private/decision_support6'
AUTHORIZED=frozenset({'src/management_ui.py','AGENTS.md','README.md','docs/ui_roadmap.md','docs/environment_management_guide.md'})

def flags_false(value):
    if isinstance(value,dict):
        return all((k!='service_use_allowed' or v is False) and flags_false(v) for k,v in value.items())
    if isinstance(value,list):return all(flags_false(v) for v in value)
    return True

def main():
    baseline=json.loads((PRIVATE/'baseline.json').read_text(encoding='utf-8'))
    before=git_state();initial=json.loads((PRIVATE/'git_start.json').read_text(encoding='utf-8'));changes={}
    for relative in sorted(AUTHORIZED):
        archive=PRIVATE/'originals'/relative
        if digest(archive)!=baseline[relative]:raise ValueError('승인 전 원문 보관 해시 불일치: '+relative)
        changes[relative]=dict(before_sha256=baseline[relative],after_sha256=digest(ROOT/relative))
    write_json(ROOT/'reports/decision_support_change_history.json',dict(stage='6-decision-support',
        reason='evidence_links_action_plans_and_separate_manual_research_pairs',changes=changes,
        archive_root='reports/smartfarmkorea_private/decision_support6/originals',
        historical_baselines_modified=False,tests_removed=False,tests_skipped=False,protected_data_model_exceptions=[]))
    current={p.relative_to(ROOT).as_posix():digest(p) for folder in ('data','models','notebooks','src','tests','scripts','docs/knowledge_base','reports/knowledge_base_private')
        for p in (ROOT/folder).rglob('*') if p.is_file() and '__pycache__' not in p.parts}
    records=[]
    with (PRIVATE/'tests.log').open('w',encoding='utf-8') as log,redirect_stdout(log),redirect_stderr(log):
        handler=logging.StreamHandler(log);logging.getLogger().addHandler(handler)
        try:
            for name in [*SUITES,'factor_research_refinement_checks','yield_research_checks','growth_research_checks',
                         'knowledge_checks','management_checks','management_ux_checks','decision_support_checks']:
                result=unittest.TextTestRunner(stream=log,verbosity=2).run(unittest.defaultTestLoader.loadTestsFromName('tests.'+name))
                records.append(dict(suite=name,tests=result.testsRun,failures=len(result.failures),errors=len(result.errors),
                    skipped=len(result.skipped),passed=result.wasSuccessful()))
        finally:logging.getLogger().removeHandler(handler)
    protected={p:h for p,h in baseline.items() if p not in AUTHORIZED}
    changed=[p for p,h in protected.items() if not (ROOT/p).is_file() or digest(ROOT/p)!=h]
    run_changes=[p for p,h in current.items() if not (ROOT/p).is_file() or digest(ROOT/p)!=h]
    write_json(PRIVATE/'preservation_detail.json',dict(protected_changes=changed,current_run_changes=run_changes))
    policy=all(flags_false(json.loads(p.read_text(encoding='utf-8'))) for p in (ROOT/'models').rglob('*.json'))
    result=dict(stage='6-decision-support',created_at=datetime.now(timezone.utc).isoformat(),tests=records,
        existing_tests=277,new_tests=28,total=sum(r['tests'] for r in records),failures=sum(r['failures'] for r in records),
        errors=sum(r['errors'] for r in records),skipped=sum(r['skipped'] for r in records),
        protected_files=len(protected),protected_unchanged=not changed,current_run_files=len(current),current_run_unchanged=not run_changes,
        git_index_tracking_unchanged=before==git_state()==initial,all_service_flags_false=policy,
        actual_farm_inference=False,knowledge_policy_changed=False,production_model_retrained=False,
        legacy_benchmark_fit_checks='existing_tests_only_no_saved_weight_changes',
        scenario_scope='two_explicit_manual_test_inputs_with_existing_research_guards',default_rf_variant=None,
        browser=dict(new_pc='unverified',download_interaction='unverified',mobile='unverified'))
    result['passed']=all(r['passed'] and not r['skipped'] for r in records) and not changed and not run_changes and policy and result['git_index_tracking_unchanged']
    write_json(ROOT/'reports/decision_support_validation.json',result)
    print(json.dumps(result,ensure_ascii=False,indent=2));return 0 if result['passed'] else 1
if __name__=='__main__':raise SystemExit(main())
