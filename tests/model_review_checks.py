"""검토용 분석의 핵심 누수/정합 검증. 웹 59개/Colab 19개와 분리해서 실행."""
from pathlib import Path
import unittest
import numpy as np
import pandas as pd
from sklearn.model_selection import GroupKFold,KFold
from src.benchmark import SPECS,preprocess
from src.team_model_audit import (team_table,regression_cv,FINAL_FEATURES,
                                  proxy_reference,stage_baseline,center_with_baseline)

ROOT=Path(__file__).resolve().parents[1]


class ModelReviewTests(unittest.TestCase):
    def test_adapter_preserves_all_reference_values(self):
        frame,_,_=preprocess(ROOT/'data')
        team=team_table(ROOT)
        self.assertEqual(len(team),127)
        self.assertEqual(team['조건칸'].nunique(),50)
        for original,key,_,_ in SPECS[2:]:
            np.testing.assert_allclose(team[original],frame[key],equal_nan=True)

    def test_random_overlap_group_isolation_and_saved_metric(self):
        data=team_table(ROOT).query("stage_id != 'early'").dropna(subset=FINAL_FEATURES+['생산량']).reset_index(drop=True)
        random,_=regression_cv(data,FINAL_FEATURES,KFold(5,shuffle=True,random_state=42))
        grouped,_=regression_cv(data,FINAL_FEATURES,GroupKFold(5),groups=data['조건칸'])
        self.assertAlmostEqual(random['pooled']['mae'],0.8410969727796913,places=10)
        self.assertAlmostEqual(random['pooled']['r2'],0.15119635462803205,places=10)
        self.assertTrue(all(f['overlapping_cells']>0 for f in random['folds']))
        self.assertTrue(all(f['overlapping_cells']==0 for f in grouped['folds']))
        self.assertEqual(sum(f['test_rows'] for f in grouped['folds']),len(data))

    def test_proxy_label_matches_rank_not_field_diagnosis(self):
        ref,_=proxy_reference(ROOT)
        self.assertEqual(len(ref),120)
        self.assertEqual(ref['조건'].nunique(),43)
        self.assertEqual(int(ref['수준'].eq('하위').sum()),43)
        self.assertTrue((ref['행수']>=2).all())

    def test_inference_centering_is_independent_of_validation_batch(self):
        ref,num=proxy_reference(ROOT)
        features=[c for c in num if c!='생산량']
        tr,te=next(GroupKFold(5).split(ref,groups=ref['조건']))
        baseline,fallback=stage_baseline(ref.iloc[tr],features)
        fixed=baseline.copy(deep=True)
        batch=center_with_baseline(ref.iloc[te],features,baseline,fallback)
        one=center_with_baseline(ref.iloc[[te[0]]],features,baseline,fallback)
        pd.testing.assert_frame_equal(batch.iloc[[0]],one)
        pd.testing.assert_frame_equal(baseline,fixed)


if __name__=='__main__':unittest.main()
