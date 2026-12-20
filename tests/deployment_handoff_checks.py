"""8-2 승인 전 독립 사본의 파일/기능 제한 검증. Git/Cloud/API 작업 없음."""
import json
from pathlib import Path
import unittest
from scripts.build_deployment_bundle import validate_bundle
ROOT=Path(__file__).resolve().parents[1]
FOLDER=ROOT/'build/deployment/tomato-smartfarm-pbl-8-2'
class HandoffTests(unittest.TestCase):
    def test_exact_reviewed_copy(self):
        manifest=validate_bundle(FOLDER)
        self.assertEqual(len(manifest['files'])+1,58)
        self.assertFalse((FOLDER/'.git').exists())
        self.assertFalse(manifest['research_assets_included'])
    def test_no_inference_assets_or_credentials(self):
        for name in ('data','models','notebooks','reports','.env','.streamlit/secrets.toml'):
            self.assertFalse((FOLDER/name).exists())
        profile=json.loads((FOLDER/'deployment_profile.json').read_text(encoding='utf-8'))
        self.assertFalse(profile['service_use_allowed']);self.assertEqual(profile['api_default'],'disabled')
    def test_portable_entry_requirements_and_sources(self):
        self.assertTrue((FOLDER/'app.py').is_file())
        text=(FOLDER/'requirements.txt').read_text(encoding='utf-8')
        self.assertIn('google-genai==2.34.0',text);self.assertNotIn('-r ',text)
        self.assertIn('eol=lf',(FOLDER/'.gitattributes').read_text())
        registry=json.loads((FOLDER/'docs/chatbot_external_knowledge.json').read_text(encoding='utf-8'))
        self.assertEqual(len(registry['items']),4)
