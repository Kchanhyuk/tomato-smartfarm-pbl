"""저장 산출물 검증. 기존 기준표 행/구조 변경 테스트만 사용하며 실제 농가 결과를 생성하지 않는다."""
import json
from pathlib import Path
import shutil
import tempfile
import unittest
from unittest.mock import patch

import numpy as np
import pandas as pd
from sklearn.ensemble import RandomForestClassifier
from sklearn.impute import SimpleImputer
from sklearn.linear_model import LinearRegression
from sklearn.pipeline import make_pipeline

from src.artifacts.build import canonical,features_frame
from src.artifacts.runtime import (load_internal_model,load_analysis,verified_file,file_hash)
from src.team_model_audit import (team_table,proxy_reference,FINAL_FEATURES,stage_baseline,center_with_baseline)

ROOT=Path(__file__).resolve().parents[1]


class ModelArtifactTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        if not (ROOT/'models/artifact_manifest.json').exists():
            raise RuntimeError('먼저 python scripts/build_model_artifacts.py를 실행하세요.')
        cls.table=team_table(ROOT)
        cls.ref,cls.num=proxy_reference(ROOT)
        cls.originals=[c for c in cls.num if c!='생산량']
        cls.X=features_frame(cls.ref,cls.originals)
        cls.X['condition_id']=cls.ref['조건']
        cls.X['stage_id']=cls.ref.stage_id

    def test_01_manifest_metadata_provenance_and_data_hashes(self):
        catalog=json.loads((ROOT/'models/artifact_manifest.json').read_text(encoding='utf-8'))
        self.assertFalse(catalog['service_use_allowed'])
        for entry in catalog['files']:
            with self.subTest(path=entry['path']):
                self.assertEqual(file_hash(verified_file(ROOT,entry['path'])),entry['sha256'])
                self.assertTrue(entry['model_version'])
        for path in (ROOT/'models').rglob('metadata.json'):
            meta=json.loads(path.read_text(encoding='utf-8'))
            self.assertFalse(meta['service_use_allowed'])
            self.assertIn(meta['status'],['research_only','validation_pending'])
            for source in meta['provenance']['files']:
                self.assertEqual(file_hash(ROOT/source['path']),source['sha256'])
            self.assertEqual(file_hash(ROOT/'models'/meta['data']['training_file']),meta['data']['training_data_sha256'])

    def test_02_environmental_results_match_existing_review(self):
        analysis=load_analysis(ROOT)
        old=json.loads((ROOT/'reports/model_review/model1/summary.json').read_text(encoding='utf-8'))
        self.assertAlmostEqual(analysis['within_r2'],old['within_r2'],places=12)
        self.assertAlmostEqual(analysis['loco']['within_r2'],old['loco_within_r2'],places=12)
        self.assertEqual(analysis['analysis_rows'],old['analysis_rows'])
        prior=pd.read_csv(ROOT/'reports/model_review/model1/모델B_관리요인.csv',index_col=0)
        for row in analysis['within_coefficients']:
            self.assertAlmostEqual(row['coefficient'],prior.loc[row['original_name']].iloc[0],places=12)
            self.assertGreater(row['one_sd'],0)
            self.assertTrue(0<=row['p_value']<=1)
            self.assertLessEqual(row['ci95_lower'],row['ci95_upper'])
        self.assertEqual(len(analysis['vif']),7)
        self.assertEqual(len(analysis['sensitivity']),4)

    def test_03_yield_reload_matches_fresh_original(self):
        d=self.table.query("stage_id != 'early'").dropna(subset=FINAL_FEATURES+['생산량'])
        original=LinearRegression().fit(d[FINAL_FEATURES],d['생산량'])
        saved=load_internal_model(ROOT,'yield_prediction',allow_research=True)
        np.testing.assert_allclose(saved.predict(features_frame(d,FINAL_FEATURES)),original.predict(d[FINAL_FEATURES]),rtol=0,atol=1e-12)

    def test_04_yield_order_and_missing_input(self):
        model=load_internal_model(ROOT,'yield_prediction',allow_research=True)
        d=self.table.dropna(subset=FINAL_FEATURES).iloc[:3]
        X=features_frame(d,FINAL_FEATURES)
        np.testing.assert_array_equal(model.predict(X),model.predict(X[X.columns[::-1]]))
        with self.assertRaises(ValueError):model.predict(X.drop(columns=X.columns[0]))
        # 구조/결측 처리 검증 전용 변경이며 농가 측정값으로 사용하지 않는다.
        missing=X.copy();missing.iloc[0,0]=np.nan
        with self.assertRaises(ValueError):model.predict(missing)

    def test_05_original_rf_reload_matches_fresh_training(self):
        cols=self.originals
        centered=self.ref[cols]-self.ref.groupby('조건')[cols].transform('mean')
        y=self.ref['수준'].eq('하위').astype(int)
        original=make_pipeline(SimpleImputer(strategy='median'),RandomForestClassifier(
            n_estimators=300,min_samples_leaf=3,class_weight='balanced',random_state=42)).fit(centered,y)
        saved=load_internal_model(ROOT,'growth_diagnosis',variant='original_condition_centering',allow_research=True)
        np.testing.assert_allclose(saved.predict_proba(self.X),original.predict_proba(centered),rtol=0,atol=1e-12)

    def test_06_fixed_rf_reload_matches_fixed_mean_experiment(self):
        cols=self.originals
        baseline,fallback=stage_baseline(self.ref,cols)
        centered=center_with_baseline(self.ref,cols,baseline,fallback)
        original=make_pipeline(SimpleImputer(strategy='median'),RandomForestClassifier(
            n_estimators=300,min_samples_leaf=3,class_weight='balanced',random_state=42)).fit(centered,self.ref['수준'].eq('하위'))
        saved=load_internal_model(ROOT,'growth_diagnosis',variant='fixed_stage_centering',allow_research=True)
        np.testing.assert_allclose(saved.predict_proba(self.X),original.predict_proba(centered),rtol=0,atol=1e-12)

    def test_07_single_row_and_unknown_reference(self):
        for mode,key in [('original_condition_centering','condition_id'),('fixed_stage_centering','stage_id')]:
            model=load_internal_model(ROOT,'growth_diagnosis',variant=mode,allow_research=True)
            np.testing.assert_allclose(model.predict_proba(self.X.iloc[[0]]),model.predict_proba(self.X)[[0]],rtol=0,atol=1e-12)
            with self.assertRaises(ValueError):model.predict(self.X.drop(columns=key))
            unsupported=self.X.iloc[[0]].copy()
            # 실제 기준표의 초기 단계는 분류 학습에 없으므로 자동 대체하지 않아야 한다.
            early=self.table[self.table.stage_id.eq('early')].iloc[0]
            unsupported[key]='early' if key=='stage_id' else early['조건칸']+'℃'
            with self.assertRaises(ValueError):model.predict(unsupported)

    def test_08_operational_default_and_implicit_load_are_blocked(self):
        with self.assertRaises(PermissionError):load_internal_model(ROOT,'yield_prediction')
        with self.assertRaises(ValueError):load_internal_model(ROOT,'growth_diagnosis',allow_research=True)
        with self.assertRaises(ValueError):load_internal_model(ROOT,'../outside',allow_research=True)
        meta=json.loads((ROOT/'models/growth_diagnosis/metadata.json').read_text(encoding='utf-8'))
        self.assertIsNone(meta['default_variant'])

    def test_09_tampered_file_rejected_before_deserialization(self):
        with tempfile.TemporaryDirectory(prefix='model-artifact-integrity-') as temp:
            directory=Path(temp)
            shutil.copytree(ROOT/'models',directory/'models')
            target=directory/'models/yield_prediction/model.joblib'
            target.write_bytes(target.read_bytes()+b'changed-for-integrity-test')
            with patch('src.artifacts.runtime.joblib.load') as loader:
                with self.assertRaises(ValueError):
                    load_internal_model(directory,'yield_prediction',allow_research=True)
                loader.assert_not_called()

    def test_10_evaluation_keeps_original_and_additional_separate(self):
        now=json.loads((ROOT/'models/yield_prediction/evaluation.json').read_text(encoding='utf-8'))
        prior=json.loads((ROOT/'reports/model_review/model2/summary.json').read_text(encoding='utf-8'))
        for key in ('random_kfold','group_kfold','nested_group_cv'):
            for metric in ('mae','rmse','r2'):
                self.assertAlmostEqual(now[key]['pooled'][metric],prior[key]['pooled'][metric],places=12)
        growth=json.loads((ROOT/'models/growth_diagnosis/evaluation.json').read_text(encoding='utf-8'))
        self.assertEqual(set(growth['experiments']),{'original_cohort_centering','train_only_stage_centering_sensitivity'})
        self.assertEqual(growth['class_counts'],{'not_lower':77,'lower':43})


if __name__=='__main__':unittest.main()
