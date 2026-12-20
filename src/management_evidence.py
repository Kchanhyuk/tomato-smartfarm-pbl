"""원문 대조된 관리 판단용 확장 자료. 기존12개 지식 카탈로그/정책은 보존한다."""
from dataclasses import dataclass
import json
import math
from pathlib import Path
from .knowledge_documents import sha

RULE_PATH=Path('reports/knowledge_base_private/management_rules_v1')

@dataclass(frozen=True)
class Evidence:
    status:str
    message:str
    items:tuple=()

def load_evidence(root):
    try:
        root=Path(root);base=root/RULE_PATH;catalog=json.loads((base/'catalog.json').read_text(encoding='utf-8'))
        path=base/'rules.json'
        if sha(path)!=catalog['sha256']:raise ValueError('규칙 해시')
        source=(root/catalog['source_path']).resolve()
        if not source.is_relative_to((root/'docs/knowledge_base/official_sources').resolve()):raise ValueError('원문 경로')
        if sha(source)!=catalog['source_sha256']:raise ValueError('원문 해시')
        data=json.loads(path.read_text(encoding='utf-8'))
        if data['redistribution_allowed'] is not False or data['automatic_control_allowed'] is not False:raise ValueError('정책')
        ids=set()
        for i in data['items']:
            if i['id'] in ids or not i['origin_verified'] or i['source_sha256']!=catalog['source_sha256']:raise ValueError('근거 오류')
            ids.add(i['id'])
            if i['bounds'] is not None:
                if (len(i['bounds'])!=2 or any(isinstance(v,bool) or not isinstance(v,(int,float)) or not math.isfinite(v) for v in i['bounds'])
                    or i['bounds'][0]>i['bounds'][1] or i['unit'] not in ('%','°C','dS/m','무차원') or i['numeric_unit_verified'] is not True):raise ValueError('단위/범위')
            if i['role']=='numeric_withheld' and i['bounds'] is not None:raise ValueError('보류 수치 사용')
            if not all(i[k] for k in ('topic','scope','limitations','locations','source_url')):raise ValueError('메타데이터')
        return Evidence('ready','추가 원문 대조 관리 근거 · 참고 범위/조건 확인용',tuple(data['items']))
    except FileNotFoundError:return Evidence('missing','관리 판단용 추가 근거가 없어 범위/재배 방법 제안을 보류합니다.')
    except (ValueError,KeyError,TypeError,OSError):return Evidence('invalid','관리 근거의 원문·해시·단위 확인 실패로 제안을 보류합니다.')
