"""5-5 시각 보완. 23℃ 입력은 사용자가 요청한 검증용 값이며 실제 관측 자료가 아니다."""
from copy import deepcopy
from io import BytesIO
from pathlib import Path
import unittest

import pandas as pd
from streamlit.testing.v1 import AppTest

from src.benchmark import preprocess
from src.factor_research import (load_research, effect_figure, fixed_text, interval_text,
    statistics_table, download_csv, farm_context, farm_difference_display, FACTOR_MENU)
from src.web_service import analyse_input, validate_input

ROOT = Path(__file__).resolve().parents[1]


class FactorRefinementTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.frame = preprocess(ROOT/'data')[0]
        cls.research = load_research(ROOT)
        if not cls.research.ready:
            raise RuntimeError(cls.research.message)

    def app(self, *, units=False, confirmed=()):
        app = AppTest.from_file(str(ROOT/'app.py'), default_timeout=30)
        app.session_state['menu'] = FACTOR_MENU
        app.session_state['farm_record'] = validate_input('mid_11_12', 1695, 15.8, {'day_temperature':23})
        app.session_state['confirmed_variables'] = list(confirmed)
        app.session_state['units_confirmed'] = units
        app.run()
        self.assertEqual(len(app.exception), 0)
        return app

    def test_01_labels_three_decimals_separated_from_ci_and_values_preserved(self):
        before = deepcopy(self.research.analysis)
        fig = effect_figure(self.research.analysis)
        rows = sorted(before['within_coefficients'], key=lambda r:abs(r['coefficient']), reverse=True)
        self.assertEqual(len(fig.layout.annotations), len(rows))
        for annotation, row in zip(fig.layout.annotations, rows):
            self.assertEqual(annotation.text, f"{row['coefficient']:+.3f}")
            self.assertEqual(annotation.x, row['coefficient'])
            self.assertEqual(annotation.y, row['original_name'])
            self.assertGreaterEqual(annotation.yshift, 20)
            self.assertFalse(annotation.showarrow)
        self.assertTrue(all(trace.text is None for trace in fig.data if trace.type == 'bar'))
        self.assertEqual(fig.data[-1].marker.symbol, 'line-ns')
        self.assertEqual(fig.data[-1].marker.size, 10)
        self.assertEqual(fig.data[-1].marker.line.width, 2)
        self.assertEqual(fig.layout.shapes[0].x0, 0)
        self.assertGreaterEqual(fig.layout.shapes[0].line.width, 2)
        self.assertEqual(fig.layout.shapes[0].layer, 'above')
        self.assertEqual(self.research.analysis, before)

    def test_02_fixed_display_does_not_round_graph_or_export_data(self):
        analysis = self.research.analysis
        row = analysis['within_coefficients'][0]
        self.assertEqual(fixed_text(row['coefficient'], signed=True), '-0.168')
        self.assertEqual(interval_text(row, decimals=3), '[-0.375, 0.005]')
        self.assertEqual(fixed_text(None), '미확인')
        self.assertEqual(fixed_text(float('nan')), '미확인')
        saved = pd.read_csv(ROOT/'models/environmental_factors/within_coefficients.csv')
        table = statistics_table(analysis)
        csv = pd.read_csv(BytesIO(download_csv(analysis)))
        pd.testing.assert_frame_equal(csv, table)
        self.assertEqual(table.iloc[0]['1SD 효과'], row['coefficient'])
        self.assertNotEqual(table.iloc[0]['1SD 효과'], float(fixed_text(row['coefficient'])))
        self.assertAlmostEqual(saved.iloc[0].coefficient, csv.iloc[0]['1SD 효과'], places=12)

    def test_03_23_22_confirmed_shows_one_decimal_difference_only(self):
        record = validate_input('mid_11_12',1695,15.8,{'day_temperature':23})
        detail = farm_context(self.frame,record,'day_temperature',units_confirmed=True,confirmed_variables=['day_temperature'])
        self.assertEqual(detail['current'],'23 °C')
        self.assertEqual(detail['reference'],'22 °C')
        self.assertEqual(farm_difference_display(detail,'day_temperature'), ('+1.0 °C','비교 가능'))
        comparison = analyse_input(self.frame,record,units_confirmed=True,confirmed_variables=['day_temperature'])[2]
        self.assertEqual(detail['difference_value'], comparison.loc[comparison.variable.eq('day_temperature'),'difference'].iloc[0])
        app = self.app(units=True, confirmed=['day_temperature'])
        self.assertTrue(any('차이(현재−기준) · +1.0 °C' == m.value for m in app.markdown))

    def test_04_23_22_unconfirmed_explains_hold_without_computing_delta(self):
        for units, confirmed, reason in [(False,['day_temperature'],'측정 단위 확인'),
                                         (True,[],'집계 기간·측정 정의 확인')]:
            with self.subTest(units=units):
                app = self.app(units=units,confirmed=confirmed)
                self.assertTrue(any('현재값 · 23 °C' == m.value for m in app.markdown))
                self.assertTrue(any('참고 기준 · 22 °C' in m.value for m in app.markdown))
                self.assertTrue(any('차이(현재−기준) · —' == m.value for m in app.markdown))
                self.assertFalse(any('차이(현재−기준) · +1.0' in m.value for m in app.markdown))
                self.assertTrue(any(reason in c.value for c in app.caption))

    def test_05_metric_explanations_and_card_precision_table_unchanged(self):
        app = self.app()
        self.assertTrue(any('동일 환경 조건 구간 내 설명력' in c.value for c in app.caption))
        self.assertTrue(any('구간 단위 검증 결과' in c.value for c in app.caption))
        self.assertTrue(any('실제 농가 예측 정확도가 아닙니다' in c.value for c in app.caption))
        self.assertTrue(any('1SD 효과 추정값 · -0.168 kg/3.3㎡' == m.value for m in app.markdown))
        self.assertTrue(any('조건 내 1SD 크기 · 0.476 °C' == m.value for m in app.markdown))
        self.assertEqual(app.dataframe[0].value.iloc[0]['1SD 효과'], format(self.research.analysis['within_coefficients'][0]['coefficient'],'.6g'))

    def test_06_humidity_ph_and_noncomparable_states_use_existing_policy(self):
        record = validate_input('mid_01_02',1400,5,{'day_humidity':80,'irrigation_ph':6.2})
        for key, ending in [('day_humidity','%p'),('irrigation_ph','무차원')]:
            detail = farm_context(self.frame,record,key,units_confirmed=True,confirmed_variables=record.values)
            text, _ = farm_difference_display(detail,key)
            self.assertTrue(text.endswith(ending))
        for record in [None, validate_input('early',9000,25,{}),validate_input('mid_11_12',1110,11.2,{})]:
            detail = farm_context(self.frame,record,'day_temperature')
            text, reason = farm_difference_display(detail,'day_temperature')
            self.assertEqual(text,'—')
            self.assertTrue(reason)


if __name__ == '__main__':
    unittest.main()
