import unittest
from pathlib import Path
import numpy as np
import pandas as pd
from src.final_studies import growth_type,GROWTH,prepare_hourly,risk_events,recent_risks,weekly_replay

ROOT=Path(__file__).resolve().parents[1]

class FinalStudyTests(unittest.TestCase):
    def test_growth_order_and_missing(self):
        top=pd.DataFrame({k:[9.,10.,11.] for k in GROWTH})
        self.assertIn('웃자람',growth_type(dict(zip(GROWTH,[12,8,10])),top)[0])
        self.assertIn('세력 약화',growth_type(dict(zip(GROWTH,[10,8,10])),top)[0])
        self.assertIn('과번무',growth_type(dict(zip(GROWTH,[10,12,12])),top)[0])
        self.assertIn('생장 정체',growth_type(dict(zip(GROWTH,[8,10,10])),top)[0])
        self.assertIn('정상',growth_type(dict(zip(GROWTH,[10,10,10])),top)[0])
        self.assertIn('보류',growth_type({},top)[0])
        self.assertIn('보류',growth_type(dict(zip(GROWTH,[10,10,10])),top*0)[0])

    def sensor(self,times,temp=32,humidity=95):
        return pd.DataFrame({'time':times,'temperature':temp,'humidity':humidity})

    def test_night_is_not_day_heat(self):
        h,_=prepare_hourly(self.sensor(pd.date_range('2025-01-01',periods=6,freq='h')))
        self.assertNotIn('낮 고온',risk_events(h)['유형'].tolist())
        self.assertIn('낮 고온',risk_events(h,original_day_bug=True)['유형'].tolist())

    def test_missing_clock_breaks_runs_even_bridge(self):
        times=pd.date_range('2025-01-01 10:00',periods=5,freq='h').delete(2)
        h,_=prepare_hourly(self.sensor(times),bridge=True)
        self.assertEqual(len(risk_events(h)),0)

    def test_duplicate_clock_rejected(self):
        with self.assertRaises(ValueError):prepare_hourly(self.sensor(['2025-01-01','2025-01-01']))

    def test_humidity_bounds_and_empty(self):
        h,q=prepare_hourly(self.sensor(pd.date_range('2025-01-01',periods=4,freq='h'),humidity=105))
        self.assertEqual(q['valid'],0)
        self.assertTrue(recent_risks(risk_events(h),h.index[-1]).empty)

    def test_report_replay_and_conversion(self):
        data=pd.read_csv(next((ROOT/'data/team_data/model_2').glob('*.csv')))
        raw=weekly_replay(ROOT,data,confirmed=True,correct_units=False)
        fixed=weekly_replay(ROOT,data,confirmed=True,correct_units=True)
        self.assertEqual(len(raw),37)
        self.assertEqual(raw['원 모델 출력'].notna().sum(),30)
        self.assertAlmostEqual(raw.inflorescence_height.dropna().iloc[0]/10,fixed.inflorescence_height.dropna().iloc[0])
        self.assertAlmostEqual(raw['보고서 방식 0절단 출력'].sum(),604.29,places=2)
        self.assertFalse(np.allclose(raw['원 모델 출력'].dropna(),fixed['원 모델 출력'].dropna()))
        self.assertEqual(len(data),37)

    def test_explicit_research_required(self):
        with self.assertRaises(ValueError):weekly_replay(ROOT,pd.DataFrame())
