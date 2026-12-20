"""Git 읽기 전용 감사. 식별 경로/해시/비밀 후보 상세는 기존 Git 제외 폴더에만 저장."""
from collections import Counter
import json
from pathlib import Path
import re
import subprocess
import sys
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT))
from scripts.snapshot_deployment import PRIVATE

def git(*args):return subprocess.check_output(['git',*args],cwd=ROOT)
def category(path):
    p=path.casefold()
    if p=='.env.example':return None  # 값 없는 기존 예시 설정은 실제 비밀정보와 구분한다.
    if p.startswith('data/smartfarmkorea/') or p.startswith('data/team_data/'):return 'farm_originals'
    if p.startswith('notebooks/team_models/'):return 'team_original_notebooks'
    if p.startswith('models/') or p.startswith('reports/model') or p.startswith('notebooks/model_integration/'):return 'models_or_research_outputs'
    if p.startswith('reports/knowledge_base_private/') or p.startswith('docs/knowledge_base/cultivation/') or p.startswith('docs/knowledge_base/official_sources/') or p.endswith(('.hwp','.hwpx','.pdf')):return 'documents_permission_pending'
    if p.startswith('reports/smartfarmkorea_private/') or p.startswith('reports/new_team_data_private/'):return 'individual_records_or_identifiers'
    if p.endswith('secrets.toml') or '/.env' in p or p.startswith('.env'):return 'secret_config_review'
    if p.startswith('data/') or p.endswith('.ipynb'):return 'other_data_notebooks_pending_review'
    return None

def audit():
    tracked=[p for p in git('ls-files','-z').decode('utf-8').split('\0') if p]
    history={}
    for line in git('rev-list','--objects','--all').decode('utf-8').splitlines():
        oid,_,name=line.partition(' ')
        if name:history[oid]=name
    sensitive=[dict(path=p,category=category(p)) for p in tracked if category(p)]
    historical=[dict(object=oid,path=p,category=category(p)) for oid,p in history.items() if category(p)]
    # 파이프로 모든 blob을 한 프로세스에서 읽는다. 내용/비밀 후보 값은 출력·저장하지 않는다.
    ids=list(history)
    candidates=[];total_bytes=0
    process=subprocess.Popen(['git','cat-file','--batch'],cwd=ROOT,stdin=subprocess.PIPE,stdout=subprocess.PIPE)
    try:
        for oid in ids:
            process.stdin.write((oid+'\n').encode());process.stdin.flush()
            header=process.stdout.readline().decode('ascii').strip().split()
            if len(header)!=3:raise RuntimeError('Git object 검사 실패')
            kind=header[1];size=int(header[2]);body=process.stdout.read(size);process.stdout.read(1)
            if kind!='blob':continue
            total_bytes+=size
            if re.search(rb'AIza[A-Za-z0-9_-]{30,}|(?m:^-----BEGIN (?:RSA |EC |OPENSSH )?PRIVATE KEY-----)',body):
                candidates.append(dict(object=oid,path=history[oid],reason='secret_pattern_candidate_review_required'))
    finally:process.stdin.close();process.stdout.close();process.wait(timeout=15)
    detail=dict(tracked_sensitive=sensitive,history_sensitive=historical,secret_candidates=candidates)
    PRIVATE.mkdir(parents=True,exist_ok=True);(PRIVATE/'git_audit_private.json').write_text(json.dumps(detail,ensure_ascii=False,indent=2),encoding='utf-8')
    summary=dict(tracked_files=len(tracked),commits=int(git('rev-list','--count','--all')),history_objects=len(history),
        current_sensitive_counts=dict(Counter(x['category'] for x in sensitive)),history_sensitive_counts=dict(Counter(x['category'] for x in historical)),
        secret_pattern_candidates=len(candidates),scanned_blob_bytes=total_bytes,
        remote_configured=True,remote_visibility='unverified_connector_404',
        history_changed=False,index_changed=False,permission_confirmed=False,
        limitation='pattern_scan_not_complete_secret_detection_remote_history_or_account_visibility_not_verified')
    (ROOT/'reports/deployment_git_audit.json').write_text(json.dumps(summary,ensure_ascii=False,indent=2),encoding='utf-8')
    print(json.dumps(summary,ensure_ascii=False,indent=2));return summary
if __name__=='__main__':audit()
