"""읽기 전용 원본에서 농가별 집계 검증/연구 통합을 재실행하는 공통 과정."""
from pathlib import Path
import json
import math

import numpy as np
import pandas as pd

from .audit import sha256, json_write
from .multiscale import load_multiscale,cross_validate,supply_diagnostics,aggregation_rules
from .farm_analysis import (ResearchWindow,integrate_window,correlations,benchmark_readiness,
                            revisit_target,model_readiness_review)


def safe(value):
    if isinstance(value,dict):return {str(k):safe(v) for k,v in value.items()}
    if isinstance(value,(list,tuple)):return [safe(v) for v in value]
    if isinstance(value,(pd.Timestamp,Path)):return str(value)
    if isinstance(value,(np.integer,)):return int(value)
    if isinstance(value,(np.bool_,)):return bool(value)
    if value is pd.NA or (isinstance(value,(float,np.floating)) and not math.isfinite(value)):return None
    if isinstance(value,np.floating):return float(value)
    return value


def write_json(path,value):json_write(path,safe(value))


def run_analysis(root,private,*,create_plots=True):
    root,private=Path(root),Path(private)
    if not private.resolve().is_relative_to((root/'reports/smartfarmkorea_private').resolve()):
        raise ValueError('실제 농가 관측/그림은 기존 Git 제외 폴더 아래에만 저장합니다.')
    private.mkdir(parents=True,exist_ok=True)
    bundles,inventory,timing,quality,codes=load_multiscale(root)
    inventory.to_csv(private/'source_inventory.csv',index=False,encoding='utf-8-sig')
    timing.to_csv(private/'file_timing_quality.csv',index=False,encoding='utf-8-sig')
    quality.to_csv(private/'variable_quality.csv',index=False,encoding='utf-8-sig')
    fields=sorted(set(quality.variable))
    pd.DataFrame([dict(variable=f,**aggregation_rules(f)) for f in fields]).to_csv(private/'aggregation_rules.csv',index=False,encoding='utf-8-sig')
    all_comparisons=[];periods={};integrations={};growth_stats=[];supply=[];coverages=[];corr_records=[];corr_matrices={};benchmark=[];integration_summary=[]
    from ..benchmark import load_processed
    reference=load_processed(root/'data/processed/tomato_benchmark.csv')
    for fid,bundle in bundles.items():
        folder=private/('glass' if bundle['facility']=='glass' else 'plastic')/fid
        folder.mkdir(parents=True,exist_ok=True)
        write_json(folder/'sources.json',bundle['sources'])
        for scale,frame in bundle['frames'].items():
            frame.to_csv(folder/f'provided_{scale}_numeric.csv',encoding='utf-8-sig')
        comparisons,period,diagnostic=cross_validate(bundle,folder)
        all_comparisons.append(comparisons);periods[fid]=period
        write_json(folder/'aggregation_diagnostics.json',diagnostic)
        supply.extend(supply_diagnostics(bundle))
        if bundle['facility']=='plastic':
            for days in (1,7,14):
                result=integrate_window(bundle,ResearchWindow(days))
                prefix=folder/f'research_lag{days}d'
                result['data'].to_csv(str(prefix)+'.csv',index=False,encoding='utf-8-sig')
                result['features'].to_csv(str(prefix)+'_features.csv',index=False,encoding='utf-8-sig')
                result['lineage'].to_csv(str(prefix)+'_source_records.csv',index=False,encoding='utf-8-sig')
                integration_summary.append(dict(farm_id=fid,facility='plastic',lookback_days=days,status=result['status'],
                    rows=len(result['data']),environment_usable_rows=int(result['data'].usable_state_variables.gt(0).sum()) if len(result['data']) else 0,
                    official=False,service_use_allowed=False))
                if not result['features'].empty:
                    for cutoff in (.5,.75,1.):
                        coverages.append(dict(farm_id=fid,lookback_days=days,coverage_threshold=cutoff,
                            feature_summaries=int((result['features'].coverage>=cutoff).sum()),
                            all_summaries=len(result['features']),interpretation='연구용 자료 품질 민감도; 농업 적정 범위 아님'))
                if days==7:integrations[fid]=result
            result=integrations[fid]
            if len(result['data']):
                corr,levels,changes=correlations(result['data'],fid)
                corr_records.append(corr);corr_matrices[fid]=levels
                levels.to_csv(folder/'correlation_levels.csv',encoding='utf-8-sig')
                changes.to_csv(folder/'correlation_changes.csv',encoding='utf-8-sig')
                benchmark.append(dict(farm_id=fid,**benchmark_readiness(result['data'],bundle,reference)))
                for name in ['growth_length','stem_diameter','inflorescence_height']:
                    v=result['data'][name]
                    growth_stats.append(dict(farm_id=fid,variable=name,rows=len(v),missing=int(v.isna().sum()),
                        zeros=int(v.eq(0).sum()),min=float(v.min()),median=float(v.median()),max=float(v.max())))
        else:
            benchmark.append(dict(farm_id=fid,status='excluded_glass',rows=0,selected=False))
        print(f'분석 계산 완료: {fid} ({bundle["facility"]})',flush=True)
    comparisons=pd.concat(all_comparisons,ignore_index=True)
    comparisons.to_csv(private/'aggregation_method_comparison.csv',index=False,encoding='utf-8-sig')
    pd.DataFrame(supply).to_csv(private/'supply_counter_diagnostics.csv',index=False,encoding='utf-8-sig')
    pd.DataFrame(coverages).to_csv(private/'coverage_sensitivity.csv',index=False,encoding='utf-8-sig')
    pd.DataFrame(integration_summary).to_csv(private/'research_integration_summary.csv',index=False,encoding='utf-8-sig')
    pd.DataFrame(growth_stats).to_csv(private/'growth_statistics.csv',index=False,encoding='utf-8-sig')
    if corr_records:pd.concat(corr_records,ignore_index=True).to_csv(private/'exploratory_correlations.csv',index=False,encoding='utf-8-sig')
    target_recheck=revisit_target(bundles['F03'],periods['F03'],private)
    readiness=model_readiness_review(integrations,root)
    write_json(private/'model_readiness.json',readiness)
    write_json(private/'benchmark_readiness.json',benchmark)
    from .farm_plots import plot_farm,plot_cohort
    figures=[]
    if create_plots:
        for fid,bundle in bundles.items():
            folder=private/('glass' if bundle['facility']=='glass' else 'plastic')/fid/'figures'
            figures.extend(plot_farm(bundle,folder,corr_matrices.get(fid)))
            print(f'EDA 그림 완료: {fid}',flush=True)
        figures.extend(plot_cohort(bundles,private/'figures'))
    write_json(private/'figure_index.json',[str(Path(p).relative_to(private)) for p in figures])
    mean_daily=comparisons[(comparisons.route=='hourly_to_daily')&(comparisons.method=='mean')]
    ranked={}
    for fid in bundles:
        folder=private/('glass' if bundles[fid]['facility']=='glass' else 'plastic')/fid
        ranked[fid]=json.loads((folder/'aggregation_diagnostics.json').read_text(encoding='utf-8'))
    summary=dict(stage='5-4B_extension_and_5-4C',farms=len(bundles),plastic_farms=8,glass_farms=1,
        environmental_files=len(inventory),new_hour_daily_files=int(inventory.scale.isin(['hourly','daily']).sum()),
        hourly_records=int(timing[timing.scale=='hourly'].rows.sum()),daily_records=int(timing[timing.scale=='daily'].rows.sum()),
        invalid_timestamps=int(timing.invalid_timestamp.sum()),duplicate_timestamps=int(timing.duplicate_timestamp.sum()),
        absent_hourly_records=int(timing[timing.scale=='hourly'].absent_grid_records.sum()),
        variable_quality_records=len(quality),aggregation_comparisons=len(comparisons),
        hourly_daily_mean_comparable_cells=int(mean_daily.comparable.sum()),
        hourly_daily_mean_weighted_rounding_match=float((mean_daily.within_rounding_tolerance_rate*mean_daily.comparable).sum()/mean_daily.comparable.sum()),
        hourly_daily_mean_max_error=float(mean_daily.max_abs_error.max()),
        empirical_anchors=ranked,official_aggregation_confirmed=False,target_four_rows=target_recheck,
        research_integrations=integration_summary,official_integrated_rows=0,
        primary_7d_rows=sum(len(r['data']) for r in integrations.values()),figures=len(figures),
        correlation_records=sum(len(c) for c in corr_records),benchmark_selected_rows=0,
        model_predictions_generated=False,actual_yield_available=False,diagnosis_truth_available=False,
        service_use_allowed=False,models_retrained=False,ui_changed=False,
        assumptions=dict(clock='원문 시간대 미기재; source-local-clock를 Asia/Seoul로 연구 가정, UTC변환 없음',
            hourly_interval='[라벨시각, +1시간) 보수적 구간 가정; 센서 원시/실제 이용가능시각은 미확인',
            main_window='조사일 전7일00시~조사일00시 미만, 조사 당일 제외; 1일/14일 민감도',
            minimum_coverage='.75, 24*기간 기대 시간 수 대비 변수별 유효수; .5/1.0 민감도, 결측 보간 없음',
            units='환경은 정의서 후보 단위이며 원문 기재 없음. 급액량 환산/누적 총량 해석 금지',
            correlations='농가 내 Spearman, 최소8쌍·p값 없음; 14일 초과 조사 공백의 차분 제외'))
    write_json(private/'analysis_summary.json',summary)
    return summary
