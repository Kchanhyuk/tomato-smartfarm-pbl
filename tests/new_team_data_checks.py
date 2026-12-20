"""신규 자료 단위/재현/보존 검증. 농가 정답 없는 예측 성능을 계산하지 않는다."""
import io
import json
from pathlib import Path
import unittest
from unittest.mock import patch

import numpy as np
import pandas as pd

from src.artifacts.runtime import file_hash
from tests.preservation_history import assert_preserved
from src.artifacts.team_data_review import (read_team_farm,convert_growth_units,mm_to_cm,farm_quality,
    conditional_research_comparison,range_review,notebook_versions,extract_hwpx,TEAM_DOCUMENTS,resolve_source)

ROOT=Path(__file__).resolve().parents[1]


class NewTeamDataTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.raw,_,_=read_team_farm(ROOT)
        cls.quality,cls.prepared=farm_quality(ROOT)
        cls.summary=json.loads((ROOT/'reports/new_team_data/summary.json').read_text(encoding='utf-8'))

    def test_01_mm_to_cm_from_explicit_raw_columns(self):
        self.assertAlmostEqual(float(mm_to_cm(pd.Series([308.89])).iloc[0]),30.889,places=12)
        np.testing.assert_allclose(self.prepared.growth_length,self.raw['생장길이(mm)']/10,equal_nan=True)
        np.testing.assert_allclose(self.prepared.inflorescence_height,self.raw['화방높이(mm)']/10,equal_nan=True)

    def test_02_idempotent_conversion_and_persisted_marker(self):
        again=convert_growth_units(self.prepared)
        pd.testing.assert_frame_equal(again,self.prepared)
        persisted=pd.read_csv(io.StringIO(self.prepared.to_csv(index=False)))
        np.testing.assert_allclose(convert_growth_units(persisted).inflorescence_height,self.prepared.inflorescence_height,equal_nan=True)
        unknown=self.prepared.drop(columns='conversion_version')
        with self.assertRaises(ValueError):convert_growth_units(unknown)

    def test_03_stem_mm_and_source_zero_values_are_preserved(self):
        np.testing.assert_allclose(self.prepared.stem_diameter,self.raw['줄기직경(mm)'],equal_nan=True)
        self.assertEqual(int(self.prepared.supply_amount_unconfirmed.eq(0).sum()),19)
        self.assertEqual(int(self.prepared.inflorescence_height.eq(0).sum()),1)

    def test_04_original_csv_and_new_sources_unchanged(self):
        for source in self.summary['inventory']:
            self.assertEqual(file_hash(resolve_source(ROOT,source['path'])),source['sha256'])
        before=file_hash(resolve_source(ROOT,'data/team_data/model_2/시설원예_2.csv'))
        converted=convert_growth_units(self.raw)
        self.assertIsNot(converted,self.raw)
        self.assertEqual(file_hash(resolve_source(ROOT,'data/team_data/model_2/시설원예_2.csv')),before)

    def test_05_dated_and_undated_records_are_separate(self):
        self.assertEqual(self.quality['dated_rows'],31)
        self.assertEqual(self.quality['undated_rows'],6)
        self.assertEqual(self.quality['author_rule_candidate_rows'],30)
        self.assertFalse(self.quality['undated_environment_rows_joined'])
        self.assertFalse(self.prepared.loc[self.prepared.date_missing,'author_comparison_candidate'].any())

    def test_06_unknown_supply_units_block_default_comparison(self):
        with patch('src.artifacts.team_data_review.load_internal_model') as loader:
            result,rows=conditional_research_comparison(ROOT,self.prepared)
            self.assertEqual(result['status'],'blocked_unconfirmed_supply_unit')
            self.assertIsNone(rows)
            loader.assert_not_called()
        self.assertNotIn('irrigation_daily',self.prepared)
        self.assertTrue(self.prepared.supply_unit_status.eq('unknown').all())

    def test_07_ood_values_are_reported_without_clipping(self):
        before=self.prepared.copy(deep=True)
        ordinary=range_review(ROOT,self.prepared)
        assumed=range_review(ROOT,self.prepared,assume_supply_scale=True)
        self.assertIsNone(ordinary['irrigation_daily']['outside_count'])
        self.assertEqual(assumed['irrigation_daily']['outside_count'],20)
        self.assertEqual(assumed['inflorescence_height']['outside_count'],7)
        self.assertEqual(assumed['stem_diameter']['outside_count'],0)
        pd.testing.assert_frame_equal(before,self.prepared)

    def test_08_notebook_versions_and_model_weights_are_distinct(self):
        versions=notebook_versions(ROOT)
        self.assertNotEqual(versions['previous']['sha256'],versions['incoming']['sha256'])
        self.assertNotEqual(versions['previous']['path'],versions['incoming']['path'])
        self.assertEqual(versions['previous']['saved']['mae'],versions['incoming']['saved']['mae'])
        archive=ROOT/self.summary['metadata_update']['history']
        for relative,digest in self.summary['metadata_update']['weight_hashes'].items():
            self.assertEqual(file_hash(ROOT/'models'/relative),digest)
            self.assertEqual(file_hash(archive/relative),digest)
        self.assertFalse(self.summary['metadata_update']['model_files_retrained'])

    def test_09_existing_web_and_analysis_code_preserved(self):
        old=json.loads((ROOT/'reports/model_storage/preserved_files.json').read_text(encoding='utf-8'))
        for path in ['app.py','src/web_service.py','src/benchmark.py','src/plots.py','src/dashboard_view.py','src/comparison_visuals.py']:
            assert_preserved(self, ROOT, path, old[path])
        for path in (ROOT/'models').rglob('metadata.json'):
            self.assertFalse(json.loads(path.read_text(encoding='utf-8'))['service_use_allowed'])

    def test_10_original_replay_and_cm_research_sum_reconcile(self):
        replay=self.summary['replay'];comp=self.summary['conditional_comparison']
        self.assertEqual(replay['executed_cells'],list(range(17)))
        self.assertFalse(replay['old_unit_branch_ran'])
        self.assertAlmostEqual(replay['incoming_displayed_sum'],comp['raw_mm_sum'],places=10)
        self.assertAlmostEqual(comp['corrected_cm_sum'],self.summary['notebook_versions']['previous']['saved']['displayed_sum'],places=10)
        self.assertAlmostEqual(comp['difference'],comp['height_linear_component'],places=10)
        self.assertLessEqual(replay['trained_model_prediction_max_difference'],1e-12)
        self.assertFalse(comp['quantities_are_weekly_or_total_kg'])

    def test_11_no_automatic_environment_mapping_or_farm_accuracy(self):
        self.assertEqual(self.quality['actual_yield_columns'],[])
        self.assertFalse(self.quality['farm_prediction_metrics_computed'])
        for name in ['day_temperature','solar_radiation','irrigation_ec','irrigation_ph']:
            self.assertNotIn(name,self.prepared)
        comp=self.summary['conditional_comparison']
        self.assertFalse(comp['actual_yield_observed'])
        self.assertFalse(comp['service_use_allowed'])

    def test_12_hwpx_is_team_source_with_unverified_case_data(self):
        for expected,relative in zip([11,8],TEAM_DOCUMENTS):
            doc=extract_hwpx(resolve_source(ROOT,relative))
            self.assertEqual(len(doc['references']),expected)
            self.assertTrue(doc['team_authored_document'])
            self.assertFalse(doc['official_rda_publication'])
            self.assertFalse(doc['layout_images_verified'])
            self.assertFalse(doc['original_case_time_series_available'])
            self.assertTrue(all('paragraph[' in p['locator'] for p in doc['paragraphs']))


if __name__=='__main__':unittest.main()
