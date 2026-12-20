"""5-7 기존206개+대리 분류 테스트, 원본/모델/Git 보존 검증. 생성기는 실행하지 않는다."""
import argparse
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
from tests.preservation_history import AUTHORIZED_5_7

PRIVATE=ROOT/'reports/smartfarmkorea_private/web_5_7'
CHANGED=AUTHORIZED_5_7|{'tests/preservation_history.py','AGENTS.md','README.md','docs/ui_roadmap.md','reports/yield_research_web_validation.md'}


def record_changes():
    baseline=json.loads((PRIVATE/'baseline.json').read_text(encoding='utf-8'));changes={}
    for relative in sorted(AUTHORIZED_5_7):
        archive=PRIVATE/'originals'/relative
        if digest(archive)!=baseline[relative]:raise ValueError('승인 전 원문 불일치')
        changes[relative]={'before_sha256':digest(archive),'after_sha256':digest(ROOT/relative)}
    (ROOT/'reports/growth_research_change_history.json').write_text(json.dumps({
        'stage':'5-7','reason':'growth_proxy_research_ui_and_explicit_preservation_history',
        'historical_baselines_modified':False,'tests_removed':False,'tests_skipped':False,
        'changes':changes,'protected_data_model_exceptions':[],
        'archive_root':'reports/smartfarmkorea_private/web_5_7/originals'},ensure_ascii=False,indent=2)+'\n',encoding='utf-8')


def main():
    parser=argparse.ArgumentParser(description=__doc__);parser.add_argument('--record-authorized-changes',action='store_true')
    args=parser.parse_args();PRIVATE.mkdir(parents=True,exist_ok=True)
    if args.record_authorized_changes:record_changes()
    git_before=git_state()
    files={p.relative_to(ROOT).as_posix():digest(p) for folder in ('data','models','notebooks','src')
           for p in (ROOT/folder).rglob('*') if p.is_file() and '__pycache__' not in p.parts}
    records=[]
    with (PRIVATE/'tests.log').open('w',encoding='utf-8') as log,redirect_stdout(log),redirect_stderr(log):
        handler=logging.StreamHandler(log);logging.getLogger().addHandler(handler)
        try:
            for name in [*SUITES,'factor_research_refinement_checks','yield_research_checks','growth_research_checks']:
                result=unittest.TextTestRunner(stream=log,verbosity=2).run(unittest.defaultTestLoader.loadTestsFromName('tests.'+name))
                records.append(dict(suite=name,tests=result.testsRun,failures=len(result.failures),errors=len(result.errors),
                                    skipped=len(result.skipped),passed=result.wasSuccessful()))
        finally:logging.getLogger().removeHandler(handler)
    unchanged=all((ROOT/p).is_file() and digest(ROOT/p)==h for p,h in files.items());stage=None;initial_git=None
    if (PRIVATE/'baseline.json').exists():
        baseline=json.loads((PRIVATE/'baseline.json').read_text(encoding='utf-8'));protected={p:h for p,h in baseline.items() if p not in CHANGED}
        stage=dict(files=len(protected),unchanged=all((ROOT/p).is_file() and digest(ROOT/p)==h for p,h in protected.items()))
    if (PRIVATE/'git_start.json').exists():initial_git=git_state()==json.loads((PRIVATE/'git_start.json').read_text(encoding='utf-8'))
    report=dict(stage='5-7',created_at=datetime.now(timezone.utc).isoformat(),tests=records,total=sum(r['tests'] for r in records),
        failures=sum(r['failures'] for r in records),errors=sum(r['errors'] for r in records),skipped=sum(r['skipped'] for r in records),
        current_run_preservation=dict(files=len(files),unchanged=unchanged),stage_start_preservation=stage,
        git_current_run_unchanged=git_before==git_state(),git_stage_start_unchanged=initial_git,
        service_use_allowed=False,default_variant=None,actual_farm_inference=False,model_artifacts_changed=False,
        inference_scope='explicit_variant_and_complete_test_input_with_stored_reference',
        browser={'pc':'unverified','mobile':'unverified'},
        yield_user_pc={'environment':'Python 3.12.14','inputs':{'irrigation_daily':932,'stem_diameter_mm':9.45,'height_mm':194.5,'height_cm':19.45},
            'display_value':'2.051 kg/3.3㎡','user_verified':['page_model_run','download_button_visible'],
            'user_unverified':['downloaded_json_contents','cm_mm_screen_equivalence','mobile'],
            'automated_cm_mm_equivalence':'tested_separately_not_browser_verification'})
    report['passed']=all(r['passed'] and r['skipped']==0 for r in records) and unchanged and git_before==git_state() \
        and initial_git is not False and (stage is None or stage['unchanged'])
    (ROOT/'reports/growth_research_web_validation.json').write_text(json.dumps(report,ensure_ascii=False,indent=2)+'\n',encoding='utf-8')
    print(json.dumps(report,ensure_ascii=False,indent=2));return 0 if report['passed'] else 1


if __name__=='__main__':raise SystemExit(main())
