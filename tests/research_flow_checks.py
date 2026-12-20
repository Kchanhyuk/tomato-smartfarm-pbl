import unittest
from pathlib import Path
from copy import deepcopy
from unittest.mock import patch
import pandas as pd
from streamlit.testing.v1 import AppTest
from src.research_flow import save,linked,identity,invalidate,draft_from_farm,validated_links
from src.web_service import validate_input,INPUT_KINDS
from src.yield_research import load_yield_bundle,FEATURES
from src.benchmark import STAGE_IDS
from src.farm_session import retain_controls
from src.final_studies import weekly_replay

ROOT=Path(__file__).resolve().parents[1]

class FlowTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):cls.bundle=load_yield_bundle(ROOT)
    def state(self):
        values=self.bundle.training.iloc[0][list(FEATURES)].to_dict()
        record=validate_input(STAGE_IDS[0],200,10,values,input_kind=INPUT_KINDS[0])
        return dict(farm_record=record,units_confirmed=True,confirmed_variables=list(FEATURES),input_revision=1)
    def app(self):return AppTest.from_file(str(ROOT/'app.py'),default_timeout=60).run()
    def goto(self,a,n):
        key=[b.key for b in a.button if str(b.key).startswith('nav_')][n]
        return a.button(key=key).click().run()
    def test_source_linking_and_expiry(self):
        s=self.state();save(s,'yield','x',{'value':1},model=self.bundle.fingerprint,association=identity(s))['selected']=True
        self.assertIn('yield',validated_links(ROOT,s))
        s['input_revision']=2;self.assertFalse(linked(s))
    def test_stale_model_excluded(self):
        s=self.state();save(s,'yield','x',{},model='old',association=identity(s))['selected']=True
        self.assertFalse(validated_links(ROOT,s))
    def test_actual_farm_load_blocked(self):
        s=self.state();s['farm_record']=validate_input(STAGE_IDS[0],200,10,{},input_kind=INPUT_KINDS[1])
        with self.assertRaises(ValueError):draft_from_farm(s,FEATURES)
    def test_draft_is_independent(self):
        s=self.state();original=deepcopy(s['farm_record']);v=draft_from_farm(s,FEATURES);v[FEATURES[0]]=999
        self.assertEqual(s['farm_record'],original)
    def test_reference_replay_unchanged(self):
        d=pd.read_csv(next((ROOT/'data/team_data/model_2').glob('*.csv')))
        raw=weekly_replay(ROOT,d,confirmed=True,correct_units=False);fixed=weekly_replay(ROOT,d,confirmed=True)
        self.assertEqual((len(raw),raw['원 모델 출력'].notna().sum()),(37,30))
        self.assertAlmostEqual(raw['보고서 방식 0절단 출력'].sum(),604.2888,places=4)
        self.assertAlmostEqual(fixed['보고서 방식 0절단 출력'].sum(),32.4649,places=4)
    def test_yield_example_and_menu_persistence(self):
        a=self.goto(self.app(),4);a.button(key='wf_y_example').click().run();a.checkbox(key='wf_y_ack').check().run()
        self.assertFalse(a.button(key='wf_y_run').disabled)
        a.button(key='wf_y_run').click().run();self.assertEqual(len(a.exception),0)
        value=a.session_state['flow_results']['yield']['payload']['value']
        self.goto(a,0);self.goto(a,4)
        self.assertEqual(len(a.exception),0);self.assertEqual(a.session_state['flow_results']['yield']['payload']['value'],value)
        self.assertTrue(any(x.label=='현재 자료 활용' for x in a.tabs))
        a.number_input(key='wf_y_irrigation_daily').set_value(250).run()
        self.assertTrue(a.button(key='wf_y_run').disabled)
        self.assertNotIn('yield',a.session_state['flow_results'])
    def test_study_case_download_persists(self):
        a=self.goto(self.app(),4);a.button(key='wf_case_run').click().run();self.assertEqual(len(a.exception),0)
        self.assertEqual(len(a.session_state['flow_results']['weekly_case']['payload'][0]),37)
        self.goto(a,0);self.goto(a,4);self.assertEqual(len(a.exception),0)
        self.assertTrue(len(a.get('download_button')))
    def test_rf_execution_and_risk_navigation(self):
        from src.growth_research import load_growth_bundle
        b=load_growth_bundle(ROOT);row=b.training.dropna(subset=list(b.features)).iloc[0]
        a=self.goto(self.app(),5);a.selectbox(key='wf_rf_variant').select('original_condition_centering').run()
        a.selectbox(key='wf_rf_stage').select(row.stage_id).run();a.selectbox(key='wf_rf_condition').select(row.condition_id).run()
        a.button(key='wf_rf_example').click().run();a.checkbox(key='wf_rf_ack').check().run();a.button(key='wf_rf_run').click().run()
        self.assertEqual(len(a.exception),0);self.assertIn('predicted_class',a.session_state['flow_results']['rf']['payload'])
        a.selectbox(key='wf_risk_source').select('F01').run();a.button(key='wf_risk_run').click().run()
        self.assertEqual(len(a.exception),0);self.assertIn('risk',a.session_state['flow_results'])
        self.goto(a,0);self.goto(a,5);self.assertEqual(len(a.exception),0)
        self.assertIn('risk',a.session_state['flow_results'])
    def test_rule_and_control_invalidation(self):
        from src.final_studies import GROWTH
        a=self.goto(self.app(),5);a.selectbox(key='wf_rule_stage').select(STAGE_IDS[0]).run()
        for k in GROWTH:a.number_input(key='wf_rule_'+k).set_value(10).run()
        a.button(key='wf_rule_run').click().run();self.assertEqual(len(a.exception),0)
        self.assertIn('rule',a.session_state['flow_results'])
        a.number_input(key='wf_rule_stem_diameter').set_value(12).run();self.assertNotIn('rule',a.session_state['flow_results'])
    def test_hourly_charts_use_svg_without_webgl(self):
        import plotly.express as px
        original=px.line;figures=[]
        def capture(*args,**kwargs):
            figure=original(*args,**kwargs);figures.append(figure);return figure
        a=self.goto(self.app(),5)
        a.selectbox(key='wf_risk_source').select('F01').run()
        with patch('src.research_flow_ui.px.line',side_effect=capture):
            a.button(key='wf_risk_run').click().run()
        self.assertEqual(len(a.exception),0)
        self.assertEqual(len(figures),2)
        for figure in figures:
            self.assertGreater(len(figure.data[0].x),1000)
            self.assertTrue(all(trace.type=='scatter' for trace in figure.data))
