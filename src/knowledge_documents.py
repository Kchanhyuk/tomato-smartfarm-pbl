"""6단계 로컬 문서 감사. 원문은 수정하지 않으며 외부 API/검색 모델을 사용하지 않는다."""
from __future__ import annotations
import hashlib
import json
import re
import struct
import shutil
import subprocess
import sys
import unicodedata
from pathlib import Path
from xml.etree import ElementTree as ET

PRIVATE = Path('reports/knowledge_base_private/stage6')
SOURCE_URL = ('https://www.nongsaro.go.kr/portal/ps/psb/psbx/cropEbookLst.ps?'
              'menuId=PS65290&sStdPrdlstCode=VC010803&stdPrdlstCode=VC&totalSearchYn=Y')
BOOK = '농업기술길잡이 106 - 토마토 (농촌진흥청, 2020, 개정 9판 1쇄)'
CHAPTERS = [(9,1,'토마토 재배현황과 경영특성'),(31,2,'토마토의 특성'),(43,3,'모종 기르기'),
            (67,4,'토양재배'),(109,5,'관비재배 기술'),(141,6,'수경재배 기술'),
            (173,7,'착과증진 및 품질 향상'),(195,8,'영양장애 및 생리장해'),
            (243,9,'토양 및 시비관리'),(277,10,'병해충 예방과 방제'),(333,11,'수확 후 관리 및 저장'),
            (348,12,'특집: 농업인 업무상 재해와 안전보건 관리의 이해')]
SECTIONS = {1:[(11,'생산 및 유통현황'),(19,'경영성과 분석'),(25,'경영개선 방향')],
 2:[(32,'토마토의 내력'),(33,'식물적 특성'),(36,'생리적 특성'),(38,'환경에 대한 적응성')],
 3:[(44,'토마토 모종 기르기의 특징'),(46,'육묘방식과 육묘법'),(59,'접목육묘 기술')],
 4:[(68,'일반토마토'),(82,'방울토마토'),(97,'송이토마토')],
 5:[(110,'관비재배의 필요성'),(111,'관비재배의 정의 및 특징'),(113,'관비재배 시 고려사항'),(119,'관비재배용 자재'),(128,'토마토 관비재배')],
 6:[(142,'수경재배의 특징 및 현황'),(145,'수경재배 방식'),(148,'배양액 관리 기술'),(161,'토마토 수경재배 기술')],
 7:[(174,'토마토 착과관리'),(186,'뒤영벌을 이용한 토마토 수분법')],
 8:[(196,'영양장애'),(220,'생리장해')],
 9:[(244,'토양관리'),(251,'시비관리'),(264,'연작장해 경감 기술')],
 10:[(278,'주요 병 발생생태와 방제'),(297,'주요 해충 발생생태와 방제'),(316,'바이러스병'),(321,'농약안전사용'),(323,'농약사용 시 주의사항')],
 11:[(334,'수확시기 및 수확방법'),(336,'품질 구성요소'),(338,'수확 후 전처리(예냉)'),(340,'저장 기술'),(343,'콜드체인시스템'),(345,'수확 후 손실 방지')]}

def sha(path): return hashlib.sha256(Path(path).read_bytes()).hexdigest()
def normalized(text): return re.sub(r'\s+', '', unicodedata.normalize('NFC', text))
def write_json(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2)+'\n', encoding='utf-8')

def location(pdf_page, text):
    # PDF p.35=인쇄32, p.41=38, p.71=68. 양면 공통 머리말의 두 번호를 한 쪽으로 혼동하지 않는다.
    printed = pdf_page-3 if 12 <= pdf_page <= 363 else None
    found = [c for c in CHAPTERS if printed is not None and c[0] <= printed]
    chapter = found[-1] if found else None
    sections = [s for s in SECTIONS.get(chapter[1],[]) if s[0] <= printed] if chapter else []
    return dict(printed_page=printed, chapter=chapter[1] if chapter else None,
                chapter_title=chapter[2] if chapter else '서지/목차',
                section=sections[-1][1] if sections else '장/절 미상 또는 도입부',
                page_mapping='본문 PDF쪽−3; 목차·양면 공통 머리말 대조, 개별 판면은 원문 확인 필요')

def extract_hwp(path, output):
    import olefile
    with olefile.OleFileIO(path) as ole:
        header=ole.openstream('FileHeader').read()
    flags=struct.unpack_from('<I',header,36)[0]
    if flags & 6:
        return dict(status='blocked_protected_document', missing='암호/배포용 문서는 해제하지 않음')
    exe=Path(sys.executable).parent/('hwp5proc.exe' if sys.platform=='win32' else 'hwp5proc')
    if not exe.exists():exe=Path(shutil.which('hwp5proc') or str(exe))
    result=subprocess.run([str(exe),'xml',str(path)],capture_output=True,timeout=120)
    if result.returncode: return dict(status='failed',missing=result.stderr.decode('utf-8',errors='replace')[:500])
    output.mkdir(parents=True,exist_ok=True)
    (output/'document.xml').write_bytes(result.stdout)
    tree=ET.fromstring(result.stdout)
    paragraphs=[{'paragraph':i+1,'attributes':p.attrib,'text':''.join(p.itertext())} for i,p in enumerate(tree.iter('Paragraph'))]
    tables=[]
    for i,t in enumerate(tree.iter('TableControl')):
        cells=[{'attributes':c.attrib,'text':''.join(c.itertext())} for c in t.iter('TableCell')]
        tables.append({'table':i+1,'cells':cells,'validation':'셀 구조 추출; 병합/그림/배치 미검증'})
    text='\n'.join(p['text'] for p in paragraphs)
    (output/'text.txt').write_text(text,encoding='utf-8')
    write_json(output/'paragraphs.json',paragraphs);write_json(output/'tables.json',tables)
    properties={e.attrib.get('id-label'):e.attrib.get('value') for e in tree.iter('Property') if e.attrib.get('id-label')}
    return dict(status='extracted_partial_layout',paragraphs=len(paragraphs),tables=len(tables),text=text,
                metadata=properties,
                image_objects=sum(1 for _ in tree.iter('ShapePicture')),
                missing='이미지 내 글자/OCR·수식·표 병합/쪽 배치 미검증; HWP 인쇄 쪽번호 복원하지 않음')

def audit_documents(root):
    from pypdf import PdfReader
    import pdfplumber
    from .artifacts.team_data_review import extract_hwpx
    root=Path(root);out=root/PRIVATE;out.mkdir(parents=True,exist_ok=True)
    pdfs=list((root/'docs/knowledge_base/official_sources').glob('*.pdf'))
    if len(pdfs)!=1: raise ValueError('공식 PDF 1개를 확인해야 합니다.')
    pdf=pdfs[0];reader=PdfReader(pdf)
    if reader.is_encrypted: raise ValueError('보호 PDF는 처리하지 않습니다.')
    pages=[];chunks=[];records=[]
    with pdfplumber.open(pdf) as doc:
        for index,page in enumerate(reader.pages):
            text=page.extract_text() or '';number=index+1;loc=location(number,text)
            try: tables=doc.pages[index].extract_tables();table_status='자동 추출 후보; 셀/수치 원문 검증 전'
            except (ValueError,TypeError) as exc: tables=[];table_status='추출 실패: '+str(exc)
            headings=[s.strip() for s in text.splitlines() if re.match(r'^(?:[가-하]\.\s|\([가-하0-9]+\)|[0-9]{2}$)',s.strip())]
            item=dict(pdf_page=number,**loc,text=text,headings=headings,tables=tables,table_status=table_status,
                      extraction_status='text_extracted' if text.strip() else 'no_text_image_or_blank_unverified')
            pages.append(item)
            if text.strip():
                chunks.append(dict(knowledge_id=f'rda2020_pdf_{number:03d}',source='official_pdf',pdf_page=number,
                    **loc,text=text,source_sha256=sha(pdf),origin_verified=True,
                    claim_verified=False,numeric_unit_verified=False,
                    scope='토마토; 장/절별 토양/관비/수경·일반/방울 구분 필요',
                    retrieval_eligible=(number!=42 and not any(w in text for w in ('농약','등록약제','살포','약제'))
                        and not (loc['chapter']==10 and (loc['printed_page'] or 0)>=321)),
                    use='로컬 보존용 문맥; 검증된 개별 지식만 화면 점검에 사용'))
    write_json(out/'pdf_pages.json',pages);write_json(out/'canonical_chunks.json',chunks)
    records.append(dict(path=pdf.relative_to(root).as_posix(),sha256=sha(pdf),bytes=pdf.stat().st_size,
        type='official_pdf',pages=len(pages),nonempty_pages=sum(bool(p['text'].strip()) for p in pages),
        tables=sum(len(p['tables']) for p in pages),status='text_and_table_candidates',
        edition='2020-12-18 개정9판1쇄; PDF p.5 판권 확인',
        license='표지 p.1 공공누리 제2유형: 출처표시/상업적 이용금지. 제3자 권리·가공본 재배포 범위 별도 검토',
        distribution='local_only_pending_review',online_byte_identity_verified=False))
    hwps=[]
    for index,path in enumerate(sorted((root/'docs/knowledge_base/cultivation').glob('*.hwp'))):
        try:result=extract_hwp(path,out/'hwp'/f'hwp_{index+1:02d}')
        except (ImportError,OSError,subprocess.TimeoutExpired,ET.ParseError,struct.error) as exc:
            result=dict(status='failed',missing=f'본문/표 추출 보류: {type(exc).__name__}; 비보호 HWP 또는 PDF/텍스트 변환 필요')
        text=result.pop('text','');body='\n'.join(text.splitlines()[1:]);body_hash=hashlib.sha256(normalized(body).encode()).hexdigest()
        # 위치가 비슷하다는 이유로 원문 동일 판본이라고 단정하지 않는다.
        clean=normalized(body);matches=[]
        for p in pages:
            source=normalized(p['text']);grams={clean[i:i+18] for i in range(0,max(0,len(clean)-17),18)}
            count=sum(g in source for g in grams)
            if count>=2: matches.append(dict(pdf_page=p['pdf_page'],printed_page=p['printed_page'],matched_18char_segments=count))
        entry=dict(path=path.relative_to(root).as_posix(),sha256=sha(path),bytes=path.stat().st_size,
             type='user_hwp',**result,body_sha256=body_hash,pdf_overlap_candidates=matches,
             origin_verified=False,origin_status='본문 대응 후보 있음; HWP 자체 판본/원출처 미확인',
             retrieval_eligible=False,canonical_source='official_pdf',distribution='local_only_pending_review')
        duplicate=next((d for d in hwps if d['body_sha256']==body_hash),None)
        entry['duplicate_of']=duplicate['path'] if duplicate and clean else None
        hwps.append(entry)
    records.extend(hwps)
    for index,path in enumerate(sorted((root/'docs/knowledge_base/team_documents').glob('*.hwpx'))):
        result=extract_hwpx(path);write_json(out/'team'/f'team_{index+1:02d}.json',result)
        records.append(dict(path=path.relative_to(root).as_posix(),sha256=sha(path),bytes=path.stat().st_size,
            type='team_compilation',status='xml_extracted',origin_verified=False,retrieval_eligible=False,
            classification='조원 정리/개별 사례/임의 임계값 혼재; 공식 원문과 같은 주제라는 사실만으로 수치 검증되지 않음',
            distribution='local_only_pending_review'))
    manifest=dict(schema_version='1.0',source_url=SOURCE_URL,documents=records,
        official_pdf_sha256=sha(pdf),canonical_chunks=len(chunks),all_chapters_preserved=True,
        extraction_not_full_verification=True,redistribution_allowed=False,
        exclusions=['HWP 중복·PDF 중복은 검색 단위에서 제외','2020 농약등록/투약 정보는 점검/검색 활용 제외',
                    'CO2 mg/L와 ppm 동일시 문구의 수치 검증 보류','조원 탐색 임계값은 실행 규칙 아님'])
    write_json(out/'document_manifest.json',manifest)
    return manifest
