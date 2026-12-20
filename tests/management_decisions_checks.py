"""관리 판단용 기능 fixture. 예시 수치는 실제 농가 자료/성능이 아니다."""
from dataclasses import replace
from pathlib import Path
from tempfile import TemporaryDirectory
import json
import shutil
import unittest
from streamlit.testing.v1 import AppTest
from src.benchmark import preprocess,select_reference,METRICS
from src.web_service import validate_input
from src.management import build_check,load_knowledge,research_links
from src.management_evidence import load_evidence,RULE_PATH
from src.management_decisions import ManagementContext,decide_field,refine_support,CATEGORIES
from src.management_decisions_ui import scenario_review,selected_scenario,enrich_model_states
from src.decision_support import build_support
from src.research_scenarios import ScenarioDraft,compare_scenarios,session_context,fingerprint
from src.yield_research import FEATURES

ROOT=Path(__file__).resolve().parents[1]

class ManagementDecisionTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.frame=preprocess(ROOT/'data')[0];cls.k=load_knowledge(ROOT);cls.e=load_evidence(ROOT);cls.links=research_links(ROOT)
        cls.ref=select_reference(cls.frame,'mid_01_02',1400,5).candidates.iloc[0]

    def record(self,**values):
        data={k:float(self.ref[k]) for k in METRICS if k!='yield' and self.ref[k]==self.ref[k]}
        data.update(values)
        return validate_input('mid_01_02',1400,5,data,label='관리판단 알고리즘 fixture · 실제 농가 아님')

    def report(self,record=None,frame=None,confirmed=True):
        record=record or self.record()
        return build_check(frame if frame is not None else self.frame,record,knowledge=self.k,links=self.links,
                           units_confirmed=confirmed,confirmed_variables=record.values if confirmed else ())

    def judge(self,field,record,context=ManagementContext(),**kwargs):
        report=self.report(record,**kwargs)
        return decide_field(field,report,self.e,context,units_confirmed=kwargs.get('confirmed',True),
                            confirmed_variables=record.values if kwargs.get('confirmed',True) else ())

    def app(self,record=None):
        a=AppTest.from_file(str(ROOT/'app.py'),default_timeout=40);a.session_state['menu']='환경관리 개선안'
        if record:
            a.session_state['farm_record']=record;a.session_state['confirmed_variables']=list(record.values);a.session_state['units_confirmed']=True
        a.run();self.assertEqual(len(a.exception),0);return a

    def pair(self):
        y=self.links['yield_model'];a=y.training.iloc[0][list(FEATURES)].to_dict();b=y.training.iloc[1][list(FEATURES)].to_dict()
        units={s['name']:s['unit'] for s in y.metadata['input_schema']}
        return ScenarioDraft('yield',a,b,units,units)

    def test_01_new_evidence_separate_from_original_twelve_and_units_verified(self):
        self.assertEqual(self.k.status,'ready');self.assertEqual(len(self.k.items),12)
        self.assertEqual(self.e.status,'ready');self.assertEqual(len(self.e.items),15)
        self.assertEqual(len({r['id'] for r in self.e.items}),15)
        for r in self.e.items:
            self.assertTrue(r['origin_verified']);self.assertTrue(r['locations']);self.assertFalse(r['publication_allowed'])
            if r['bounds'] is not None:self.assertTrue(r['numeric_unit_verified'])
        co2=next(r for r in self.e.items if r['id']=='co2_qualitative')
        self.assertIsNone(co2['bounds']);self.assertEqual(co2['role'],'numeric_withheld')

    def test_02_humidity_70_vs_reference_76_is_maintain_not_increase(self):
        frame=self.frame.copy();frame['day_humidity']=76
        record=self.record(day_humidity=70);report=self.report(record,frame=frame)
        row=next(r for r in report['rows'] if r['variable']=='day_humidity');self.assertEqual(row['difference'],-6)
        d=decide_field('humidity',report,self.e,ManagementContext(),units_confirmed=True,confirmed_variables=record.values)
        self.assertEqual(d['category'],'현 상태 유지');self.assertEqual((d['ranges'][0]['lower'],d['ranges'][0]['upper']),(65,80))
        self.assertIn('높일 근거는 없습니다',d['reason'])

    def test_03_humidity_outside_and_condensation_have_different_decisions(self):
        low=self.judge('humidity',self.record(day_humidity=55))
        high=self.judge('humidity',self.record(day_humidity=85))
        wet=self.judge('humidity',self.record(day_humidity=85),ManagementContext(condensation='yes',ventilation_safe=True,confirmed=True))
        self.assertEqual(low['category'],'관리 상태 점검');self.assertEqual(high['category'],'관리 상태 점검')
        self.assertEqual(wet['category'],'조건부 개선 검토');self.assertNotEqual(wet['actions'],high['actions'])

    def test_04_within_day_range_does_not_hide_condensation(self):
        ctx=ManagementContext(condensation='yes',ventilation_safe=True,confirmed=True)
        self.assertEqual(self.judge('humidity',self.record(day_humidity=70),ctx)['category'],'조건부 개선 검토')
        unsafe=replace(ctx,ventilation_safe=False)
        self.assertEqual(self.judge('humidity',self.record(day_humidity=70),unsafe)['category'],'관리 상태 점검')

    def test_05_temperature_maintain_vs_conditional_soil_shading(self):
        self.assertEqual(self.judge('temperature',self.record(day_temperature=25,night_temperature=18))['category'],'현 상태 유지')
        ctx=ManagementContext(cultivation='soil',season='hot_retarding',light='excessive',afternoon_heat_confirmed=True,confirmed=True)
        high=self.judge('temperature',self.record(day_temperature=33),ctx)
        self.assertEqual(high['category'],'조건부 개선 검토');self.assertIn('일시 차광',str(high['actions']))
        self.assertEqual(self.judge('temperature',self.record(day_temperature=33),replace(ctx,cultivation='hydro'))['category'],'관리 상태 점검')

    def test_06_conditions_entered_without_confirmation_not_applied(self):
        ctx=ManagementContext(cultivation='soil',season='hot_retarding',light='excessive',afternoon_heat_confirmed=True)
        self.assertEqual(self.judge('temperature',self.record(day_temperature=33),ctx)['category'],'관리 상태 점검')

    def test_07_growth_observation_and_phase_change_actual_action(self):
        base=ManagementContext(cultivation='soil',phase='flower_fruit',growth_balance='vegetative_excess',soil_analysis_confirmed=True,confirmed=True)
        over=self.judge('growth',self.record(),base)
        balanced=self.judge('growth',self.record(),replace(base,growth_balance='balanced'))
        wrong=self.judge('growth',self.record(),replace(base,phase='early'))
        self.assertEqual(over['category'],'조건부 개선 검토');self.assertEqual(balanced['category'],'현 상태 유지')
        self.assertEqual(wrong['category'],'관리 상태 점검');self.assertNotEqual(over['actions'],wrong['actions'])

    def test_08_hydro_stage_changes_same_ec_decision_and_soil_cannot_borrow_it(self):
        ctx=ManagementContext(cultivation='hydro',phase='peak',nutrient_profile_confirmed=True,confirmed=True)
        record=self.record(irrigation_ec=2.3,irrigation_ph=6)
        self.assertEqual(self.judge('irrigation',record,ctx)['category'],'현 상태 유지')
        self.assertEqual(self.judge('irrigation',record,replace(ctx,phase='early'))['category'],'조건부 개선 검토')
        self.assertEqual(self.judge('irrigation',record,replace(ctx,cultivation='soil'))['category'],'추가 정보 필요')
        self.assertEqual(self.judge('irrigation',record,replace(ctx,nutrient_profile_confirmed=False))['category'],'추가 정보 필요')

    def test_09_soil_dry_fruit_fill_uses_water_method_without_dose(self):
        ctx=ManagementContext(cultivation='soil',phase='fruit_fill',root_moisture='dry',confirmed=True)
        d=self.judge('irrigation',self.record(),ctx)
        self.assertEqual(d['category'],'조건부 개선 검토');self.assertIn('분할',str(d['actions']))
        self.assertFalse(any('cc/day' in a['text'] or 'mL' in a['text'] for a in d['actions']))

    def test_10_light_management_is_not_co2_concentration_prescription(self):
        ctx=ManagementContext(phase='flower_fruit',light='insufficient',work_safe=True,confirmed=True)
        d=self.judge('co2',self.record(co2=800),ctx)
        self.assertEqual(d['category'],'조건부 개선 검토');self.assertIn('CO₂ 농도 처방이 아닙니다',d['reason'])
        self.assertIn('세척',str(d['actions']))
        plain=self.judge('co2',self.record(co2=800));self.assertEqual(plain['category'],'관리 상태 점검');self.assertFalse(plain['ranges'])

    def test_11_unconfirmed_definition_and_missing_values_never_get_range_recommendation(self):
        self.assertEqual(self.judge('humidity',self.record(day_humidity=70),confirmed=False)['category'],'추가 정보 필요')
        record=validate_input('mid_01_02',1400,5,{},label='결측검증 fixture')
        self.assertEqual(self.judge('humidity',record)['category'],'추가 정보 필요')
        self.assertEqual(self.judge('humidity',self.record(day_humidity=0))['category'],'관리 상태 점검')

    def test_12_literature_review_can_work_without_benchmark_and_never_creates_reference(self):
        record=replace(self.record(day_humidity=70),solar_radiation=100000)
        report=self.report(record);self.assertIsNone(report['selected'])
        self.assertTrue(all(r['difference'] is None for r in report['rows']))
        d=self.judge('humidity',record);self.assertEqual(d['category'],'현 상태 유지')

    def test_13_missing_or_corrupt_extra_evidence_fails_closed(self):
        with TemporaryDirectory() as folder:
            e=load_evidence(Path(folder));self.assertEqual(e.status,'missing')
            d=decide_field('humidity',self.report(self.record(day_humidity=70)),e,ManagementContext(),units_confirmed=True,confirmed_variables=['day_humidity'])
            self.assertEqual(d['category'],'추가 정보 필요')
            base=Path(folder)/RULE_PATH;base.mkdir(parents=True);(base/'catalog.json').write_text('{',encoding='utf-8')
            self.assertEqual(load_evidence(Path(folder)).status,'invalid')

    def test_14_refinement_preserves_comparison_and_research_coefficients(self):
        record=self.record(day_humidity=70);report=self.report(record)
        before=json.dumps(report,ensure_ascii=False,default=str);base=build_support(report,self.k,self.links,record)
        new=refine_support(base,report,self.e,ManagementContext(),units_confirmed=True,confirmed_variables=record.values)
        self.assertEqual(json.dumps(report,ensure_ascii=False,default=str),before)
        for a,b in zip(base['plans'],new['plans']):
            self.assertEqual([r['effect_1sd'] for r in a['research']],[r['effect_1sd'] for r in b['research']])
        self.assertEqual({d['category'] for d in new['decisions'].values()}-set(CATEGORIES),set())

    def test_15_actions_are_not_identical_across_values_or_farming_conditions(self):
        dry=self.judge('humidity',self.record(day_humidity=55))
        normal=self.judge('humidity',self.record(day_humidity=70))
        wet=self.judge('humidity',self.record(day_humidity=85),ManagementContext(condensation='yes',ventilation_safe=True,confirmed=True))
        self.assertNotEqual(dry['actions'],normal['actions']);self.assertNotEqual(normal['actions'],wet['actions'])
        for d in (dry,normal,wet):self.assertTrue(2<=len(d['actions'])<=3)

    def test_16_hwp_and_official_unit_ambiguities_are_not_operational_ranges(self):
        data=json.loads((ROOT/RULE_PATH/'rules.json').read_text(encoding='utf-8'))
        self.assertEqual(len(data['hwp_crosscheck']),5)
        self.assertTrue(all(not r['bounds'] for r in self.e.items if r['role']=='numeric_withheld'))
        self.assertEqual(next(r for r in self.e.items if r['id']=='ph_scope')['role'],'reference_only')
        self.assertIsNone(next(r for r in self.e.items if r['id']=='soil_water_stage')['bounds'])

    def test_17_independent_scenario_management_review_uses_virtual_values_only(self):
        g=self.links['growth'];row=g.training.loc[g.training.reference_id.eq('mid_11_12_003')].iloc[0]
        values=row[list(g.features)].to_dict();units={s['name']:s['unit'] for s in g.metadata['input_schema']}
        d=ScenarioDraft('growth',values,values,units,units,'original_condition_centering',row.stage_id,row.condition_id)
        result=compare_scenarios(ROOT,d,assumptions_confirmed=True)['result'];review=scenario_review(result,self.e)
        self.assertFalse(review['actual_farm_result']);self.assertIn('virtual_after',review)
        humidity=review['virtual_after']['humidity'];self.assertTrue(humidity['ranges'])
        self.assertEqual(humidity['ranges'][0]['value'],values['day_humidity'])

    def test_18_scenario_not_selected_or_changed_model_cannot_link(self):
        result=compare_scenarios(ROOT,self.pair(),assumptions_confirmed=True)['result'];farm=self.record()
        sig='fixture_signature';ctx=session_context(farm,None,0)
        state={'ds_pair_result':{'signature':sig,'response':{'status':'research_pair_only','result':result}},
            'ds_scenario_assumption':True,'ds_use_for_management':True,
            'ds_management_selected':dict(signature=sig,context=ctx,result_sha=fingerprint(result),artifact=result['artifact_fingerprint'])}
        self.assertIsNotNone(selected_scenario(state,self.links,farm,None))
        self.assertIsNone(selected_scenario({**state,'ds_use_for_management':False},self.links,farm,None))
        self.assertIsNone(selected_scenario(state,self.links,replace(farm,label='새 농가'),None))
        links={**self.links,'yield_model':replace(self.links['yield_model'],fingerprint='changed')}
        self.assertIsNone(selected_scenario(state,links,farm,None))

    def test_19_model_application_summary_separates_actual_and_independent_outputs(self):
        farm=self.record();base=build_support(self.report(farm),self.k,self.links,farm)
        result=compare_scenarios(ROOT,self.pair(),assumptions_confirmed=True)['result']
        enrich_model_states(base,result)
        for m in base['models']:self.assertIn('미제공',m['application_summary']['농가모델출력'])
        self.assertEqual(base['models'][1]['application_summary']['독립연구출력'],'사용자가 선택한 결과 있음')
        self.assertEqual(base['models'][2]['application_summary']['독립연구출력'],'미선택/미실행')

    def test_20_ui_context_changes_humidity_judgement_without_changing_farm(self):
        farm=self.record(day_humidity=70);app=self.app(farm)
        self.assertTrue(any('현 상태 유지' in m.value and '주간 평균습도' in m.value for m in app.markdown))
        app.selectbox(key='mgmt_ctx_condensation').select('yes').run()
        app.checkbox(key='mgmt_ctx_ventilation_safe').check().run();app.checkbox(key='mgmt_ctx_confirmed').check().run()
        self.assertTrue(any('조건부 개선 검토' in m.value and '결로' in m.value for m in app.markdown))
        self.assertEqual(app.session_state['farm_record'],farm)

    def test_21_ui_context_does_not_carry_to_new_farm(self):
        app=self.app(self.record());app.selectbox(key='mgmt_ctx_cultivation').select('soil').run()
        app.checkbox(key='mgmt_ctx_confirmed').check().run()
        app.session_state['farm_record']=replace(self.record(),label='새 자료');app.session_state['input_revision']=2;app.run()
        self.assertIsNone(app.selectbox(key='mgmt_ctx_cultivation').value);self.assertFalse(app.checkbox(key='mgmt_ctx_confirmed').value)

    def test_22_ui_scenario_requires_opt_in_and_input_change_clears_selection(self):
        app=self.app(self.record());d=self.pair();app.selectbox(key='ds_scenario_model').select('yield').run()
        for side,values in [('before',d.before),('after',d.after)]:
            for key,v in values.items():app.number_input(key='ds_scenario_'+side+'_'+key).set_value(float(v))
        app.run();app.checkbox(key='ds_scenario_assumption').check().run();app.button(key='ds_run').click().run()
        self.assertFalse(app.checkbox(key='ds_use_for_management').value)
        self.assertNotIn('ds_management_selected',app.session_state)
        app.checkbox(key='ds_use_for_management').check().run();self.assertIn('ds_management_selected',app.session_state)
        self.assertTrue(any('사용자 선택 독립 연구 검토' in m.value for m in app.markdown))
        app.number_input(key='ds_scenario_after_stem_diameter').set_value(float(d.after['stem_diameter'])+.1).run()
        self.assertNotIn('ds_management_selected',app.session_state)

    def test_23_model_range_or_definition_limit_does_not_generate_farm_inference(self):
        farm=self.record(irrigation_daily=1e9);base=build_support(self.report(farm,confirmed=False),self.k,self.links,farm)
        enrich_model_states(base,None)
        self.assertTrue(all(not m['service_use_allowed'] for m in base['models']))
        self.assertIn('0/',base['models'][1]['application_summary']['측정정의확인'])
        self.assertEqual(base['models'][1]['inputs'][0]['관측 범위'],'범위 밖')

    def test_24_new_evidence_is_reproducible_from_same_review_seed(self):
        from scripts.build_management_evidence import build
        from src.knowledge_documents import sha
        with TemporaryDirectory() as folder:
            root=Path(folder);base=root/RULE_PATH;base.mkdir(parents=True)
            shutil.copy2(ROOT/RULE_PATH/'seed.json',base/'seed.json')
            old=Path('reports/knowledge_base_private/stage6/document_manifest.json');(root/old).parent.mkdir(parents=True)
            shutil.copy2(ROOT/old,root/old)
            manifest=json.loads((ROOT/old).read_text(encoding='utf-8'));pdf=next(d['path'] for d in manifest['documents'] if d['type']=='official_pdf')
            (root/pdf).parent.mkdir(parents=True);shutil.copy2(ROOT/pdf,root/pdf)
            build(root);before=sha(base/'rules.json');build(root);self.assertEqual(sha(base/'rules.json'),before)
            self.assertEqual(load_evidence(root).status,'ready')

if __name__=='__main__':unittest.main()
