"""5-4C 명시적 과거기간 통합/탐색. 운영 주차·모델 입력으로 자동 승격하지 않는다."""
from dataclasses import dataclass
import hashlib
import json

import numpy as np
import pandas as pd

from .audit import numeric_view, json_write
from .integration import prepare_source, add_unit_views, IntegrationError, model_input_review
from .multiscale import category, aggregate, week_keys


@dataclass(frozen=True)
class ResearchWindow:
    days: int
    minimum_coverage: float = .75
    clock_assumption: str = 'Asia/Seoul source-local-clock assumption; no UTC conversion'
    version: str = 'trailing_calendar_days_excluding_survey_day_v1'

    def validate(self):
        if not isinstance(self.days,int) or self.days<=0 or not 0<=self.minimum_coverage<=1:
            raise IntegrationError('양의 정수 기간과0~1 포함률이 필요합니다.')
        if not self.clock_assumption:
            raise IntegrationError('원문 시간대 미확인에 대한 연구용 시계 가정을 기록하세요.')


def integrate_window(bundle, spec):
    spec.validate()
    h = bundle['frames']['hourly']
    g_raw = bundle['growth']
    source = bundle['sources']['growth']
    identity=bundle['identity']; env_source=bundle['sources'].get('hourly',{})
    if any(str(env_source.get(key,''))!=expected for key,expected in [('farm',identity.farm),('cycle',identity.cycle),('crop',identity.crop)]):
        return dict(status='blocked_identity_provenance',data=pd.DataFrame(),features=pd.DataFrame(),lineage=pd.DataFrame())
    if not isinstance(h.index,pd.DatetimeIndex) or h.index.tz is not None:
        return dict(status='blocked_clock_contract',data=pd.DataFrame(),features=pd.DataFrame(),lineage=pd.DataFrame())
    if (h.index.minute!=0).any() or (h.index.second!=0).any():
        return dict(status='blocked_non_hourly_clock_grid',data=pd.DataFrame(),features=pd.DataFrame(),lineage=pd.DataFrame())
    h=h.sort_index()
    g = prepare_source(g_raw,'growth',bundle['identity'],source_path=source['path'],source_hash=source['sha256'])
    if h.index.has_duplicates or g.growth_date.duplicated().any() or g.growth_date.isna().any():
        return dict(status='blocked_duplicate_timestamp_or_survey_date',data=pd.DataFrame(),features=pd.DataFrame(),lineage=pd.DataFrame())
    g=g.sort_values('growth_date').reset_index(drop=True)
    raw_clock = pd.to_datetime(bundle['raw']['hourly']['수집일'],format='%Y-%m-%d %H%M%S',errors='coerce')
    source_rows = pd.Series(np.arange(len(raw_clock))+2,index=pd.DatetimeIndex(raw_clock))
    wide, long, lineage = [], [], []
    for _, grow in g.iterrows():
        cutoff = pd.Timestamp(grow.growth_date).normalize()
        start = cutoff-pd.Timedelta(days=spec.days)
        # 시간 라벨이 시작/끝 어느 쪽이어도 조사일 이후를 넣지 않는 보수적 [t,t+1h) 가정.
        selected = h[(h.index>=start) & ((h.index+pd.Timedelta(hours=1))<=cutoff)]
        expected = spec.days*24
        row = grow.to_dict()
        oid = f'{bundle["farm_id"]}_survey_{int(grow.growth_source_row)}'
        row.update(observation_id=oid,period_start=start,period_end_exclusive=cutoff,prediction_content_cutoff=cutoff,
                   lookback_days=spec.days,expected_hour_records=expected,observed_timestamp_records=len(selected),
                   window_version=spec.version,clock_assumption=spec.clock_assumption,actual_availability_known=False,
                   max_source_timestamp=selected.index.max() if len(selected) else pd.NaT,
                   assumed_max_interval_end=selected.index.max()+pd.Timedelta(hours=1) if len(selected) else pd.NaT,
                   join_status='research_assumption_trailing_window',service_use_allowed=False)
        usable_state = 0
        for timestamp in selected.index:
            lineage.append(dict(observation_id=oid,lookback_days=spec.days,hourly_source_id=bundle['farm_id']+'_hourly',
                                source_row=int(source_rows.loc[timestamp]),timestamp=timestamp))
        for field in h:
            v=selected[field]
            count=int(v.notna().sum()); coverage=count/expected
            kind=category(field)
            if kind=='direction':
                methods=['circular_mean','min','max']
            elif kind in ('amount_unknown_unit_and_counter','cumulative_unknown_reset'):
                methods=['mean','max','last','sum','positive_change_sum']
            elif kind=='binary_or_aggregated_state':
                methods=['mean','max']
            else:
                methods=['mean','min','max']
            for method in methods:
                if not count:
                    value=np.nan
                elif method=='mean':value=float(v.mean())
                elif method=='min':value=float(v.min())
                elif method=='max':value=float(v.max())
                elif method=='last':value=float(v.dropna().iloc[-1])
                elif method=='sum':value=float(v.sum(min_count=1))
                elif method=='positive_change_sum':
                    # 관측 공백을 넘는 차이/누적 초기값을 임의 추정하지 않는다.
                    adjacent=selected.index.to_series().diff().eq(pd.Timedelta(hours=1))
                    value=float(v.diff().where(adjacent).clip(lower=0).sum(min_count=1))
                else:
                    radians=np.deg2rad(v.dropna())
                    sx,cx=float(np.sin(radians).mean()),float(np.cos(radians).mean())
                    value=float(np.degrees(np.arctan2(sx,cx))%360) if np.hypot(sx,cx)>1e-12 else np.nan
                enough=coverage>=spec.minimum_coverage and count>0
                diagnostic=kind in ('amount_unknown_unit_and_counter','cumulative_unknown_reset')
                feature=f'{field}__{method}'
                row['feature__'+feature]=value if enough else np.nan
                if enough and kind=='state' and method=='mean':usable_state+=1
                long.append(dict(farm_id=bundle['farm_id'],observation_id=oid,survey_date=cutoff,
                    growth_source_row=int(grow.growth_source_row),lookback_days=spec.days,
                    period_start=start,period_end_exclusive=cutoff,variable=field,category=kind,method=method,
                    raw_summary_value=value,usable_value=value if enough else np.nan,
                    valid_hour_records=count,expected_hour_records=expected,coverage=coverage,
                    missing_fraction=1-coverage,source_id=bundle['farm_id']+'_hourly',
                    status='no_values' if count==0 else ('insufficient_coverage' if not enough else ('numeric_diagnostic_only' if diagnostic else 'research_usable')),
                    unit_status='헤더 단위 미기재; 공식 항목 후보 단위 참조',physical_total_confirmed=False,
                    record_lineage_table='window_source_records.csv',actual_availability_known=False,service_use_allowed=False))
            if field=='양액-(양액)공급량':
                row['environment__양액-(양액)공급량']=float(v.mean()) if count else np.nan
        # 공통 변환 함수의 선택 필드 슬롯. 부재는 명시적 결측이며 원본 열 생성/0 대체가 아니다.
        row.setdefault('environment__양액-(양액)공급량',np.nan)
        row['supply_field_present']='양액-(양액)공급량' in h
        row['usable_state_variables']=usable_state
        row['analysis_status']='research_assumption_integrated' if usable_state else 'growth_only_environment_insufficient'
        wide.append(row)
    data=add_unit_views(pd.DataFrame(wide))
    return dict(status='research_assumption_integrated',data=data,features=pd.DataFrame(long),lineage=pd.DataFrame(lineage))


def correlations(data, fid):
    env=[c for c in data if c.startswith('feature__') and c.endswith('__mean') and category(c[len('feature__'):-len('__mean')])=='state']
    fields=env+['growth_length','stem_diameter','inflorescence_height']
    values=data.sort_values('growth_date')[fields]
    levels=values.corr(method='spearman',min_periods=8)
    # 14일 초과 조사 간격은 차분으로 연결하지 않는다. 수준값의 시간/계절 추세에 대한 민감도만 확인한다.
    differences=values.diff()
    gap=data.sort_values('growth_date').growth_date.diff().dt.days
    differences.loc[gap>14,:]=np.nan
    changes=differences.corr(method='spearman',min_periods=8)
    records=[]
    for mode,frame,corr in [('levels',values,levels),('adjacent_survey_differences',differences,changes)]:
        for i,a in enumerate(fields):
            for b in fields[i+1:]:
                n=int(frame[[a,b]].notna().all(axis=1).sum())
                records.append(dict(farm_id=fid,mode=mode,variable_a=a,variable_b=b,paired_observations=n,
                    spearman=float(corr.loc[a,b]) if pd.notna(corr.loc[a,b]) else None,
                    interpretation='농가 내 탐색적 연관성; 반복/중첩 기간·계절·0 기록 의미의 교란. p값/인과/수확량 분석 아님'))
    return pd.DataFrame(records),levels,changes


def benchmark_readiness(data, bundle, reference, *, confirmed_stage=None, confirmed_solar=None,
                        confirmed_outside=None, definitions_confirmed=False):
    from ..benchmark import select_reference
    if bundle['facility']!='plastic':
        return dict(status='excluded_glass',selected=False,rows=len(data))
    missing=[]
    if confirmed_stage is None:missing.append('생육 시기')
    if confirmed_solar is None:missing.append('외부 일적산 일사/단위')
    if confirmed_outside is None:missing.append('외기기온 집계')
    if not definitions_confirmed:missing.append('동일 측정·집계 정의')
    if missing:
        return dict(status='blocked_reference_conditions_unconfirmed',selected=False,rows=len(data),missing=missing,
                    note='월/생육주차/내부일사로 필수 조건을 추정하지 않음')
    selected=select_reference(reference,confirmed_stage,confirmed_solar,confirmed_outside,facility_type='plastic')
    return dict(status='existing_algorithm_called_on_confirmed_conditions',selected=True,selection=selected)


def revisit_target(bundle, periods, private):
    if periods.empty:
        return dict(status='no_empirical_period_candidate',official_definition_confirmed=False)
    audit_root=next(p for p in [private,*private.parents] if p.name=='smartfarmkorea_private')
    old=pd.read_csv(audit_root/'integration_5_4B/mismatched_investigations.csv')
    source=bundle['frames']['hourly']; provided=bundle['frames']['weekly']
    output=[]
    for _,candidate in periods.drop_duplicates(['period_start','week']).iterrows():
        for _,row in old.iterrows():
            if int(row.growth_week)!=int(candidate.week):continue
            start,end=pd.Timestamp(candidate.period_start),pd.Timestamp(candidate.period_end)
            cutoff=pd.Timestamp(row.survey_date)
            part=source[(source.index>=start)&(source.index<end)]
            for field in str(row.variables).split(';'):
                output.append(dict(survey_date=cutoff,growth_week=int(row.growth_week),legacy_environment_week=int(row.replay_environment_week),
                    anchor_id=candidate.anchor_id,period_start=start,period_end=end,variable=field,
                    hourly_mean=float(part[field].mean()) if part[field].notna().any() else None,
                    provided_week_value=provided.loc[int(candidate.week),field],
                    error_to_provided=float(part[field].mean()-provided.loc[int(candidate.week),field]) if part[field].notna().any() else None,
                    period_contains_survey_date=bool(start<=cutoff<end),period_extends_after_survey_midnight=bool(end>cutoff),
                    status='empirical_reconstruction_only_not_official'))
    frame=pd.DataFrame(output)
    frame.to_csv(private/'target_four_rows_period_recheck.csv',index=False,encoding='utf-8-sig')
    return dict(status='empirical_period_rechecked',numeric_records=len(frame),
        within_tolerance=int(frame.error_to_provided.abs().le(.011).sum()) if len(frame) else 0,
        max_abs_error=float(frame.error_to_provided.abs().max()) if len(frame) else None,
        future_period_records=int(frame.period_extends_after_survey_midnight.sum()) if len(frame) else 0,
        official_definition_confirmed=False,legacy_mismatch_rows=4,legacy_mismatch_cells=36)


def model_readiness_review(integrations, root):
    root=__import__('pathlib').Path(root)
    metadata=json.loads((root/'models/yield_prediction/metadata.json').read_text(encoding='utf-8'))
    reviews={fid:model_input_review(result['data'],metadata) for fid,result in integrations.items() if not result['data'].empty}
    return dict(farm_input_reviews=reviews, models=[
        dict(model='environmental_factors',stored_results_display_possible=True,service_use_allowed=False,
             next_step='승현 기준표 회귀 결과/불확실성/LOCO를 연구 결과로 표시 가능. 농가 인과효과/개별 예측으로 표시 금지'),
        dict(model='yield_prediction',stored_results_display_possible=True,service_use_allowed=False,
             next_step='줄기/화방 표기 단위는 대응. 급액량의 단위/분모/순간·누적·기간 불명으로 실제 농가 추론 차단. 현재는 입력 품질/범위와 기준표 연구 평가 설명 시연만 가능'),
        dict(model='growth_diagnosis',stored_results_display_possible=True,service_use_allowed=False,
             next_step='생산량 하위 순위 대리 분류를 실제 정상/부진으로 해석 금지. 실제 시계열 시각화/기간별 환경 노출 통계는 가능하나 병장해 위험 임계치·지속시간은 별도 농업 문헌/실제 라벨 검증 필요')])
