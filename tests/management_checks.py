"""6단계 점검 테스트. 수치 fixture는 기존 기준표에서 가져온 기능 검증용이며 실제 농가가 아니다."""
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
from src.web_service import validate_input,analyse_input
from src.management import (MANAGEMENT_MENU,load_knowledge,research_links,build_check,report_csv,report_html,effect_for)
from src.factor_research import interval_text
ROOT=Path(__file__).resolve().parents[1]

class ManagementTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.frame=preprocess(ROOT/'data')[0];cls.knowledge=load_knowledge(ROOT);cls.links=research_links(ROOT)
        cls.ref=select_reference(cls.frame,'mid_01_02',1400,5).candidates.iloc[0]

    def record(self,**changes):
        values={k:float(self.ref[k]) for k in METRICS if k!='yield' and pd.notna(self.ref[k])}
        values.update(day_temperature=float(self.ref.day_temperature)+1,day_humidity=float(self.ref.day_humidity)-2)
        record=validate_input('mid_01_02',1400,5,values,label='기준표 기반 알고리즘 테스트')
        return replace(record,**changes)

    def check(self,record=None,**kwargs):
        return build_check(self.frame,record,knowledge=self.knowledge,links=self.links,**kwargs)

    def app(self,record=None,**state):
        app=AppTest.from_file(str(ROOT/'app.py'),default_timeout=35)
        app.session_state['menu']=MANAGEMENT_MENU
        if record is not None:
            app.session_state['farm_record']=record;app.session_state['confirmed_variables']=list(record.values)
            app.session_state['units_confirmed']=True
        for k,v in state.items():app.session_state[k]=v
        app.run();self.assertEqual(len(app.exception),0)
        return app

    def test_01_no_farm_no_numeric_results_and_structure(self):
        report=self.check();self.assertFalse(report['has_record']);self.assertIsNone(report['selected'])
        self.assertTrue(all(r['current'] is None and r['difference'] is None for r in report['rows']))
        app=self.app();self.assertEqual(app.metric[0].value,'데이터 입력 대기')
        self.assertTrue(all(d.disabled for d in app.get('download_button')))
        for heading in ['현재 농가 기본정보','환경관리 점검 요약','온실 환경 점검','생육 상태 점검','급액 관리 점검','관련 연구 결과','병해 및 생리장해 참고 정보']:
            self.assertIn(heading,[s.value for s in app.subheader])

    def test_02_calculations_exactly_match_shared_comparison(self):
        record=self.record();report=self.check(record,confirmed_variables=record.values,units_confirmed=True)
        _,chosen,comparison=analyse_input(self.frame,record,confirmed_variables=record.values,units_confirmed=True)
        self.assertEqual(chosen,report['selected']);self.assertEqual(len(report['rows']),14)
        for r in report['rows']:
            ref=comparison.loc[comparison.variable.eq(r['variable'])].iloc[0]
            if r['comparable']:self.assertEqual(ref.difference,r['difference'])
            else:self.assertIsNone(r['difference'])
        self.assertEqual(report['counts']['comparable']+report['counts']['pending'],14)

    def test_03_humidity_percentage_points_temperature_original_scale(self):
        record=self.record();report=self.check(record,confirmed_variables=record.values,units_confirmed=True)
        rows={r['variable']:r for r in report['rows']}
        self.assertEqual(rows['day_humidity']['difference'],-2)
        self.assertEqual(rows['day_humidity']['difference_unit'],'%p')
        self.assertIn('+1.00',rows['day_temperature']['difference_text'])
        self.assertNotIn('%',rows['day_temperature']['difference_text'])

    def test_04_missing_values_remain_missing(self):
        record=self.record(values={'day_temperature':23})
        report=self.check(record,confirmed_variables=['day_temperature'],units_confirmed=True)
        row=next(r for r in report['rows'] if r['variable']=='stem_diameter')
        self.assertEqual(row['current_text'],'미입력');self.assertIsNone(row['difference'])
        self.assertIn('0으로',row['field_checks'])

    def test_05_unconfirmed_units_or_definitions_withhold_differences(self):
        for units,confirmed in [(False,['day_temperature']),(True,[])]:
            report=self.check(self.record(),confirmed_variables=confirmed,units_confirmed=units)
            self.assertEqual(report['counts']['comparable'],0)
            self.assertTrue(all(r['difference'] is None for r in report['rows']))

    def test_06_missing_reference_or_frame_is_not_replaced(self):
        record=self.record(solar_radiation=100000)
        report=self.check(record,confirmed_variables=record.values,units_confirmed=True)
        self.assertIsNone(report['selected']);self.assertEqual(report['candidates'],[])
        report=build_check(None,record,knowledge=self.knowledge)
        self.assertIn('확인 필요',report['info']['비교상태'])

    def test_07_boundary_requires_choice_and_changed_candidate_recomputes(self):
        # 기존 전처리 구간의 공유 경계에서 복수 후보를 찾는다. 새 기준이나 농가 수치를 생성하지 않는다.
        record=None
        for _,r in self.frame.iterrows():
            solar=r.solar_radiation_upper;temp=(r.outside_temperature_lower+r.outside_temperature_upper)/2
            selection=select_reference(self.frame,r.stage_id,solar,temp)
            if len(selection.candidates)>1:
                record=replace(self.record(),stage_id=r.stage_id,solar_radiation=solar,outside_temperature=temp);break
        self.assertIsNotNone(record)
        report=self.check(record);self.assertIsNone(report['selected'])
        ids=report['candidates'];a=self.check(record,candidate_id=ids[0]);b=self.check(record,candidate_id=ids[-1])
        self.assertNotEqual(a['selected'],b['selected'])
        self.assertEqual(a['candidates'],b['candidates'])

    def test_08_stale_candidate_fails_closed(self):
        report=self.check(self.record(),candidate_id='not_in_current_search')
        self.assertIsNone(report['selected']);self.assertIn('이전 선택',report['info']['비교상태'])
        self.assertEqual(report['counts']['comparable'],0)

    def test_09_zero_iqr_does_not_block_raw_difference(self):
        frame=self.frame.copy();frame['day_temperature']=22
        record=self.record(values={'day_temperature':23})
        report=build_check(frame,record,confirmed_variables=['day_temperature'],units_confirmed=True)
        row=next(r for r in report['rows'] if r['variable']=='day_temperature')
        self.assertEqual(row['difference'],1);self.assertIsNone(row['scaled_difference'])

    def test_10_missing_reference_variable_has_no_difference(self):
        frame=self.frame.copy();frame['co2']=float('nan')
        report=build_check(frame,self.record(),confirmed_variables=['co2'],units_confirmed=True)
        row=next(r for r in report['rows'] if r['variable']=='co2')
        self.assertIsNone(row['difference']);self.assertEqual(row['reference_text'],'기준 결측')

    def test_11_stored_research_effect_is_not_multiplied_by_farm_difference(self):
        result=effect_for(self.links,'day_temperature')
        r=next(r for r in self.links['factor'].analysis['within_coefficients'] if r['variable']=='day_temperature')
        self.assertIn(f"{r['coefficient']:+.3f}",result);self.assertIn(interval_text(r,decimals=3),result)
        self.assertIn('개별 농가 효과가 아닙니다',result)

    def test_12_missing_knowledge_preserves_comparison_without_invented_guidance(self):
        with TemporaryDirectory() as folder:knowledge=load_knowledge(Path(folder))
        record=self.record();report=build_check(self.frame,record,knowledge=knowledge,
            confirmed_variables=record.values,units_confirmed=True)
        self.assertGreater(report['counts']['comparable'],0)
        self.assertTrue(all(not r['principles'] for r in report['rows']))

    def test_13_csv_has_context_units_sources_and_no_fabricated_scores(self):
        record=self.record();report=self.check(record,confirmed_variables=record.values,units_confirmed=True)
        raw=report_csv(report);self.assertTrue(raw.startswith(b'\xef\xbb\xbf'))
        table=pd.read_csv(BytesIO(raw));self.assertEqual(len(table),14)
        for column in ['자료구분','선택기준','생육시기','점검의견','관련연구','원출처URL','출처','한계','적용조건']:self.assertIn(column,table)
        self.assertTrue(table['자료구분'].str.contains('테스트').all())
        self.assertFalse(any('점수' in c or '예측량' in c for c in table.columns))

    def test_14_html_and_csv_escape_untrusted_farm_label(self):
        report=self.check(self.record(label='<script>alert(1)</script>'))
        html=report_html(report).decode('utf-8');self.assertNotIn('<script>',html);self.assertIn('&lt;script&gt;',html)
        report=self.check(self.record(label='=HYPERLINK("example")'))
        table=pd.read_csv(BytesIO(report_csv(report)));self.assertTrue(table['농가명'].str.startswith("'").all())

    def test_15_page_navigation_preserves_farm_and_reference(self):
        record=self.record();chosen=self.ref.reference_id
        app=self.app(record,chosen_reference_id=chosen)
        app.button(key='management_factor').click().run();self.assertEqual(len(app.exception),0)
        app.button(key='nav_'+MANAGEMENT_MENU).click().run();self.assertEqual(len(app.exception),0)
        self.assertEqual(app.session_state['farm_record'],record);self.assertEqual(app.session_state['chosen_reference_id'],chosen)

    def test_16_new_farm_and_clear_never_leave_stale_check(self):
        app=self.app(self.record());self.assertTrue(any('+1.00' in m.value for m in app.markdown))
        app.session_state['farm_record']=self.record(values={'day_temperature':float(self.ref.day_temperature)-3})
        app.run();self.assertTrue(any('-3.00' in m.value for m in app.markdown));self.assertFalse(any('+1.00' in m.value for m in app.markdown))
        del app.session_state['farm_record'];app.run();self.assertEqual(app.metric[0].value,'데이터 입력 대기')

    def test_17_research_predictions_not_imported_or_model_loaded_automatically(self):
        with patch('src.management_ui.inspect_growth_model',side_effect=AssertionError('명시적 조회 전 로드 금지')):
            app=self.app(self.record(),yield_test_result={'value':999999},growth_test_result={'class':1,'probability':.99})
            self.assertIsNone(app.selectbox(key='management_growth_variant').value)
            self.assertFalse(any('999999' in m.value for m in app.markdown))

    def test_18_explicit_importance_and_variant_change(self):
        app=self.app();app.selectbox(key='management_growth_variant').select('original_condition_centering').run()
        app.button(key='management_importance').click().run();self.assertEqual(len(app.exception),0)
        self.assertEqual(len(app.dataframe),1)
        app.selectbox(key='management_growth_variant').select('fixed_stage_centering').run()
        self.assertEqual(len(app.dataframe),0)

    def test_19_missing_research_is_graceful_and_service_remains_blocked(self):
        from src.factor_research import ResearchResult
        from src.yield_research import YieldServiceAdapter
        from src.growth_research import GrowthServiceAdapter
        links={**self.links,'factor':ResearchResult('missing','기능 검증용 산출물 누락')}
        with patch('src.management_ui.research_links',return_value=links):
            app=self.app();self.assertTrue(any('산출물 누락' in i.value for i in app.info))
        self.assertEqual(YieldServiceAdapter().analyse({}).status,'service_blocked')
        self.assertEqual(GrowthServiceAdapter().analyse({}).status,'service_blocked')

    def test_20_actual_farm_values_not_written_to_disk(self):
        with patch('pathlib.Path.write_text',side_effect=AssertionError('농가 자료 저장 금지')),patch('pathlib.Path.write_bytes',side_effect=AssertionError('농가 자료 저장 금지')):
            report=self.check(self.record());self.assertTrue(report_csv(report));self.assertTrue(report_html(report))

if __name__=='__main__':unittest.main()
