"""8-1 전체459개+신규 검증·허용 사본·의존성·Git/원본 보존. 실제 배포/외부 API 없음."""
from contextlib import redirect_stdout,redirect_stderr
import csv
from datetime import datetime,timezone
import json
import logging
import os
from pathlib import Path
import subprocess
import sys
import unittest
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT))
from scripts.validate_factor_research import digest,git_state
from scripts.validate_farm_management import SUITES_ALL
from scripts.validate_decision_support import flags_false
from scripts.snapshot_deployment import AUTHORIZED,PRIVATE
from scripts.build_deployment_bundle import build_bundle,validate_bundle,policy
from scripts.audit_deployment_git import audit
from src.knowledge_documents import write_json
from src.gemini_connection import runtime_info

FINAL=ROOT/'build/deployment/release_candidate_8_1_final'

def main():
    baseline=json.loads((PRIVATE/'baseline.json').read_text(encoding='utf-8'))
    initial=json.loads((PRIVATE/'git_start.json').read_text(encoding='utf-8'));before=git_state();changes={}
    for f in sorted(AUTHORIZED):
        if digest(PRIVATE/'originals'/f)!=baseline[f]:raise ValueError('보관 원문 불일치: '+f)
        changes[f]=dict(before_sha256=baseline[f],after_sha256=digest(ROOT/f))
    write_json(ROOT/'reports/deployment_readiness_change_history.json',dict(stage='8-1',
        reason='restricted_release_and_integrated_readiness_checks',changes=changes,
        archive_root='reports/smartfarmkorea_private/deployment_8_1/originals',historical_baselines_modified=False,
        tests_removed=False,tests_skipped=False,protected_data_model_exceptions=[]))
    manifest=validate_bundle(FINAL) if FINAL.exists() else build_bundle(FINAL)
    if any(digest(ROOT/p)!=h for p,h in manifest['source_hashes'].items()):raise ValueError('배포 사본의 원본 버전이 바뀌었습니다. 기존 사본을 보존하고 새 검토 경로를 지정하세요.')
    with (ROOT/'reports/deployment_target_files.csv').open('w',encoding='utf-8-sig',newline='') as f:
        writer=csv.DictWriter(f,fieldnames=['target','category','bytes','sha256','permission_status']);writer.writeheader()
        for name,item in sorted(manifest['files'].items()):
            writer.writerow(dict(target=name,category='reviewed_web_summary' if name=='docs/chatbot_external_knowledge.json' else 'runtime_code_or_generated_config',
                bytes=item['bytes'],sha256=item['sha256'],permission_status='final_operator_review_required'))
        writer.writerow(dict(target='release_manifest.json',category='generated_manifest',bytes=(FINAL/'release_manifest.json').stat().st_size,
            sha256=digest(FINAL/'release_manifest.json'),permission_status='final_operator_review_required'))
    with (ROOT/'reports/deployment_excluded_categories.csv').open('w',encoding='utf-8-sig',newline='') as f:
        writer=csv.writer(f);writer.writerow(['category','status'])
        for name in policy()['excluded_categories']:writer.writerow([name,'not_copied'])
    current={p.relative_to(ROOT).as_posix():digest(p)
        for folder in ('data','models','notebooks','src','tests','scripts','docs/knowledge_base','reports/knowledge_base_private')
        for p in (ROOT/folder).rglob('*') if p.is_file() and '__pycache__' not in p.parts}
    records=[];os.environ.setdefault('MPLCONFIGDIR',str(PRIVATE/'matplotlib_cache'));os.environ.setdefault('MPLBACKEND','Agg')
    with (PRIVATE/'tests.log').open('w',encoding='utf-8') as log,redirect_stdout(log),redirect_stderr(log):
        handler=logging.StreamHandler(log);logging.getLogger().addHandler(handler)
        try:
            for name in [*SUITES_ALL,'chatbot_checks','gemini_connection_checks','chatbot_generation_checks','chatbot_quality_checks','deployment_checks']:
                result=unittest.TextTestRunner(stream=log,verbosity=2).run(unittest.defaultTestLoader.loadTestsFromName('tests.'+name))
                records.append(dict(suite=name,tests=result.testsRun,failures=len(result.failures),errors=len(result.errors),
                    skipped=len(result.skipped),passed=result.wasSuccessful()))
        finally:logging.getLogger().removeHandler(handler)
    pip=subprocess.run([sys.executable,'-m','pip','check'],capture_output=True,text=True,encoding='utf-8')
    (PRIVATE/'pip_check.log').write_text(pip.stdout+pip.stderr,encoding='utf-8')
    with (PRIVATE/'server_lifecycle_driver.log').open('w',encoding='utf-8') as log:
        lifecycle=subprocess.run([sys.executable,'-X','utf8','-B',str(ROOT/'scripts/check_streamlit_lifecycle.py'),str(FINAL),
            '--output',str(PRIVATE/'server_lifecycle_final.json')],cwd=ROOT,stdout=log,stderr=log,timeout=110)
    with (PRIVATE/'git_audit.log').open('w',encoding='utf-8') as log,redirect_stdout(log):git_audit=audit()
    isolated=json.loads((PRIVATE/'isolated_final_tests.json').read_text(encoding='utf-8'))
    shutdown=json.loads((PRIVATE/'server_lifecycle_final.json').read_text(encoding='utf-8'))
    protected={p:h for p,h in baseline.items() if p not in AUTHORIZED}
    changed=[p for p,h in protected.items() if not (ROOT/p).is_file() or digest(ROOT/p)!=h]
    run_changes=[p for p,h in current.items() if not (ROOT/p).is_file() or digest(ROOT/p)!=h]
    write_json(PRIVATE/'preservation_detail.json',dict(protected_changes=changed,current_run_changes=run_changes))
    model_policy=all(flags_false(json.loads(p.read_text(encoding='utf-8'))) for p in (ROOT/'models').rglob('*.json'))
    report=dict(stage='8-1',created_at=datetime.now(timezone.utc).isoformat(),tests=records,
        existing_tests=sum(r['tests'] for r in records[:-1]),new_tests=records[-1]['tests'],total=sum(r['tests'] for r in records),
        failures=sum(r['failures'] for r in records),errors=sum(r['errors'] for r in records),skipped=sum(r['skipped'] for r in records),
        protected_files=len(protected),protected_unchanged=not changed,current_run_files=len(current),current_run_unchanged=not run_changes,
        git_index_tracking_unchanged=before==git_state()==initial,all_service_flags_false=model_policy,default_rf_variant=None,
        actual_farm_inference=False,production_model_retrained=False,runtime=runtime_info(),external_gemini_api_calls=0,
        deployment_performed=False,commit_push_performed=False,pip_check_passed=pip.returncode==0,
        restricted_bundle=dict(path=FINAL.relative_to(ROOT).as_posix(),files=len(manifest['files'])+1,
            bytes=sum(p.stat().st_size for p in FINAL.rglob('*') if p.is_file() and '__pycache__' not in p.parts),
            research_assets_included=False,full_research_feature_deployment_ready=False,operator_publication_review_required=True),
        isolated_validation=isolated,server_lifecycle=shutdown,git_audit=git_audit,
        linux_execution=False,fresh_dependency_install=False,browser_pc=False,browser_mobile=False,
        browser_blocker='native_pipe_and_browser_access_host_unavailable',cloud_account_and_remote_visibility='unverified')
    validate_bundle(FINAL)
    report['passed']=all(r['passed'] and not r['skipped'] for r in records) and not changed and not run_changes and model_policy and report['git_index_tracking_unchanged'] and pip.returncode==0 and isolated['passed'] and shutdown['passed']
    write_json(ROOT/'reports/deployment_readiness_validation.json',report)
    print(json.dumps({k:v for k,v in report.items() if k not in ('tests','git_audit','isolated_validation','server_lifecycle')},ensure_ascii=False,indent=2))
    return 0 if report['passed'] else 1
if __name__=='__main__':raise SystemExit(main())
