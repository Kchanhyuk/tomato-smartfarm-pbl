"""기존 공개 보류 정책과 별도로 검토된 외부 요약 이용권한을 관리한다."""
from dataclasses import asdict
import hashlib
import json
from pathlib import Path
from urllib.parse import urlparse
from .chatbot_knowledge import ChatDocument,Corpus
from .research_scenarios import fingerprint

REGISTRY='docs/chatbot_external_knowledge.json'
REVIEWED_SHA='529cee8f80e20b45d5ee1d8c7a3871349682b77148dc6adec44819e4e1914f58'

def load_external_knowledge(root):
    try:
        content=(Path(root)/REGISTRY).read_bytes()
        data=json.loads(content)
        digest=hashlib.sha256(json.dumps(data,ensure_ascii=False,sort_keys=True,separators=(',',':')).encode()).hexdigest()
        if digest!=REVIEWED_SHA:raise ValueError('검토 카탈로그 변경')
        items=data['items'];ids=set();docs=[]
        for item in items:
            if item['knowledge_id'] in ids:raise ValueError('중복 지식')
            ids.add(item['knowledge_id'])
            if item['license']!='KOGL-1' or item['external_summary_allowed'] is not True or item['verified_fact_summary_allowed'] is not True:raise ValueError('권한 불일치')
            url=urlparse(item['url'])
            if url.scheme!='https' or url.hostname not in ('www.rda.go.kr','www.nongsaro.go.kr'):raise ValueError('출처 오류')
            if not item['license_evidence'] or not item['conditions'] or len(item['summary'])>400:raise ValueError('범위 확인 실패')
            docs.append(ChatDocument(item['knowledge_id'],item['title'],item['summary'],tuple(item['variables']),
                'official',item['title'],item['publisher'],int(item['date'][:4]),item['location'],item['url'],
                item['conditions'],item['limits'],hashlib.sha256(item['summary'].encode()).hexdigest()))
        return dict(status='ready',fingerprint=digest,documents=tuple(docs),items=items,
            message='제1유형 출처표시를 확인한 짧은 정성 요약만 외부 활용 가능')
    except (OSError,ValueError,KeyError,TypeError):
        return dict(status='withheld',fingerprint='withheld',documents=(),items=[],message='외부 요약 카탈로그 누락/변경·권한 확인 실패로 문헌 전송 보류')

def combined_corpus(base,rights):
    docs=tuple(base.documents)+tuple(rights['documents'])
    return Corpus(docs,fingerprint([asdict(d) for d in docs]),base.notices)

def rights_inventory(root,rights):
    """원문을 복제하거나 기존 manifest/publication_allowed를 수정하지 않는다."""
    manifest=Path(root)/'reports/knowledge_base_private/stage6/document_manifest.json'
    rows=[]
    if manifest.is_file():
        for d in json.loads(manifest.read_text(encoding='utf-8'))['documents']:
            rows.append(dict(document=Path(d['path']).name,source_type=d['type'],license=d.get('license','원출처/판본 이용범위 미확인'),
                local_search_allowed=True,external_api_allowed=False,original_quote_allowed=False,external_fact_summary_allowed=False,
                reason='기존 로컬 검토/검증 범위만 사용. 제2유형·판본/제3자 권리·무료API 재이용 범위 미확인',publication_allowed=False))
    rows += [dict(document=i['title'],source_type='official_web_summary',license=i['license'],
        local_search_allowed=i['local_search_allowed'],external_api_allowed=i['external_summary_allowed'],original_quote_allowed=False,
        external_fact_summary_allowed=i['verified_fact_summary_allowed'],reason=i['license_evidence']+'; 출처표시·요약 변경 사실 명시·원문/첨부 제외',
        source_url=i['url']) for i in rights['items']]
    return rows
