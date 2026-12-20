"""6단계 종합 지원. 수치는 기준표 기반 기능 fixture이며 실제 농가·성능 자료가 아니다."""
from copy import deepcopy
from dataclasses import replace
from io import BytesIO
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
import pandas as pd
from streamlit.testing.v1 import AppTest
from src.benchmark import preprocess,select_reference,METRICS
from src.web_service import validate_input
from src.management import load_knowledge,research_links,build_check
from src.management_ux import farmer_report_csv
from src.decision_support import build_support,decision_csv,decision_html
from src.research_scenarios import (ScenarioDraft,prepare_pair,compare_scenarios,scenario_signature,
    session_context,result_is_current,SCENARIO_ASSUMPTION)
from src.yield_research import FEATURES,prepare_test_input,predict_research_test,YieldServiceAdapter
from src.growth_research import prepare_growth_input,predict_growth_test,GrowthServiceAdapter

ROOT=Path(__file__).resolve().parents[1]

class DecisionSupportTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.frame=preprocess(ROOT/'data')[0];cls.links=research_links(ROOT);cls.knowledge=load_knowledge(ROOT)
        cls.ref=select_reference(cls.frame,'mid_01_02',1400,5).candidates.iloc[0]
        cls.y=cls.links['yield_model'];cls.g=cls.links['growth']
        cls.yunits={s['name']:s['unit'] for s in cls.y.metadata['input_schema']}
        cls.gunits={s['name']:s['unit'] for s in cls.g.metadata['input_schema']}
        cls.grow=cls.g.training.loc[cls.g.training.reference_id.eq('mid_11_12_003')].iloc[0]

    def farm(self,**changes):
        values={k:float(self.ref[k]) for k in METRICS if k!='yield' and pd.notna(self.ref[k])}
        return replace(validate_input('mid_01_02',1400,5,values,label='종합 지원 알고리즘 fixture'),**changes)

    def check(self,record=None,**kwargs):
        report=build_check(self.frame,record,knowledge=self.knowledge,links=self.links,**kwargs)
        support=build_support(report,self.knowledge,self.links,record,
            units_confirmed=kwargs.get('units_confirmed',False),confirmed_variables=kwargs.get('confirmed_variables',()))
        return report,support

    def ydraft(self):
        a=self.y.training.iloc[0][list(FEATURES)].to_dict();b=self.y.training.iloc[1][list(FEATURES)].to_dict()
        return ScenarioDraft('yield',a,b,self.yunits.copy(),self.yunits.copy())

    def gdraft(self,variant='original_condition_centering'):
        row=self.grow;values=row[list(self.g.features)].to_dict()
        return ScenarioDraft('growth',values.copy(),values.copy(),self.gunits.copy(),self.gunits.copy(),
            variant,row.stage_id,row.condition_id if variant=='original_condition_centering' else None)

    def app(self,farm=None):
        a=AppTest.from_file(str(ROOT/'app.py'),default_timeout=40);a.session_state['menu']='환경관리 개선안'
        if farm:
            a.session_state['farm_record']=farm;a.session_state['confirmed_variables']=list(farm.values);a.session_state['units_confirmed']=True
        a.run();self.assertEqual(len(a.exception),0);return a

    def test_01_connections_have_exact_official_evidence_and_shared_variables(self):
        _,support=self.check(self.farm());index={i['knowledge_id']:i for i in self.knowledge.items}
        self.assertTrue(support['connections'])
        for edge in support['connections']:
            item=index[edge['knowledge_id']];self.assertEqual(edge['variables'],item['variables'])
            self.assertEqual(edge['rationale'],item['summary']);self.assertFalse(edge['causal_claim']);self.assertFalse(edge['diagnosis'])
            self.assertIn('인쇄',edge['source']);self.assertGreater(len(edge['fields']),1)

    def test_02_plans_have_actions_preconditions_followup_and_limits(self):
        _,support=self.check(self.farm());self.assertEqual(len(support['plans']),5)
        for p in support['plans']:
            for k in ('current_state','related_variables','action','before','after','rationale','required_data','action_provenance'):
                self.assertTrue(p[k])
            self.assertIn('보류',p['conditional_method'])
        self.assertIn('설치된',support['plans'][0]['action']);self.assertIn('설정',support['plans'][0]['before'])

    def test_03_effect_direction_and_ci_exactly_match_stored_results(self):
        _,support=self.check(self.farm());source={r['variable']:r for r in self.links['factor'].analysis['within_coefficients']}
        for p in support['plans']:
            for r in p['research']:
                original=source[r['variable']];self.assertEqual(r['effect_1sd'],original['coefficient'])
                self.assertEqual((r['ci_lower'],r['ci_upper']),(original['ci95_lower'],original['ci95_upper']))
                self.assertIn('개별 농가 인과효과 아님',r['scope'])

    def test_04_missing_knowledge_has_no_invented_edges_or_sources(self):
        with TemporaryDirectory() as folder:k=load_knowledge(Path(folder))
        report=build_check(self.frame,self.farm(),knowledge=k)
        support=build_support(report,k,self.links,self.farm())
        self.assertEqual(support['connections'],[]);self.assertTrue(all(not p['sources'] for p in support['plans']))
        self.assertTrue(all('보류' in p['rationale'] for p in support['plans']))

    def test_05_no_farm_partial_unknown_or_no_reference_stays_pending(self):
        for farm in (None,self.farm(values={'co2':400}),self.farm(solar_radiation=100000)):
            report,support=self.check(farm)
            self.assertTrue(all(r['difference'] is None for r in report['rows']))
            self.assertFalse(support['actual_farm_inference'])
            self.assertTrue(all(not m['service_use_allowed'] for m in support['models']))

    def test_06_farm_readiness_reports_missing_units_definitions_and_ranges(self):
        farm=self.farm(values={'irrigation_daily':10000000,'stem_diameter':0})
        _,support=self.check(farm)
        rows=support['models'][1]['inputs'];self.assertEqual(rows[0]['관측 범위'],'범위 밖')
        self.assertEqual(rows[1]['현재 적용값'],0)
        self.assertTrue(all(r['단위 확인']=='미확인' for r in rows))
        self.assertTrue(all(r['측정 정의 확인']=='미확인' for r in rows))
        self.assertIn('실제 병해',support['models'][2]['reason'])

    def test_07_procedural_order_not_deviation_ranking_and_input_immutable(self):
        report,support=self.check(self.farm());original=json.dumps(report,default=str,ensure_ascii=False)
        self.assertEqual([t['phase'] for t in support['timeline']],['지금 확인할 사항','지속적으로 기록할 사항','다음 생육 조사에서 확인할 사항','추가 자료 확보 후 검토할 관리 방법'])
        decision_csv(report,support);decision_html(report,support)
        self.assertEqual(json.dumps(report,default=str,ensure_ascii=False),original)

    def test_08_research_predictions_never_called_for_farm_support(self):
        with patch('src.research_scenarios.predict_research_test',side_effect=AssertionError('농가 추론 금지')),patch('src.research_scenarios.predict_growth_test',side_effect=AssertionError('농가 분류 금지')):
            self.check(self.farm())
        self.assertEqual(YieldServiceAdapter().analyse({}).status,'service_blocked')
        self.assertEqual(GrowthServiceAdapter().analyse({}).status,'service_blocked')

    def test_09_scenario_requires_explicit_assumption_and_typed_manual_input(self):
        self.assertEqual(compare_scenarios(ROOT,self.ydraft())['status'],'assumption_required')
        self.assertEqual(compare_scenarios(ROOT,self.farm(),assumptions_confirmed=True)['status'],'invalid_input')
        self.assertEqual(compare_scenarios(ROOT,replace(self.ydraft(),input_kind='actual_farm'),assumptions_confirmed=True)['status'],'invalid_input')

    def test_10_yield_pair_matches_existing_runner_and_reports_arithmetic_difference(self):
        draft=self.ydraft();out=compare_scenarios(ROOT,draft,assumptions_confirmed=True)
        self.assertEqual(out['status'],'research_pair_only');result=out['result']
        for side in ('before','after'):
            request=prepare_test_input(getattr(draft,side),getattr(draft,side+'_units'),self.y)
            expected=predict_research_test(ROOT,request,assumptions_confirmed=True)
            self.assertEqual(result[side]['output'],expected.output)
        self.assertEqual(result['difference']['model_output_difference'],result['after']['output']['value']-result['before']['output']['value'])
        self.assertNotIn('increase_rate',result['difference']);self.assertIsNone(result['difference']['aggregation_period'])

    def test_11_mm_cm_conversion_is_once_and_raw_inputs_remain_separate(self):
        d=self.ydraft();values=d.before.copy();values['inflorescence_height']*=10
        draft=replace(d,before=values,before_units={**d.before_units,'inflorescence_height':'mm'},after=d.before)
        out=compare_scenarios(ROOT,draft,assumptions_confirmed=True)['result']
        self.assertAlmostEqual(out['difference']['model_output_difference'],0,places=12)
        self.assertEqual(out['before']['output']['inputs']['inflorescence_height'],d.before['inflorescence_height'])
        self.assertEqual(out['before']['output']['raw_inputs']['inflorescence_height'],values['inflorescence_height'])

    def test_12_both_rf_variants_match_existing_runner_and_class_order(self):
        for variant in ('original_condition_centering','fixed_stage_centering'):
            draft=self.gdraft(variant);out=compare_scenarios(ROOT,draft,assumptions_confirmed=True)
            self.assertEqual(out['status'],'research_pair_only');result=out['result']
            request=prepare_growth_input(self.g,variant,draft.stage_id,draft.condition_id,draft.before,draft.before_units)
            expected=predict_growth_test(ROOT,request,assumptions_confirmed=True)
            self.assertEqual(result['before']['output'],expected.output)
            self.assertEqual(result['after']['output']['class_order'],[0,1])
            self.assertFalse(result['difference']['class_changed'])
            self.assertEqual(result['difference']['class_probability_difference'],{'0':0,'1':0})

    def test_13_all_missing_bad_unit_and_nonfinite_values_block_before_inference(self):
        d=self.ydraft();bad=[replace(d,after={**d.after,'stem_diameter':None}),
            replace(d,after={**d.after,'stem_diameter':float('inf')}),replace(d,after_units={**d.after_units,'stem_diameter':'cm'}),
            replace(d,after={**d.after,'stem_diameter':-1})]
        with patch('src.research_scenarios.predict_research_test',side_effect=AssertionError('검증 실패 추론 금지')):
            for draft in bad:self.assertIsNone(compare_scenarios(ROOT,draft,assumptions_confirmed=True)['result'])

    def test_14_domain_extrapolation_and_rf_missing_context_block(self):
        d=self.ydraft();out=compare_scenarios(ROOT,replace(d,after={**d.after,'irrigation_daily':1e9}),assumptions_confirmed=True)
        self.assertEqual(out['status'],'withheld')
        g=self.gdraft()
        for draft in (replace(g,variant=None),replace(g,condition_id='nearest_not_allowed'),replace(g,stage_id='early')):
            self.assertIsNone(compare_scenarios(ROOT,draft,assumptions_confirmed=True)['result'])

    def test_15_combination_domain_and_missing_rf_means_not_bypassed(self):
        with patch('src.research_scenarios.input_domain',return_value=('outside_combination','모의 조합 범위 밖')),patch('src.research_scenarios.predict_research_test',side_effect=AssertionError('조합 보류')):
            self.assertEqual(compare_scenarios(ROOT,self.ydraft(),assumptions_confirmed=True)['status'],'withheld')
        with patch('src.research_scenarios.growth_input_domain',return_value=('missing_reference','모의 참조 평균 누락')),patch('src.research_scenarios.predict_growth_test',side_effect=AssertionError('참조 보류')):
            self.assertIsNone(compare_scenarios(ROOT,self.gdraft(),assumptions_confirmed=True)['result'])

    def test_16_runtime_and_loading_failure_never_return_partial_pair(self):
        from src.model_contracts import ModelResponse
        with patch('src.research_scenarios.runtime_status',return_value=(False,'모의 Python/패키지 불일치')):
            self.assertEqual(compare_scenarios(ROOT,self.ydraft(),assumptions_confirmed=True)['status'],'runtime_unavailable')
        ok=predict_research_test(ROOT,prepare_test_input(self.ydraft().before,self.yunits,self.y),assumptions_confirmed=True)
        with patch('src.research_scenarios.predict_research_test',side_effect=[ok,ModelResponse('load_error','모의 두 번째 로딩 실패')]):
            out=compare_scenarios(ROOT,self.ydraft(),assumptions_confirmed=True)
            self.assertIsNone(out['result']);self.assertEqual(out['status'],'execution_withheld')

    def test_17_model_missing_and_fingerprint_change_fail_closed(self):
        from src.yield_research import YieldBundle
        with patch('src.research_scenarios.load_yield_bundle',return_value=YieldBundle('missing','검증용 누락')):
            self.assertIsNone(compare_scenarios(ROOT,self.ydraft(),assumptions_confirmed=True)['result'])
        ok=predict_research_test(ROOT,prepare_test_input(self.ydraft().before,self.yunits,self.y),assumptions_confirmed=True)
        wrong=replace(ok,output={**ok.output,'artifact_fingerprint':'changed'})
        with patch('src.research_scenarios.predict_research_test',return_value=wrong):
            self.assertEqual(compare_scenarios(ROOT,self.ydraft(),assumptions_confirmed=True)['status'],'artifact_changed')

    def test_18_state_signature_changes_for_inputs_model_reference_farm_and_units(self):
        draft=self.ydraft();context=session_context(self.farm(),'a',1);sig=scenario_signature(draft,self.y,context)
        saved={'signature':sig};self.assertTrue(result_is_current(saved,sig,True));self.assertFalse(result_is_current(saved,sig,False))
        for changed in (replace(draft,after={**draft.after,'stem_diameter':draft.after['stem_diameter']+.1}),replace(draft,after_units={**draft.after_units,'inflorescence_height':'mm'})):
            self.assertNotEqual(sig,scenario_signature(changed,self.y,context))
        self.assertNotEqual(sig,scenario_signature(draft,self.y,session_context(self.farm(),'b',1)))
        self.assertNotEqual(sig,scenario_signature(draft,self.y,session_context(self.farm(label='다른 입력'),'a',2)))
        self.assertNotEqual(sig,scenario_signature(draft,replace(self.y,fingerprint='new'),context))

    def test_19_report_preserves_legacy_detail_and_separates_manual_scenario(self):
        report,support=self.check(self.farm());scenario=compare_scenarios(ROOT,self.ydraft(),assumptions_confirmed=True)['result']
        table=pd.read_csv(BytesIO(decision_csv(report,support,scenario)),dtype=object,keep_default_na=False)
        original=pd.read_csv(BytesIO(farmer_report_csv(report)),dtype=object,keep_default_na=False)
        pd.testing.assert_frame_equal(table.iloc[:19][original.columns].reset_index(drop=True),original)
        self.assertIn('분야별 실행 계획',set(table['영역']));self.assertIn('연구용 시나리오 · 실제 농가와 별도',set(table['영역']))
        html=decision_html(report,support,scenario).decode('utf-8');self.assertIn('실행 후 확인',html)
        self.assertIn('별도 연구용 시나리오',html);self.assertIn('실제 농가 분석 아님',html)

    def test_20_report_escapes_farm_names_and_writes_no_private_data(self):
        report,support=self.check(self.farm(label='<script>bad()</script>'))
        with patch('pathlib.Path.write_text',side_effect=AssertionError('농가 디스크 저장 금지')),patch('pathlib.Path.write_bytes',side_effect=AssertionError('농가 디스크 저장 금지')):
            self.assertNotIn('<script>',decision_html(report,support).decode('utf-8'));self.assertTrue(decision_csv(report,support))

    def test_21_new_ui_no_farm_or_model_default_and_keeps_all_old_sections(self):
        app=self.app();self.assertIsNone(app.selectbox(key='ds_scenario_model').value)
        self.assertEqual(app.metric[0].value,'데이터 입력 대기')
        self.assertTrue(all(not e.proto.expanded for e in app.expander))
        self.assertIn('단계별 관리 계획',[s.value for s in app.subheader])
        self.assertTrue(all(d.disabled for d in app.get('download_button')))

    def test_22_ui_yield_pair_is_separate_and_edit_resets_result_and_assumption(self):
        farm=self.farm();app=self.app(farm);app.selectbox(key='ds_scenario_model').select('yield').run();d=self.ydraft()
        self.assertTrue(all(n.value is None for n in app.number_input))
        for side,values in [('before',d.before),('after',d.after)]:
            for k,v in values.items():app.number_input(key='ds_scenario_'+side+'_'+k).set_value(float(v))
        app.run();app.checkbox(key='ds_scenario_assumption').check().run();app.button(key='ds_run').click().run()
        self.assertEqual(len(app.exception),0);self.assertIn('ds_pair_result',app.session_state)
        self.assertEqual(app.session_state['farm_record'],farm)
        self.assertTrue(any(m.label.startswith('기존 테스트') for m in app.metric))
        app.number_input(key='ds_scenario_after_stem_diameter').set_value(float(d.after['stem_diameter'])+.1).run()
        self.assertNotIn('ds_pair_result',app.session_state);self.assertFalse(app.checkbox(key='ds_scenario_assumption').value)
        self.assertFalse(any(m.label.startswith('기존 테스트') for m in app.metric))

    def test_23_ui_rf_variant_stage_and_context_are_explicit(self):
        app=self.app(self.farm());app.selectbox(key='ds_scenario_model').select('growth').run()
        self.assertIsNone(app.selectbox(key='ds_scenario_variant').value);self.assertIsNone(app.selectbox(key='ds_scenario_stage').value)
        app.selectbox(key='ds_scenario_variant').select('original_condition_centering').run()
        app.selectbox(key='ds_scenario_stage').select(self.grow.stage_id).run()
        self.assertIsNone(app.selectbox(key='ds_scenario_condition').value);self.assertTrue(app.button(key='ds_run').disabled)

    def test_24_ui_menu_navigation_and_reset_preserve_farm_and_candidate(self):
        farm=self.farm();app=self.app(farm);app.session_state['chosen_reference_id']=self.ref.reference_id
        app.selectbox(key='ds_scenario_model').select('yield').run()
        app.number_input(key='ds_scenario_before_stem_diameter').set_value(9.45).run()
        app.button(key='nav_종합 대시보드').click().run();app.button(key='nav_환경관리 개선안').click().run()
        self.assertEqual(app.number_input(key='ds_scenario_before_stem_diameter').value,9.45)
        app.button(key='ds_reset').click().run();self.assertEqual(len(app.exception),0)
        self.assertEqual(app.session_state['farm_record'],farm);self.assertEqual(app.session_state['chosen_reference_id'],self.ref.reference_id)

    def test_25_ui_rf_pair_runs_with_explicit_context_and_actual_inputs(self):
        app=self.app(self.farm());d=self.gdraft()
        app.selectbox(key='ds_scenario_model').select('growth').run()
        app.selectbox(key='ds_scenario_variant').select(d.variant).run()
        app.selectbox(key='ds_scenario_stage').select(d.stage_id).run()
        app.selectbox(key='ds_scenario_condition').select(d.condition_id).run()
        for side,values in [('before',d.before),('after',d.after)]:
            for k,v in values.items():app.number_input(key='ds_scenario_'+side+'_'+k).set_value(float(v))
        app.run();app.checkbox(key='ds_scenario_assumption').check().run();app.button(key='ds_run').click().run()
        self.assertEqual(len(app.exception),0)
        result=app.session_state['ds_pair_result']['response']['result']
        self.assertEqual(result['before']['output']['actual_pipeline_input']['condition_id'],d.condition_id)
        self.assertEqual(result['after']['output']['class_order'],[0,1])
        self.assertTrue(any(x.key=='ds_download' for x in app.get('download_button')))
        app.selectbox(key='ds_scenario_variant').select('fixed_stage_centering').run()
        self.assertNotIn('ds_pair_result',app.session_state)

    def test_26_farm_change_removes_previous_scenario_without_copying_new_farm(self):
        farm=self.farm();app=self.app(farm);d=self.ydraft();app.selectbox(key='ds_scenario_model').select('yield').run()
        for side,values in [('before',d.before),('after',d.after)]:
            for k,v in values.items():app.number_input(key='ds_scenario_'+side+'_'+k).set_value(float(v))
        app.run();app.checkbox(key='ds_scenario_assumption').check().run();app.button(key='ds_run').click().run()
        self.assertIn('ds_pair_result',app.session_state)
        app.session_state['farm_record']=self.farm(label='다른 적용 자료');app.session_state['input_revision']=2;app.run()
        self.assertNotIn('ds_pair_result',app.session_state)
        self.assertEqual(app.number_input(key='ds_scenario_before_stem_diameter').value,d.before['stem_diameter'])

    def test_27_unit_change_clears_height_and_requires_new_assumption(self):
        app=self.app();app.selectbox(key='ds_scenario_model').select('yield').run()
        app.number_input(key='ds_scenario_before_inflorescence_height').set_value(19.45).run()
        app.checkbox(key='ds_scenario_assumption').check().run()
        app.selectbox(key='ds_scenario_before_height_unit').select('mm').run()
        self.assertIsNone(app.number_input(key='ds_scenario_before_inflorescence_height').value)
        self.assertFalse(app.checkbox(key='ds_scenario_assumption').value)
        self.assertEqual(len(app.exception),0)

    def test_28_research_pair_json_contains_provenance_context_and_no_service_activation(self):
        result=compare_scenarios(ROOT,self.gdraft(),assumptions_confirmed=True)['result']
        loaded=json.loads(json.dumps(result,ensure_ascii=False,allow_nan=False))
        self.assertEqual(loaded['data_kind'],'independent_manual_research_scenario')
        self.assertFalse(loaded['service_use_allowed']);self.assertFalse(loaded['actual_farm_inference'])
        self.assertEqual(loaded['assumption'],SCENARIO_ASSUMPTION)
        for side in ('before','after'):
            self.assertTrue(loaded[side]['model_version']);self.assertTrue(loaded[side]['output']['artifact_fingerprint'])
            self.assertEqual(loaded[side]['output']['input_kind'],'research_test_only')
            self.assertIn('actual_pipeline_input',loaded[side]['output'])

if __name__=='__main__':unittest.main()
