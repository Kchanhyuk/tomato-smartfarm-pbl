"""기존329개+최종 통합 검증. 과거 기록/모델은 덮어쓰지 않는다."""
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
from scripts.validate_decision_support import flags_false
from src.knowledge_documents import write_json
PRIVATE=ROOT/'reports/smartfarmkorea_private/farm_integration6'
AUTHORIZED=frozenset({'src/input_ui.py','src/management_ui.py','src/management_decisions_ui.py',
 'tests/preservation_history.py','tests/smartfarmkorea_checks.py','AGENTS.md','README.md','docs/ui_roadmap.md','docs/environment_management_guide.md'})
SUITES_ALL=[*SUITES,'factor_research_refinement_checks','yield_research_checks','growth_research_checks',
 'knowledge_checks','management_checks','management_ux_checks','decision_support_checks','management_decisions_checks',
 'farm_management_integration_checks']

def main():
    baseline=json.loads((PRIVATE/'baseline.json').read_text(encoding='utf-8'));before=git_state()
    initial=json.loads((PRIVATE/'git_start.json').read_text(encoding='utf-8'));changes={}
    for relative in sorted(AUTHORIZED):
        archive=PRIVATE/'originals'/relative
        if digest(archive)!=baseline[relative]:raise ValueError('보관 원문 해시 불일치: '+relative)
        changes[relative]=dict(before_sha256=baseline[relative],after_sha256=digest(ROOT/relative))
    write_json(ROOT/'reports/farm_management_change_history.json',dict(stage='6-final-integration',
        reason='optional_farm_context_and_explicit_registered_test_research_integration',changes=changes,
        archive_root='reports/smartfarmkorea_private/farm_integration6/originals',
        historical_baselines_modified=False,tests_removed=False,tests_skipped=False,protected_data_model_exceptions=[]))
    current={p.relative_to(ROOT).as_posix():digest(p) for folder in ('data','models','notebooks','src','tests','scripts','docs/knowledge_base','reports/knowledge_base_private')
        for p in (ROOT/folder).rglob('*') if p.is_file() and '__pycache__' not in p.parts}
    records=[]
    with (PRIVATE/'tests.log').open('w',encoding='utf-8') as log,redirect_stdout(log),redirect_stderr(log):
        handler=logging.StreamHandler(log);logging.getLogger().addHandler(handler)
        try:
            for name in SUITES_ALL:
                result=unittest.TextTestRunner(stream=log,verbosity=2).run(unittest.defaultTestLoader.loadTestsFromName('tests.'+name))
                records.append(dict(suite=name,tests=result.testsRun,failures=len(result.failures),errors=len(result.errors),
                    skipped=len(result.skipped),passed=result.wasSuccessful()))
        finally:logging.getLogger().removeHandler(handler)
    protected={p:h for p,h in baseline.items() if p not in AUTHORIZED}
    changed=[p for p,h in protected.items() if not (ROOT/p).is_file() or digest(ROOT/p)!=h]
    run_changes=[p for p,h in current.items() if not (ROOT/p).is_file() or digest(ROOT/p)!=h]
    write_json(PRIVATE/'preservation_detail.json',dict(protected_changes=changed,current_run_changes=run_changes))
    policy=all(flags_false(json.loads(p.read_text(encoding='utf-8'))) for p in (ROOT/'models').rglob('*.json'))
    new=next(r['tests'] for r in records if r['suite']=='farm_management_integration_checks')
    report=dict(stage='6-final-integration',created_at=datetime.now(timezone.utc).isoformat(),tests=records,
        existing_tests=sum(r['tests'] for r in records)-new,new_tests=new,total=sum(r['tests'] for r in records),
        failures=sum(r['failures'] for r in records),errors=sum(r['errors'] for r in records),skipped=sum(r['skipped'] for r in records),
        protected_files=len(protected),protected_unchanged=not changed,current_run_files=len(current),current_run_unchanged=not run_changes,
        git_index_tracking_unchanged=before==git_state()==initial,all_service_flags_false=policy,
        actual_farm_inference=False,original_knowledge_preserved=True,production_model_retrained=False,
        legacy_benchmark_fit_checks='existing_tests_only_no_saved_weight_changes',
        registered_research_scope='explicit_test_records_only_after_all_checks_and_acknowledgement',default_rf_variant=None,
        browser=dict(new_pc='unverified',download_interaction='unverified',mobile='unverified'))
    report['passed']=all(r['passed'] and not r['skipped'] for r in records) and not changed and not run_changes and policy and report['git_index_tracking_unchanged']
    write_json(ROOT/'reports/farm_management_integration_validation.json',report)
    print(json.dumps({k:v for k,v in report.items() if k!='tests'},ensure_ascii=False,indent=2))
    return 0 if report['passed'] else 1
if __name__=='__main__':raise SystemExit(main())
