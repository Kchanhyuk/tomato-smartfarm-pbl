"""5-5 조회/표시 검증. 농가 입력 fixture는 실제 관측 자료가 아닌 테스트 전용이다."""
from copy import deepcopy
import hashlib
from io import BytesIO
import json
from pathlib import Path
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

import pandas as pd
from streamlit.testing.v1 import AppTest

from src.benchmark import preprocess, select_reference
from src.dashboard_view import dashboard_summary
from src.factor_research import (FILES, EFFECT_UNIT, ResearchResult, load_research, statistics_table,
    download_csv, effect_figure, farm_context, review_text, FACTOR_MENU)
from src.web_service import validate_input, analyse_input
from tests.preservation_history import assert_preserved

ROOT = Path(__file__).resolve().parents[1]


class FactorResearchTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.frame, _, _ = preprocess(ROOT/'data')
        cls.saved = load_research(ROOT)
        if not cls.saved.ready:
            raise RuntimeError(cls.saved.message)

    def fixture_root(self, folder):
        target = Path(folder)
        (target/'models/environmental_factors').mkdir(parents=True)
        for name in FILES:
            shutil.copyfile(ROOT/'models/environmental_factors'/name, target/'models/environmental_factors'/name)
        shutil.copyfile(ROOT/'models/artifact_manifest.json', target/'models/artifact_manifest.json')
        return target

    def register_fixture_changes(self, root):
        manifest = root/'models/artifact_manifest.json'
        data = json.loads(manifest.read_text(encoding='utf-8'))
        for entry in data['files']:
            path = root/'models'/entry['path']
            if path.exists():
                entry['sha256'] = hashlib.sha256(path.read_bytes()).hexdigest()
        manifest.write_text(json.dumps(data, ensure_ascii=False), encoding='utf-8')

    def app(self, record=None, chosen=None, confirmed=(), units=False):
        app = AppTest.from_file(str(ROOT/'app.py'), default_timeout=30)
        app.session_state['menu'] = FACTOR_MENU
        if record is not None:
            app.session_state['farm_record'] = record
            app.session_state['chosen_reference_id'] = chosen
            app.session_state['confirmed_variables'] = list(confirmed)
            app.session_state['units_confirmed'] = units
        app.run()
        self.assertEqual(len(app.exception), 0)
        return app

    def test_01_registered_results_match_json_csv_and_no_inference(self):
        self.assertTrue(self.saved.ready)
        raw = json.loads((ROOT/'models/environmental_factors/analysis.json').read_text(encoding='utf-8'))
        self.assertEqual(self.saved.analysis, raw)
        self.assertFalse(self.saved.metadata['service_use_allowed'])
        self.assertFalse(self.saved.metadata['output']['farm_inference'])
        table = statistics_table(raw)
        csv = pd.read_csv(ROOT/'models/environmental_factors/within_coefficients.csv')
        for i, row in csv.iterrows():
            for stored, column in [('coefficient','회귀계수(표준화)'), ('coefficient','1SD 효과'),
                                   ('standard_error','표준오차(군집)'), ('p_value','p값(군집)'),
                                   ('ci95_lower','95% CI 하한(부트스트랩)'), ('ci95_upper','95% CI 상한(부트스트랩)')]:
                self.assertAlmostEqual(table.iloc[i][column], row[stored], places=12)

    def test_02_missing_artifact_or_manifest(self):
        for name in ['environmental_factors/analysis.json','environmental_factors/metadata.json',
                     'environmental_factors/vif.csv','artifact_manifest.json']:
            with self.subTest(file=name), TemporaryDirectory() as folder:
                root = self.fixture_root(folder)
                (root/'models'/name).unlink()
                self.assertEqual(load_research(root).status, 'missing')

    def test_03_tampered_hash_or_malformed_json_blocks_view(self):
        with TemporaryDirectory() as folder:
            root = self.fixture_root(folder)
            path = root/'models/environmental_factors/analysis.json'
            path.write_text('{bad', encoding='utf-8')
            self.assertEqual(load_research(root).status, 'invalid')
            self.register_fixture_changes(root)
            self.assertEqual(load_research(root).status, 'invalid')

    def test_04_wrong_scale_invalid_interval_or_policy_rejected(self):
        for change in ['scale', 'interval', 'policy', 'counts', 'nonfinite', 'version']:
            with self.subTest(change=change), TemporaryDirectory() as folder:
                root = self.fixture_root(folder)
                path = root/'models/environmental_factors/analysis.json'
                analysis = json.loads(path.read_text(encoding='utf-8'))
                meta_path = root/'models/environmental_factors/metadata.json'
                meta = json.loads(meta_path.read_text(encoding='utf-8'))
                if change == 'scale': analysis['within_coefficients'][0]['coefficient_unit'] = 'per °C'
                if change == 'interval': analysis['within_coefficients'][0]['ci95_lower'] = 99
                if change == 'policy': meta['service_use_allowed'] = True
                if change == 'counts': analysis['source_rows'] += 1
                if change == 'nonfinite': analysis['within_coefficients'][0]['p_value'] = float('nan')
                if change == 'version': meta['model_version'] = 'different'
                path.write_text(json.dumps(analysis, ensure_ascii=False), encoding='utf-8')
                meta_path.write_text(json.dumps(meta, ensure_ascii=False), encoding='utf-8')
                self.register_fixture_changes(root)
                self.assertEqual(load_research(root).status, 'invalid')

    def test_05_csv_disagreement_even_with_valid_hashes(self):
        with TemporaryDirectory() as folder:
            root = self.fixture_root(folder)
            path = root/'models/environmental_factors/within_coefficients.csv'
            table = pd.read_csv(path)
            table.loc[0, 'coefficient'] += 1
            table.to_csv(path, index=False)
            self.register_fixture_changes(root)
            self.assertEqual(load_research(root).status, 'invalid')

    def test_06_duplicate_registry_and_outside_symlink_guard(self):
        with TemporaryDirectory() as folder:
            root = self.fixture_root(folder)
            path = root/'models/artifact_manifest.json'
            manifest = json.loads(path.read_text(encoding='utf-8'))
            manifest['files'].append(manifest['files'][0])
            path.write_text(json.dumps(manifest), encoding='utf-8')
            self.assertEqual(load_research(root).status, 'invalid')
        # 실제 심볼릭 링크 생성 권한 없이도 resolve 결과가 모델 디렉터리 밖이면 거부함을 검증.
        resolve = Path.resolve
        with patch.object(Path, 'resolve', lambda p, *a, **kw: ROOT/'outside.json'
                          if p.name == 'analysis.json' else resolve(p, *a, **kw)):
            self.assertEqual(load_research(ROOT).status, 'invalid')

    def test_07_effect_plot_exact_values_ci_scale_signs_and_sort(self):
        rows = self.saved.analysis['within_coefficients']
        fig = effect_figure(self.saved.analysis)
        plotted = {label: x for trace in fig.data if trace.type == 'bar' for label, x in zip(trace.y, trace.x)}
        self.assertEqual(plotted, {r['original_name']: r['coefficient'] for r in rows})
        sorted_rows = sorted(rows, key=lambda r: abs(r['coefficient']), reverse=True)
        self.assertEqual(list(fig.layout.yaxis.categoryarray), [r['original_name'] for r in sorted_rows])
        ci = fig.data[-1]
        self.assertEqual(list(ci.x), [x for r in sorted_rows for x in [r['ci95_lower'], r['ci95_upper'], None]])
        self.assertTrue(all(r['coefficient_unit'] == EFFECT_UNIT for r in rows))
        self.assertEqual(fig.layout.shapes[0].x0, 0)
        fig = effect_figure(self.saved.analysis, sort_absolute=False)
        self.assertEqual(list(fig.layout.yaxis.categoryarray), [r['original_name'] for r in rows])

    def test_08_uncertainty_pvalue_and_bootstrap_disagreement(self):
        row = self.saved.analysis['within_coefficients'][0]
        self.assertLess(row['p_value'], .05)
        self.assertLessEqual(row['ci95_lower'], 0)
        self.assertGreaterEqual(row['ci95_upper'], 0)
        self.assertIn('판단 차이', review_text(row))
        self.assertIn('방향 불확실', review_text(row))

    def test_09_missing_statistics_not_zero_or_fake_intervals(self):
        analysis = deepcopy(self.saved.analysis)
        row = analysis['within_coefficients'][0]
        for key in ['coefficient', 'ci95_lower', 'p_value']:
            row[key] = None
        self.assertIn('신뢰구간 미산출', review_text(row))
        self.assertTrue(pd.isna(statistics_table(analysis).iloc[0]['1SD 효과']))
        fig = effect_figure(analysis)
        self.assertNotIn(row['original_name'], [v for t in fig.data for v in t.y if v is not None])
        self.assertIn('미확인', download_csv(analysis).decode('utf-8-sig'))

    def test_10_download_preserves_precision_and_has_no_farm_data(self):
        payload = download_csv(self.saved.analysis)
        self.assertTrue(payload.startswith(b'\xef\xbb\xbf'))
        table = pd.read_csv(BytesIO(payload))
        pd.testing.assert_frame_equal(table, statistics_table(self.saved.analysis))
        self.assertEqual(len(table), len(self.saved.metadata['input_schema']))
        self.assertFalse(any('농가명' in col or '현재값' in col for col in table.columns))

    def test_11_no_farm_view_metrics_matches_saved_results(self):
        app = self.app()
        metrics = {m.label: m.value for m in app.metric}
        a = self.saved.analysis
        self.assertEqual(metrics, {'분석 행 수':f"{a['analysis_rows']}행", '분석 환경 조건 구간 수':f"{a['analysis_cells']}개",
                                  'within R²':f"{a['within_r2']:.4f}", 'LOCO R²':f"{a['loco']['within_r2']:.4f}"})
        self.assertNotIn('farm_record', app.session_state)
        table = app.dataframe[0].value
        self.assertEqual(table.iloc[0]['1SD 효과'], format(a['within_coefficients'][0]['coefficient'], '.6g'))
        self.assertTrue(any('농가 데이터 입력 대기' in c.value for c in app.caption))
        self.assertEqual(len(app.get('plotly_chart')), 1)
        self.assertEqual(len(app.get('download_button')), 1)

    def test_12_missing_or_invalid_results_render_error_no_fake_metrics(self):
        for status in ('missing', 'invalid'):
            with self.subTest(status=status), patch('src.factor_research_ui.load_research',
                    return_value=ResearchResult(status, '검증용 산출물 오류')):
                app = self.app()
                self.assertTrue(any('산출물 오류' in e.value for e in app.error))
                self.assertEqual(len(app.metric), 0)
                self.assertEqual(len(app.get('plotly_chart')), 0)

    def test_13_current_reference_and_difference_match_shared_comparison(self):
        record = validate_input('mid_01_02', 1400, 5, {'day_temperature':22, 'day_humidity':80})
        _, chosen, comparison = analyse_input(self.frame, record, confirmed_variables=record.values)
        detail = farm_context(self.frame, record, 'day_temperature', confirmed_variables=record.values, units_confirmed=True)
        summary = dashboard_summary(record, comparison, chosen_id=chosen)
        card = next(c for c in summary['cards'] if c['key'] == 'day_temperature')
        for field in ('current', 'reference', 'difference', 'status'):
            self.assertEqual(detail[field], card[field])
        humid = farm_context(self.frame, record, 'day_humidity', confirmed_variables=record.values, units_confirmed=True)
        self.assertTrue(humid['difference'].endswith('%p'))
        app = self.app(record, confirmed=record.values, units=True)
        self.assertTrue(any('현재값 · '+detail['current'] == m.value for m in app.markdown))

    def test_14_unconfirmed_units_definitions_and_missing_values(self):
        record = validate_input('mid_01_02', 1400, 5, {'day_temperature':22})
        for units, confirmed, status in [(False, record.values, '단위 미확인'), (True, (), '집계 기간')]:
            detail = farm_context(self.frame, record, 'day_temperature', units_confirmed=units, confirmed_variables=confirmed)
            self.assertIn(status, detail['status'])
            self.assertEqual(detail['difference'], '—')
        detail = farm_context(self.frame, record, 'co2', units_confirmed=True, confirmed_variables=['co2'])
        self.assertEqual(detail['current'], '미입력')
        self.assertEqual(detail['status'], '현재값 미입력')

    def test_15_no_reference_and_stale_candidate_do_not_substitute(self):
        record = validate_input('early', 9000, 25, {'co2':400})
        detail = farm_context(self.frame, record, 'co2', candidate_id='old-farm-candidate')
        self.assertIsNone(detail['chosen'])
        self.assertEqual(detail['reference'], '—')
        self.assertIn('기준 없음', detail['status'])
        self.assertEqual(len(self.app(record).metric), 4)

    def test_16_multiple_candidates_no_auto_choice_and_change(self):
        record = validate_input('mid_11_12', 1110, 11.2, {'co2':400})
        ids = select_reference(self.frame, record.stage_id, 1110, 11.2).candidates.reference_id.tolist()
        detail = farm_context(self.frame, record, 'co2', candidate_id='stale')
        self.assertIsNone(detail['chosen'])
        self.assertEqual(detail['reference'], '—')
        for rid in (ids[0], ids[-1]):
            expected = analyse_input(self.frame, record, candidate_id=rid, confirmed_variables=['co2'])[2]
            detail = farm_context(self.frame, record, 'co2', candidate_id=rid, confirmed_variables=['co2'], units_confirmed=True)
            row = expected[expected.variable.eq('co2')].iloc[0]
            self.assertEqual(detail['chosen'], rid)
            self.assertEqual(detail['difference'], f'{row.difference:+g} {row.unit}')

    def test_17_variable_change_navigation_and_candidate_preservation(self):
        record = validate_input('mid_11_12', 1110, 11.2, {'co2':400})
        rid = select_reference(self.frame, record.stage_id, 1110, 11.2).candidates.reference_id.iloc[-1]
        app = self.app(record, rid, ['co2'], True)
        app.selectbox(key='factor_variable').set_value('co2').run()
        app.toggle(key='factor_sort_absolute').set_value(False).run()
        app.button(key='factor_comparison').click().run()
        self.assertEqual(len(app.exception), 0)
        self.assertEqual(app.selectbox(key='candidate_0').value, rid)
        app.button(key='nav_'+FACTOR_MENU).click().run()
        self.assertEqual(app.session_state['farm_record'], record)
        self.assertEqual(app.session_state['chosen_reference_id'], rid)
        app.button(key='nav_종합 대시보드').click().run()
        self.assertEqual({m.label:m.value for m in app.metric}['주요 환경관리 요인'], '연구 결과 조회 가능')
        self.assertEqual(app.session_state['chosen_reference_id'], rid)

    def test_18_benchmark_load_failure_still_allows_research_view(self):
        with patch('src.benchmark.preprocess', side_effect=ValueError('검증용 기준표 누락')):
            app = self.app()
            self.assertEqual(len(app.metric), 4)
            self.assertTrue(any('기준표 누락' in e.value for e in app.error))
        record = validate_input('early', 1200, 25, {'co2':400})
        self.assertIn('확인 필요', farm_context(None, record, 'co2')['status'])

    def test_19_reader_does_not_import_machine_learning_or_read_private_rows(self):
        code = ('import sys; from pathlib import Path; from src.factor_research import load_research; '
                'assert load_research(Path.cwd()).ready; '
                'assert not any(n in sys.modules for n in [\'joblib\',\'sklearn\',\'src.artifacts.build\'])')
        result = subprocess.run([sys.executable, '-X', 'utf8', '-B', '-c', code], cwd=ROOT, capture_output=True, text=True)
        self.assertEqual(result.returncode, 0, result.stderr)
        opened = []
        original = Path.open
        def tracked(p, *args, **kwargs):
            opened.append(p.as_posix())
            return original(p, *args, **kwargs)
        with patch.object(Path, 'open', tracked):
            self.app()
        self.assertFalse(any('smartfarmkorea_private' in p or p.endswith('.joblib') for p in opened))

    def test_20_explicit_preservation_history_rejects_unapproved_or_later_edits(self):
        with TemporaryDirectory() as folder:
            root = Path(folder)
            (root/'models').mkdir()
            (root/'models/model.joblib').write_bytes(b'changed-test-fixture')
            with self.assertRaises(AssertionError):
                assert_preserved(self, root, 'models/model.joblib', '0'*64)
            (root/'app.py').write_bytes(b'later-edit-test-fixture')
            (root/'reports').mkdir()
            archive = root/'reports/smartfarmkorea_private/web_5_5/originals/app.py'
            archive.parent.mkdir(parents=True)
            archive.write_bytes(b'original-test-fixture')
            before = hashlib.sha256(archive.read_bytes()).hexdigest()
            (root/'reports/factor_research_change_history.json').write_text(json.dumps({
                'stage':'5-5', 'reason':'stored_research_view_and_explicit_preservation_history',
                'changes':{'app.py':{'before_sha256':before, 'after_sha256':'1'*64}}}), encoding='utf-8')
            with self.assertRaises(AssertionError):
                assert_preserved(self, root, 'app.py', before)

    def test_21_missing_render_metadata_rejected_before_ui(self):
        for field in ['methodology', 'limitations']:
            with self.subTest(field=field), TemporaryDirectory() as folder:
                root = self.fixture_root(folder)
                path = root/'models/environmental_factors/analysis.json'
                analysis = json.loads(path.read_text(encoding='utf-8'))
                del analysis[field]
                path.write_text(json.dumps(analysis), encoding='utf-8')
                self.register_fixture_changes(root)
                self.assertEqual(load_research(root).status, 'invalid')

    def test_22_nullable_statistics_load_and_render_as_missing(self):
        with TemporaryDirectory() as folder:
            root = self.fixture_root(folder)
            path = root/'models/environmental_factors/analysis.json'
            analysis = json.loads(path.read_text(encoding='utf-8'))
            for field in ['coefficient', 'standard_error', 'p_value', 'ci95_lower', 'ci95_upper']:
                analysis['within_coefficients'][0][field] = None
            path.write_text(json.dumps(analysis), encoding='utf-8')
            pd.DataFrame(analysis['within_coefficients']).to_csv(root/'models/environmental_factors/within_coefficients.csv', index=False)
            self.register_fixture_changes(root)
            result = load_research(root)
            self.assertTrue(result.ready)
            with patch('src.factor_research_ui.load_research', return_value=result):
                app = self.app()
                self.assertEqual(app.dataframe[0].value.iloc[0]['1SD 효과'], '미확인')
                self.assertTrue(any('신뢰구간 미산출' in c.value for c in app.caption))

    def test_23_missing_reference_variable_retains_common_status(self):
        frame = self.frame.copy()
        frame['co2'] = float('nan')
        record = validate_input('mid_01_02', 1400, 5, {'co2':400})
        detail = farm_context(frame, record, 'co2', confirmed_variables=['co2'], units_confirmed=True)
        self.assertEqual(detail['current'], '400 ppm')
        self.assertEqual(detail['status'], '기준값 결측')
        self.assertEqual(detail['reference'], '—')
        self.assertEqual(detail['difference'], '—')


if __name__ == '__main__':
    unittest.main()
