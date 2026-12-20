"""3단계 시각화 검증. 모든 입력/변경 fixture는 알고리즘 테스트 전용."""
from pathlib import Path
import unittest
import numpy as np
import pandas as pd
from streamlit.testing.v1 import AppTest
from src.benchmark import preprocess,select_reference
from src.web_service import validate_input,analyse_input,display_comparison
from src.comparison_visuals import radar_data,radar_figure,raw_figures,group_rows,readable_table,GROUPS
from src.dashboard_view import MANAGEMENT_KEYS

ROOT=Path(__file__).resolve().parents[1]


class VisualizationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.frame,_,_=preprocess(ROOT/'data')

    def result(self,values=None,confirmed=True):
        ref=select_reference(self.frame,'mid_01_02',1400,5).candidates.iloc[0]
        if values is None:
            values={key:float(ref[key]) for key in MANAGEMENT_KEYS}
        record=validate_input('mid_01_02',1400,5,values)
        result=analyse_input(self.frame,record,confirmed_variables=values if confirmed else ())[2]
        return record,result

    def test_normal_radar_colors_and_hover(self):
        record,result=self.result()
        data,offset,reason=radar_data(self.frame,record.stage_id,result)
        self.assertEqual(len(data),6);self.assertEqual(reason,'')
        figure=radar_figure(data,offset)
        self.assertEqual([t.line.color for t in figure.data],['#2563EB','#16A34A'])
        self.assertIn('customdata',figure.data[0].hovertemplate)
        self.assertTrue((data.radius_current>0).all())
        figure.to_json()

    def test_negative_and_outside_reference_extent_not_clipped(self):
        record,result=self.result({'day_temperature':-20,'night_temperature':-15,'co2':5000})
        data,offset,_=radar_data(self.frame,record.stage_id,result)
        self.assertEqual(len(data),3)
        self.assertGreater(offset,1)
        for _,row in data.iterrows():
            expected=result[result.variable.eq(row.variable)].iloc[0].scaled_difference
            self.assertAlmostEqual(row.radius_current-row.radius_reference,expected)
        self.assertGreater(data.z_current.max(),10)
        self.assertEqual(data.loc[data.variable.eq('day_temperature'),'current'].iloc[0],-20)

    def test_missing_current_reference_and_zero_iqr_excluded(self):
        record,result=self.result()
        fixture=result.copy()
        fixture.loc[fixture.variable.eq('co2'),['current','scaled_difference']]=np.nan
        fixture.loc[fixture.variable.eq('co2'),'status']='missing_current'
        fixture.loc[fixture.variable.eq('day_humidity'),'reference']=np.nan
        fixture.loc[fixture.variable.eq('day_humidity'),'status']='missing_reference'
        fixture.loc[fixture.variable.eq('irrigation_ph'),'stage_iqr']=0
        fixture.loc[fixture.variable.eq('irrigation_ph'),'status']='comparable_no_scale'
        data,offset,_=radar_data(self.frame,record.stage_id,fixture)
        self.assertEqual(len(data),3)
        self.assertNotIn('co2',set(data.variable))
        self.assertIsNotNone(radar_figure(data,offset))

    def test_too_few_and_actual_early_iqr_zero(self):
        record,result=self.result({'co2':400,'day_temperature':20})
        data,offset,reason=radar_data(self.frame,record.stage_id,result)
        self.assertIsNone(radar_figure(data,offset));self.assertTrue(reason)
        record=validate_input('early',1200,25,{'day_temperature':25,'night_temperature':20,'day_humidity':80})
        result=analyse_input(self.frame,record,confirmed_variables=record.values)[2]
        data,offset,_=radar_data(self.frame,'early',result)
        self.assertIsNone(offset);self.assertIsNone(radar_figure(data,offset))

    def test_unconfirmed_values_generate_no_comparison_graphs(self):
        record,result=self.result(confirmed=False)
        data,offset,_=radar_data(self.frame,record.stage_id,result)
        self.assertIsNone(radar_figure(data,offset))
        self.assertTrue(all(not raw_figures(result,group) for group in GROUPS))

    def test_raw_graph_axes_keep_units_separate(self):
        _,result=self.result({'growth_length':20,'stem_diameter':10,'inflorescence_height':21,
                              'day_temperature':20,'co2':400})
        figures=raw_figures(result,'생육 상태')
        self.assertEqual(set(unit for unit,_ in figures),{'cm','mm'})
        for unit,fig in figures:
            self.assertEqual(fig.layout.xaxis.title.text,unit)
            labels=set(fig.data[0].y)
            expected=set(group_rows(result,'생육 상태').loc[lambda x:x.unit.eq(unit)&x.status.isin(['comparable','comparable_no_scale']),'label'])
            self.assertEqual(labels,expected)

    def test_visualization_does_not_mutate_comparison(self):
        record,result=self.result()
        before=result.copy(deep=True)
        data,offset,_=radar_data(self.frame,record.stage_id,result)
        radar_figure(data,offset)
        for group in GROUPS:raw_figures(result,group)
        table=display_comparison(result)
        self.assertIn('—',readable_table(table).to_html())
        pd.testing.assert_frame_equal(result,before)

    def test_no_match_no_radar_or_raw_graph(self):
        record=validate_input('early',9000,25,{'co2':400})
        selection,chosen,result=analyse_input(self.frame,record,confirmed_variables=record.values)
        self.assertIsNone(chosen);self.assertEqual(selection.status,'no_match')
        data,offset,_=radar_data(self.frame,'early',result)
        self.assertIsNone(radar_figure(data,offset))
        self.assertFalse(raw_figures(result,'온실 환경'))

    def test_ui_full_radar_and_classified_table_matches_dashboard(self):
        record,result=self.result()
        app=AppTest.from_file(str(ROOT/'app.py'),default_timeout=30)
        app.session_state['farm_record']=record
        app.session_state['confirmed_variables']=list(record.values)
        app.session_state['units_confirmed']=True
        app.run()
        dashboard=app.dataframe[-1].value.copy()
        app.button(key='dashboard_detail').click().run()
        self.assertEqual(len(app.exception),0)
        pd.testing.assert_frame_equal(dashboard,app.dataframe[-1].value)
        app.selectbox(key='comparison_group').set_value('급액 관리').run()
        expected=display_comparison(group_rows(result,'급액 관리'))
        pd.testing.assert_frame_equal(app.dataframe[-1].value,expected)

    def test_candidate_selection_changes_radar_baseline(self):
        record=validate_input('mid_11_12',1110,11.2,{'day_temperature':20,'night_temperature':17,'co2':450})
        selection,chosen,result=analyse_input(self.frame,record,confirmed_variables=record.values)
        self.assertIsNone(chosen)
        self.assertIsNone(radar_data(self.frame,record.stage_id,result)[1])
        baselines=[]
        for rid in selection.candidates.reference_id:
            result=analyse_input(self.frame,record,candidate_id=rid,confirmed_variables=record.values)[2]
            data,offset,_=radar_data(self.frame,record.stage_id,result)
            self.assertEqual(len(data),3)
            baselines.append(tuple(data.reference))
        self.assertGreater(len(set(baselines)),1)


if __name__=='__main__':unittest.main()
