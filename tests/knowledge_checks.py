"""공식 문서/로컬 지식 카탈로그 검증. 농가 관측값을 생성하지 않는다."""
from copy import deepcopy
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
from src.knowledge_documents import PRIVATE,location,normalized,sha
from src.management import load_knowledge
ROOT=Path(__file__).resolve().parents[1]

class KnowledgeTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.bundle=load_knowledge(ROOT)
        cls.manifest=json.loads((ROOT/PRIVATE/'document_manifest.json').read_text(encoding='utf-8'))

    def test_01_official_edition_and_full_page_coverage(self):
        d=self.manifest['documents'][0];self.assertEqual(d['pages'],364)
        self.assertEqual(d['nonempty_pages'],342);self.assertIn('2020-12-18',d['edition'])
        pages=json.loads((ROOT/PRIVATE/'pdf_pages.json').read_text(encoding='utf-8'))
        self.assertEqual([p['pdf_page'] for p in pages],list(range(1,365)))
        self.assertTrue(any(p['tables'] for p in pages));self.assertTrue(all('table_status' in p for p in pages))

    def test_02_page_and_section_locators_match_toc(self):
        for number,printed,chapter,section in [(36,33,2,'식물적 특성'),(39,36,2,'생리적 특성'),
            (41,38,2,'환경에 대한 적응성'),(71,68,4,'일반토마토'),(151,148,6,'배양액 관리 기술')]:
            loc=location(number,'');self.assertEqual((loc['printed_page'],loc['chapter'],loc['section']),(printed,chapter,section))

    def test_03_original_hashes_and_extraction_limitations(self):
        for d in self.manifest['documents']:
            self.assertEqual(sha(ROOT/d['path']),d['sha256'])
            if d['type']=='user_hwp':
                self.assertIn('미검증',d['missing']);self.assertGreater(d['paragraphs'],0)

    def test_04_hwp_duplicate_body_has_one_canonical_source(self):
        rows=[d for d in self.manifest['documents'] if '일반토마토' in d['path']]
        self.assertEqual(len(rows),2);self.assertEqual(rows[0]['body_sha256'],rows[1]['body_sha256'])
        self.assertEqual(sum(d['duplicate_of'] is not None for d in rows),1)
        self.assertTrue(all(not d['retrieval_eligible'] for d in rows))
        self.assertTrue(all(d['pdf_overlap_candidates'] for d in rows))

    def test_05_canonical_chunks_do_not_include_hwp_or_team_duplicates(self):
        chunks=json.loads((ROOT/PRIVATE/'canonical_chunks.json').read_text(encoding='utf-8'))
        self.assertEqual(len(chunks),len({p['knowledge_id'] for p in chunks}))
        self.assertTrue(all(p['source']=='official_pdf' for p in chunks))
        self.assertTrue(all(not p['claim_verified'] for p in chunks))
        self.assertTrue(all(not p['retrieval_eligible'] for p in chunks if p['chapter']==10 and p['printed_page']>=321))

    def test_06_co2_units_and_numeric_rules_withheld(self):
        self.assertEqual(self.bundle.status,'ready');self.assertEqual(len(self.bundle.items),12)
        self.assertTrue(all(not i['numeric_rule_allowed'] for i in self.bundle.items))
        self.assertFalse(any('co2' in i['variables'] for i in self.bundle.items))
        self.assertEqual(self.bundle.withheld[0]['status'],'withheld')

    def test_07_knowledge_metadata_and_source_scope(self):
        self.assertTrue(all(i['origin_verified'] for i in self.bundle.items))
        for i in self.bundle.items:
            self.assertEqual(i['pdf_page']-3,i['printed_page'])
            for key in ['knowledge_id','topic','variables','cultivation_method','growth_stage','source_document',
                        'source_url','section','field_checks','applicability','limitations']:
                self.assertTrue(i[key])
        self.assertTrue(any('수경' in i['cultivation_method'] for i in self.bundle.items))
        self.assertTrue(any('토양' in i['cultivation_method'] for i in self.bundle.items))

    def test_08_team_docs_are_not_official_or_retrievable(self):
        rows=[d for d in self.manifest['documents'] if d['type']=='team_compilation']
        self.assertEqual(len(rows),2);self.assertTrue(all(not d['origin_verified'] and not d['retrieval_eligible'] for d in rows))
        review=json.loads((ROOT/PRIVATE/'team_source_comparison.json').read_text(encoding='utf-8'))
        self.assertIn('임의',str(review['exclusions']))

    def test_09_missing_and_corrupt_catalog_fail_closed(self):
        with TemporaryDirectory() as folder:
            self.assertEqual(load_knowledge(Path(folder)).status,'missing')
            base=Path(folder)/PRIVATE;base.mkdir(parents=True)
            (base/'catalog.json').write_text('{',encoding='utf-8')
            self.assertEqual(load_knowledge(Path(folder)).status,'invalid')

    def test_10_unverified_claim_or_source_hash_is_blocked(self):
        original=json.loads((ROOT/PRIVATE/'verified_knowledge.json').read_text(encoding='utf-8'))
        for change in ['origin_verified','numeric_rule_allowed','source_sha256']:
            data=deepcopy(original);data['items'][0][change]={'origin_verified':False,'numeric_rule_allowed':True,'source_sha256':'0'*64}[change]
            original_load=json.loads
            def fake_load(text,*a,**kw):
                r=original_load(text,*a,**kw)
                return data if isinstance(r,dict) and 'withheld' in r else r
            with patch('src.management.json.loads',side_effect=fake_load):
                self.assertEqual(load_knowledge(ROOT).status,'invalid')

    def test_11_private_outputs_and_new_documents_ignored(self):
        import subprocess
        for relative in [str(PRIVATE/'verified_knowledge.json'),*[d['path'] for d in self.manifest['documents'] if d['type']=='user_hwp']]:
            result=subprocess.run(['git','check-ignore','--no-index',relative],cwd=ROOT,capture_output=True)
            self.assertEqual(result.returncode,0)
        self.assertFalse(self.manifest['redistribution_allowed'])

    def test_12_hwp_older_metadata_does_not_certify_2020_edition(self):
        rows=[d for d in self.manifest['documents'] if d['type']=='user_hwp']
        self.assertTrue(all(not d['origin_verified'] for d in rows))
        self.assertTrue(any('2014' in str(d['metadata']) for d in rows))

if __name__=='__main__':unittest.main()
