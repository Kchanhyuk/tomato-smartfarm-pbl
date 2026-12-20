"""7-5: 기존 승인 fixture의 CSV/실제 AppTest 메뉴 왕복. 실제 농가01/외부 API와 구분."""
from copy import deepcopy
from dataclasses import asdict,replace
from io import StringIO
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch,Mock
import csv
import json
import unittest
from streamlit.testing.v1 import AppTest
from tests import chatbot_checks
from src.benchmark import METRICS,select_reference
from src.web_service import INPUT_KINDS
from src.farm_context import bind_context,applied_context
from src.farm_session import apply_farm,clear_farm,checkpoint_farm,ensure_farm_session
from src.chatbot_context import build_chat_context
from src.chatbot_service import answer_local,add_question,clear_conversation
from src.chatbot_gemini import GeminiSettings
from src.chatbot_generation import grant_consent,consent_valid,generate_answer,SYSTEM
from src.chatbot_rights import load_external_knowledge
from src.farm_research_bridge import load_registered_draft,execute_registered,linked_results

ROOT=Path(__file__).resolve().parents[1]
CONFIG=GeminiSettings('dummy-quality-secret','gemini-3.5-flash-lite',True,True)
MENUS=('종합 대시보드','농가 데이터 입력','우수농가 환경 비교','수확량 영향 요인 분석','수확량 예측','생육 이상 진단','환경관리 개선안','AI 농업 챗봇')
QUESTIONS=('토마토 재배 시 온도와 습도는 어떻게 관리해야 하나요?','그렇다면 야간 온도는 어떻게 관리해야 하나요?',
    '현재 우리 농장의 환경관리 개선안을 알려주세요.','수확량을 높이려면 어떤 환경 요인을 관리해야 하나요?',
    '배꼽썩음과의 발생 원인과 예방법을 알려주세요.')

class ChatbotQualityTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        chatbot_checks.ChatbotTests.setUpClass();cls.frame=chatbot_checks.ChatbotTests.frame;cls.links=chatbot_checks.ChatbotTests.links;cls.farm=chatbot_checks.ChatbotTests.farm
        cls.base=deepcopy(chatbot_checks.ChatbotTests.state);cls.context=build_chat_context(ROOT,cls.frame,cls.base)
        cls.rights=load_external_knowledge(ROOT)

    def app(self,menu='농가 데이터 입력',state=None):
        app=AppTest.from_file(str(ROOT/'app.py'),default_timeout=45)
        for k,v in (state or {}).items():app.session_state[k]=deepcopy(v)
        app.session_state['menu']=menu;app.run();self.assertFalse(app.exception);return app

    def state(self,app):
        result={}
        for key in ('farm_record','units_confirmed','confirmed_variables','input_revision','chosen_reference_id','applied_farm_context'):
            try:result[key]=app.session_state[key]
            except KeyError:pass
        return result

    def fixture_csv(self):
        # 현재 저장소에 사용자 테스트농가01 CSV가 없다. 기존 unit fixture의 값만 직렬화한다.
        out=StringIO();writer=csv.writer(out);keys=['stage_id','solar_radiation','outside_temperature','label',*METRICS,'context_cultivation','context_confirmed']
        writer.writerow(keys);writer.writerow([self.farm.stage_id,self.farm.solar_radiation,self.farm.outside_temperature,self.farm.label,
            *[self.farm.values.get(k) for k in METRICS],'hydro','true'])
        return out.getvalue().encode('utf-8-sig')

    def apply_csv(self,app):
        file=SimpleNamespace(getvalue=self.fixture_csv)
        with patch('src.input_ui.st.file_uploader',return_value=file):
            app.run();app.checkbox(key='csv_units').check().run()
            app.multiselect(key='csv_confirmed').set_value(list(self.base['confirmed_variables'])).run()
            app.checkbox(key='csv_review').check().run();app.button(key='apply_csv').click().run()
        self.assertFalse(app.exception)

    def test_01_csv_final_apply_all_eight_menus_twice_and_rerun(self):
        app=self.app();self.apply_csv(app)
        app.button(key='nav_우수농가 환경 비교').click().run()
        candidate=next((s for s in app.selectbox if s.key and s.key.startswith('candidate_')),None)
        if candidate:candidate.select_index(0).run()
        before=self.state(app)
        for menu in [*MENUS,*reversed(MENUS),'농가 데이터 입력']:
            with self.subTest(menu=menu):
                app.button(key='nav_'+menu).click().run();app.run()
                self.assertFalse(app.exception);self.assertEqual(self.state(app),before)
                self.assertEqual(applied_context(self.state(app),before['farm_record']).cultivation,'hydro')
        self.assertTrue(any('마지막 적용 자료 유지' in s.value for s in app.success))

    def test_02_csv_uploader_gone_last_applied_values_still_visible(self):
        app=self.app();self.apply_csv(app);record=app.session_state['farm_record']
        app.button(key='nav_종합 대시보드').click().run();app.button(key='nav_농가 데이터 입력').click().run()
        self.assertEqual(app.session_state['farm_record'],record)
        self.assertTrue(any('마지막 적용값 확인' in x.label for x in app.expander))

    def test_03_draft_edits_and_reset_do_not_apply(self):
        app=self.app(state=self.base);before=self.state(app)
        app.text_input(key='manual_label').set_value('적용하지 않은 초안').run()
        app.button(key='nav_종합 대시보드').click().run();self.assertEqual(self.state(app),before)
        app.button(key='nav_농가 데이터 입력').click().run();app.button(key='manual_reset').click().run()
        self.assertEqual(self.state(app),before)

    def test_04_explicit_clear_is_not_restored_and_new_session_is_empty(self):
        app=self.app(state=self.base);app.button(key='clear_record').click().run()
        app.button(key='nav_종합 대시보드').click().run();self.assertNotIn('farm_record',app.session_state)
        self.assertNotIn('farm_record',self.app('AI 농업 챗봇').session_state)

    def test_05_new_apply_invalidates_old_reference_link_and_consent(self):
        state=deepcopy(self.base);state.update(chosen_reference_id='old',registered_test_results={'yield':'old'},chat_gen_consent={'old':True})
        apply_farm(state,replace(self.farm,label='새로 적용한 테스트'),[],False)
        self.assertIsNone(state['chosen_reference_id']);self.assertNotIn('registered_test_results',state);self.assertNotIn('chat_gen_consent',state)
        self.assertEqual(state['input_revision'],2);self.assertFalse(state['units_confirmed'])

    def test_06_snapshots_are_separate_and_missing_projection_can_recover(self):
        state={};apply_farm(state,self.farm,self.base['confirmed_variables'],True)
        ensure_farm_session(state);state['farm_record'].values['day_temperature']=24
        self.assertEqual(state['_applied_farm_session']['farm_record'].values['day_temperature'],23)
        state.pop('farm_record');ensure_farm_session(state);self.assertEqual(state['farm_record'],self.farm)
        clear_farm(state);ensure_farm_session(state);self.assertNotIn('farm_record',state)

    def test_07_dialogue_mode_reset_and_menu_do_not_change_farm(self):
        app=self.app('AI 농업 챗봇',self.base);before=self.state(app)
        app.radio(key='chat_mode').set_value('현재 농가 맞춤형 상담').run();app.button(key='chat_suggest_0').click().run()
        messages=deepcopy(app.session_state['chat_messages'])
        app.button(key='nav_수확량 예측').click().run();app.button(key='nav_AI 농업 챗봇').click().run()
        self.assertEqual(app.session_state['chat_messages'],messages);self.assertEqual(self.state(app),before)
        app.button(key='chat_reset').click().run();self.assertEqual(self.state(app),before)
        app.radio(key='chat_mode').set_value('일반 토마토 재배 상담').run();self.assertEqual(self.state(app),before)

    def test_08_generative_session_consent_survives_menu_and_no_automatic_request(self):
        with patch('src.chatbot_ui._settings',return_value=CONFIG),patch('src.chatbot_generation.sdk_generate_natural') as model:
            app=self.app('AI 농업 챗봇',self.base);app.radio(key='chat_engine').set_value('Gemini 생성형 상담').run()
            app.checkbox(key='chat_gen_ack').check().run();consent=deepcopy(app.session_state['chat_gen_consent'])
            for menu in ('환경관리 개선안','수확량 예측','AI 농업 챗봇'):
                app.button(key='nav_'+menu).click().run()
            self.assertTrue(app.checkbox(key='chat_gen_ack').value);self.assertEqual(app.session_state['chat_gen_consent'],consent)
            model.assert_not_called()

    def test_09_valid_registered_result_survives_menu_widget_lifecycle(self):
        app=self.app('환경관리 개선안',self.base)
        app.button(key='registered_load').click().run();app.selectbox(key='registered_model').set_value('yield').run()
        app.checkbox(key='registered_assumption').check().run();app.button(key='registered_run').click().run()
        original=deepcopy(app.session_state['registered_test_results'])
        for menu in ('AI 농업 챗봇','수확량 영향 요인 분석','환경관리 개선안'):
            app.button(key='nav_'+menu).click().run();self.assertFalse(app.exception)
        self.assertEqual(app.session_state['registered_test_results'],original)
        self.assertTrue(app.checkbox(key='registered_assumption').value)

    def test_10_general_temperature_humidity_provides_verified_numeric_references(self):
        answer=answer_local(self.context,'general',QUESTIONS[0]);text=str(answer['consultation'])
        self.assertIn('65',text);self.assertIn('80',text);self.assertIn('주간',text);self.assertIn('야간',text)
        self.assertTrue(all(s['evidence_ids'] for s in answer['consultation']));self.assertNotIn(self.farm.label,str(answer))

    def test_11_explicit_night_followup_has_night_not_day_target(self):
        state={};add_question(state,self.context,'general',QUESTIONS[0]);answer=add_question(state,self.context,'general',QUESTIONS[1])['answer']
        ids=[r['knowledge_id'] for r in answer['references']]
        self.assertEqual(ids[0],'management:night_temperature');self.assertNotIn('management:day_temperature',ids)
        self.assertIn('15.5',str(answer['consultation']));self.assertIn('새벽',answer['summary'])

    def test_12_implicit_followup_preserves_night_and_does_not_request_values(self):
        state={};add_question(state,self.context,'farm',QUESTIONS[1]);message=add_question(state,self.context,'farm','그럼 어떻게 하면 되나요?')
        self.assertIn('야간',message['resolved_question']);self.assertIn('temperature',message['topics'])
        self.assertNotIn('농가 데이터를 먼저 적용',message['answer']['summary'])

    def test_13_comprehensive_question_covers_all_five_management_fields(self):
        answer=answer_local(self.context,'farm',QUESTIONS[2])
        self.assertEqual({t['field'] for t in answer['decision_trace']},{'temperature','humidity','co2','growth','irrigation'})
        self.assertEqual(sum(p['kind']=='현재 적용 자료의 로컬 분석' for p in answer['parts']),5)

    def test_14_current_values_differences_equal_existing_comparison(self):
        answer=answer_local(self.context,'farm',QUESTIONS[2]);text=str(answer)
        for key in ('day_temperature','night_temperature','day_humidity','co2'):
            row=next(r for r in self.context['analysis']['comparison'] if r['variable']==key)
            self.assertIn(row['current_text'],text);self.assertIn(row['difference_text'],text)

    def test_15_yield_question_uses_all_three_researches_and_roles(self):
        answer=answer_local(self.context,'farm',QUESTIONS[3]);ids={r['knowledge_id'] for r in answer['references']}
        self.assertIn('research:yield',ids);self.assertIn('research:growth',ids);self.assertTrue(any(i.startswith('research:factor:') for i in ids))
        self.assertIn('대리',str(answer['consultation']));self.assertTrue(any(s['role']=='연구 요약' for s in answer['consultation']))

    def test_16_ber_question_uses_ber_and_conditioned_water_management(self):
        answer=answer_local(self.context,'general',QUESTIONS[4]);ids=[r['knowledge_id'] for r in answer['references']]
        self.assertEqual(ids[0],'rda2020_check_ber');self.assertIn('수분',str(answer['consultation']));self.assertIn('칼슘',answer['summary'])
        self.assertFalse(any('research:' in i for i in ids));self.assertIn('현장',str(answer))

    def test_17_conclusions_change_with_values_context_and_missing(self):
        before=answer_local(self.context,'farm','습도 관리')
        record=replace(self.farm,values={**self.farm.values,'day_humidity':90})
        state={**self.base,'farm_record':record};bind_context(state,record,{'condensation':'yes','ventilation_safe':True,'confirmed':True})
        changed=answer_local(build_chat_context(ROOT,self.frame,state),'farm','습도 관리')
        self.assertNotEqual(before['summary'],changed['summary']);self.assertIn('환기',str(changed['consultation']))
        missing=replace(self.farm,values={k:None for k in self.farm.values})
        answer=answer_local(build_chat_context(ROOT,self.frame,{**self.base,'farm_record':missing}),'farm',QUESTIONS[2])
        self.assertIn('추가 정보 필요',answer['summary'])

    def test_18_no_farm_no_reference_and_missing_knowledge_are_useful_without_fake(self):
        context=build_chat_context(ROOT,self.frame,{})
        self.assertIn('자료가 없습니다',answer_local(context,'farm',QUESTIONS[2])['summary'])
        out=build_chat_context(ROOT,self.frame,{**self.base,'farm_record':replace(self.farm,solar_radiation=1e9)})
        answer=answer_local(out,'farm',QUESTIONS[2]);self.assertFalse(out['analysis']['selection']['selected'])
        self.assertTrue(answer['consultation']);self.assertIn('비교',str(answer))
        from src.chatbot_knowledge import Corpus
        empty={**context,'corpus':Corpus((),'empty')}
        self.assertIn('부족',answer_local(empty,'general',QUESTIONS[0])['summary'])

    def test_19_related_research_linked_exact_and_invalidated_on_change(self):
        state=deepcopy(self.base);load_registered_draft(state);execute_registered(ROOT,state,self.links,self.frame,'yield',assumptions_confirmed=True)
        answer=answer_local(build_chat_context(ROOT,self.frame,state),'farm',QUESTIONS[3])
        self.assertTrue(any(p['kind']=='정확히 연결된 등록 테스트 연구' for p in answer['parts']))
        state['input_revision']+=1;answer=answer_local(build_chat_context(ROOT,self.frame,state),'farm',QUESTIONS[3])
        self.assertFalse(any(p['kind']=='정확히 연결된 등록 테스트 연구' for p in answer['parts']))

    def test_20_no_actual_inference_and_local_privacy_during_generated_fallback(self):
        actual=build_chat_context(ROOT,self.frame,{**self.base,'farm_record':replace(self.farm,input_kind=INPUT_KINDS[1])})
        transport=Mock(side_effect=AssertionError('외부 요청 금지'))
        result=generate_answer(ROOT,actual,CONFIG,{},'farm',QUESTIONS[2],transport=transport)
        self.assertEqual(result['status'],'local');transport.assert_not_called()
        self.assertEqual(len(answer_local(actual,'farm',QUESTIONS[2])['decision_trace']),5)

    def test_21_optional_generated_sections_allow_direct_simple_answers(self):
        from src.chatbot_generation import build_packet,validate_generated
        state={};grant_consent(state,self.context,self.rights,CONFIG,'general');add_question(state,self.context,'general',QUESTIONS[1])
        packet=build_packet(self.context,self.rights,CONFIG,'general',QUESTIONS[1],state)
        raw=json.dumps(dict(answer='야간 보온과 환기는 겨울 작형과 외기 조건에 맞춰 검토하세요.',actions=[],before=[],after=[],citation_ids=[packet.sources[0]['knowledge_id']]))
        value=validate_generated(raw,packet,self.context,CONFIG);self.assertFalse(value['before']);self.assertFalse(value['after']);self.assertIn('빈 배열',SYSTEM)

    def test_22_api_error_keeps_concrete_local_answer_and_no_extra_calls(self):
        state={};grant_consent(state,self.context,self.rights,CONFIG,'general');message=add_question(state,self.context,'general',QUESTIONS[0])
        transport=Mock(side_effect=TimeoutError('private details'))
        result=generate_answer(ROOT,self.context,CONFIG,state,'general',QUESTIONS[0],transport=transport)
        self.assertEqual(result['status'],'local');self.assertEqual(transport.call_count,1)
        self.assertIn('65',str(message['answer']['consultation']))

    def test_23_questions_have_different_answers_and_traceable_real_sources(self):
        answers=[answer_local(self.context,'farm' if i in (2,3) else 'general',q) for i,q in enumerate(QUESTIONS)]
        self.assertEqual(len({a['summary'] for a in answers}),5)
        allowed={d.knowledge_id for d in self.context['corpus'].documents}
        for answer in answers:
            self.assertTrue({r['knowledge_id'] for r in answer['references']}<=allowed)
            self.assertTrue(all(r['location'] for r in answer['references']))

    def test_24_local_readable_supplement_visible_with_gemini_not_hidden(self):
        def output(settings,packet):return json.dumps(dict(answer='주야간 관리 조건을 구분하세요.',actions=[],before=[],after=[],citation_ids=[packet.sources[0]['knowledge_id']]))
        with patch('src.chatbot_ui._settings',return_value=CONFIG),patch('src.chatbot_generation.sdk_generate_natural',side_effect=output):
            app=self.app('AI 농업 챗봇');app.radio(key='chat_engine').set_value('Gemini 생성형 상담').run()
            app.checkbox(key='chat_gen_ack').check().run();app.chat_input(key='chat_question').set_value(QUESTIONS[0]).run()
            self.assertFalse(app.exception);self.assertTrue(app.session_state['chat_messages'][-1].get('generation'))
            self.assertTrue(any('65' in m.value for m in app.markdown))
            self.assertTrue(any(e.label=='연결 상태·검색 및 API 진단' and not e.proto.expanded for e in app.expander))

    def test_25_pure_session_and_answer_helpers_do_not_write_data(self):
        state=deepcopy(self.base)
        with patch('pathlib.Path.write_text',side_effect=AssertionError('파일 저장 금지')),patch('pathlib.Path.write_bytes',side_effect=AssertionError('파일 저장 금지')):
            ensure_farm_session(state);checkpoint_farm(state);answer_local(self.context,'farm',QUESTIONS[2]);clear_conversation(state)
            self.assertEqual(state['farm_record'],self.farm)

    def test_26_generic_our_farm_phrase_is_not_an_identifier_but_actual_data_stays_blocked(self):
        from src.chatbot_generation import screen_question,build_packet
        state={};grant_consent(state,self.context,self.rights,CONFIG,'farm',include_test=True)
        add_question(state,self.context,'farm',QUESTIONS[2])
        self.assertEqual(screen_question(QUESTIONS[2],self.context,CONFIG,'farm'),QUESTIONS[2])
        packet=build_packet(self.context,self.rights,CONFIG,'farm',QUESTIONS[2],state)
        self.assertNotIn(self.farm.label,json.dumps(packet.public_dict(),ensure_ascii=False))
        with self.assertRaises(ValueError):screen_question(self.farm.label+'의 개선안',self.context,CONFIG,'farm')

    def test_27_full_existing_plan_details_are_preserved_in_collapsed_answer(self):
        app=self.app('AI 농업 챗봇',self.base);app.radio(key='chat_mode').set_value('현재 농가 맞춤형 상담').run()
        app.chat_input(key='chat_question').set_value(QUESTIONS[2]).run()
        message=app.session_state['chat_messages'][-1]
        full=[p['text'] for p in message['answer']['parts'] if p['kind']=='현재 적용 자료의 로컬 분석']
        rendered=[m.value for m in app.markdown]
        self.assertEqual(len(full),5);self.assertTrue(all(text in rendered for text in full))
        self.assertTrue(any(e.label=='이 답변의 근거·출처 및 적용 한계' and not e.proto.expanded for e in app.expander))

if __name__=='__main__':unittest.main()
