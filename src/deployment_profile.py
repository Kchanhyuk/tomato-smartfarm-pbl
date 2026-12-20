"""별도 공개 검토 패키지의 명시적 제한. 연구 프로젝트 기본 동작은 바꾸지 않는다."""
import json
import os
from pathlib import Path

PROFILE='restricted_public_review_v1'

def public_profile(root):
    path=Path(root)/'deployment_profile.json'
    if not path.is_file():return False
    try:
        data=json.loads(path.read_text(encoding='utf-8'))
        if (data.get('profile')!=PROFILE or data.get('service_use_allowed') is not False or
            data.get('research_assets_included') is not False):raise ValueError('배포 정책 불일치')
    except (OSError,ValueError,TypeError):raise ValueError('배포 정책 파일을 검증할 수 없습니다.') from None
    return True

def configure_public_runtime(root):
    restricted=public_profile(root)
    if restricted:os.environ['GEMINI_SHARED_BUDGET_ENABLED']='true'
    return restricted
