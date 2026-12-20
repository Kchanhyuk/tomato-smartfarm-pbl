"""공식 PDF의 원문 위치를 검토한 정성적 점검 자료를 로컬에 구성한다. LLM/RAG 아님."""
from pathlib import Path
import argparse
import sys
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from src.knowledge_documents import audit_documents,PRIVATE,BOOK,SOURCE_URL,sha,write_json,normalized

# 수치 처방 없이 원문에서 재확인한 원리와 현장 질문만 보관한다.
# 이 요약도 공개 재배포 검토 전이므로 생성 파일은 PRIVATE에만 기록한다.
# 원문 기반 요약 seed는 재배포 검토 전 PRIVATE/curation_seed.json에만 보관한다.

def build(root=ROOT, *, extract=False):
    import json
    root=Path(root);out=root/PRIVATE
    manifest=audit_documents(root) if extract else json.loads((out/'document_manifest.json').read_text(encoding='utf-8'))
    pages=json.loads((out/'pdf_pages.json').read_text(encoding='utf-8'))
    pdf=next(d for d in manifest['documents'] if d['type']=='official_pdf')
    if sha(root/pdf['path'])!=manifest['official_pdf_sha256']: raise ValueError('원문 해시 변경')
    seed=json.loads((out/'curation_seed.json').read_text(encoding='utf-8'))
    if seed['source_sha256']!=manifest['official_pdf_sha256']:raise ValueError('검토 요약 seed의 원문 판본 불일치')
    items=[]
    for key,topic,variables,number,anchor,summary,checks,method,stage in seed['claims']:
        p=pages[number-1]
        if normalized(anchor) not in normalized(p['text']): raise ValueError('원문 위치 불일치: '+key)
        items.append(dict(knowledge_id='rda2020_check_'+key,topic=topic,variables=variables,summary=summary,
            field_checks=checks,cultivation_method=method,growth_stage=stage,source_document=BOOK,
            source_path=pdf['path'],source_sha256=pdf['sha256'],chapter=p['chapter'],section=p['section'],
            printed_page=number-3,pdf_page=number,source_url=SOURCE_URL,origin_verified=True,
            verification='해당 원문 문장 대조; 표/약제/수치 처방은 채택하지 않음',
            numeric_unit_status='정성 원리만 채택; 수치 기준 미사용',numeric_rule_allowed=False,
            applicability='현재 농가의 재배 방식·품종·생육 단계 확인 후 참고',
            limitations='2020년 문헌. 현장 진단/인과효과/최적 설정값 아님. 약제·농도·급액 처방 미제공.',
            symptoms=summary if key in ('ber','leaf_mold','gray_mold') else '',
            disease_reference=key in ('ber','disease','leaf_mold','gray_mold'),
            publication_allowed=False))
    blocked=[dict(knowledge_id='rda2020_co2_units',topic='CO₂ 단위 검토',variables=['co2'],origin_verified=True,
       source_document=BOOK,chapter=2,section='환경에 대한 적응성/이산화탄소',printed_page=39,pdf_page=42,
       source_url=SOURCE_URL,numeric_unit_status='mg l⁻¹(ppm) 병기: 기체 질량농도와 체적비를 동일시할 근거 부족',
       numeric_rule_allowed=False,status='withheld',reason='기온·기압·농도 정의 및 원출처 교정 확인 전 환산·위험 임계값 미사용')]
    write_json(out/'verified_knowledge.json',dict(schema_version='1.0',items=items,withheld=blocked,
        service_use_allowed=False,actual_farm_inference=False,redistribution_allowed=False))
    # 과거 팀 자료는 덮어쓰지 않고 별도 위치에 주제별 대조 기록을 둔다.
    team_matches=[]
    for path in sorted((out/'team').glob('*.json')):
        source=json.loads(path.read_text(encoding='utf-8'))
        for p in source['paragraphs']:
            matches=[i for i in items if i['topic'].replace(' 참고','') in p['text']]
            if matches:
                team_matches.append(dict(team_source_sha256=source['source_sha256'],locator=p['locator'],
                    related_official_ids=[i['knowledge_id'] for i in matches],
                    verification='주제 일치만 확인; 해당 조원 문장·수치·사례 자체의 원출처 검증 아님'))
    write_json(out/'team_source_comparison.json',dict(
        shared_topics=['잎곰팡이병','잿빛곰팡이병','배꼽썩음과','급배액'],
        paragraph_topic_matches=team_matches,
        official_anchors=[{k:i[k] for k in ('knowledge_id','topic','pdf_page','printed_page','section')} for i in items],
        status='관련 원리는 공식 원문 대조; 조원 개별 문장·수치 전체 검증/동일 출처 확인은 미완료',
        exclusions=['방울토마토 환경 사례를 완숙토마토 규칙으로 사용하지 않음','원 시계열 없는 사례 재현 미완료',
        '급배액 비율/EC/지속시간/일사 등 임의 기준을 실행하지 않음','공기 습도와 실제 잎 물기를 동일시하지 않음']))
    filenames=['document_manifest.json','verified_knowledge.json']
    write_json(out/'catalog.json',dict(schema_version='1.0',files={n:sha(out/n) for n in filenames},
        source_path=pdf['path'],source_sha256=pdf['sha256'],redistribution_allowed=False))
    print(f'로컬 점검 지식 {len(items)}개 / CO₂ 수치 보류 / 원문·가공본 공개 보류')

if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__);parser.add_argument('--extract',action='store_true')
    args=parser.parse_args();build(extract=args.extract)
