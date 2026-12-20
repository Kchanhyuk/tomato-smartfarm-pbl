"""6단계 전체 테스트 및 원본/분석/모델/Git 상태 보존 검사. 모델 생성·재학습 없음."""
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
from src.knowledge_documents import write_json
from tests.preservation_history import AUTHORIZED_6
PRIVATE=ROOT/'reports/smartfarmkorea_private/management_stage6'
CHANGED=AUTHORIZED_6|{'tests/preservation_history.py','AGENTS.md','README.md','docs/ui_roadmap.md','reports/growth_research_web_validation.md'}

def record_changes():
    baseline=json.loads((PRIVATE/'baseline.json').read_text(encoding='utf-8'));changes={}
    for relative in sorted(AUTHORIZED_6):
        archive=PRIVATE/'originals'/relative
        if digest(archive)!=baseline[relative]:raise ValueError('승인 전 원문 불일치')
        changes[relative]={'before_sha256':digest(archive),'after_sha256':digest(ROOT/relative)}
    write_json(ROOT/'reports/management_change_history.json',dict(stage='6',reason='management_check_view_and_local_knowledge_preservation',
        historical_baselines_modified=False,tests_removed=False,tests_skipped=False,changes=changes,
        protected_data_model_exceptions=[],archive_root='reports/smartfarmkorea_private/management_stage6/originals'))

def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--record-authorized-changes',action='store_true');args=p.parse_args()
    if args.record_authorized_changes:record_changes()
    before=git_state();baseline=json.loads((PRIVATE/'baseline.json').read_text(encoding='utf-8'))
    current={p.relative_to(ROOT).as_posix():digest(p) for folder in ('data','models','notebooks','src')
        for p in (ROOT/folder).rglob('*') if p.is_file() and '__pycache__' not in p.parts}
    records=[]
    suites=[*SUITES,'factor_research_refinement_checks','yield_research_checks','growth_research_checks',
            'knowledge_checks','management_checks']
    with (PRIVATE/'tests.log').open('w',encoding='utf-8') as log,redirect_stdout(log),redirect_stderr(log):
        handler=logging.StreamHandler(log);logging.getLogger().addHandler(handler)
        try:
            for name in suites:
                result=unittest.TextTestRunner(stream=log,verbosity=2).run(unittest.defaultTestLoader.loadTestsFromName('tests.'+name))
                records.append(dict(suite=name,tests=result.testsRun,failures=len(result.failures),errors=len(result.errors),
                    skipped=len(result.skipped),passed=result.wasSuccessful()))
        finally:logging.getLogger().removeHandler(handler)
    protected={p:h for p,h in baseline.items() if p not in CHANGED}
    changed=[p for p,h in protected.items() if not (ROOT/p).is_file() or digest(ROOT/p)!=h]
    run_changed=[p for p,h in current.items() if not (ROOT/p).is_file() or digest(ROOT/p)!=h]
    write_json(PRIVATE/'preservation_detail.json',dict(stage_start_changes=changed,current_run_changes=run_changed))
    initial=json.loads((PRIVATE/'git_start.json').read_text(encoding='utf-8'))
    result=dict(stage='6',created_at=datetime.now(timezone.utc).isoformat(),tests=records,
        total=sum(r['tests'] for r in records),failures=sum(r['failures'] for r in records),
        errors=sum(r['errors'] for r in records),skipped=sum(r['skipped'] for r in records),
        protected_files=len(protected),protected_unchanged=not changed,
        current_run_files=len(current),current_run_unchanged=not run_changed,
        git_index_tracking_unchanged=before==git_state()==initial,
        service_use_allowed=False,actual_farm_inference=False,chatbot_implemented=False,
        browser={'pc':'unverified','mobile':'unverified'},
        user_growth_pc={'variant':'original_condition_centering','training_row':'mid_11_12_003','class':0,
            'probabilities':{'0':.8697,'1':.1303},'confusion_matrix':[[66,11],[9,34]],
            'verified':['performance_cards','importance','download_button_visible','original_variant_test'],
            'unverified':['fixed_stage_screen_run','downloaded_json_contents','mobile']})
    result['passed']=all(r['passed'] and not r['skipped'] for r in records) and not changed and not run_changed and result['git_index_tracking_unchanged']
    write_json(ROOT/'reports/environment_management_validation.json',result)
    print(json.dumps(result,ensure_ascii=False,indent=2));return 0 if result['passed'] else 1
if __name__=='__main__':raise SystemExit(main())
