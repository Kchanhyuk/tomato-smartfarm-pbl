"""4단계 직접/CSV 입력 검증. 숫자는 테스트 전용이며 원본에 저장하지 않는다."""
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch
import unittest
import pandas as pd
from streamlit.testing.v1 import AppTest
from src.benchmark import STAGES
from src.web_service import validate_input,read_farm_csv
from src.input_workflow import empty_draft,validate_step,draft_record

ROOT=Path(__file__).resolve().parents[1]


class InputWorkflowTests(unittest.TestCase):
    def app(self,old=None):
        app=AppTest.from_file(str(ROOT/'app.py'),default_timeout=30)
        if old is not None:
            app.session_state['farm_record']=old
            app.session_state['chosen_reference_id']='previous_candidate'
        app.run()
        app.button(key='nav_농가 데이터 입력').click().run()
        self.assertEqual(len(app.exception),0)
        return app

    def next(self,app):
        app.button(key='manual_next').click().run()
        self.assertEqual(len(app.exception),0)

    def through_review(self,app,label='테스트 온실'):
        app.text_input(key='manual_label').set_value(label)
        app.selectbox(key='manual_stage').set_value(STAGES[3])
        self.next(app)
        app.number_input(key='manual_solar').set_value(1400)
        app.number_input(key='manual_outside').set_value(5)
        self.next(app)
        app.number_input(key='manual_daily_temperature').set_value(18.7)
        self.next(app)
        self.next(app)
        self.next(app)

    def apply(self,app):
        app.multiselect(key='manual_confirmed').set_value(['daily_temperature']).run()
        app.checkbox(key='manual_review').check()
        app.button(key='apply_manual').click().run()
        self.assertEqual(len(app.exception),0)

    def test_previous_and_menu_roundtrip_preserve_draft(self):
        app=self.app()
        app.text_input(key='manual_label').set_value('임시 온실')
        app.selectbox(key='manual_stage').set_value(STAGES[3])
        self.next(app)
        app.number_input(key='manual_solar').set_value(1400).run()
        app.button(key='manual_previous').click().run()
        self.assertEqual(app.text_input(key='manual_label').value,'임시 온실')
        self.next(app)
        self.assertEqual(app.number_input(key='manual_solar').value,1400)
        app.button(key='nav_AI 농업 챗봇').click().run()
        app.button(key='nav_농가 데이터 입력').click().run()
        self.assertEqual(app.number_input(key='manual_solar').value,1400)
        self.assertNotIn('farm_record',app.session_state)

    def test_required_stage_and_external_validation(self):
        app=self.app()
        self.next(app)
        self.assertNotIn('manual_step',app.session_state)
        self.assertTrue(app.error)
        app.selectbox(key='manual_stage').set_value(STAGES[3])
        self.next(app)
        self.next(app)
        self.assertEqual(app.session_state['manual_step'],1)
        self.assertTrue(any('누적일사량' in e.value for e in app.error))
        draft=empty_draft();draft['stage']=STAGES[3];draft['solar_radiation']=-1;draft['outside_temperature']=5
        with self.assertRaises(ValueError):validate_step(draft,1)

    def test_optional_empty_and_final_ack_required(self):
        app=self.app()
        self.through_review(app)
        app.button(key='apply_manual').click().run()
        self.assertNotIn('farm_record',app.session_state)
        self.assertTrue(any('확인' in e.value for e in app.error))
        self.apply(app)
        record=app.session_state['farm_record']
        self.assertEqual(record.values,{'daily_temperature':18.7})

    def test_unapplied_changes_leave_old_analysis_and_reset_preserves_old(self):
        old=validate_input('early',1200,25,{'co2':400},label='이전 농가')
        app=self.app(old)
        self.through_review(app)
        self.assertEqual(app.session_state['farm_record'],old)
        self.assertEqual(app.session_state['chosen_reference_id'],'previous_candidate')
        app.button(key='manual_reset').click().run()
        self.assertEqual(app.session_state['manual_draft'],empty_draft())
        self.assertEqual(app.session_state['farm_record'],old)
        self.assertIsNone(app.selectbox(key='manual_stage').value)
        app.button(key='clear_record').click().run()
        self.assertNotIn('farm_record',app.session_state)
        self.assertNotIn('chosen_reference_id',app.session_state)
        self.assertEqual(app.session_state['manual_draft'],empty_draft())

    def test_new_farm_even_same_conditions_clears_candidate(self):
        old=validate_input('mid_01_02',1400,5,{'daily_temperature':17},label='이전')
        app=self.app(old)
        self.through_review(app,'신규')
        self.apply(app)
        self.assertEqual(app.session_state['farm_record'].label,'신규')
        self.assertEqual(app.session_state['farm_record'].values['daily_temperature'],18.7)
        self.assertIsNone(app.session_state['chosen_reference_id'])
        self.assertEqual(app.session_state['input_revision'],1)

    def test_direct_and_csv_validation_results_match(self):
        draft=empty_draft();draft.update(stage=STAGES[3],solar_radiation=1400,outside_temperature=5,label='검증')
        draft['values']['daily_temperature']=18.7
        direct=draft_record(draft)
        text='label,stage_id,solar_radiation,outside_temperature,daily_temperature\n검증,mid_01_02,1400,5,18.7\n'
        self.assertEqual(direct,read_farm_csv(text.encode('utf-8-sig'))[0])

    def test_invalid_csv_and_header_only_keep_applied_data(self):
        old=validate_input('early',1200,25,{})
        for content in [b'stage_id,solar_radiation,outside_temperature\n',b'bad,data\n1,2\n',
                        b'stage_id,solar_radiation,outside_temperature\nearly,,25\n']:
            with self.subTest(content=content),patch('streamlit.file_uploader',return_value=SimpleNamespace(getvalue=lambda:content)):
                app=self.app(old)
                self.assertTrue(app.error)
                self.assertEqual(app.session_state['farm_record'],old)

    def test_csv_row_change_resets_confirmations_and_shows_full_values(self):
        content=b'stage_id,solar_radiation,outside_temperature,co2\nearly,1200,25,400\nmid_01_02,1400,5,500\n'
        with patch('streamlit.file_uploader',return_value=SimpleNamespace(getvalue=lambda:content)):
            app=self.app()
            app.checkbox(key='csv_units').check()
            app.checkbox(key='csv_review').check().run()
            app.selectbox(key='csv_row').set_value(1).run()
            self.assertFalse(app.checkbox(key='csv_units').value)
            self.assertFalse(app.checkbox(key='csv_review').value)
            self.assertTrue(any('500' in d.value.to_string() for d in app.dataframe))
            app.checkbox(key='csv_units').check()
            app.checkbox(key='csv_review').check()
            app.button(key='apply_csv').click().run()
            self.assertEqual(app.session_state['farm_record'].values,{'co2':500})
            app.button(key='csv_edit').click().run()
            self.assertFalse(app.checkbox(key='csv_review').value)
            self.assertEqual(app.session_state['farm_record'].values,{'co2':500})

    def test_applied_dashboard_detail_match_and_edit_keeps_result(self):
        app=self.app();self.through_review(app);self.apply(app)
        record=app.session_state['farm_record']
        app.button(key='input_dashboard').click().run()
        dashboard=app.dataframe[-1].value.copy()
        app.button(key='dashboard_detail').click().run()
        pd.testing.assert_frame_equal(dashboard,app.dataframe[-1].value)
        app.button(key='nav_농가 데이터 입력').click().run()
        app.button(key='manual_edit').click().run()
        app.text_input(key='manual_label').set_value('미적용 수정').run()
        self.assertEqual(app.session_state['farm_record'],record)

    def test_shared_optional_validation_rejects_invalid_but_not_empty(self):
        draft=empty_draft()
        for step in [2,3,4,5]:validate_step(draft,step)
        draft['values']['day_humidity']=101
        with self.assertRaises(ValueError):validate_step(draft,2)
        draft['values']['irrigation_ph']=15
        with self.assertRaises(ValueError):validate_step(draft,4)


if __name__=='__main__':unittest.main()
