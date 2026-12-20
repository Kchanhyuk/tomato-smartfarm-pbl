"""웹 전용 검증: python -m unittest tests.web_checks -v.

기존 Colab 자동 검색(test_*.py)의 19개 테스트와 분리한다. 모든 수치는 테스트 전용이다.
"""
import csv
from io import StringIO
from pathlib import Path
from types import SimpleNamespace
import unittest
import unicodedata
from unittest.mock import patch

import pandas as pd

from src.benchmark import preprocess, select_reference, compare_farm, Selection, METRICS, STAGES, UNITS
from src.web_service import (validate_input, read_farm_csv, csv_template, analyse_input,
                              comparison_chart_data, display_comparison, INPUT_KINDS)
from src.model_contracts import MODEL_INFO, model_status

ROOT = Path(__file__).resolve().parents[1]


class WebAdapterTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.frame, _, _ = preprocess(ROOT / "data")

    def test_direct_input_missing_invalid_and_zero(self):
        record = validate_input('early', 1200, -1, {'day_humidity':0, 'co2':'-', 'yield':None})
        self.assertEqual(record.values, {'day_humidity':0})
        for stage, solar, outside, values in [
            (None,1200,25,{}), ('early',None,25,{}), ('early',1200,float('inf'),{}),
            ('early',-1,25,{}), ('early',1200,25,{'day_humidity':101}),
            ('early',1200,25,{'irrigation_ph':15}), ('early',1200,25,{'co2':True}),
            ('early',1200,25,{'typo':1})]:
            with self.subTest(values=values), self.assertRaises(ValueError):
                validate_input(stage,solar,outside,values)

    def test_csv_korean_nfd_bom_cp949_and_multiple_rows(self):
        text = '농가명,생육 시기,누적일사량,외기기온,일일 평균온도,잔존CO₂\n테스트A,생육중기(1~2월),"1,400",5,18.7,-\n테스트B,생육초기,1200,25,,350\n'
        for encoding, content in [('utf-8-sig',text), ('utf-8',unicodedata.normalize('NFD',text)), ('cp949',text)]:
            records = read_farm_csv(content.encode(encoding))
            self.assertEqual(len(records),2)
            self.assertEqual(records[0].stage_id,'mid_01_02')
            self.assertEqual(records[0].solar_radiation,1400)
            self.assertNotIn('co2',records[0].values)
            self.assertNotIn('daily_temperature',records[1].values)
            self.assertEqual(records[1].values['co2'],350)

    def test_csv_invalid_row_duplicate_header_unknown_and_empty(self):
        cases = [csv_template(), b'bad,x\n1,2\n',
            b'stage_id,stage,solar_radiation,outside_temperature\nearly,early,1200,25\n',
            b'stage_id,solar_radiation,outside_temperature\nearly,1200,25\nearly,bad,25\n',
            b'stage_id,solar_radiation,outside_temperature\nearly,1200\n',
            b'x'*(5*1024*1024+1)]
        for content in cases:
            with self.subTest(size=len(content)), self.assertRaises(ValueError):
                read_farm_csv(content)

    def test_web_result_exactly_matches_notebook_functions(self):
        record = validate_input('mid_01_02',1400,5,{'daily_temperature':18.7,'day_humidity':85.7})
        selection, chosen, result = analyse_input(self.frame,record,confirmed_variables=record.values)
        notebook_selection = select_reference(self.frame,record.stage_id,1400,5)
        expected = compare_farm(self.frame,notebook_selection,record.values,units=UNITS,confirmed_variables=record.values)
        pd.testing.assert_frame_equal(result,expected)
        self.assertEqual(chosen,notebook_selection.selected_id)
        self.assertEqual(set(comparison_chart_data(result)['정규화 편차']),set(expected.scaled_difference.dropna()))
        self.assertEqual(len(display_comparison(result)),15)

    def test_candidate_selection_no_match_and_metadata_preserved(self):
        record = validate_input('mid_11_12',1110,11.2,{'daily_temperature':18.5})
        selection, chosen, result = analyse_input(self.frame,record,confirmed_variables=record.values)
        self.assertEqual(selection.status,'ambiguous_boundary')
        self.assertIsNone(chosen); self.assertTrue(result.empty)
        for rid in selection.candidates.reference_id:
            _, chosen, result = analyse_input(self.frame,record,candidate_id=rid,confirmed_variables=record.values)
            expected_selection = Selection(selection.status,selection.message,selection.matched,selection.candidates[selection.candidates.reference_id.eq(rid)],selection.interval_count)
            expected = compare_farm(self.frame,expected_selection,record.values,units=UNITS,confirmed_variables=record.values)
            pd.testing.assert_frame_equal(result,expected)
            self.assertEqual(chosen,rid)
        _,_,pending = analyse_input(self.frame,record,candidate_id=rid,units_confirmed=False,confirmed_variables=record.values)
        self.assertTrue(pending.difference.isna().all())
        _,_,pending = analyse_input(self.frame,record,candidate_id=rid)
        self.assertTrue(pending.difference.isna().all())
        absent = validate_input('early',9000,25,{})
        self.assertTrue(analyse_input(self.frame,absent)[2].empty)
        with self.assertRaises(ValueError):
            analyse_input(self.frame,record,candidate_id='nonexistent')

    def test_models_have_no_predictions(self):
        for name in MODEL_INFO:
            response = model_status(name)
            self.assertEqual(response.status,'not_connected')
            self.assertIsNone(response.output)
            self.assertIsNone(response.model_version)


class StreamlitFlowTests(unittest.TestCase):
    def new_app(self):
        from streamlit.testing.v1 import AppTest
        app = AppTest.from_file(str(ROOT/'app.py'), default_timeout=25).run()
        self.assertEqual(len(app.exception),0)
        return app

    def test_all_menus_initially_render_without_fake_data(self):
        app = self.new_app()
        self.assertNotIn('farm_record',app.session_state)
        for menu in ['종합 대시보드','농가 데이터 입력','우수농가 환경 비교',*MODEL_INFO,'환경관리 개선안','AI 농업 챗봇']:
            app.button(key=f'nav_{menu}').click().run()
            self.assertEqual(len(app.exception),0,menu)
        self.assertNotIn('farm_record',app.session_state)

    def test_manual_submission_and_comparison_table(self):
        app = self.new_app()
        app.button(key='nav_농가 데이터 입력').click().run()
        app.selectbox(key='manual_stage').set_value(STAGES[3])
        app.button(key='manual_next').click().run()
        app.number_input(key='manual_solar').set_value(1400)
        app.number_input(key='manual_outside').set_value(5)
        app.button(key='manual_next').click().run()
        app.number_input(key='manual_daily_temperature').set_value(18.7)
        app.button(key='manual_next').click().run()
        app.button(key='manual_next').click().run()
        app.button(key='manual_next').click().run()
        app.multiselect(key='manual_confirmed').set_value(['daily_temperature'])
        app.run()
        app.checkbox(key='manual_review').check()
        app.button(key='apply_manual').click().run()
        self.assertEqual(len(app.exception),0)
        record = app.session_state['farm_record']
        self.assertEqual(record.input_kind,INPUT_KINDS[0])
        app.button(key='nav_우수농가 환경 비교').click().run()
        self.assertEqual(len(app.exception),0)
        frame,_,_ = preprocess(ROOT/'data')
        expected = analyse_input(frame,record,confirmed_variables=['daily_temperature'])[2]
        pd.testing.assert_frame_equal(app.dataframe[-1].value,display_comparison(expected))
        app.button(key='nav_종합 대시보드').click().run()
        self.assertEqual(len(app.exception),0)
        self.assertTrue(any('테스트 입력' in w.value for w in app.warning))

    def test_empty_form_rejected_without_creating_record(self):
        app = self.new_app()
        app.button(key='nav_농가 데이터 입력').click().run()
        app.button(key='manual_next').click().run()
        self.assertEqual(len(app.exception),0)
        self.assertNotIn('farm_record',app.session_state)
        self.assertTrue(any('새 입력은 적용되지 않았습니다' in e.value for e in app.error))

    def test_boundary_choice_required_and_outside_condition(self):
        app = self.new_app()
        record = validate_input('mid_11_12',1110,11.2,{'daily_temperature':18.5})
        app.session_state['farm_record'] = record
        app.session_state['confirmed_variables'] = ['daily_temperature']
        app.session_state['units_confirmed'] = True
        app.button(key='nav_우수농가 환경 비교').click().run()
        selector = app.selectbox(key='candidate_0')
        self.assertIsNone(selector.value)
        frame,_,_ = preprocess(ROOT/'data')
        rid = select_reference(frame,'mid_11_12',1110,11.2).candidates.reference_id.iloc[-1]
        selector.set_value(rid).run()
        self.assertEqual(len(app.exception),0)
        self.assertEqual(app.session_state['chosen_reference_id'],rid)
        self.assertEqual(len(app.dataframe[-1].value),15)
        app.session_state['farm_record'] = validate_input('early',9000,25,{})
        app.run()
        self.assertEqual(len(app.exception),0)
        self.assertTrue(any('비교할 기준이 없습니다' in x.value for x in app.info))

    def test_csv_row_apply_through_ui(self):
        # AppTest의 업로더 입력은 모의 파일로 연결하고 CSV 파서는 실제 실행한다.
        payload = b'stage_id,solar_radiation,outside_temperature,daily_temperature\nmid_01_02,1400,5,18.7\nearly,1200,25,25\n'
        file = SimpleNamespace(getvalue=lambda:payload)
        app = self.new_app()
        with patch('streamlit.file_uploader', return_value=file):
            app.button(key='nav_농가 데이터 입력').click().run()
            self.assertEqual(len(app.exception),0)
            app.selectbox(key='csv_row').set_value(1).run()
            app.checkbox(key='csv_units').check()
            app.multiselect(key='csv_confirmed').set_value(['daily_temperature'])
            app.checkbox(key='csv_review').check()
            app.button(key='apply_csv').click().run()
        self.assertEqual(len(app.exception),0)
        self.assertEqual(app.session_state['farm_record'].stage_id,'early')


    def test_navigation_preserves_applied_data_and_reference_choice(self):
        app = self.new_app()
        record = validate_input('mid_11_12',1110,11.2,{'daily_temperature':18.5})
        app.session_state['farm_record'] = record
        app.session_state['confirmed_variables'] = ['daily_temperature']
        app.session_state['units_confirmed'] = True
        app.button(key='nav_우수농가 환경 비교').click().run()
        frame,_,_ = preprocess(ROOT/'data')
        rid = select_reference(frame,record.stage_id,1110,11.2).candidates.reference_id.iloc[-1]
        app.selectbox(key='candidate_0').set_value(rid).run()
        for menu in ['농가 데이터 입력','AI 농업 챗봇','수확량 예측','종합 대시보드','우수농가 환경 비교']:
            app.button(key=f'nav_{menu}').click().run()
            self.assertEqual(len(app.exception),0)
            self.assertEqual(app.session_state['farm_record'],record)
            self.assertEqual(app.session_state['chosen_reference_id'],rid)
        self.assertEqual(app.selectbox(key='candidate_0').value,rid)
        self.assertEqual(app.button(key='nav_우수농가 환경 비교').proto.type,'primary')


if __name__ == '__main__':
    unittest.main()
