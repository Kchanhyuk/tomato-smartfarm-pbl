"""허용 목록만 새 사본에 복사. 연구 원본/이력/비밀/모델을 자동 포함하지 않는다."""
import argparse
import hashlib
import json
from pathlib import Path
import re
import shutil
import sys
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT))
from src.deployment_profile import PROFILE

def digest(path):return hashlib.sha256(Path(path).read_bytes()).hexdigest()
def policy(root=ROOT):return json.loads((Path(root)/'deployment/file_policy.json').read_text(encoding='utf-8'))

def validate_bundle(folder,expected=None):
    folder=Path(folder).resolve();manifest=json.loads((folder/'release_manifest.json').read_text(encoding='utf-8'))
    config=policy()
    allowed=set(expected if expected is not None else [*config['allowed_sources'],*config['generated_targets']])|{'release_manifest.json'}
    if set(manifest['files'])!=allowed-{'release_manifest.json'}:raise ValueError('검토 허용 목록 밖 manifest 항목')
    present={p.relative_to(folder).as_posix() for p in folder.rglob('*') if p.is_file() and '__pycache__' not in p.parts}
    if present!=allowed:raise ValueError('허용 목록과 배포 사본 파일이 다릅니다.')
    for relative,entry in manifest['files'].items():
        path=(folder/relative).resolve()
        if not path.is_relative_to(folder) or path.is_symlink() or digest(path)!=entry['sha256']:raise ValueError('사본 경로/해시 검증 실패')
        if path.suffix.lower() in ('.csv','.xlsx','.pdf','.hwp','.hwpx','.ipynb','.joblib','.pickle','.pkl'):raise ValueError('제외 자료 발견')
        text=path.read_text(encoding='utf-8-sig')
        if re.search(r'AIza[\w-]{30,}|(?m:^-----BEGIN (?:RSA |EC |OPENSSH )?PRIVATE KEY-----)',text):raise ValueError('비밀 후보 발견 · 원문 미출력')
    if any((folder/p).exists() for p in ('.git','models','reports','notebooks','data')):raise ValueError('연구/이력 폴더가 포함됐습니다.')
    return manifest

def build_bundle(destination,root=ROOT):
    root=Path(root).resolve();destination=Path(destination).resolve()
    base=(root/'build/deployment').resolve()
    if not destination.is_relative_to(base) or destination==base:raise ValueError('배포 사본은 build/deployment/의 새 하위 폴더만 허용합니다.')
    if destination.exists():raise ValueError('기존 사본은 덮어쓰지 않습니다. 새 폴더 이름을 지정하세요.')
    config=policy(root);sources=config['allowed_sources']
    if len(sources)!=len(set(sources)):raise ValueError('허용 목록 중복')
    for relative in sources:
        src=root/relative
        if not src.resolve().is_relative_to(root) or src.is_symlink() or not src.is_file():raise ValueError('허용 원본 경로 오류')
        # 중간 디렉터리 symlink도 다른 자료를 끌어오지 못하게 한다.
        if any(p.is_symlink() for p in src.parents if p!=root and p.is_relative_to(root)):raise ValueError('심볼릭 링크 제외')
    destination.mkdir(parents=True)
    for relative in sources:
        src=root/relative;target=destination/relative;target.parent.mkdir(parents=True,exist_ok=True)
        target.write_bytes(src.read_text(encoding='utf-8-sig').replace('\r\n','\n').replace('\r','\n').encode('utf-8'))
    generated={
        'requirements.txt':(root/'requirements-runtime.txt').read_text(encoding='utf-8'),
        'packages.txt':'fonts-nanum\n',
        'README.md':('# 토마토 환경관리 · 공개 검토용 제한 구성\n\n'
            '기준표·조원 모델/연구 산출물·비공개 PDF/HWP/지식은 배포 권한 확인 전 제외했습니다.\n'
            '8개 메뉴는 유지하지만 기준 비교·연구 모델·문헌 기반 맞춤 판단은 자료 미제공으로 제한됩니다.\n'
            '가상 테스트 직접/CSV 입력·세션 보존·허용 공식 요약의 로컬 상담은 가능합니다. CSV는 전송 확인 후에만 업로드합니다. 실제 농가 추론/자동 제어는 제공하지 않습니다.\n\n'
            'Python3.12에서 pip install -r requirements.txt 후 streamlit run app.py로 실행합니다.\n'
            'Cloud Advanced settings에서 Python3.12를 선택하고 비밀값은 서버 Secrets에만 넣습니다. 기본 API는 꺼져 있습니다.\n'
            '유료 전환/검색 도구 없이 기존 동의와 서버 전체 호출 보호를 적용합니다. 실제 키·농가 자료를 Git에 넣지 마세요.\n'
            '자료는 세션 메모리에서만 사용합니다. Streamlit 호스팅 서비스의 전송/접근 정책도 운영자가 확인해야 합니다.\n'
            '4개 공식 웹 요약의 문서별 이용 조건은 docs/chatbot_license_review.md와 레지스트리를 참고하세요.\n'),
        '.gitignore':'.env\n.env.*\nsecrets.toml\n.streamlit/secrets.toml\n__pycache__/\n.venv/\n*.log\ndata/\nmodels/\nnotebooks/\nreports/\n*.csv\n*.xlsx\n*.pdf\n*.hwp\n*.hwpx\n*.joblib\n*.pickle\n*.pkl\n',
        '.gitattributes':'* text=auto eol=lf\n',
        'deployment_profile.json':json.dumps(dict(profile=PROFILE,research_assets_included=False,service_use_allowed=False,
            api_default='disabled',shared_api_budget='required_single_process',knowledge='four_reviewed_web_summaries_only'),ensure_ascii=False,indent=2)+'\n'}
    if set(generated)!=(set(config['generated_targets'])-{'release_manifest.json'}):raise ValueError('생성 대상 불일치')
    for name,text in generated.items():(destination/name).write_bytes(text.replace('\r\n','\n').encode('utf-8'))
    files={p.relative_to(destination).as_posix():dict(sha256=digest(p),bytes=p.stat().st_size) for p in destination.rglob('*') if p.is_file()}
    manifest=dict(profile=PROFILE,research_assets_included=False,files=files,total_bytes=sum(r['bytes'] for r in files.values()),
        publication_review_required=True,source_history_copied=False,live_deployment_performed=False,
        source_hashes={p:digest(root/p) for p in [*sources,'requirements-runtime.txt','deployment/file_policy.json','scripts/build_deployment_bundle.py']},export_text_encoding='UTF-8_LF')
    (destination/'release_manifest.json').write_text(json.dumps(manifest,ensure_ascii=False,indent=2)+'\n',encoding='utf-8')
    validate_bundle(destination,set(sources)|set(generated))
    return manifest

if __name__=='__main__':
    parser=argparse.ArgumentParser();parser.add_argument('--output',required=True)
    args=parser.parse_args();result=build_bundle(ROOT/args.output)
    print(json.dumps({k:v for k,v in result.items() if k not in ('files','source_hashes')},ensure_ascii=False,indent=2))
