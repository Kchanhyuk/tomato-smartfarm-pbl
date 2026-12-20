"""8-1: 원본 없는 사본·원본 있는 통합 UI·서버 호출 보호. 실제 API/배포는 하지 않는다."""
from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
import csv
from io import BytesIO,StringIO
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import Mock,patch
from uuid import uuid4
from tests import chatbot_quality_checks as quality
from scripts.build_deployment_bundle import build_bundle,validate_bundle,policy
from src.api_budget import SharedBudget
from src.chatbot_generation import generate_answer,grant_consent
from src.chatbot_gemini import make_packet,call_gemini
from src.chatbot_service import add_question
from src.chatbot_context import build_chat_context
from src.chatbot_knowledge import retrieve
from src.chatbot_rights import load_external_knowledge
from src.benchmark import select_reference
from src.web_service import analyse_input,display_comparison
from src.dashboard_view import dashboard_summary
from src.management import build_check,load_knowledge
from src.deployment_profile import public_profile

ROOT=Path(__file__).resolve().parents[1]
PRIVATE=ROOT/'reports/smartfarmkorea_private/deployment_8_1'
os.environ.setdefault('MPLCONFIGDIR',str(PRIVATE/'matplotlib_cache'))

class DeploymentChecks(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        quality.ChatbotQualityTests.setUpClass();cls.q=quality.ChatbotQualityTests()
        cls.folder=ROOT/'build/deployment'/('test_8_1_'+uuid4().hex)
        cls.manifest=build_bundle(cls.folder)
        cls.isolated_data=None

    def isolated(self):
        if type(self).isolated_data is None:
            report=PRIVATE/'isolated_final_tests.json';log=PRIVATE/'isolated_final_tests.log'
            with log.open('w',encoding='utf-8') as stream:
                result=subprocess.run([sys.executable,'-X','utf8','-I','-B',str(ROOT/'scripts/check_deployment_bundle.py'),
                    str(self.folder),'--report',str(report)],cwd=self.folder,stdout=stream,stderr=stream,timeout=100)
            self.assertEqual(result.returncode,0,log.name)
            type(self).isolated_data=json.loads(report.read_text(encoding='utf-8'))
        return type(self).isolated_data

    def test_01_bundle_exact_allowlist_no_research_or_secrets(self):
        result=validate_bundle(self.folder)
        self.assertFalse(result['research_assets_included']);self.assertFalse(result['source_history_copied'])
        self.assertFalse(any((self.folder/p).exists() for p in ('.git','models','data','notebooks','reports','.env','.streamlit/secrets.toml')))
        self.assertTrue(public_profile(self.folder));self.assertFalse(public_profile(ROOT))

    def test_02_forbidden_extra_file_or_manifest_entry_is_rejected(self):
        with TemporaryDirectory() as tmp:
            dest=Path(tmp)/'copy';shutil.copytree(self.folder,dest)
            (dest/'private.csv').write_text('not a farm observation',encoding='utf-8')
            with self.assertRaises(ValueError):validate_bundle(dest)
            (dest/'private.csv').unlink()
            meta=json.loads((dest/'release_manifest.json').read_text(encoding='utf-8'));meta['files']['unreviewed.py']={'sha256':'x','bytes':1}
            (dest/'release_manifest.json').write_text(json.dumps(meta),encoding='utf-8')
            with self.assertRaises(ValueError):validate_bundle(dest)

    def test_03_new_path_only_and_text_hashes_utf8_lf(self):
        with self.assertRaises(ValueError):build_bundle(self.folder)
        with self.assertRaises(ValueError):build_bundle(ROOT/'not_allowed_export')
        self.assertEqual(self.manifest['export_text_encoding'],'UTF-8_LF')
        for relative in self.manifest['files']:
            self.assertNotIn(b'\r',(self.folder/relative).read_bytes())
        self.assertIn('eol=lf',(self.folder/'.gitattributes').read_text(encoding='utf-8'))

    def test_04_isolated_source_environment_without_key_all_menus(self):
        data=self.isolated();self.assertTrue(data['passed'])
        self.assertEqual(data['menus_checked'],8);self.assertTrue(data['applied_record_preserved']);self.assertEqual(data['external_api_calls'],0)

    def test_05_bundle_public_knowledge_fallback_without_original_pdf(self):
        context=build_chat_context(self.folder,None,{})
        self.assertEqual(len(context['corpus'].documents),4)
        self.assertTrue(retrieve(context['corpus'],'야간 온도 관리'))
        self.assertFalse(context['analysis']['linked_research'])
        self.assertTrue(all(not d.publication_allowed for d in context['corpus'].documents))

    def test_06_all_runtime_dependencies_are_pinned_and_installed(self):
        import importlib.metadata
        from packaging.requirements import Requirement
        text=(self.folder/'requirements.txt').read_text(encoding='utf-8');names=set()
        for line in text.splitlines():
            if not line or line.startswith('#'):continue
            req=Requirement(line);names.add(req.name)
            self.assertIn(importlib.metadata.version(req.name),req.specifier)
            self.assertTrue(str(req.specifier).startswith('=='))
        self.assertTrue({'streamlit','google-genai','scikit-learn','matplotlib','scipy'}<=names)
        self.assertFalse({'ipykernel','nbclient','nbformat'}&names)

    def test_07_requirements_include_graph_has_no_cycles(self):
        def check(path,ancestors=()):
            self.assertNotIn(path,ancestors)
            for line in path.read_text(encoding='utf-8').splitlines():
                if line.startswith('-r '):check(path.parent/line[3:].strip(),(*ancestors,path))
        check(ROOT/'requirements.txt');check(ROOT/'requirements-chatbot.txt')

    def test_08_global_budget_blocks_eleven_sessions_and_daily_limit(self):
        budget=SharedBudget();model='gemini-3.5-flash-lite'
        self.assertTrue(all(budget.reserve('test',model,now=0,day='d1') for _ in range(10)))
        self.assertFalse(budget.reserve('test',model,now=0,day='d1'))
        for minute in range(1,10):self.assertTrue(all(budget.reserve('test',model,now=minute*61,day='d1') for _ in range(10)))
        self.assertFalse(budget.reserve('test',model,now=1000,day='d1'))
        self.assertTrue(budget.reserve('test',model,now=1100,day='d2'))

    def test_09_global_budget_atomic_under_concurrent_requests(self):
        budget=SharedBudget()
        with ThreadPoolExecutor(max_workers=20) as pool:results=list(pool.map(lambda _:budget.reserve('concurrent','gemini-3.5-flash-lite',now=0),range(30)))
        self.assertEqual(sum(results),10)

    def test_10_other_model_limit_and_no_plaintext_keys(self):
        budget=SharedBudget();key='dummy-global-budget-key'
        self.assertTrue(all(budget.reserve(key,'gemini-3.8-flash',now=0) for _ in range(4)))
        self.assertFalse(budget.reserve(key,'gemini-3.8-flash',now=0));self.assertFalse(budget.reserve(key,'unapproved-model'))
        self.assertNotIn(key,str(budget._states))

    def test_11_global_budget_blocks_both_api_paths_before_network(self):
        context=self.q.context;settings=quality.CONFIG;rights=load_external_knowledge(ROOT);state={}
        grant_consent(state,context,rights,settings,'general');add_question(state,context,'general','야간 온도')
        mock=Mock(side_effect=AssertionError('API 금지'))
        docs=retrieve(context['corpus'],'야간 온도');packet=make_packet(context,'general',docs,('temperature',))
        with patch('src.api_budget.reserve_server_call',return_value=False):
            self.assertEqual(generate_answer(ROOT,context,settings,state,'general','야간 온도',transport=mock)['status'],'local')
            self.assertEqual(call_gemini(settings,packet,{},context=context,approved=True,transport=mock)['status'],'local')
        mock.assert_not_called()

    def test_12_session_budget_is_additional_and_disabled_settings_do_not_call(self):
        mock=Mock(side_effect=AssertionError('API 금지'))
        with patch('src.api_budget.reserve_server_call') as reserve:
            from dataclasses import replace
            result=generate_answer(ROOT,self.q.context,replace(quality.CONFIG,api_key=''),{},'general','온도',transport=mock)
            self.assertEqual(result['status'],'local');reserve.assert_not_called();mock.assert_not_called()

    def test_13_reupload_csv_requires_review_new_values_do_not_leave_stale(self):
        q=self.q;app=q.app();q.apply_csv(app);before=app.session_state['farm_record'];revision=app.session_state['input_revision']
        rows=list(csv.reader(StringIO(q.fixture_csv().decode('utf-8-sig'))));rows[1][rows[0].index('day_temperature')]='24'
        out=StringIO();csv.writer(out).writerows(rows);file=SimpleNamespace(getvalue=lambda:out.getvalue().encode('utf-8-sig'))
        with patch('src.input_ui.st.file_uploader',return_value=file):
            app.run();self.assertEqual(app.session_state['farm_record'],before);self.assertFalse(app.checkbox(key='csv_review').value)
            app.checkbox(key='csv_review').check().run();app.button(key='apply_csv').click().run()
        self.assertEqual(app.session_state['farm_record'].values['day_temperature'],24)
        self.assertEqual(app.session_state['input_revision'],revision+1);self.assertIsNone(app.session_state['chosen_reference_id'])
        self.assertFalse(app.session_state['units_confirmed'])

    def test_14_confirmed_reference_comparison_dashboard_management_chat_agree(self):
        q=self.q;state=deepcopy(q.base);r=q.farm
        chosen=select_reference(q.frame,r.stage_id,r.solar_radiation,r.outside_temperature).candidates.reference_id.iloc[0]
        state['chosen_reference_id']=chosen
        _,selected,comparison=analyse_input(q.frame,r,candidate_id=chosen,confirmed_variables=state['confirmed_variables'],units_confirmed=True)
        context=build_chat_context(ROOT,q.frame,state);summary=dashboard_summary(r,comparison,chosen_id=selected)
        self.assertEqual(context['analysis']['selection']['selected'],selected)
        for key in ('day_temperature','night_temperature','day_humidity'):
            row=comparison.loc[comparison.variable.eq(key)].iloc[0];mapped=next(x for x in context['analysis']['comparison'] if x['variable']==key)
            self.assertEqual(mapped['difference'],row.difference)
        self.assertIn('%p',summary['cards'][2]['difference'])

    def test_15_reference_change_invalidates_dialogue_and_external_consent(self):
        q=self.q;app=q.app('AI 농업 챗봇',q.base);app.radio(key='chat_mode').set_value('현재 농가 맞춤형 상담').run()
        app.chat_input(key='chat_question').set_value('습도 관리').run();self.assertTrue(app.session_state['chat_messages'])
        chosen=select_reference(q.frame,q.farm.stage_id,q.farm.solar_radiation,q.farm.outside_temperature).candidates.reference_id.iloc[0]
        app.session_state['chosen_reference_id']=chosen;app.run();self.assertFalse(app.session_state['chat_messages'])
        self.assertFalse(app.exception)

    def test_16_download_bytes_csv_png_html_preserve_units_and_limits(self):
        from src.management_ux import farmer_report_csv,farmer_report_html
        from src.plots import plot_comparison
        q=self.q;r=q.farm;chosen=select_reference(q.frame,r.stage_id,r.solar_radiation,r.outside_temperature).candidates.reference_id.iloc[0]
        _,_,comparison=analyse_input(q.frame,r,candidate_id=chosen,confirmed_variables=q.base['confirmed_variables'],units_confirmed=True)
        import pandas as pd
        csv_bytes=display_comparison(comparison).to_csv(index=False).encode('utf-8-sig')
        exported=pd.read_csv(BytesIO(csv_bytes));humidity=exported.loc[exported['항목'].eq('주간 평균습도')].iloc[0]
        self.assertEqual(humidity['단위'],'%')  # 이 열은 측정 단위. 차이는 UI/보고서에서 %p로 명시.
        expected=comparison.loc[comparison.variable.eq('day_humidity')].iloc[0].difference
        self.assertAlmostEqual(humidity['차이(현재-기준)'],expected)
        report=build_check(q.frame,r,candidate_id=chosen,confirmed_variables=q.base['confirmed_variables'],units_confirmed=True,
            knowledge=load_knowledge(ROOT),links=q.links)
        self.assertIn('%p',farmer_report_csv(report).decode('utf-8-sig'))
        html=farmer_report_html(report).decode('utf-8');self.assertIn('<html',html.lower())
        fig=plot_comparison(comparison,input_kind='알고리즘 검증용 테스트 입력');buf=BytesIO();fig.savefig(buf,format='png')
        import matplotlib.pyplot as plt
        plt.close(fig);self.assertTrue(buf.getvalue().startswith(b'\x89PNG\r\n\x1a\n'))

    def test_17_css_and_config_keep_responsive_and_upload_limit(self):
        text=(ROOT/'app.py').read_text(encoding='utf-8');self.assertIn('@media(max-width:768px)',text);self.assertIn("width='stretch'",text)
        config=(self.folder/'.streamlit/config.toml').read_text(encoding='utf-8');self.assertIn('maxUploadSize = 5',config)
        self.assertNotIn('enableXsrfProtection = false',config);self.assertNotIn('enableCORS = false',config)

    def test_18_two_independent_app_sessions_do_not_share_farm_or_chat(self):
        q=self.q;a=q.app('AI 농업 챗봇',q.base);b=q.app('AI 농업 챗봇')
        a.chat_input(key='chat_question').set_value('습도 관리').run()
        self.assertNotIn('farm_record',b.session_state);self.assertFalse(b.session_state.get('chat_messages',[]))
        self.assertEqual(a.session_state['farm_record'],q.farm)

    def test_19_public_upload_requires_test_only_declaration_before_file_widget(self):
        self.assertTrue(self.isolated()['test_only_upload_gate'])

if __name__=='__main__':unittest.main()
