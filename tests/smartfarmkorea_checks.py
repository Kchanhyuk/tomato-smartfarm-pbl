"""5-4A 검증. 합성 값은 파싱/검증 전용 fixture이며 농가 분석 결과가 아니다."""
from pathlib import Path
import json
import subprocess
import tempfile
import unittest
from tests.preservation_history import assert_preserved
import unicodedata

import numpy as np
import pandas as pd
from openpyxl import Workbook

from src.smartfarmkorea.audit import (discover, read_source, definition_tables, numeric_view,
    weeks, week_summary, quality_table, resolve_field, metadata_for, sha256, GROWTH_FIELDS)

ROOT = Path(__file__).resolve().parents[1]
PUBLIC = [ROOT / 'reports' / f'smartfarmkorea_{s}' for s in (
    'farm_summary.csv', 'variable_mapping.csv', 'data_quality.csv', 'definition_variables.csv',
    'definition_schema.csv', 'data_audit.md', 'validation.json')]


class SmartfarmkoreaChecks(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.summary = pd.read_csv(ROOT / 'reports/smartfarmkorea_farm_summary.csv')
        cls.quality = pd.read_csv(ROOT / 'reports/smartfarmkorea_data_quality.csv')
        cls.mapping = pd.read_csv(ROOT / 'reports/smartfarmkorea_variable_mapping.csv')
        cls.codes, cls.schema = definition_tables(next((ROOT / 'docs/data_sources').glob('*.hwpx')))
        cls.private = ROOT / 'reports/smartfarmkorea_private'
        # 사용자가 후속 작업을 stage할 수 있다. 과거 빈 index가 아닌 이번 실행 전후를 비교한다.
        cls.index_at_start = subprocess.check_output(['git','diff','--cached','--raw','-z'],cwd=ROOT)
        cls.tracked_at_start = subprocess.check_output(['git','ls-files','-z'],cwd=ROOT)
        cls.historical_index = (cls.private/'git_index_before.bin').read_bytes()

    def test_discovery_nfc_nfd_and_extension_case(self):
        for form in ('NFC', 'NFD'):
            with self.subTest(form=form), tempfile.TemporaryDirectory() as tmp:
                farm = Path(tmp) / 'audit_test'
                farm.mkdir()
                names = [unicodedata.normalize(form, s) for s in ('생육정보.XLSX', '주기준_환경정보.xlsx')]
                for name in names:
                    (farm / name).write_bytes(b'fixture only; no real farm')
                pairs = discover(tmp)
                self.assertEqual(len(pairs), 1)
                self.assertEqual({p.name for p in pairs[0][1].values()}, set(names))

    def test_ambiguous_sources_not_silently_selected(self):
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp) / 'fixture'
            p.mkdir()
            for name in ('환경정보.xlsx', '환경정보2.xlsx', '생육정보.xlsx'):
                (p / name).touch()
            with self.assertRaises(ValueError):
                discover(tmp)

    def test_xlsx_duplicate_and_blank_headers_preserved(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / 'fixture.xlsx'
            book = Workbook()
            book.active.append(['SKIP', 'SKIP', None, '수치'])
            book.active.append([None, 123, None, 0])
            book.save(path)
            before = sha256(path)
            df, info = read_source(path)
            self.assertEqual(info['duplicate_header_names'], ['SKIP'])
            self.assertEqual(info['blank_header_count'], 1)
            self.assertEqual(df['수치'].iloc[0], 0)
            self.assertEqual(sha256(path), before)

    def test_weekly_export_does_not_claim_raw_sensor_cadence(self):
        self.assertEqual(len(self.summary), 9)
        self.assertTrue(self.summary.environment_start_date.str.contains('미확인').all())
        self.assertTrue(self.quality.sensor_cadence.str.contains('미확인').all())
        self.assertTrue(self.quality.multiple_sensors.str.contains('미확인').all())
        self.assertTrue(self.summary.exported_sample_count.str.contains('미확인').all())

    def test_zero_missing_invalid_and_nonfinite_are_separate(self):
        source = pd.Series([0, None, '-', 'bad', '1,234', 'inf', -4])
        before = source.copy(deep=True)
        values, missing, invalid = numeric_view(source)
        self.assertEqual(int(missing.sum()), 2)
        self.assertEqual(int(invalid.sum()), 2)
        self.assertEqual(values.iloc[0], 0)
        self.assertEqual(values.iloc[4], 1234)
        self.assertEqual(values.iloc[6], -4)
        pd.testing.assert_series_equal(source, before)

    def test_week_gaps_duplicates_and_bad_labels(self):
        s = pd.Series(['01주차', '03주차', '03주차', 'bad'])
        result = week_summary(s)
        self.assertEqual(result['week_missing_between'], '2')
        self.assertEqual(result['duplicate_weeks'], 1)
        self.assertEqual(result['week_unparseable'], 1)
        self.assertEqual(weeks(pd.Series([6, '07주차'])).tolist(), [6, 7])

    def test_quality_iqr_zero_and_all_missing(self):
        source = pd.DataFrame({'수집일': ['01주차', '02주차', '03주차'],
                               '내부-내부온도': [0, 0, 0], '내부-내부습도': [None, None, None]})
        q = quality_table(source, 'environment', 'fixture', self.codes).set_index('variable')
        self.assertEqual(q.loc['내부-내부온도', 'iqr'], 0)
        self.assertEqual(q.loc['내부-내부온도', 'zero_count'], 3)
        self.assertTrue(pd.isna(q.loc['내부-내부온도', 'tukey_review_count']))
        self.assertTrue(pd.isna(q.loc['내부-내부습도', 'min']))
        self.assertEqual(q.loc['내부-내부습도', 'missing_count'], 3)

    def test_official_schema_required_fields_and_no_sample_id_disclosure(self):
        self.assertEqual(set(self.schema.required), {'필수', '선택'})
        self.assertIn('표본번호', self.schema[self.schema.kind == 'growth'].field.tolist())
        self.assertNotIn('샘플데이터', self.schema.columns)
        self.assertTrue((self.codes.required == '측정 항목별 필수/선택 지정 없음').all())

    def test_definition_and_length_conversion_rules_only(self):
        for field in ('생장길이(mm)', '줄기직경(mm)', '화방높이(mm)'):
            u = resolve_field(field, 'growth', self.codes)
            self.assertEqual(u['definition_unit'], 'mm')
            self.assertEqual(u['unit_check'], '일치')
        self.assertTrue(self.mapping[self.mapping.common_variable == 'growth_length'].conversion_rule.str.contains('/ 10').all())
        self.assertTrue(self.mapping[self.mapping.common_variable == 'inflorescence_height'].conversion_rule.str.contains('/ 10').all())
        self.assertTrue((self.mapping[self.mapping.common_variable == 'stem_diameter'].conversion_rule == 'mm 그대로').all())

    def test_supply_drainage_and_inside_outside_never_conflated(self):
        m = self.mapping
        self.assertTrue((m[m.common_variable == 'irrigation_ec'].smartfarmkorea_variable == '양액-(양액)공급EC').all())
        self.assertTrue((m[m.common_variable == 'irrigation_ph'].smartfarmkorea_variable == '양액-(양액)공급PH').all())
        self.assertTrue(m[m.common_variable == 'solar_radiation'].smartfarmkorea_variable.str.startswith('외부-').all())
        self.assertTrue((m[m.common_variable == 'day_temperature'].mapping_status == '비교 불가 또는 근거 부족').all())
        self.assertTrue(m[m.common_variable == 'irrigation_daily'].aggregation_requirement.str.contains('미확인').all())

    def test_glass_separated_and_no_automatic_operating_comparison(self):
        self.assertEqual(self.summary.facility_type.value_counts().to_dict(), {'plastic': 8, 'glass': 1})
        self.assertFalse(self.mapping.comparison_ready.any())
        glass = self.mapping[self.mapping.facility_type == 'glass']
        self.assertTrue(glass.restriction.str.contains('비교 대상 제외').all())
        self.assertFalse(self.summary.service_use_allowed.any())

    def test_unverified_metadata_not_inferred_from_order(self):
        m = metadata_for(Path('arbitrary_unverified'), {})
        self.assertFalse(m['verified'])
        self.assertEqual(m['facility'], '미확인')
        self.assertIsNone(m['advertised_samples'])

    def test_hyeri_identification_and_row_order_mismatch_evidence(self):
        h = json.loads((self.private / 'hyeri_comparison.json').read_text(encoding='utf-8'))
        self.assertTrue(h['matched_by_values_and_official_second_card'])
        self.assertEqual(h['dated_rows'], 31)
        self.assertEqual(h['undated_rows'], 6)
        self.assertFalse(h['reconstruction_performed'])
        self.assertEqual([x['start_position_zero_based'] for x in h['environment_row_order_hypotheses'] if x['all_equal']], [5])
        supply = h['environment_same_week_checks']['양액-(양액)공급량']
        self.assertEqual(supply['both_numeric'] - supply['equal_values'], 4)
        self.assertEqual(h['supply_zero_count_team'], 19)

    def test_no_yield_or_diagnosis_truth_generated(self):
        self.assertFalse(self.summary.actual_yield_in_export.any())
        self.assertFalse(self.summary.observed_abnormality_label_in_export.any())
        self.assertTrue((self.mapping[self.mapping.common_variable == 'yield'].mapping_status == '원자료 없음').all())

    def test_raw_and_existing_artifact_hashes_preserved(self):
        baseline = json.loads((self.private / 'baseline.json').read_text(encoding='utf-8'))
        self.assertTrue(any(p.endswith('.joblib') for p in baseline))
        for relative, expected in baseline.items():
            assert_preserved(self, ROOT, relative, expected)

    def test_public_outputs_no_identifiers_original_rows_or_auxiliary_values(self):
        inventory = json.loads((self.private / 'source_manifest.json').read_text(encoding='utf-8'))
        private_ids = {x['folder_identifier'] for x in inventory['files']}
        for path in [*PUBLIC, ROOT / 'docs/smartfarmkorea_data_guide.md']:
            self.assertTrue(path.exists())
            text = path.read_text(encoding='utf-8-sig')
            self.assertNotRegex(text, r'PF_\d+_\d+')
            for identifier in private_ids:
                self.assertNotIn(identifier, text)
        # 품질표에는 행별 조사일·센서 시각·측정값 열을 내보내지 않는다.
        self.assertNotIn('조사일', self.quality.columns)
        self.assertNotIn('측정값', self.quality.columns)

    def test_git_exclusions_and_original_index_state_preserved(self):
        for relative in ('data/smartfarmkorea/raw/FUTURE/private.xlsx',
                         'docs/data_sources/FUTURE.hwpx',
                         'reports/smartfarmkorea_private/source_manifest.json',
                         'data/team_data/model_2/FUTURE.csv'):
            result = subprocess.run(['git', 'check-ignore', '--no-index', '-q', '--', relative], cwd=ROOT)
            self.assertEqual(result.returncode, 0)
        before = (self.private / 'git_index_before.bin').read_bytes()
        after = subprocess.run(['git', 'diff', '--cached', '--raw', '-z'], cwd=ROOT,
                               capture_output=True, check=True).stdout
        self.assertEqual(before, self.historical_index, '과거 index 기록을 덮어쓰면 안 됩니다.')
        self.assertEqual(self.index_at_start, after, '이번 실행 중 index가 바뀌었습니다.')
        self.assertEqual(self.tracked_at_start,subprocess.check_output(['git','ls-files','-z'],cwd=ROOT))


if __name__ == '__main__':
    unittest.main()
