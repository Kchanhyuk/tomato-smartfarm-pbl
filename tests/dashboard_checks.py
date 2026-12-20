"""2단계 대시보드 검증. 입력 수치는 모두 테스트 전용이다."""
from pathlib import Path
import unittest
import pandas as pd
from streamlit.testing.v1 import AppTest
from src.benchmark import preprocess,select_reference
from src.web_service import validate_input,analyse_input,INPUT_KINDS
from src.dashboard_view import dashboard_summary,MANAGEMENT_KEYS

ROOT=Path(__file__).resolve().parents[1]


class DashboardTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.frame,_,_=preprocess(ROOT/'data')

    def app(self,record=None,confirmed=(),units=True):
        app=AppTest.from_file(str(ROOT/'app.py'),default_timeout=25)
        if record is not None:
            app.session_state['farm_record']=record
            app.session_state['confirmed_variables']=list(confirmed)
            app.session_state['units_confirmed']=units
        app.run()
        self.assertEqual(len(app.exception),0)
        return app

    def record(self):
        ref=select_reference(self.frame,'mid_01_02',1400,5).candidates.iloc[0]
        values={k:float(ref[k]) for k in MANAGEMENT_KEYS}
        values['day_humidity']+=2
        return validate_input('mid_01_02',1400,5,values,label='테스트 온실')

    def metrics(self,app):
        return {m.label:m.value for m in app.metric}

    def test_no_input_structure_and_service_links(self):
        app=self.app()
        metrics=self.metrics(app)
        self.assertEqual(len(metrics),4)
        self.assertEqual(metrics['비교 가능한 환경·생육 항목 수'],'분석 대기')
        self.assertIn(metrics['예상 수확량'],['연구용 테스트 시연 가능','연구 결과 조회 가능'])
        for key in MANAGEMENT_KEYS:
            from src.benchmark import LABELS
            self.assertTrue(any(LABELS[key] in m.value for m in app.markdown))
        self.assertEqual(len([b for b in app.button if b.key and b.key.startswith('dashboard_link_')]),5)
        self.assertNotIn('farm_record',app.session_state)

    def test_full_input_humidity_pp_and_no_fake_predictions(self):
        record=self.record()
        app=self.app(record,record.values)
        self.assertEqual(self.metrics(app)['비교 가능한 환경·생육 항목 수'],'6개')
        self.assertIn(self.metrics(app)['예상 수확량'],['연구용 테스트 시연 가능','연구 결과 조회 가능'])
        selection,chosen,result=analyse_input(self.frame,record,confirmed_variables=record.values)
        view=dashboard_summary(record,result,chosen_id=chosen,selection_status=selection.status)
        humidity=next(c for c in view['cards'] if c['key']=='day_humidity')
        self.assertEqual(humidity['difference'],'+2 %p')
        self.assertEqual(humidity['direction'],'기준보다 높음')

    def test_partial_missing_and_early_iqr_zero_count(self):
        record=validate_input('early',1200,25,{'night_temperature':23.5,'growth_length':20})
        app=self.app(record,record.values)
        self.assertEqual(self.metrics(app)['비교 가능한 환경·생육 항목 수'],'1개')
        self.assertTrue(any('현재값 미입력' in c.value for c in app.caption))
        self.assertFalse(any('None' in c.value or 'NaN' in c.value for c in app.caption))

    def test_units_and_definitions_unconfirmed(self):
        record=self.record()
        for units,confirmed in [(False,record.values),(True,())]:
            with self.subTest(units=units):
                app=self.app(record,confirmed,units)
                self.assertEqual(self.metrics(app)['비교 가능한 환경·생육 항목 수'],'0개')
                table=app.dataframe[-1].value
                self.assertTrue(table['차이(현재-기준)'].isna().all())

    def test_out_of_range_keeps_structure(self):
        app=self.app(validate_input('early',9000,25,{'co2':400}),['co2'])
        self.assertEqual(len(app.metric),4)
        self.assertEqual(self.metrics(app)['비교 가능한 환경·생육 항목 수'],'분석 대기')
        self.assertTrue(any('비교 기준이 없습니다' in i.value for i in app.info))
        self.assertIsNotNone(app.button(key='dashboard_detail'))

    def test_candidates_change_and_navigation_preservation(self):
        record=validate_input('mid_11_12',1110,11.2,{'co2':400})
        app=self.app(record,['co2'])
        self.assertIsNone(app.selectbox(key='candidate_0').value)
        self.assertEqual(self.metrics(app)['비교 가능한 환경·생육 항목 수'],'분석 대기')
        ids=select_reference(self.frame,record.stage_id,1110,11.2).candidates.reference_id.tolist()
        for rid in [ids[0],ids[-1]]:
            app.selectbox(key='candidate_0').set_value(rid).run()
            self.assertEqual(len(app.exception),0)
            self.assertEqual(app.session_state['chosen_reference_id'],rid)
            expected=analyse_input(self.frame,record,candidate_id=rid,confirmed_variables=['co2'])[2]
            self.assertEqual(app.dataframe[-1].value.iloc[9]['기준값'],expected[expected.variable.eq('co2')].iloc[0].reference)
        app.button(key='dashboard_link_AI 농업 챗봇').click().run()
        app.button(key='nav_종합 대시보드').click().run()
        self.assertEqual(app.session_state['farm_record'],record)
        self.assertEqual(app.selectbox(key='candidate_0').value,ids[-1])

    def test_dashboard_and_detail_identical_values(self):
        record=self.record()
        app=self.app(record,record.values)
        dashboard_table=app.dataframe[-1].value.copy()
        app.button(key='dashboard_detail').click().run()
        self.assertEqual(len(app.exception),0)
        self.assertEqual(app.session_state['menu'],'우수농가 환경 비교')
        pd.testing.assert_frame_equal(dashboard_table,app.dataframe[-1].value)

    def test_user_data_type_and_input_navigation(self):
        record=validate_input('early',1200,25,{},input_kind=INPUT_KINDS[1],label='사용자 제출 온실')
        app=self.app(record)
        self.assertTrue(any('사용자 제공 농가 자료' in i.value for i in app.info))
        self.assertFalse(any('테스트 입력 ·' in w.value for w in app.warning))
        app.button(key='dashboard_input').click().run()
        self.assertEqual(app.session_state['menu'],'농가 데이터 입력')
        self.assertEqual(app.session_state['farm_record'],record)


if __name__=='__main__':
    unittest.main()
