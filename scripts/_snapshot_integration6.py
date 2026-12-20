"""이번 승인 작업 전 원문/해시와 현재 Git index를 읽기 전용으로 보관."""
import json
import shutil
import sys
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from scripts.validate_factor_research import digest,git_state
PRIVATE=ROOT/'reports/smartfarmkorea_private/farm_integration6'
AUTHORIZED={'src/input_ui.py','src/management_ui.py','src/management_decisions_ui.py',
 'tests/preservation_history.py','AGENTS.md','README.md','docs/ui_roadmap.md','docs/environment_management_guide.md'}
if __name__=='__main__':
    if (PRIVATE/'baseline.json').exists():raise SystemExit('기존 작업 전 baseline은 덮어쓰지 않습니다.')
    files=[p for folder in ('data','models','notebooks','src','tests','scripts','docs','reports','.streamlit')
           for p in (ROOT/folder).rglob('*') if p.is_file() and '__pycache__' not in p.parts and PRIVATE not in p.parents]
    files += [ROOT/p for p in ('AGENTS.md','README.md','app.py','.gitignore','requirements.txt')]
    baseline={p.relative_to(ROOT).as_posix():digest(p) for p in files}
    PRIVATE.mkdir(parents=True,exist_ok=True)
    for relative in AUTHORIZED:
        target=PRIVATE/'originals'/relative;target.parent.mkdir(parents=True,exist_ok=True)
        shutil.copy2(ROOT/relative,target)
    (PRIVATE/'baseline.json').write_text(json.dumps(baseline,ensure_ascii=False,indent=2),encoding='utf-8')
    (PRIVATE/'git_start.json').write_text(json.dumps(git_state(),ensure_ascii=False),encoding='utf-8')
    print('보관 파일 수:',len(baseline))
