"""실제 기준표 + 명시적 최소 테스트 fixture를 이용한 알고리즘 검증."""
import unittest
import hashlib
import tempfile
import unicodedata
from pathlib import Path
import numpy as np
import pandas as pd
from src.benchmark import (preprocess, validate_roundtrip, parse_interval, parse_number,
    select_reference, interval_maxima, compare_farm, STAGE_IDS, METRICS, UNITS, GROUP, load_processed)

ROOT = Path(__file__).resolve().parents[1]


class BenchmarkTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.frame, cls.manifest, cls.dictionary = preprocess(ROOT / "data")

    def original_csv_paths(self):
        # preprocess의 NFC 판별·확장자 대소문자 독립 검색 결과를 재사용한다.
        # 실제 파일명으로 경로를 구성하며 빈 목록을 조용히 허용하지 않는다.
        paths = [ROOT / "data" / name for name in self.manifest.source_file]
        self.assertEqual(len(paths), 6, "테스트 원본 CSV 6개가 필요합니다")
        self.assertTrue(all(path.is_file() for path in paths))
        return sorted(paths, key=lambda p: self.comparison_filename(p.name))

    @staticmethod
    def comparison_filename(name):
        # 결과 대조용 키만 정규화한다. 실제 경로나 기록된 파일명은 변경하지 않는다.
        path = Path(unicodedata.normalize("NFC", name))
        return path.stem + path.suffix.lower()

    def comparable_frame(self, frame):
        result = frame.copy()
        result["source_file"] = result.source_file.map(self.comparison_filename)
        return result

    def test_shape_missing_and_dictionary(self):
        self.assertEqual(len(self.frame), 127)
        self.assertEqual(self.frame.groupby("stage_id").size().reindex(STAGE_IDS).tolist(), [1,20,33,24,36,13])
        self.assertEqual(int(self.frame[METRICS].isna().sum().sum()), 26)
        self.assertEqual(set(self.frame.columns), set(self.dictionary.variable))
        self.assertFalse(self.dictionary.variable.duplicated().any())

    def test_unicode_filenames_preserve_paths_bytes_hashes_and_values(self):
        # 파일명만 다른 임시 복사본. 실제 원본은 읽기만 하고 변경하지 않는다.
        originals = self.original_csv_paths()
        for form, extension in [(f, e) for f in ["NFC", "NFD", "mixed"]
                                for e in [".CSV", ".csv", ".CsV", "mixed"]]:
            with self.subTest(form=form, extension=extension), tempfile.TemporaryDirectory(prefix="smartfarm-unicode-") as tmp:
                directory = Path(tmp) / unicodedata.normalize("NFD", "기준자료")
                directory.mkdir()
                snapshots = {}
                for i, original in enumerate(originals):
                    normalization = ("NFC" if i % 2 == 0 else "NFD") if form == "mixed" else form
                    suffix = [".CSV", ".csv", ".CsV"][i % 3] if extension == "mixed" else extension
                    actual_name = unicodedata.normalize(normalization, original.stem) + suffix
                    content = original.read_bytes()
                    (directory / actual_name).write_bytes(content)
                    snapshots[actual_name] = content
                actual, manifest, dictionary = preprocess(directory)
                self.assertEqual(set(manifest.source_file), set(snapshots))
                self.assertEqual(set(actual.source_file), set(snapshots))
                self.assertEqual({p.name: p.read_bytes() for p in directory.iterdir()}, snapshots)
                for _, row in manifest.iterrows():
                    self.assertEqual(row.sha256, hashlib.sha256(snapshots[row.source_file]).hexdigest())
                    self.assertTrue(actual.loc[actual.source_file.eq(row.source_file), "source_sha256"].eq(row.sha256).all())
                self.assertEqual(validate_roundtrip(actual, directory)["original_cells_checked"], 2159)
                # 출처 파일명은 실제 표현을 유지하고 나머지 모든 값·ID·스키마는 동일하다.
                pd.testing.assert_frame_equal(self.comparable_frame(actual), self.comparable_frame(self.frame))
                pd.testing.assert_frame_equal(dictionary, self.dictionary)

    def test_unicode_stage_input_selection(self):
        expected = select_reference(self.frame, STAGE_IDS[2], 1000, 15)
        for form in ["NFC", "NFD"]:
            stage = unicodedata.normalize(form, "생육중기(11~12월)")
            result = select_reference(self.frame, stage, 1000, 15)
            self.assertEqual(result.status, expected.status)
            pd.testing.assert_frame_equal(result.matched, expected.matched)
            pd.testing.assert_frame_equal(result.candidates, expected.candidates)

    def test_unicode_duplicate_stage_still_rejected(self):
        with tempfile.TemporaryDirectory(prefix="smartfarm-duplicate-") as tmp:
            directory = Path(tmp)
            originals = self.original_csv_paths()
            # 6개 파일이지만 정규화 후 같은 시기 2개, 다른 시기 1개 누락인 잘못된 입력.
            for original in originals[:-1]:
                (directory / unicodedata.normalize("NFC", original.name)).write_bytes(original.read_bytes())
            duplicate = originals[0]
            (directory / unicodedata.normalize("NFD", duplicate.name)).write_bytes(duplicate.read_bytes())
            with self.assertRaisesRegex(ValueError, "생육 시기 불일치/중복"):
                preprocess(directory)

    def test_existing_processed_result_unchanged(self):
        saved = load_processed(ROOT / "data/processed/tomato_benchmark.csv")
        pd.testing.assert_frame_equal(self.comparable_frame(self.frame), self.comparable_frame(saved), check_dtype=False)

    def test_every_original_cell_and_hash(self):
        self.assertEqual(validate_roundtrip(self.frame, ROOT / "data")["original_cells_checked"], 2159)

    def test_csv_roundtrip(self):
        from io import StringIO
        loaded = load_processed(StringIO(self.frame.to_csv(index=False)))
        self.assertEqual(validate_roundtrip(loaded, ROOT / "data")["rows"], 127)

    def test_parsing_ranges_missing_invalid(self):
        self.assertEqual(parse_interval("1,110~2,280"), (1110, 2280))
        self.assertEqual(parse_interval("-2.6~5.6"), (-2.6, 5.6))
        self.assertTrue(np.isnan(parse_number("-")))
        self.assertEqual(parse_number("1,615"), 1615)
        for value in [True, np.inf, "NaN", "bad", [], {}]:
            with self.subTest(value=value), self.assertRaises(ValueError):
                parse_number(value)
        for text in ["1~0", "1", "-~2", "1~2~3"]:
            with self.subTest(text=text), self.assertRaises(ValueError):
                parse_interval(text)

    def test_all_interval_midpoints(self):
        # 실제 모든 구간을 순회하여 독립적으로 추출한 최대값/행 집합과 비교.
        for keys, part in self.frame.groupby(GROUP):
            facility, sid, sl, su, tl, tu = keys
            result = select_reference(self.frame, sid, (sl+su)/2, (tl+tu)/2, facility)
            expected = set(part.loc[part["yield"].eq(part["yield"].max()), "reference_id"])
            self.assertEqual(set(result.candidates.reference_id), expected)
            self.assertEqual(result.interval_count, 1)
            self.assertEqual(len(result.matched), len(part))

    def test_every_boundary_preserves_interval_candidates(self):
        for _, rect in self.frame[GROUP].drop_duplicates().iterrows():
            for solar in [rect.solar_radiation_lower, rect.solar_radiation_upper]:
                for temp in [rect.outside_temperature_lower, rect.outside_temperature_upper]:
                    result = select_reference(self.frame, rect.stage_id, solar, temp)
                    matches = self.frame[(self.frame.stage_id == rect.stage_id)
                        & (self.frame.solar_radiation_lower <= solar) & (self.frame.solar_radiation_upper >= solar)
                        & (self.frame.outside_temperature_lower <= temp) & (self.frame.outside_temperature_upper >= temp)]
                    expected = set()
                    for _, part in matches.groupby(GROUP):
                        expected.update(part.loc[part["yield"] == part["yield"].max(), "reference_id"])
                    self.assertEqual(set(result.candidates.reference_id), expected)
                    if len(matches[GROUP].drop_duplicates()) > 1:
                        self.assertEqual(result.status, "ambiguous_boundary")
                        self.assertIsNone(result.selected_id)

    def test_tie_fixture_preserved(self):
        # 알고리즘 테스트 전용: 실제 기준 행 복제 fixture. 분석/EDA에 합치지 않음.
        fixture = self.frame.iloc[[0]].copy()
        extra = fixture.copy(); extra["reference_id"] = "TEST_ONLY_TIE"
        fixture = pd.concat([fixture, extra], ignore_index=True)
        r = select_reference(fixture, "early", 1200, 25)
        self.assertEqual(r.status, "ambiguous_tie")
        self.assertEqual(len(r.candidates), 2)
        self.assertIsNone(r.selected_id)

    def test_missing_yield_fixture(self):
        fixture = self.frame.iloc[[0]].copy(); fixture["yield"] = np.nan
        r = select_reference(fixture, "early", 1200, 25)
        self.assertEqual(r.status, "missing_reference_yield")
        self.assertIsNone(r.selected_id)

    def test_no_match_and_invalid_inputs(self):
        for sid, solar, temp, expected in [
            ("early", 9000, 25, "no_match"), ("early", 1000, 0, "no_match"),
            ("early", None, 25, "missing_input"), ("early", "bad", 25, "invalid_input"),
            ("early", -1, 25, "invalid_input"), ("early", True, 25, "invalid_input"),
            ("early", 1200, np.inf, "invalid_input"), ("unknown", 1200, 25, "invalid_stage")]:
            with self.subTest(expected=expected):
                r = select_reference(self.frame, sid, solar, temp)
                self.assertEqual(r.status, expected); self.assertTrue(r.candidates.empty)
        self.assertEqual(select_reference(self.frame, "early", 1200,25,"glass").status, "unsupported_facility")
        for stage in [None, [], pd.NA, 1]:
            self.assertEqual(select_reference(self.frame, stage,1200,25).status,"invalid_stage")
        self.assertEqual(select_reference(self.frame, "early", np.nan,25).status,"missing_input")

    def test_comparison_difference_and_iqr(self):
        r = select_reference(self.frame, "mid_01_02", 1400, 5)
        ref = r.candidates.iloc[0]
        # 알고리즘 테스트 입력: 실제 농가 값 아님.
        values = {"daily_temperature": ref.daily_temperature + .5}
        c = compare_farm(self.frame, r, values, units=UNITS, confirmed_variables=values)
        row = c[c.variable.eq("daily_temperature")].iloc[0]
        stage = self.frame[self.frame.stage_id.eq("mid_01_02")].daily_temperature
        iqr = stage.quantile(.75)-stage.quantile(.25)
        self.assertAlmostEqual(row.difference, .5)
        self.assertAlmostEqual(row.scaled_difference, .5/iqr)
        self.assertTrue(c[c.variable.eq("yield")].status.eq("missing_current").all())

    def test_unconfirmed_units_metadata_invalid_missing(self):
        r = select_reference(self.frame, "early", 1200, 25)
        values = {"daily_temperature": 25, "growth_length": 20, "day_humidity": 101, "co2": "oops"}
        c = compare_farm(self.frame, r, values).set_index("variable")
        self.assertEqual(c.loc["daily_temperature", "status"], "unit_unconfirmed_or_mismatch")
        self.assertEqual(c.loc["growth_length", "status"], "missing_reference")
        self.assertEqual(c.loc["day_humidity", "status"], "invalid_current")
        self.assertEqual(c.loc["co2", "status"], "invalid_current")
        c = compare_farm(self.frame, r, {"daily_temperature": 25}, units=UNITS)
        self.assertEqual(c[c.variable.eq("daily_temperature")].iloc[0].status, "metadata_unconfirmed")
        self.assertTrue(c.difference.isna().all())

    def test_zero_iqr_and_no_match_visualization(self):
        r = select_reference(self.frame, "early", 1200,25)
        c = compare_farm(self.frame, r, {"daily_temperature":25}, units=UNITS, confirmed_variables=["daily_temperature"])
        row = c[c.variable.eq("daily_temperature")].iloc[0]
        self.assertEqual(row.status, "comparable_no_scale"); self.assertTrue(pd.isna(row.scaled_difference))
        from src.plots import plot_comparison
        import matplotlib
        matplotlib.use('Agg')
        import matplotlib.pyplot as plt
        none = select_reference(self.frame, "early", 9000,25)
        c = compare_farm(self.frame, none, {})
        self.assertTrue(c.empty)
        fig = plot_comparison(c, input_kind="알고리즘 검증용 테스트 입력"); plt.close(fig)

    def test_comparison_all_boundary_candidates(self):
        r = select_reference(self.frame, "mid_11_12", 1110, 11.2)
        self.assertEqual(r.status, "ambiguous_boundary")
        c = compare_farm(self.frame, r, {})
        self.assertEqual(set(c.reference_id), set(r.candidates.reference_id))

    def test_unknown_variable_rejected(self):
        r = select_reference(self.frame, "early", 1200,25)
        with self.assertRaises(ValueError):
            compare_farm(self.frame, r, {"typo":1})

    def test_quality_review_preserves_values_and_reaches_comparison(self):
        from src.benchmark import quality_report
        before = self.frame.copy(deep=True)
        flags = quality_report(self.frame)
        pd.testing.assert_frame_equal(self.frame, before)
        self.assertEqual(int(flags.rule.eq('temperature_consistency').sum()), 1)
        self.assertFalse(flags.rule.eq('physical_bounds').any())
        # 일평균 검토 플래그가 있는 실제 최대 기준의 비교에서도 경고를 보존.
        r = select_reference(self.frame, 'mid_11_12',1000,15)
        c = compare_farm(self.frame,r,{}).set_index('variable')
        self.assertIn('temperature_consistency',c.loc['daily_temperature','reference_review_rules'])


if __name__ == "__main__":
    unittest.main()
