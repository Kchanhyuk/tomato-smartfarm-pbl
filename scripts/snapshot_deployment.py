"""8-1 시작 전 보호 해시/승인 원문/로컬 Git 상태. 실행 이력은 덮어쓰지 않는다."""
import json
import shutil
import sys
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT))
from scripts.validate_factor_research import digest,git_state
PRIVATE=ROOT/'reports/smartfarmkorea_private/deployment_8_1'
AUTHORIZED=frozenset({'app.py','src/input_ui.py','src/chatbot_knowledge.py','src/chatbot_gemini.py','src/chatbot_generation.py',
    'tests/preservation_history.py','.gitignore','requirements.txt','AGENTS.md','README.md','docs/ui_roadmap.md'})
if __name__=='__main__':
    if (PRIVATE/'baseline.json').exists():raise SystemExit('기존 시작 기록을 보존합니다.')
    files=[p for folder in ('data','models','notebooks','src','tests','scripts','docs','reports','.streamlit')
        for p in (ROOT/folder).rglob('*') if p.is_file() and '__pycache__' not in p.parts and PRIVATE not in p.parents]
    files += [ROOT/p for p in ('AGENTS.md','README.md','app.py','.gitignore','requirements.txt','requirements-chatbot.txt')]
    PRIVATE.mkdir(parents=True,exist_ok=True)
    for f in AUTHORIZED:
        target=PRIVATE/'originals'/f;target.parent.mkdir(parents=True,exist_ok=True);shutil.copy2(ROOT/f,target)
    (PRIVATE/'baseline.json').write_text(json.dumps({p.relative_to(ROOT).as_posix():digest(p) for p in files},ensure_ascii=False,indent=2),encoding='utf-8')
    (PRIVATE/'git_start.json').write_text(json.dumps(git_state(),ensure_ascii=False),encoding='utf-8')
    print('시작 보호 파일:',len(files))
