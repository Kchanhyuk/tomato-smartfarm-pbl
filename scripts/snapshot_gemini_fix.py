"""7단계 연결 보완 전 보호 해시·Git 상태 보관. 반복 덮어쓰기 금지."""
import json
import shutil
import sys
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from scripts.validate_factor_research import digest,git_state
PRIVATE=ROOT/'reports/smartfarmkorea_private/gemini_connection_fix'
AUTHORIZED=frozenset({'src/chatbot_gemini.py','src/chatbot_ui.py','AGENTS.md','README.md','docs/chatbot_guide.md','docs/ui_roadmap.md'})
if __name__=='__main__':
    if (PRIVATE/'baseline.json').exists():raise SystemExit('기존 작업 전 기록은 보존합니다.')
    files=[p for folder in ('data','models','notebooks','src','tests','scripts','docs','reports','.streamlit')
        for p in (ROOT/folder).rglob('*') if p.is_file() and '__pycache__' not in p.parts and PRIVATE not in p.parents]
    files += [ROOT/p for p in ('AGENTS.md','README.md','app.py','.gitignore','requirements.txt','requirements-chatbot.txt')]
    baseline={p.relative_to(ROOT).as_posix():digest(p) for p in files}
    PRIVATE.mkdir(parents=True,exist_ok=True)
    for f in AUTHORIZED:
        target=PRIVATE/'originals'/f;target.parent.mkdir(parents=True,exist_ok=True);shutil.copy2(ROOT/f,target)
    (PRIVATE/'baseline.json').write_text(json.dumps(baseline,ensure_ascii=False,indent=2),encoding='utf-8')
    (PRIVATE/'git_start.json').write_text(json.dumps(git_state(),ensure_ascii=False),encoding='utf-8')
    print('작업 전 보호 파일:',len(baseline))
