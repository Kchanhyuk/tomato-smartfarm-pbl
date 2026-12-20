"""6단계 농가용 UX. 기준표에서 가져온 알고리즘 fixture이며 실제 농가 자료가 아니다."""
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
from src.benchmark import METRICS,select_reference,preprocess
from src.web_service import validate_input
from src.management import build_check,load_knowledge,report_table,research_links
from src.management_ux import field_cards,additional_materials,scope_note,farmer_report_csv,farmer_report_html,FIELDS

ROOT=Path(__file__).resolve().parents[1]

class ManagementUXTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.frame=preprocess(ROOT/'data')[0]
        cls.ref=select_reference(cls.frame,'mid_01_02',1400,5).candidates.iloc[0]
        cls.knowledge=load_knowledge(ROOT);cls.links=research_links(ROOT)

    def record(self,values=None,**changes):
        data={k:float(self.ref[k]) for k in METRICS if k!='yield' and pd.notna(self.ref[k])}
        if values is not None:data=values
        return replace(validate_input('mid_01_02',1400,5,data,label='UX 알고리즘 검증 fixture'),**changes)

    def report(self,record=None,**kwargs):
        return build_check(self.frame,record,knowledge=self.knowledge,links=self.links,**kwargs)

    def full_report(self,record=None):
        record=record or self.record()
        return self.report(record,confirmed_variables=record.values,units_confirmed=True)

    def app(self,record=None):
        app=AppTest.from_file(str(ROOT/'app.py'),default_timeout=35)
        app.session_state['menu']='환경관리 개선안'
        if record:
            app.session_state['farm_record']=record;app.session_state['confirmed_variables']=list(record.values)
            app.session_state['units_confirmed']=True
        app.run();self.assertEqual(len(app.exception),0)
        return app

    def test_01_five_fields_partition_all_fourteen_variables(self):
        report=self.full_report();cards=field_cards(report)
        self.assertEqual(len(cards),5);self.assertEqual([c['key'] for c in cards],list(FIELDS))
        keys=[r['variable'] for c in cards for r in c['rows']]
        self.assertEqual(len(keys),14);self.assertEqual(len(set(keys)),14)
        self.assertNotIn('yield',keys)
        for c in cards:self.assertTrue(2<=len(c['actions'])<=3)

    def test_02_headlines_use_real_signed_difference_and_original_units(self):
        values=self.record().values.copy();values['day_humidity']-=2;values['co2']+=12
        cards={c['key']:c for c in field_cards(self.full_report(self.record(values)))}
        self.assertIn('2%p 낮습니다',cards['humidity']['headline'])
        self.assertIn('12ppm 높습니다',cards['co2']['headline'])
        self.assertEqual(cards['humidity']['rows'][0]['difference'],-2)

    def test_03_mixed_temperature_directions_and_equal_values(self):
        values=self.record().values.copy();values['day_temperature']+=1;values['night_temperature']-=1
        card=field_cards(self.full_report(self.record(values)))[0]
        self.assertIn('주간 평균온도 높음',card['headline']);self.assertIn('야간 평균온도 낮음',card['headline'])
        self.assertIn('같음',card['headline'])

    def test_04_no_input_no_invented_summary(self):
        report=self.report()
        for card in field_cards(report):
            self.assertIn('입력',card['headline']);self.assertTrue(all(r['current_text']=='미입력' for r in card['lead']))
        self.assertEqual(additional_materials(report)[0][0],'농가 입력')

    def test_05_partial_values_explicit_pending_and_missing_materials(self):
        report=self.full_report(self.record({'day_humidity':float(self.ref.day_humidity)}))
        cards=field_cards(report)
        self.assertIn('미입력',cards[0]['headline']);self.assertIn('같습니다',cards[1]['headline'])
        self.assertTrue(any(k=='미입력 측정값' and '야간 평균온도' in v for k,v in additional_materials(report)))

    def test_06_units_and_aggregation_definitions_remain_required(self):
        for units,confirmed in [(False,self.record().values),(True,[])]:
            report=self.report(self.record(),confirmed_variables=confirmed,units_confirmed=units)
            for c in field_cards(report):self.assertIn('확인',c['headline'])
            self.assertTrue(all(r['difference'] is None for r in report['rows']))

    def test_07_no_reference_and_invalid_old_candidate_are_not_substituted(self):
        for record,kwargs in [(self.record(solar_radiation=100000),{}),(self.record(),{'candidate_id':'invalid_previous'})]:
            report=self.report(record,**kwargs)
            self.assertTrue(all('비교를 보류' in c['headline'] for c in field_cards(report)))
            self.assertIsNone(report['selected'])

    def test_08_ambiguous_candidate_pending_then_explicit_switch(self):
        for _,r in self.frame.iterrows():
            solar=r.solar_radiation_upper;temp=(r.outside_temperature_lower+r.outside_temperature_upper)/2
            s=select_reference(self.frame,r.stage_id,solar,temp)
            if len(s.candidates)>1:break
        self.assertGreater(len(s.candidates),1)
        record=self.record(stage_id=r.stage_id,solar_radiation=solar,outside_temperature=temp)
        report=self.report(record);self.assertTrue(all('후보' in c['headline'] for c in field_cards(report)))
        for chosen in s.candidates.reference_id:
            selected=self.report(record,candidate_id=chosen,confirmed_variables=record.values,units_confirmed=True)
            self.assertEqual(selected['selected'],chosen)
            self.assertEqual([r['reference'] for c in field_cards(selected) for r in c['rows']],
                [next(x for x in selected['rows'] if x['variable']==key)['reference'] for _,keys in FIELDS.values() for key in keys])

    def test_09_reference_missing_and_zero_difference_are_distinct(self):
        frame=self.frame.copy();frame['co2']=float('nan');record=self.record()
        report=build_check(frame,record,units_confirmed=True,confirmed_variables=record.values)
        cards=field_cards(report);self.assertIn('기준값이 없어',cards[2]['headline'])
        self.assertIn('같습니다',cards[1]['headline'])

    def test_10_irrigation_measurement_definition_precedes_comparison(self):
        record=self.record();confirmed=[k for k in record.values if k not in ('irrigation_daily','irrigation_per_event')]
        report=self.report(record,confirmed_variables=confirmed,units_confirmed=True)
        self.assertTrue(field_cards(report)[-1]['headline'].startswith('급액량은 단위·측정 기준 확인'))

    def test_11_unknown_cultivation_and_stage_scope_are_not_assumed(self):
        for i in self.knowledge.items:
            note=scope_note(i)
            if i['cultivation_method']!='일반 원리' or not i['growth_stage'].startswith('생육 전반'):
                self.assertIn('적용 확인 대기',note)
            else:self.assertIn('현장 조건 확인',note)
        self.assertIn('토양/수경',str(additional_materials(self.full_report())))

    def test_12_missing_knowledge_keeps_measurement_checks_and_withholds_agronomy(self):
        with TemporaryDirectory() as folder:knowledge=load_knowledge(Path(folder))
        report=build_check(self.frame,self.record(),knowledge=knowledge)
        self.assertTrue(all(not r['principles'] for r in report['rows']))
        self.assertIn('재배 근거는 확인 전까지 보류',field_cards(report)[1]['actions'][1])

    def test_13_summary_adapters_do_not_modify_calculations_or_knowledge(self):
        report=self.full_report();before=json.dumps(report,ensure_ascii=False,default=str)
        field_cards(report);additional_materials(report);farmer_report_csv(report);farmer_report_html(report)
        self.assertEqual(json.dumps(report,ensure_ascii=False,default=str),before)

    def test_14_csv_separates_summary_and_all_original_details_with_precision(self):
        report=self.full_report();data=farmer_report_csv(report)
        self.assertTrue(data.startswith(b'\xef\xbb\xbf'))
        table=pd.read_csv(BytesIO(data));self.assertEqual(len(table),19)
        self.assertEqual(table['영역'].value_counts().to_dict(),{'항목별 상세·연구 근거':14,'농가용 점검 요약':5})
        details=table[table['영역'].eq('항목별 상세·연구 근거')].reset_index(drop=True)
        old=report_table(report)
        for column in old:
            pd.testing.assert_series_equal(details[column].fillna('').astype(str),old[column].fillna('').astype(str),check_names=False)

    def test_15_html_summary_before_details_and_untrusted_text_escaped(self):
        report=self.full_report(self.record(label='<script>alert(1)</script>'))
        html=farmer_report_html(report).decode('utf-8')
        self.assertLess(html.index('<h2>농가용 점검 요약'),html.index('<h2>항목별 상세'))
        self.assertEqual(html.count('<section>'),5);self.assertNotIn('<script>',html)
        self.assertIn('&lt;script&gt;',html)
        report=self.full_report(self.record(label='=1+1'));csv=pd.read_csv(BytesIO(farmer_report_csv(report)))
        self.assertTrue(csv['농가명'].str.startswith("'").all())

    def test_16_main_order_visible_field_actions_and_collapsed_details(self):
        app=self.app(self.record());wanted=['현재 농가 기본정보','환경관리 점검 요약','분야별 환경관리 점검 및 개선 제안',
            '추가 확인이 필요한 자료','병해 및 생리장해 참고 정보','전체 항목 상세 분석','관련 연구 결과 및 공식 문헌 근거','환경관리 점검 보고서 다운로드']
        self.assertEqual([s.value for s in app.subheader if s.value in wanted],wanted)
        self.assertTrue(all(not e.proto.expanded for e in app.expander))
        for field in FIELDS:
            block=next(b for b in app.get('flex_container') if b.key=='management_field_'+field)
            direct=[v.value for v in block.children.values() if v.type=='markdown']
            self.assertTrue(any('현장에서 확인' in v for v in direct))
            self.assertTrue(2<=sum(v.startswith('- ') for v in direct)<=3)
            self.assertTrue(any('현재 **' in v and '기준' in v and '차이' in v for v in direct))

    def test_17_model_importance_updates_all_details_without_extra_click(self):
        app=self.app(self.record());app.selectbox(key='management_growth_variant').select('original_condition_centering').run()
        app.button(key='management_importance').click().run();self.assertEqual(len(app.exception),0)
        self.assertTrue(any('선택 연구 모델 변수 중요도' in m.value for m in app.markdown))
        app.selectbox(key='management_growth_variant').select('fixed_stage_centering').run()
        self.assertFalse(any('선택 연구 모델 변수 중요도' in m.value for m in app.markdown))

    def test_18_fields_and_downloads_never_write_farm_data(self):
        report=self.full_report()
        with patch('pathlib.Path.write_text',side_effect=AssertionError('농가 디스크 저장 금지')),patch('pathlib.Path.write_bytes',side_effect=AssertionError('농가 디스크 저장 금지')):
            field_cards(report);self.assertTrue(farmer_report_csv(report));self.assertTrue(farmer_report_html(report))

if __name__=='__main__':unittest.main()
