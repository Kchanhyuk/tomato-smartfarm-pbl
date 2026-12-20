"""다중 시간 단위/과거기간 통합 검증. 합성 데이터는 테스트용이며 농가 결과가 아니다."""
from pathlib import Path
import json
import tempfile
import unittest
from tests.preservation_history import assert_preserved
import subprocess
import copy
import unicodedata
import shutil
from openpyxl import Workbook

import numpy as np
import pandas as pd

from src.smartfarmkorea.audit import sha256
from src.smartfarmkorea.integration import SourceIdentity,IntegrationError
from src.smartfarmkorea.multiscale import (parse_clock,aggregate,category,aggregation_rules,
    anchor_candidates,week_keys,longest_run,compare_aggregate,cross_validate,supply_diagnostics,load_multiscale)
from src.smartfarmkorea.farm_analysis import ResearchWindow,integrate_window,benchmark_readiness,correlations

ROOT=Path(__file__).resolve().parents[1]
PRIVATE=ROOT/'reports/smartfarmkorea_private/multiscale_5_4C'


def fixture_bundle():
    idx=pd.date_range('2024-01-01',periods=12*24,freq='h')
    h=pd.DataFrame({'내부-내부온도':np.where(idx<pd.Timestamp('2024-01-10'),20.,999.),
                    '양액-(양액)공급량':0.},index=idx)
    raw=pd.DataFrame({'수집일':idx.strftime('%Y-%m-%d %H%M%S'),**{c:h[c].to_numpy() for c in h}})
    g=pd.DataFrame({'조사일':['2024-01-10'],'주차':[2],
                    '생장길이(mm)':[200.],'줄기직경(mm)':[10.],'화방높이(mm)':[300.]})
    return dict(farm_id='fixture',facility='plastic',frames={'hourly':h},raw={'hourly':raw},growth=g,
        identity=SourceIdentity('fixture-farm','fixture-cycle','fixture-crop','합성 검증 전용'),
        sources={'growth':dict(path='fixture-growth.xlsx',sha256='0'*64),
                 'hourly':dict(farm='fixture-farm',cycle='fixture-cycle',crop='fixture-crop',path='fixture-hour.xlsx',sha256='1'*64)})


class MultiscaleChecks(unittest.TestCase):
    def test_01_clock_format_and_invalid_not_fabricated(self):
        parsed=parse_clock(pd.Series(['2024-01-01 230000','bad']),'hourly')
        self.assertEqual(parsed.iloc[0].hour,23);self.assertTrue(pd.isna(parsed.iloc[1]))
        self.assertEqual(parse_clock(pd.Series(['2024-01-01']),'daily').iloc[0].hour,0)

    def test_02_all_missing_sum_and_zero_distinguished(self):
        frame=pd.DataFrame({'x':[np.nan,np.nan],'y':[0.,0.]},index=pd.date_range('2024-01-01',periods=2,freq='h'))
        result=aggregate(frame,frame.index.normalize(),'sum')
        self.assertTrue(pd.isna(result.x.iloc[0]));self.assertEqual(result.y.iloc[0],0)

    def test_03_different_variable_categories_and_methods(self):
        self.assertEqual(category('외부-누적일사량'),'cumulative_unknown_reset')
        self.assertIn('positive_change_sum',aggregation_rules('양액-(양액)공급량')['candidate_methods'])
        self.assertNotIn('sum',aggregation_rules('내부-내부온도')['candidate_methods'])
        self.assertIn('circular_mean',aggregation_rules('외부-외부풍향')['candidate_methods'])
        self.assertEqual(category('24시간평균온도'),'derived_definition_unknown')

    def test_04_direction_circular_mean_and_arithmetic_are_distinct(self):
        f=pd.DataFrame({'angle':[350.,10.]},index=pd.date_range('2024-01-01',periods=2,freq='h'))
        keys=f.index.normalize();c=float(aggregate(f,keys,'circular_mean').iloc[0,0])
        self.assertLess(min(abs(c),abs(c-360)),1e-10)
        self.assertEqual(aggregate(f,keys,'mean').iloc[0,0],180)

    def test_05_unequal_day_observations_need_count_weighting(self):
        f=pd.DataFrame({'temp':[10.,20.,20.]},index=pd.to_datetime(['2024-01-01 00:00','2024-01-02 00:00','2024-01-02 01:00']))
        daily=aggregate(f,f.index.normalize(),'mean');counts=f.groupby(f.index.normalize()).count()
        self.assertNotEqual(float(daily.mean().iloc[0]),float(f.mean().iloc[0]))
        self.assertAlmostEqual(float((daily*counts).sum().iloc[0]/counts.sum().iloc[0]),float(f.mean().iloc[0]))

    def test_06_aggregate_rejects_duplicate_clock(self):
        f=pd.DataFrame({'x':[1.,2.]},index=pd.to_datetime(['2024-01-01','2024-01-01']))
        with self.assertRaises(IntegrationError):aggregate(f,f.index.normalize(),'mean')

    def test_07_zero_runs_stop_at_gaps_and_missing(self):
        idx=pd.to_datetime(['2024-01-01 00:00','2024-01-01 01:00','2024-01-01 03:00','2024-01-01 04:00'])
        self.assertEqual(longest_run([0,0,0,np.nan],idx,lambda x:x==0,pd.Timedelta(hours=1)),2)

    def test_08_week_boundaries_and_label_shift_explicit(self):
        idx=pd.to_datetime(['2024-01-01 00:00','2024-01-07 23:00','2024-01-08 00:00'])
        anchor=dict(origin=pd.Timestamp('2024-01-01'),first_week=6)
        self.assertEqual(week_keys(idx,anchor).tolist(),[6,6,7])
        self.assertEqual(len(anchor_candidates(pd.Timestamp('2024-01-03'),1)),24)

    def test_09_numeric_match_denominator_excludes_both_missing(self):
        f=pd.DataFrame({'내부-내부온도':[1.,np.nan]},index=[1,2])
        counts=f.notna().astype(int)
        records=compare_aggregate(f,f,counts,farm_id='fixture',route='fixture',method='mean',anchor=None,source=f,keys=f.index)
        self.assertEqual(records[0]['comparable'],1);self.assertEqual(records[0]['both_missing'],1)
        self.assertEqual(records[0]['within_rounding_tolerance_rate'],1.)

    def test_10_future_and_survey_day_values_excluded(self):
        result=integrate_window(fixture_bundle(),ResearchWindow(7))
        self.assertEqual(result['data']['feature__내부-내부온도__mean'].iloc[0],20)
        self.assertTrue((result['lineage'].timestamp<pd.Timestamp('2024-01-10')).all())
        self.assertEqual(result['data'].assumed_max_interval_end.iloc[0],pd.Timestamp('2024-01-10'))
        self.assertFalse(result['data'].actual_availability_known.any())

    def test_11_coverage_threshold_preserves_missing_without_zero_imputation(self):
        b=fixture_bundle();mask=(b['frames']['hourly'].index>='2024-01-09 00:00')&(b['frames']['hourly'].index<'2024-01-09 07:00')
        b['frames']['hourly'].loc[mask,'내부-내부온도']=np.nan
        result=integrate_window(b,ResearchWindow(1))
        feature=result['features'].query("variable=='내부-내부온도' and method=='mean'").iloc[0]
        self.assertEqual(feature.valid_hour_records,17);self.assertTrue(pd.isna(feature.usable_value))
        self.assertEqual(feature.raw_summary_value,20)

    def test_12_coverage_equality_boundary_is_usable(self):
        b=fixture_bundle();mask=(b['frames']['hourly'].index>='2024-01-09')&(b['frames']['hourly'].index<'2024-01-09 06:00')
        b['frames']['hourly'].loc[mask,'내부-내부온도']=np.nan
        result=integrate_window(b,ResearchWindow(1))
        self.assertEqual(result['data']['feature__내부-내부온도__mean'].iloc[0],20)

    def test_13_zero_supply_stays_unknown_not_irrigation_daily(self):
        r=integrate_window(fixture_bundle(),ResearchWindow(1))['data']
        self.assertEqual(r.supply_amount_unconfirmed.iloc[0],0)
        self.assertNotIn('irrigation_daily',r);self.assertFalse(r.service_use_allowed.any())

    def test_14_same_units_reused_and_raw_mm_preserved(self):
        r=integrate_window(fixture_bundle(),ResearchWindow(7))['data']
        self.assertEqual(r['growth__화방높이(mm)'].iloc[0],300)
        self.assertEqual(r.inflorescence_height.iloc[0],30);self.assertEqual(r.stem_diameter.iloc[0],10)

    def test_15_cross_gap_counter_increment_not_treated_as_continuous(self):
        b=fixture_bundle();idx=pd.to_datetime(['2024-01-09 00:00','2024-01-09 01:00','2024-01-09 03:00'])
        b['frames']['hourly']=pd.DataFrame({'내부-내부온도':[20.]*3,'양액-(양액)공급량':[100.,110.,500.]},index=idx)
        b['raw']['hourly']=pd.DataFrame({'수집일':idx.strftime('%Y-%m-%d %H%M%S')})
        r=integrate_window(b,ResearchWindow(1,minimum_coverage=0))['features']
        value=r.query("variable=='양액-(양액)공급량' and method=='positive_change_sum'").raw_summary_value.iloc[0]
        self.assertEqual(value,10)

    def test_16_duplicate_survey_or_hourly_is_blocked(self):
        b=fixture_bundle();b['growth']=pd.concat([b['growth'],b['growth']],ignore_index=True)
        self.assertTrue(integrate_window(b,ResearchWindow(7))['data'].empty)
        b=fixture_bundle();b['frames']['hourly']=pd.concat([b['frames']['hourly'],b['frames']['hourly'].iloc[:1]])
        self.assertTrue(integrate_window(b,ResearchWindow(7))['data'].empty)

    def test_17_identity_mismatch_and_ambiguous_clock_are_blocked(self):
        b=fixture_bundle();b['sources']['hourly']['farm']='other-fixture'
        self.assertEqual(integrate_window(b,ResearchWindow(7))['status'],'blocked_identity_provenance')
        b=fixture_bundle();b['frames']['hourly'].index=b['frames']['hourly'].index+pd.Timedelta(minutes=5)
        self.assertEqual(integrate_window(b,ResearchWindow(7))['status'],'blocked_non_hourly_clock_grid')

    def test_18_window_contract_invalid_and_no_values_retained(self):
        with self.assertRaises(IntegrationError):integrate_window(fixture_bundle(),ResearchWindow(-1))
        b=fixture_bundle();b['growth']['조사일']='2023-12-01'
        result=integrate_window(b,ResearchWindow(7))
        self.assertEqual(len(result['data']),1)
        self.assertEqual(result['data'].usable_state_variables.iloc[0],0)
        self.assertEqual(result['data'].growth_length.iloc[0],20)

    def test_19_survey_sorting_keeps_original_row_trace(self):
        b=fixture_bundle();b['growth']=pd.concat([b['growth'].assign(조사일='2024-01-11'),b['growth']],ignore_index=True)
        r=integrate_window(b,ResearchWindow(1))['data']
        self.assertTrue(r.growth_date.is_monotonic_increasing)
        self.assertEqual(r.growth_source_row.tolist(),[3,2])

    def test_20_correlations_no_yield_and_small_samples_not_scored(self):
        r=integrate_window(fixture_bundle(),ResearchWindow(7))['data']
        result,levels,_=correlations(r,'fixture')
        self.assertTrue(result.spearman.isna().all())
        self.assertFalse(any('yield' in c or '생산량' in c for c in levels.columns))

    def test_21_reference_requires_all_confirmed_conditions(self):
        bundle=fixture_bundle()
        r=benchmark_readiness(pd.DataFrame(index=range(1)),bundle,None)
        self.assertFalse(r['selected']);self.assertIn('생육 시기',r['missing'])
        bundle['facility']='glass'
        self.assertEqual(benchmark_readiness(pd.DataFrame(),bundle,None)['status'],'excluded_glass')

    def test_22_reference_reuses_existing_algorithm_on_fixture(self):
        from src.benchmark import load_processed
        ref=load_processed(ROOT/'data/processed/tomato_benchmark.csv');row=ref.iloc[0]
        result=benchmark_readiness(pd.DataFrame(),fixture_bundle(),ref,confirmed_stage=row.stage_id,
            confirmed_solar=(row.solar_radiation_lower+row.solar_radiation_upper)/2,
            confirmed_outside=(row.outside_temperature_lower+row.outside_temperature_upper)/2,definitions_confirmed=True)
        self.assertTrue(result['selected'])

    def test_23_actual_sources_and_new_file_count(self):
        timing=pd.read_csv(PRIVATE/'file_timing_quality.csv')
        self.assertEqual(len(timing),18);self.assertEqual(timing.invalid_timestamp.sum(),0)
        self.assertEqual(timing.duplicate_timestamp.sum(),0)
        self.assertEqual(set(timing.facility_type),{'plastic','glass'})

    def test_24_all_eight_farms_have_separate_research_data(self):
        summary=json.loads((PRIVATE/'analysis_summary.json').read_text(encoding='utf-8'))
        self.assertEqual(summary['primary_7d_rows'],229);self.assertEqual(summary['official_integrated_rows'],0)
        for fid in ['F01','F02','F03','F04','F05','F06','F08','F09']:
            r=pd.read_csv(PRIVATE/'plastic'/fid/'research_lag7d.csv')
            self.assertTrue(r.observation_id.is_unique);self.assertFalse(r.service_use_allowed.any())
            self.assertTrue((pd.to_datetime(r.assumed_max_interval_end)<=pd.to_datetime(r.period_end_exclusive)).all())
        self.assertFalse((PRIVATE/'glass/F07/research_lag7d.csv').exists())

    def test_25_cross_scale_weighted_and_different_methods_recorded(self):
        r=pd.read_csv(PRIVATE/'aggregation_method_comparison.csv')
        self.assertIn('daily_to_weekly_weighted_by_available_hours',set(r.route))
        self.assertTrue({'mean','sum','positive_change_sum','circular_mean'}.issubset(set(r.method)))
        self.assertTrue((r.status=='numeric_reproduction_candidate_not_official_definition').all())
        self.assertTrue(r.source_value_inclusion.dropna().between(0,1).all())

    def test_26_four_previous_disagreements_reproduced_but_not_prediction_ready(self):
        r=pd.read_csv(PRIVATE/'target_four_rows_period_recheck.csv')
        self.assertEqual(len(r),36);self.assertTrue(r.error_to_provided.abs().le(.011).all())
        self.assertTrue(r.period_extends_after_survey_midnight.all())
        meta=json.loads((PRIVATE/'model_readiness.json').read_text(encoding='utf-8'))
        self.assertTrue(all(m['service_use_allowed'] is False for m in meta['models']))
        self.assertTrue(all(m['ready_for_model'] is False for m in meta['farm_input_reviews'].values()))

    def test_27_protected_files_and_test_maintenance_history(self):
        files=json.loads((PRIVATE/'baseline.json').read_text(encoding='utf-8'))
        for relative,h in files.items():assert_preserved(self, ROOT, relative, h)
        m=json.loads((PRIVATE/'test_maintenance.json').read_text(encoding='utf-8'))
        self.assertFalse(m['test_removed']);self.assertFalse(m['test_skipped'])
        assert_preserved(self, ROOT, m['file'], m['after_sha256'])

    def test_28_private_outputs_and_notebooks_not_tracked(self):
        for relative in ['notebooks/06_multiscale_validation.ipynb','notebooks/07_actual_farm_eda.ipynb','plastic/F03/research_lag7d.csv']:
            path=PRIVATE/relative
            self.assertTrue(path.exists())
            self.assertEqual(subprocess.run(['git','check-ignore','--no-index','-q',str(path)],cwd=ROOT).returncode,0)
        self.assertFalse(subprocess.run(['git','ls-files','--',str(PRIVATE)],cwd=ROOT,capture_output=True).stdout)

    def test_29_public_reports_no_farm_keys_or_observation_rows(self):
        for relative in ['reports/smartfarmkorea_multiscale_validation.md','reports/actual_farm_data_analysis.md',
                         'reports/smartfarmkorea_multiscale_execution.json','docs/farm_data_processing_guide.md']:
            text=(ROOT/relative).read_text(encoding='utf-8')
            self.assertNotRegex(text,r'PF_\d+_\d+')
            for stamp in pd.read_csv(ROOT/'reports/smartfarmkorea_private/integration_5_4B/mismatched_investigations.csv').survey_date:
                self.assertNotIn(stamp,text)

    def test_30_weekly_counter_has_no_verified_clock_gap_classification(self):
        b=fixture_bundle();h=b['frames']['hourly']
        b['frames']['daily']=h.groupby(h.index.normalize()).mean()
        b['frames']['weekly']=pd.DataFrame({'양액-(양액)공급량':[10.,0.,20.]},index=[1,2,3])
        rows=supply_diagnostics(b)
        weekly=next(x for x in rows if x['scale']=='weekly')
        self.assertIsNone(weekly['contiguous_negative_changes'])
        self.assertIsNone(weekly['negative_changes_across_clock_gaps'])

    def test_31_candidate_period_partial_edges_and_missing_clock_separated(self):
        path=PRIVATE/'plastic/F03/provided_week_period_candidates.csv'
        p=pd.read_csv(path)
        self.assertTrue({'outside_export_span_hours','absent_timestamps_inside_export_span','valid_counts_by_variable'}.issubset(p.columns))
        self.assertTrue((p.observed_timestamp_records+p.outside_export_span_hours+p.absent_timestamps_inside_export_span).eq(168).all())

    def test_32_nfd_uppercase_sources_preserve_bytes_paths_and_values(self):
        for form in ('NFC','NFD'):
            with self.subTest(form=form),tempfile.TemporaryDirectory() as tmp:
                root=Path(tmp); folder=root/'data/smartfarmkorea/raw/fixture-farm';folder.mkdir(parents=True)
                manifest=[]
                def book(name,header,row):
                    path=folder/unicodedata.normalize(form,name.upper())
                    wb=Workbook();wb.active.append(header);wb.active.append(row);wb.save(path)
                    return path
                for scale,token,stamp in [('hourly','시간기준','2024-01-01 000000'),('daily','일기준','2024-01-01'),('weekly','주기준','01주차')]:
                    path=book('시설원예_'+token+'_환경정보.xlsx',['수집일','내부-내부온도'],[stamp,20.])
                    if scale=='weekly':
                        manifest.append(dict(farm_id='fixture',kind='environment',path=path.relative_to(root).as_posix(),sha256=sha256(path),
                            official_metadata=dict(verified=True,facility='plastic',cycle='fixture-cycle',crop_code='fixture-crop')))
                name='시설원예_생육정보.xlsx'
                growth=book(name,['조사일','주차','생장길이(mm)','줄기직경(mm)','화방높이(mm)'],['2024-01-01',1,200.,10.,300.])
                manifest.append(dict(farm_id='fixture',kind='growth',path=(folder/name).relative_to(root).as_posix(),sha256=sha256(growth)))
                ddir=root/'docs/data_sources';ddir.mkdir(parents=True)
                definition=ddir/unicodedata.normalize(form,'정의서.HWPX')
                actual=next((ROOT/'docs/data_sources').glob('*.hwpx'));shutil.copyfile(actual,definition)
                data=dict(files=manifest,definition=dict(path='docs/data_sources/정의서.hwpx',sha256=sha256(definition)))
                private=root/'reports/smartfarmkorea_private';private.mkdir(parents=True)
                (private/'source_manifest.json').write_text(json.dumps(data,ensure_ascii=False),encoding='utf-8')
                before={p:sha256(p) for p in [*folder.iterdir(),definition]}
                bundles,_,_,_,_=load_multiscale(root)
                self.assertEqual(bundles['fixture']['frames']['hourly']['내부-내부온도'].iloc[0],20.)
                self.assertEqual(bundles['fixture']['sources']['growth']['path'],growth.relative_to(root).as_posix())
                self.assertEqual(before,{p:sha256(p) for p in before})


if __name__=='__main__':unittest.main()
