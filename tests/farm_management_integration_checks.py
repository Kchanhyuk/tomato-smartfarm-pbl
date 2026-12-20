"""등록 테스트 전용 fixture. 실제 농가의 결과/성능 검증과 구분한다."""
from dataclasses import asdict,replace
from copy import deepcopy
from io import BytesIO
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch
import json
import unittest
import unicodedata
import pandas as pd
from streamlit.testing.v1 import AppTest
from src.benchmark import preprocess,METRICS,STAGES,UNITS
from src.web_service import validate_input,read_farm_csv,INPUT_KINDS
from src.management import build_check,load_knowledge,research_links
from src.management_evidence import load_evidence
from src.management_decisions import ManagementContext,refine_support
from src.decision_support import build_support
from src.farm_context import validate_context,bind_context,applied_context,read_context_csv,extended_template
from src.farm_research_bridge import load_registered_draft,prepare_registered,execute_registered,linked_results,exact_conditions
from src.farm_management_integration import integrate_management,integrated_csv,integrated_html
from src.yield_research import prepare_test_input,predict_research_test,FEATURES

ROOT=Path(__file__).resolve().parents[1]

class FarmManagementIntegrationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.frame=preprocess(ROOT/'data')[0];cls.links=research_links(ROOT)
        cls.k=load_knowledge(ROOT);cls.e=load_evidence(ROOT)
        cls.g=cls.links['growth'].training.loc[lambda d:d.reference_id.eq('mid_11_12_003')].iloc[0]

    def farm(self,**changes):
        ref=self.frame.loc[self.frame.reference_id.eq(self.g.reference_id)].iloc[0]
        values={k:float(ref[k]) for k in METRICS if k!='yield' and pd.notna(ref[k])};values.update(changes)
        return validate_input(ref.stage_id,(ref.solar_radiation_lower+ref.solar_radiation_upper)/2,
            (ref.outside_temperature_lower+ref.outside_temperature_upper)/2,values,label='최종 통합 검증용 테스트 · 실제 농가 아님')

    def state(self,record=None):
        record=record or self.farm()
        state=dict(farm_record=record,units_confirmed=True,confirmed_variables=list(record.values),input_revision=1,chosen_reference_id=None)
        bind_context(state,record,{});return state

    def analysis(self,record=None,ctx=ManagementContext(),linked=None):
        record=record or self.farm();report=build_check(self.frame,record,knowledge=self.k,links=self.links,
            units_confirmed=True,confirmed_variables=record.values)
        support=refine_support(build_support(report,self.k,self.links,record),report,self.e,ctx,
            units_confirmed=True,confirmed_variables=record.values)
        return report,support,integrate_management(report,support,ctx,self.links,record,linked)

    def app(self,record=None,menu='환경관리 개선안'):
        app=AppTest.from_file(str(ROOT/'app.py'),default_timeout=45)
        for k,v in self.state(record).items():app.session_state[k]=v
        app.session_state['menu']=menu;app.run();self.assertEqual(len(app.exception),0)
        return app

    def test_01_optional_context_absent_has_no_assumed_values(self):
        self.assertEqual(validate_context(),ManagementContext())
        text='stage_id,solar_radiation,outside_temperature\nearly,1200,25\n'
        records,contexts=read_context_csv(text.encode(),input_kind=INPUT_KINDS[0])
        self.assertEqual(records,read_farm_csv(text.encode()));self.assertEqual(contexts,[ManagementContext()])

    def test_02_extended_csv_matches_legacy_measurements_and_supports_nfd_cp949(self):
        base='stage_id,solar_radiation,outside_temperature,day_humidity'
        text=base+',context_cultivation,context_phase,context_condensation,context_confirmed\nmid_01_02,1400,5,70,수경재배,early,yes,true\n'
        for content in (text.encode('cp949'),unicodedata.normalize('NFD',text).encode('utf-8-sig')):
            records,contexts=read_context_csv(content,input_kind=INPUT_KINDS[0])
            self.assertEqual(records[0].values,{'day_humidity':70.});self.assertEqual(contexts[0].cultivation,'hydro')
            self.assertTrue(contexts[0].confirmed)

    def test_03_invalid_context_is_rejected_not_guessed(self):
        for data in ({'cultivation':'자동선택'},{'confirmed':'yes'},{'unexpected':'soil'}):
            with self.assertRaises(ValueError):validate_context(data)
        for suffix in ('context_confirmed\nmaybe','context_phase\ninvalid'):
            text='stage_id,solar_radiation,outside_temperature,'+suffix.replace('\n','\nearly,1200,25,')+'\n'
            with self.assertRaises(ValueError):read_context_csv(text.encode(),input_kind=INPUT_KINDS[0])

    def test_04_context_binds_to_record_revision_and_never_changes_measurements(self):
        record=self.farm();state=self.state(record);before=deepcopy(record)
        bind_context(state,record,dict(cultivation='soil',confirmed=True))
        self.assertEqual(applied_context(state,record).cultivation,'soil');self.assertEqual(record,before)
        state['input_revision']+=1;self.assertEqual(applied_context(state,record),ManagementContext())

    def test_05_csv_template_empty_and_multiple_rows_have_separate_context(self):
        with self.assertRaises(ValueError):read_context_csv(extended_template(),input_kind=INPUT_KINDS[0])
        text='stage_id,solar_radiation,outside_temperature,context_cultivation\nearly,1200,25,soil\nmid_01_02,1400,5,hydro\n'
        records,contexts=read_context_csv(text.encode(),input_kind=INPUT_KINDS[0])
        self.assertEqual(len(records),2);self.assertEqual([c.cultivation for c in contexts],['soil','hydro'])

    def test_06_real_farm_and_misleading_label_cannot_load_or_execute(self):
        actual=replace(self.farm(),input_kind=INPUT_KINDS[1],label='테스트라는 이름의 실제 농가')
        state=self.state(actual)
        with self.assertRaises(ValueError):load_registered_draft(state)
        with self.assertRaises(ValueError):execute_registered(ROOT,state,self.links,self.frame,'yield',assumptions_confirmed=True)

    def test_07_loading_draft_does_not_execute_or_change_applied_data(self):
        state=self.state();before=deepcopy(state['farm_record'])
        with patch('src.farm_research_bridge.predict_research_test',side_effect=AssertionError('자동 실행 금지')):
            load_registered_draft(state)
        self.assertEqual(state['farm_record'],before);self.assertNotIn('registered_test_results',state)
        state['registered_test_draft']['values']['stem_diameter']=999
        with self.assertRaises(ValueError):prepare_registered(state,self.links,self.frame,'yield')

    def test_08_missing_definitions_values_and_outside_domain_are_blocked(self):
        for state in (self.state(),self.state(self.farm(irrigation_daily=1e9)),self.state(self.farm(stem_diameter=None))):
            if state['farm_record'].values.get('irrigation_daily',0)<1e9 and 'stem_diameter' in state['farm_record'].values:
                state['confirmed_variables']=[]
            load_registered_draft(state)
            with self.assertRaises(ValueError):prepare_registered(state,self.links,self.frame,'yield')

    def test_09_explicit_assumption_required_and_result_matches_saved_pipeline(self):
        state=self.state();load_registered_draft(state)
        with self.assertRaises(ValueError):execute_registered(ROOT,state,self.links,self.frame,'yield')
        req,b=prepare_registered(state,self.links,self.frame,'yield')
        expected=predict_research_test(ROOT,req,assumptions_confirmed=True)
        result=execute_registered(ROOT,state,self.links,self.frame,'yield',assumptions_confirmed=True)
        self.assertEqual(asdict(result['response']),asdict(expected));self.assertFalse(result['reused'])
        self.assertFalse(result['response'].output['actual_farm_inference'])

    def test_10_exact_valid_result_is_reused_without_another_inference(self):
        state=self.state();load_registered_draft(state);execute_registered(ROOT,state,self.links,self.frame,'yield',assumptions_confirmed=True)
        with patch('src.farm_research_bridge.predict_research_test',side_effect=AssertionError('일치 결과 재실행 금지')):
            reused=execute_registered(ROOT,state,self.links,self.frame,'yield',assumptions_confirmed=True)
        self.assertTrue(reused['reused']);self.assertIn('yield',linked_results(state,self.links,self.frame))

    def test_11_existing_independent_test_is_only_explicitly_linked_when_identical(self):
        state=self.state();load_registered_draft(state);req,b=prepare_registered(state,self.links,self.frame,'yield')
        response=predict_research_test(ROOT,req,assumptions_confirmed=True)
        state['yield_test_result']=(req,b.fingerprint,response)
        self.assertEqual(linked_results(state,self.links,self.frame),{})
        with patch('src.farm_research_bridge.predict_research_test',side_effect=AssertionError('중복 실행')):
            result=execute_registered(ROOT,state,self.links,self.frame,'yield',assumptions_confirmed=True)
        self.assertIn('독립',result['origin']);self.assertFalse(linked_results(state,self.links,self.frame)['yield']['actual_farm_result'])

    def test_12_context_units_record_reference_revision_changes_invalidate_link(self):
        original=self.state();load_registered_draft(original);execute_registered(ROOT,original,self.links,self.frame,'yield',assumptions_confirmed=True)
        for key,value in [('units_confirmed',False),('confirmed_variables',[]),('input_revision',2),('chosen_reference_id','changed'),
                          ('farm_record',replace(original['farm_record'],label='새 입력')),('applied_farm_context',None)]:
            state=deepcopy(original);state[key]=value
            self.assertFalse(linked_results(state,self.links,self.frame),key)

    def test_13_model_fingerprint_version_or_result_tampering_is_excluded(self):
        state=self.state();load_registered_draft(state);execute_registered(ROOT,state,self.links,self.frame,'yield',assumptions_confirmed=True)
        for bundle in (replace(self.links['yield_model'],fingerprint='changed'),
                       replace(self.links['yield_model'],metadata={**self.links['yield_model'].metadata,'model_version':'changed'})):
            self.assertFalse(linked_results(state,{**self.links,'yield_model':bundle},self.frame))
        state['registered_test_results']['yield']['response'].output['value']=999
        self.assertFalse(linked_results(state,self.links,self.frame))

    def test_14_rf_needs_explicit_variant_and_exact_environment_reference(self):
        state=self.state();load_registered_draft(state)
        for variant,condition in ((None,None),('original_condition_centering','近似')):
            with self.assertRaises(ValueError):prepare_registered(state,self.links,self.frame,'growth',variant,condition)
        self.assertIn(self.g.condition_id,exact_conditions(self.frame,state['farm_record']))
        result=execute_registered(ROOT,state,self.links,self.frame,'growth',variant='original_condition_centering',
            condition=self.g.condition_id,assumptions_confirmed=True)
        output=result['response'].output
        self.assertEqual(output['predicted_class'],0);self.assertEqual(round(output['class_probabilities']['0'],4),.8697)
        self.assertIsNone(integrate_management(*self.analysis()[:2],ManagementContext(),self.links,state['farm_record'])['default_rf_variant'])

    def test_15_fixed_stage_rf_is_separate_explicit_research_variant(self):
        state=self.state();load_registered_draft(state)
        result=execute_registered(ROOT,state,self.links,self.frame,'growth',variant='fixed_stage_centering',assumptions_confirmed=True)
        self.assertEqual(result['response'].status,'research_only');self.assertIsNone(result['response'].output['condition_id'])

    def test_16_recommendation_trace_resolves_and_separates_reference_only(self):
        report,support,result=self.analysis(self.farm(day_humidity=70))
        self.assertEqual(len(result['recommendations']),5)
        for r in result['recommendations']:
            for identity in r['used_evidence']+r['reference_only']:self.assertIn(identity,result['evidence_catalog'])
        humidity=next(r for r in result['recommendations'] if r['field']=='humidity')
        self.assertIn('literature:air_humidity',humidity['used_evidence']);self.assertEqual(humidity['category'],'현 상태 유지')
        self.assertTrue(any(e['kind']=='조건 내 회귀' for e in result['evidence_catalog'].values()))
        self.assertFalse(result['actual_farm_inference']);self.assertFalse(result['service_use_allowed'])

    def test_17_measurement_and_context_changes_produce_different_recommendations(self):
        a=self.analysis(self.farm(day_humidity=70))[2]
        b=self.analysis(self.farm(day_humidity=85))[2]
        c=self.analysis(self.farm(day_humidity=70),ManagementContext(condensation='yes',ventilation_safe=True,confirmed=True))[2]
        r=lambda x:next(r for r in x['recommendations'] if r['field']=='humidity')
        self.assertNotEqual(r(a)['category'],r(b)['category']);self.assertEqual(r(c)['category'],'조건부 개선 검토')
        self.assertNotEqual(r(a)['actions'],r(c)['actions']);self.assertIn('context',r(c)['used_evidence'])

    def test_18_registered_result_changes_research_followup_not_farm_judgement(self):
        state=self.state();load_registered_draft(state);execute_registered(ROOT,state,self.links,self.frame,'yield',assumptions_confirmed=True)
        a=self.analysis(state['farm_record'])[2];b=self.analysis(state['farm_record'],linked=linked_results(state,self.links,self.frame))[2]
        self.assertEqual([r['category'] for r in a['recommendations']],[r['category'] for r in b['recommendations']])
        growth=next(r for r in b['recommendations'] if r['field']=='growth')
        self.assertIn('registered_research:yield',growth['used_evidence']);self.assertIn('연구 해석',growth['after'])
        self.assertTrue(all(m['actual_farm_output'] is None for m in b['model_status']))

    def test_19_invalidated_research_never_enters_management_recommendations(self):
        state=self.state();load_registered_draft(state);execute_registered(ROOT,state,self.links,self.frame,'yield',assumptions_confirmed=True)
        state['farm_record']=replace(state['farm_record'],input_kind=INPUT_KINDS[1])
        result=self.analysis(state['farm_record'],linked=linked_results(state,self.links,self.frame))[2]
        self.assertFalse(result['linked_research']);self.assertFalse(any(k.startswith('registered_research:') for k in result['evidence_catalog']))

    def test_20_exports_include_trace_preserve_original_details_and_escape(self):
        record=replace(self.farm(),label='=1+1<script>')
        report,support,result=self.analysis(record)
        csv=pd.read_csv(BytesIO(integrated_csv(report,support,result)))
        self.assertEqual(len(csv[csv['영역'].eq('항목별 상세·연구 근거')]),14)
        self.assertTrue(csv.loc[csv['영역'].eq('통합 판단 근거 추적'),'사용근거ID'].notna().all())
        self.assertTrue(csv['농가명'].dropna().str.startswith("'").all())
        html=integrated_html(report,support,result).decode();self.assertNotIn('<script>',html)
        self.assertIn('&lt;script&gt;',html);self.assertIn('농가 맞춤형 종합 환경관리 제안',html)

    def test_21_ui_optional_context_survives_steps_without_applying_early(self):
        farm=self.farm();app=self.app(farm,'농가 데이터 입력')
        app.selectbox(key='manual_ctx_cultivation').select('hydro').run()
        app.selectbox(key='manual_stage').set_value(STAGES[3]);app.button(key='manual_next').click().run()
        app.button(key='manual_previous').click().run()
        self.assertEqual(app.selectbox(key='manual_ctx_cultivation').value,'hydro')
        self.assertEqual(app.session_state['farm_record'],farm)
        self.assertIsNone(applied_context(app.session_state,farm).cultivation)

    def test_22_ui_final_apply_binds_context_and_reset_only_clears_draft(self):
        app=self.app(menu='농가 데이터 입력')
        app.selectbox(key='manual_ctx_cultivation').select('soil').run()
        app.checkbox(key='manual_ctx_confirmed').check().run()
        app.selectbox(key='manual_stage').set_value(STAGES[3]);app.button(key='manual_next').click().run()
        app.number_input(key='manual_solar').set_value(1400);app.number_input(key='manual_outside').set_value(5)
        for _ in range(4):app.button(key='manual_next').click().run()
        app.checkbox(key='manual_review').check();app.button(key='apply_manual').click().run()
        farm=app.session_state['farm_record'];self.assertEqual(applied_context(app.session_state,farm).cultivation,'soil')
        app.button(key='manual_reset').click().run()
        self.assertNotIn('manual_context_draft',app.session_state)
        self.assertEqual(applied_context(app.session_state,farm).cultivation,'soil')
        app.button(key='nav_환경관리 개선안').click().run()
        self.assertEqual(app.selectbox(key='mgmt_ctx_cultivation').value,'soil');self.assertEqual(len(app.exception),0)

    def test_23_ui_csv_row_context_applies_and_remains_on_menu_change(self):
        content=b'stage_id,solar_radiation,outside_temperature,context_cultivation,context_confirmed\nearly,1200,25,soil,true\nmid_01_02,1400,5,hydro,false\n'
        with patch('streamlit.file_uploader',return_value=SimpleNamespace(getvalue=lambda:content)):
            app=self.app(menu='농가 데이터 입력');app.selectbox(key='csv_row').select(1).run()
            app.checkbox(key='csv_units').check();app.checkbox(key='csv_review').check();app.button(key='apply_csv').click().run()
            self.assertEqual(applied_context(app.session_state,app.session_state['farm_record']).cultivation,'hydro')
            app.button(key='nav_환경관리 개선안').click().run()
            self.assertEqual(app.selectbox(key='mgmt_ctx_cultivation').value,'hydro');self.assertFalse(app.checkbox(key='mgmt_ctx_confirmed').value)

    def test_24_ui_farmer_summary_precedes_research_and_details_collapsed(self):
        app=self.app();headers=[s.value for s in app.subheader]
        self.assertLess(headers.index('종합 환경관리 제안'),headers.index('환경관리 점검 요약'))
        self.assertTrue(all(not e.proto.expanded for e in app.expander))
        self.assertIsNone(app.selectbox(key='management_growth_variant').value)

    def test_25_ui_explicit_registered_run_invalidation_and_actual_farm_block(self):
        app=self.app();farm=app.session_state['farm_record'];app.button(key='registered_load').click().run()
        app.selectbox(key='registered_model').select('yield').run()
        self.assertTrue(app.button(key='registered_run').disabled)
        app.checkbox(key='registered_assumption').check().run();app.button(key='registered_run').click().run()
        self.assertEqual(len(app.exception),0);self.assertIn('yield',app.session_state['registered_test_results'])
        self.assertTrue(any('등록 테스트의 연구 출력' in m.value for m in app.markdown))
        self.assertEqual(app.session_state['farm_record'],farm)
        app.selectbox(key='mgmt_ctx_condensation').select('yes').run()
        self.assertFalse(linked_results(app.session_state,self.links,self.frame))
        app.session_state['farm_record']=replace(farm,input_kind=INPUT_KINDS[1]);app.run()
        self.assertTrue(app.button(key='registered_load').disabled);self.assertEqual(len(app.exception),0)

    def test_26_empty_farm_keeps_structure_no_inference_and_no_disk_writes(self):
        with patch('src.farm_research_bridge.predict_research_test',side_effect=AssertionError('자동 추론 금지')):
            app=AppTest.from_file(str(ROOT/'app.py'),default_timeout=40);app.session_state['menu']='환경관리 개선안';app.run()
            self.assertEqual(len(app.exception),0);self.assertTrue(app.button(key='registered_load').disabled)
        report,support,result=self.analysis()
        with patch('pathlib.Path.write_text',side_effect=AssertionError('농가 저장 금지')),patch('pathlib.Path.write_bytes',side_effect=AssertionError('농가 저장 금지')):
            self.assertTrue(integrated_csv(report,support,result));self.assertTrue(integrated_html(report,support,result))

    def test_27_runtime_incompatible_even_cached_research_cannot_be_linked(self):
        state=self.state();load_registered_draft(state);execute_registered(ROOT,state,self.links,self.frame,'yield',assumptions_confirmed=True)
        with patch('src.farm_research_bridge.runtime_status',return_value=(False,'환경 버전 불일치')):
            self.assertFalse(linked_results(state,self.links,self.frame))
            with self.assertRaises(ValueError):execute_registered(ROOT,state,self.links,self.frame,'yield',assumptions_confirmed=True)

    def test_28_malformed_previous_result_is_not_reused(self):
        state=self.state();load_registered_draft(state);request,bundle=prepare_registered(state,self.links,self.frame,'yield')
        state['yield_test_result']=(request,bundle.fingerprint,{'value':99999})
        result=execute_registered(ROOT,state,self.links,self.frame,'yield',assumptions_confirmed=True)
        self.assertFalse(result['reused']);self.assertNotEqual(result['response'].output['value'],99999)

if __name__=='__main__':unittest.main()
