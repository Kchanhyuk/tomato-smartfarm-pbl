"""7-4 전체 회귀·생성형 mock·원본/Git 보존 검증. 실제 API 요청은 하지 않는다."""
from contextlib import redirect_stdout,redirect_stderr
from datetime import datetime,timezone
import json
import logging
from pathlib import Path
import sys
import unittest
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from scripts.validate_factor_research import digest,git_state
from scripts.validate_farm_management import SUITES_ALL
from scripts.validate_decision_support import flags_false
from scripts.snapshot_generative_chat import AUTHORIZED,PRIVATE
from src.knowledge_documents import write_json
from src.gemini_connection import runtime_info
from src.chatbot_rights import load_external_knowledge


def main():
    baseline=json.loads((PRIVATE/'baseline.json').read_text(encoding='utf-8'))
    initial=json.loads((PRIVATE/'git_start.json').read_text(encoding='utf-8'))
    before=git_state();changes={}
    for f in sorted(AUTHORIZED):
        if digest(PRIVATE/'originals'/f)!=baseline[f]:raise ValueError('작업 전 원문 불일치: '+f)
        changes[f]=dict(before_sha256=baseline[f],after_sha256=digest(ROOT/f))
    write_json(ROOT/'reports/generative_chat_change_history.json',dict(stage='7-4',
        reason='permission_scoped_natural_language_generation_and_focused_retrieval',changes=changes,
        archive_root='reports/smartfarmkorea_private/generative_chat_7_4/originals',
        historical_baselines_modified=False,tests_removed=False,tests_skipped=False,protected_data_model_exceptions=[]))
    current={p.relative_to(ROOT).as_posix():digest(p)
        for folder in ('data','models','notebooks','src','tests','scripts','docs/knowledge_base','reports/knowledge_base_private')
        for p in (ROOT/folder).rglob('*') if p.is_file() and '__pycache__' not in p.parts}
    records=[]
    with (PRIVATE/'tests.log').open('w',encoding='utf-8') as log,redirect_stdout(log),redirect_stderr(log):
        handler=logging.StreamHandler(log);logging.getLogger().addHandler(handler)
        try:
            for name in [*SUITES_ALL,'chatbot_checks','gemini_connection_checks','chatbot_generation_checks']:
                result=unittest.TextTestRunner(stream=log,verbosity=2).run(unittest.defaultTestLoader.loadTestsFromName('tests.'+name))
                records.append(dict(suite=name,tests=result.testsRun,failures=len(result.failures),errors=len(result.errors),
                    skipped=len(result.skipped),passed=result.wasSuccessful()))
        finally:logging.getLogger().removeHandler(handler)
    protected={p:h for p,h in baseline.items() if p not in AUTHORIZED}
    changed=[p for p,h in protected.items() if not (ROOT/p).is_file() or digest(ROOT/p)!=h]
    run_changes=[p for p,h in current.items() if not (ROOT/p).is_file() or digest(ROOT/p)!=h]
    write_json(PRIVATE/'preservation_detail.json',dict(protected_changes=changed,current_run_changes=run_changes))
    policy=all(flags_false(json.loads(p.read_text(encoding='utf-8'))) for p in (ROOT/'models').rglob('*.json'))
    rights=load_external_knowledge(ROOT);new=records[-1]['tests']
    report=dict(stage='7-4',created_at=datetime.now(timezone.utc).isoformat(),tests=records,
        existing_tests=sum(r['tests'] for r in records)-new,new_tests=new,total=sum(r['tests'] for r in records),
        failures=sum(r['failures'] for r in records),errors=sum(r['errors'] for r in records),skipped=sum(r['skipped'] for r in records),
        protected_files=len(protected),protected_unchanged=not changed,current_run_files=len(current),current_run_unchanged=not run_changes,
        git_index_tracking_unchanged=before==git_state()==initial,all_service_flags_false=policy,
        default_rf_variant=None,actual_farm_inference=False,production_model_retrained=False,
        runtime=runtime_info(),external_api_calls=0,api_tests='mock_and_network_blocked_httpx_MockTransport',
        reviewed_external_notes=len(rights['documents']),external_rights_status=rights['status'],
        original_pdf_hwps_external_use=False,original_publication_flags_changed=False,
        user_reported_previous_api_validation=dict(model='gemini-3.5-flash-lite',models_http=200,text_http=200,json_http=200,
            chatbot_http=200,streamlit_id_selection=True,root_cause='single_character_api_key_registration',verified_by='user_PC'),
        new_generative_live_api='not_performed_mock_only',browser=dict(pc='unverified_7_4',mobile='unverified'))
    report['passed']=all(r['passed'] and not r['skipped'] for r in records) and not changed and not run_changes and policy and report['git_index_tracking_unchanged'] and rights['status']=='ready'
    write_json(ROOT/'reports/generative_chat_validation.json',report)
    print(json.dumps({k:v for k,v in report.items() if k!='tests'},ensure_ascii=False,indent=2))
    return 0 if report['passed'] else 1


if __name__=='__main__':raise SystemExit(main())
