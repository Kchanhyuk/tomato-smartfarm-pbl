"""별도 검토 seed를 공식 PDF와 대조해 관리용 근거를 재현한다. 원본/기존 지식은 수정하지 않음."""
import json
from pathlib import Path
import sys
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from src.knowledge_documents import BOOK,SOURCE_URL,normalized,sha,write_json,location
from src.management_evidence import RULE_PATH

def build(root=ROOT):
    from pypdf import PdfReader
    root=Path(root);base=root/RULE_PATH;seed=json.loads((base/'seed.json').read_text(encoding='utf-8'))
    old=json.loads((root/'reports/knowledge_base_private/stage6/document_manifest.json').read_text(encoding='utf-8'))
    source=next(d for d in old['documents'] if d['type']=='official_pdf');pdf=root/source['path']
    if sha(pdf)!=source['sha256']:raise ValueError('검토한 원문 해시와 다름')
    reader=PdfReader(pdf);items=[]
    for raw in seed['items']:
        texts=[reader.pages[n-1].extract_text() or '' for n in raw['pages']]
        combined=normalized(''.join(texts))
        if any(normalized(a) not in combined for a in raw['anchors']):raise ValueError('원문 앵커 불일치: '+raw['id'])
        if raw['bounds']:
            for v in raw['bounds']:
                if str(v) not in combined and format(v,'g') not in combined:raise ValueError('수치 원문 불일치')
        locs=[dict(pdf_page=n,**location(n,text)) for n,text in zip(raw['pages'],texts)]
        items.append({**raw,'origin_verified':True,'source_document':BOOK,'source_path':source['path'],
            'source_sha256':source['sha256'],'source_url':SOURCE_URL,'locations':locs,
            'numeric_unit_verified':raw['bounds'] is not None,'publication_allowed':False,
            'verification':'2020년 원문·판면 대조. 자동 제어/위험 임계값/수확량 인과효과 아님.'})
    # HWP는 중복/구판 가능성을 표시하고 근거의 대표 원문은 PDF로 유지한다.
    write_json(base/'rules.json',dict(schema_version='1.0',edition=seed['edition'],items=items,
        redistribution_allowed=False,automatic_control_allowed=False,
        hwp_crosscheck=[{k:d[k] for k in ('path','sha256','duplicate_of','origin_status','pdf_overlap_candidates')} for d in old['documents'] if d['type']=='user_hwp']))
    write_json(base/'catalog.json',dict(sha256=sha(base/'rules.json'),source_path=source['path'],source_sha256=source['sha256']))
    print('관리 근거 항목',len(items),'· 기존12개 카탈로그 보존')
if __name__=='__main__':build()
