"""5-4B 계약/보존 검증. 작은 합성 입력은 테스트 fixture이며 실제 농가 결과가 아니다."""
from dataclasses import replace
from pathlib import Path
import io
import json
import subprocess
import unittest
from tests.preservation_history import assert_preserved

import numpy as np
import pandas as pd

from src.smartfarmkorea.audit import sha256
from src.smartfarmkorea.integration import (SourceIdentity, JoinContract, IntegrationError,
    prepare_source, integrate_sources, research_week_number_candidate, parse_dates, parse_weeks,
    add_unit_views, model_input_review)
from src.smartfarmkorea.integration_review import load_target, equal_cells

ROOT = Path(__file__).resolve().parents[1]
PRIVATE = ROOT / 'reports/smartfarmkorea_private/integration_5_4B'


def fixtures():
    identity = SourceIdentity('fixture-farm', 'fixture-cycle', 'fixture-crop', '합성 검증 전용 식별 맥락')
    g = pd.DataFrame({'조사일': ['2024-01-01', '2024-01-15'], '주차': [1, 3],
                      '생장길이(mm)': [200., 0.], '화방높이(mm)': [308.89, None], '줄기직경(mm)': [12., 9.]})
    e = pd.DataFrame({'수집일': ['01주차', '02주차'], '양액-(양액)공급량': [0., 100.]})
    gp = prepare_source(g, 'growth', identity, source_path='fixture-growth.xlsx', source_hash='0' * 64)
    ep = prepare_source(e, 'environment', identity, source_path='fixture-env.xlsx', source_hash='1' * 64)
    return gp, ep


def confirmed_contract(**kwargs):
    return JoinContract(strategy='same_week', growth_week_definition='fixture-week-v1',
                        environment_week_definition='fixture-week-v1', week_evidence='합성 계약 검증 전용', **kwargs)


class IntegrationChecks(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        # 이전 단계 이후 사용자가 정상 커밋한 파일을 오류로 취급하지 않는다.
        # 과거 감사 기록은 보존하고 이번 테스트 실행 중의 변경만 검사한다.
        cls.git_start = {
            name: subprocess.run(command, cwd=ROOT, capture_output=True, check=True).stdout
            for command, name in [(['git', 'ls-files', '-z'], 'tracked'),
                                  (['git', 'diff', '--cached', '--raw', '-z'], 'index')]
        }

    def test_01_no_default_join_strategy(self):
        g, e = fixtures()
        result = integrate_sources(g, e)
        self.assertEqual(result.status, 'blocked_strategy_not_selected')
        self.assertTrue(result.data.empty)
        self.assertEqual(len(result.pending_growth), len(g))
        self.assertEqual(len(result.pending_environment), len(e))

    def test_02_same_week_requires_definition_and_evidence(self):
        g, e = fixtures()
        contracts = [JoinContract(strategy='same_week'),
                     replace(confirmed_contract(), environment_week_definition='different'),
                     replace(confirmed_contract(), week_evidence=None)]
        for c in contracts:
            with self.subTest(contract=c):
                self.assertEqual(integrate_sources(g, e, c).status, 'blocked_week_definition_unconfirmed')

    def test_03_confirmed_key_retains_unmatched_and_lineage(self):
        g, e = fixtures()
        before = g.copy(deep=True)
        result = integrate_sources(g, e, confirmed_contract())
        self.assertEqual(len(result.data), 1)
        self.assertEqual(len(result.pending_growth), 1)
        self.assertEqual(len(result.pending_environment), 1)
        self.assertEqual(result.data.growth_source_row.iloc[0], 2)
        self.assertEqual(result.data.environment_source_row.iloc[0], 2)
        self.assertEqual(result.diagnostics['duplicate_join_rows'], 0)
        pd.testing.assert_frame_equal(g, before)

    def test_04_null_keys_do_not_match_other_null_keys(self):
        g, e = fixtures()
        g.loc[0, 'growth_week'], e.loc[0, 'environment_week'] = pd.NA, pd.NA
        result = integrate_sources(g, e, confirmed_contract())
        self.assertTrue(result.data.empty)
        self.assertEqual(len(result.pending_growth), 2)
        self.assertEqual(len(result.pending_environment), 2)
        self.assertEqual(result.status, 'no_matching_records')

    def test_05_duplicate_keys_and_many_to_many_blocked(self):
        for side in ('growth', 'environment', 'both'):
            g, e = fixtures()
            if side in ('growth', 'both'):
                g['growth_week'] = 1
            if side in ('environment', 'both'):
                e['environment_week'] = 1
            with self.subTest(side=side):
                result = integrate_sources(g, e, confirmed_contract())
                self.assertEqual(result.status, 'failed_source_or_key_validation')
                self.assertTrue(result.data.empty)

    def test_06_identity_mismatch_and_missing_metadata_blocked(self):
        for key in ('farm_key', 'cycle_key', 'crop_key'):
            g, e = fixtures()
            e['environment_' + key] = 'wrong-fixture'
            self.assertEqual(integrate_sources(g, e, confirmed_contract()).status, 'failed_source_or_key_validation')
        g, e = fixtures()
        self.assertEqual(integrate_sources(g.drop(columns='growth_source_sha256'), e).status,
                         'failed_source_or_key_validation')

    def test_07_body_identity_not_overridden_by_context(self):
        raw = pd.DataFrame({'조사일': ['2024-01-01'], '주차': [1], '농가아이디': ['actual-fixture']})
        with self.assertRaises(IntegrationError):
            prepare_source(raw, 'growth', SourceIdentity('different-fixture', 'c', 'p', 'test'),
                           source_path='test.xlsx', source_hash='0' * 64)

    def test_08_date_and_week_validation(self):
        self.assertEqual(parse_dates(pd.Series(['20240101', '2024-01-01'])).nunique(), 1)
        self.assertEqual(parse_weeks(pd.Series([1., np.nan])).iloc[0], 1)
        for invalid in ('2024-02-30', '01주차', '01/02/2024'):
            with self.assertRaises((IntegrationError, ValueError)):
                parse_dates(pd.Series([invalid]))
        for invalid in ('bad', '1.5', '0주차', '-1'):
            with self.assertRaises(IntegrationError):
                parse_weeks(pd.Series([invalid]))

    def test_09_mutated_keys_and_source_rows_revalidated(self):
        g, e = fixtures()
        g['growth_source_row'] = 2
        self.assertEqual(integrate_sources(g, e).status, 'failed_source_or_key_validation')
        g, e = fixtures()
        g['growth_week'] = ['bad', '03주차']
        self.assertEqual(integrate_sources(g, e).status, 'failed_source_or_key_validation')

    def test_10_environment_week_not_invented_as_date(self):
        g, e = fixtures()
        c = JoinContract(strategy='same_date', date_definition_confirmed=True, date_evidence='fixture')
        self.assertTrue(e.environment_date.isna().all())
        self.assertEqual(integrate_sources(g, e, c).status, 'blocked_environment_dates_missing')

    def test_11_explicit_environment_dates_can_join(self):
        g, e = fixtures()
        e['environment_date'] = pd.to_datetime(['2024-01-01', '2024-01-08'])
        c = JoinContract(strategy='same_date', date_definition_confirmed=True, date_evidence='fixture-only')
        result = integrate_sources(g, e, c)
        self.assertEqual(len(result.data), 1)
        self.assertFalse(result.data.service_use_allowed.any())

    def test_12_period_and_cycle_anchor_not_assumed(self):
        g, e = fixtures()
        self.assertTrue(integrate_sources(g, e, JoinContract(strategy='survey_period')).status.startswith('blocked_'))
        c = replace(confirmed_contract(), strategy='cycle_week')
        self.assertEqual(integrate_sources(g, e, c).status, 'blocked_cycle_anchor_unconfirmed')
        c = replace(c, cycle_anchor_confirmed=True, cycle_evidence='fixture-only')
        self.assertEqual(len(integrate_sources(g, e, c).data), 1)

    def test_13_prediction_requires_known_periods_and_available_time(self):
        g, e = fixtures()
        c = confirmed_contract(for_prediction=True, time_zone='Asia/Seoul')
        result = integrate_sources(g, e, c)
        self.assertEqual(result.status, 'blocked_temporal_provenance_missing')
        self.assertEqual(len(result.pending_growth), 2)
        self.assertEqual(len(result.pending_environment), 2)

    def test_14_prediction_rejects_future_delayed_and_naive_times(self):
        c = confirmed_contract(for_prediction=True, time_zone='Asia/Seoul',
                               periods_confirmed=True, period_evidence='fixture-only')
        for end, available, prediction in [
            ('2024-01-08T00:00+09:00', '2024-01-08T01:00+09:00', '2024-01-07T23:00+09:00'),
            ('2024-01-07T00:00+09:00', '2024-01-08T01:00+09:00', '2024-01-07T23:00+09:00'),
            ('2024-01-07', '2024-01-07T01:00+09:00', '2024-01-08T00:00+09:00')]:
            g, e = fixtures()
            e['environment__period_start'] = '2024-01-01T00:00+09:00'
            e['environment__period_end'], e['environment__available_at'] = end, available
            g['growth__prediction_at'] = prediction
            result = integrate_sources(g, e, c)
            self.assertEqual(result.status, 'blocked_temporal_leakage_or_invalid_time')
            self.assertTrue(result.data.empty)
            self.assertEqual(len(result.pending_environment), 2)

    def test_15_prediction_time_guard_valid_fixture(self):
        g, e = fixtures()
        e['environment__period_start'] = '2024-01-01T00:00+09:00'
        e['environment__period_end'] = '2024-01-07T00:00+09:00'
        e['environment__available_at'] = '2024-01-07T01:00+09:00'
        g['growth__prediction_at'] = '2024-01-08T00:00+09:00'
        c = confirmed_contract(for_prediction=True, time_zone='Asia/Seoul', periods_confirmed=True,
                               period_evidence='fixture-only')
        self.assertEqual(len(integrate_sources(g, e, c).data), 1)

    def test_16_research_candidate_cannot_claim_verified_week(self):
        g, e = fixtures()
        result = research_week_number_candidate(g, e)
        self.assertEqual(result.status, 'research_candidate_unverified_week_definition')
        self.assertTrue(result.data.join_status.str.contains('research').all())
        self.assertFalse(result.data.service_use_allowed.any())

    def test_17_units_preserve_original_values_and_supply_zero(self):
        g, e = fixtures()
        data = research_week_number_candidate(g, e).data
        before = data.copy(deep=True)
        result = add_unit_views(data)
        self.assertAlmostEqual(result.inflorescence_height.iloc[0], 30.889)
        self.assertEqual(result.stem_diameter.iloc[0], 12)
        self.assertEqual(result.supply_amount_unconfirmed.iloc[0], 0)
        self.assertNotIn('irrigation_daily', result)
        pd.testing.assert_frame_equal(data, before)
        pd.testing.assert_frame_equal(result[before.columns], before)

    def test_18_conversion_idempotent_after_csv_and_tampering_rejected(self):
        g, e = fixtures()
        converted = add_unit_views(research_week_number_candidate(g, e).data)
        pd.testing.assert_frame_equal(converted, add_unit_views(converted))
        reloaded = pd.read_csv(io.StringIO(converted.to_csv(index=False)))
        self.assertAlmostEqual(add_unit_views(reloaded).inflorescence_height.iloc[0], 30.889)
        changed = converted.copy()
        changed['inflorescence_height'] /= 10
        with self.assertRaises(IntegrationError):
            add_unit_views(changed)
        with self.assertRaises(IntegrationError):
            add_unit_views(converted.drop(columns='conversion_version'))

    def test_19_missing_values_not_zero_and_invalid_numeric_rejected(self):
        g, e = fixtures()
        g['growth__화방높이(mm)'] = np.nan
        converted = add_unit_views(research_week_number_candidate(g, e).data)
        self.assertTrue(converted.inflorescence_height.isna().all())
        g['growth__생장길이(mm)'] = 'bad'
        with self.assertRaises(IntegrationError):
            add_unit_views(research_week_number_candidate(g, e).data)

    def test_20_blank_xlsx_strings_equal_csv_missing_only_in_comparison(self):
        a = pd.DataFrame({'x': [None, 0, 1]})
        b = pd.DataFrame({'x': ['', 0, 2]})
        eq, missing = equal_cells(a, b)
        self.assertEqual(eq.x.tolist(), [True, True, False])
        self.assertTrue(missing.x.iloc[0])
        self.assertEqual(b.x.iloc[0], '')

    def test_21_actual_replay_and_candidate_counts(self):
        s = json.loads((PRIVATE / 'summary.json').read_text(encoding='utf-8'))
        self.assertEqual(s['farms_integrated'], 1)
        self.assertEqual(s['row_order_reproduction']['all_columns_equal_rows'], 37)
        self.assertEqual(s['row_order_reproduction']['environment_equal_including_missing'], 555)
        self.assertEqual(s['week_number_candidate']['environmental_equal_rows'], 27)
        self.assertEqual(s['mismatch_rows'], 4)
        self.assertEqual(s['mismatch_cells'], 36)
        self.assertEqual(s['candidate_unmatched_environment'], 11)
        self.assertEqual(s['confirmed_rows'], 0)
        self.assertIsNone(s['operational_default'])
        target = load_target(ROOT)
        saved = pd.read_csv(PRIVATE / 'legacy_row_order_replay.csv', encoding='utf-8-sig')
        eq, _ = equal_cells(target['old'], saved)
        self.assertTrue(eq.all().all())

    def test_22_four_disagreements_trace_original_rows_and_units(self):
        mismatches = pd.read_csv(PRIVATE / 'mismatched_investigations.csv')
        cells = pd.read_csv(PRIVATE / 'difference_cells.csv')
        self.assertEqual(set(mismatches.environment_week_number_shift), {2})
        self.assertEqual(set(mismatches.different_variables), {9})
        self.assertEqual(len(cells[cells.status == 'different_numeric']), 36)
        self.assertEqual(set(cells.recorded_unit), {'미기재'})
        candidate = pd.read_csv(PRIVATE / 'week_number_candidate.csv')
        self.assertTrue(candidate.growth_source_row.is_unique)
        self.assertTrue(candidate.environment_source_row.is_unique)
        self.assertTrue(candidate.growth_week.eq(candidate.environment_week).all())

    def test_23_model_readiness_blocked_and_zero_not_filtered(self):
        s = json.loads((PRIVATE / 'summary.json').read_text(encoding='utf-8'))
        review = s['model_input_reviews']['research_week_number_candidate']
        self.assertEqual(review['input_order'], ['irrigation_daily', 'stem_diameter', 'inflorescence_height'])
        self.assertEqual(review['variables'][0]['zero_count'], 19)
        self.assertIsNone(review['variables'][0]['outside_training'])
        self.assertEqual(review['variables'][2]['outside_training'], 8)
        self.assertFalse(review['ready_for_model'])
        self.assertFalse(review['predictions_generated'])
        self.assertFalse(review['metrics_computed'])

    def test_24_original_and_all_protected_hashes_unchanged(self):
        baseline = json.loads((PRIVATE / 'baseline.json').read_text(encoding='utf-8'))
        for path, expected in baseline.items():
            assert_preserved(self, ROOT, path, expected)

    def test_25_private_output_ignore_and_index_tracking_preserved(self):
        self.assertEqual(subprocess.run(['git', 'check-ignore', '--no-index', '-q', str(PRIVATE / 'week_number_candidate.csv')], cwd=ROOT).returncode, 0)
        for command, before in [(['git', 'ls-files', '-z'], 'tracked'),
                                (['git', 'diff', '--cached', '--raw', '-z'], 'index')]:
            result = subprocess.run(command, cwd=ROOT, capture_output=True, check=True)
            self.assertEqual(result.stdout, self.git_start[before])

    def test_26_public_outputs_exclude_identifiers_and_mismatch_observation_dates(self):
        rows = pd.read_csv(PRIVATE / 'mismatched_investigations.csv')
        for relative in ('reports/smartfarmkorea_integration_validation.md', 'reports/smartfarmkorea_integration_validation.json',
                         'docs/smartfarmkorea_integration_guide.md',
                         'notebooks/model_integration/05_environment_growth_integration.ipynb'):
            text = (ROOT / relative).read_text(encoding='utf-8')
            self.assertNotRegex(text, r'PF_\d+_\d+')
            for date in rows.survey_date:
                self.assertNotIn(date, text)


if __name__ == '__main__':
    unittest.main()
