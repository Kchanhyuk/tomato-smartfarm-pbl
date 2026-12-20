"""5-4B 확장: 시각 있는 내보내기의 품질 감사/집계 가설 검증. 공식 집계로 승격하지 않는다."""
from pathlib import Path
import json

import numpy as np
import pandas as pd

from .audit import (nfc, sha256, read_source, numeric_view, resolve_field,
                    definition_tables, physical_flags, json_write)
from .integration import IntegrationError, SourceIdentity, parse_weeks, parse_dates
from ..artifacts.team_data_review import resolve_source

SCALES = {'hourly': '시간기준', 'daily': '일기준', 'weekly': '주기준'}
TOLERANCE = .011  # 두 번의 소수2자리 반올림 가능성을 점검하는 수치 허용차. 측정 정확도/적정 범위가 아님.


def resolve_manifest_source(root,relative):
    resolved=resolve_source(root,relative)
    # Windows는 다른 확장자 대소문자도 is_file=True로 처리한다. 실제 디렉터리 엔트리의 이름을 추적한다.
    matches=[p for p in resolved.parent.iterdir() if p.is_file() and nfc(p.name).casefold()==nfc(resolved.name).casefold()]
    if len(matches)!=1:
        raise IntegrationError('정규화 후 원본 경로가 없거나 모호합니다.')
    return matches[0]


def parse_clock(values, scale):
    fmt = {'hourly': '%Y-%m-%d %H%M%S', 'daily': '%Y-%m-%d'}[scale]
    return pd.to_datetime(values, format=fmt, errors='coerce')


def category(name):
    if '누적일사' in name:
        return 'cumulative_unknown_reset'
    if '공급량' in name or '배액량' in name:
        return 'amount_unknown_unit_and_counter'
    if '풍향' in name:
        return 'direction'
    if '강우감지' in name:
        return 'binary_or_aggregated_state'
    if '일사량' in name:
        return 'irradiance'
    if name in ('적산온도', '24시간평균온도'):
        return 'derived_definition_unknown'
    return 'state'


def aggregation_rules(name):
    kind = category(name)
    if kind in ('amount_unknown_unit_and_counter', 'cumulative_unknown_reset'):
        methods = ['mean', 'min', 'max', 'first', 'last', 'sum', 'positive_change_sum']
        primary = 'diagnostic_only_no_physical_total'
    elif kind == 'direction':
        methods, primary = ['mean', 'circular_mean', 'min', 'max'], 'circular_mean_degrees_assumption'
    elif kind == 'binary_or_aggregated_state':
        methods, primary = ['mean', 'max', 'sum'], 'max_source_state_no_rainfall_amount'
    elif kind == 'derived_definition_unknown':
        methods, primary = ['mean', 'min', 'max', 'last'], 'exclude_until_definition_confirmed'
    else:
        methods, primary = ['mean', 'median', 'min', 'max'], 'equal_hour_mean_with_min_max'
    return dict(category=kind, candidate_methods=';'.join(methods), primary_research_summary=primary,
                physical_total_allowed=False,
                interpretation='수치 재현 후보와 농업적 집계 의미는 별개. 단위/센서 원시 가중치는 미확인')


def aggregate(frame, keys, method):
    if frame.index.has_duplicates:
        raise IntegrationError('중복 시각을 임의로 평균/삭제하지 않습니다.')
    group = frame.groupby(keys, sort=True)
    if method == 'sum':
        return group.sum(min_count=1)
    if method == 'positive_change_sum':
        # 그룹 첫 값과 음의 리셋을 추정 보충하지 않는 진단 통계. 실제 공급/적산 총량이 아님.
        return group.diff().clip(lower=0).groupby(keys, sort=True).sum(min_count=1)
    if method == 'circular_mean':
        rad = frame * np.pi / 180
        sin, cos = np.sin(rad).groupby(keys).mean(), np.cos(rad).groupby(keys).mean()
        angle = np.degrees(np.arctan2(sin, cos)) % 360
        return angle.mask(np.hypot(sin, cos) < 1e-12)
    if method not in ('mean', 'min', 'max', 'first', 'last', 'median'):
        raise IntegrationError('지원하지 않는 집계 후보입니다.')
    return getattr(group, method)()


def anchor_candidates(first_date, first_week):
    first = pd.Timestamp(first_date).normalize()
    options = [('first_observed_date', first)] + [
        (f'calendar_start_{day}', first - pd.Timedelta(days=(first.weekday() - day) % 7)) for day in range(7)]
    return [dict(anchor_id=f'{name}_shift{shift:+}', origin=origin, first_week=int(first_week) + shift,
                 basis='연구 후보: 최초 관측일/달력 요일 경계와 주차 라벨 이동, 정식일 아님')
            for name, origin in options for shift in (-1, 0, 1)]


def week_keys(index, anchor):
    return pd.Index(((index.normalize() - anchor['origin']).days // 7) + anchor['first_week'], name='week')


def longest_run(values, index, predicate, frequency):
    run, longest, previous = 0, 0, None
    for value, stamp in zip(values, index):
        valid = pd.notna(value) and bool(predicate(value))
        contiguous = previous is not None and stamp - previous == frequency
        run = (run + 1 if contiguous else 1) if valid else 0
        longest = max(longest, run)
        previous = stamp
    return longest


def audit_quality(frame, raw, kind, farm_id, codes):
    rows = []
    freq = pd.Timedelta(hours=1) if kind == 'hourly' else pd.Timedelta(days=1)
    for field in frame:
        parsed, missing, invalid = numeric_view(raw[field])
        v = frame[field].dropna()
        q1, q3 = (float(v.quantile(.25)), float(v.quantile(.75))) if len(v) else (None, None)
        units = resolve_field(field, 'environment', codes)
        rows.append(dict(farm_id=farm_id, scale=kind, variable=field, rows=len(raw),
            missing=int(missing.sum()), invalid_numeric=int(invalid.sum()), valid=len(v), zeros=int(v.eq(0).sum()),
            min=float(v.min()) if len(v) else None, q1=q1, median=float(v.median()) if len(v) else None,
            q3=q3, max=float(v.max()) if len(v) else None, iqr=(q3-q1) if len(v) else None,
            tukey_review_count=int(((v < q1-1.5*(q3-q1)) | (v > q3+1.5*(q3-q1))).sum()) if len(v) and q3>q1 else None,
            longest_contiguous_zero_records=longest_run(frame[field], frame.index, lambda x: x==0, freq),
            multiple_sensors='미확인: 센서ID 없는 넓은 내보내기',
            **units, **physical_flags(parsed, field)))
    return rows


def load_multiscale(root):
    """5-4A 출처 맥락을 재사용해 폴더별 실제 파일을 탐색. 새 파일은 내용 키 확인 범위를 명시한다."""
    root = Path(root)
    manifest = json.loads((root/'reports/smartfarmkorea_private/source_manifest.json').read_text(encoding='utf-8'))
    definition = resolve_manifest_source(root,manifest['definition']['path'])
    if sha256(definition) != manifest['definition']['sha256']:
        raise IntegrationError('공식 정의서 해시가 5-4A와 다릅니다.')
    codes, schema = definition_tables(definition)
    bundles, inventory, quality, timing = {}, [], [], []
    for entry in (x for x in manifest['files'] if x['kind']=='environment'):
        fid, meta = entry['farm_id'], entry['official_metadata']
        if not meta['verified']:
            raise IntegrationError('농가/작기 출처가 미확인입니다.')
        folder = root/entry['path']
        folder = folder.parent
        identity = SourceIdentity(folder.name, str(meta['cycle']), str(meta['crop_code']), '5-4A 공식 카드/폴더 맥락; 본문 식별키 없음')
        bundle = dict(farm_id=fid, facility=meta['facility'], identity=identity, frames={}, sources={}, raw={})
        for scale, token in SCALES.items():
            matches = [p for p in folder.iterdir() if token in nfc(p.name) and p.suffix.lower()=='.xlsx']
            if len(matches)!=1:
                raise IntegrationError('시간 단위별 환경 파일은 각1개여야 합니다.')
            path = matches[0]
            if scale=='weekly' and sha256(path)!=entry['sha256']:
                raise IntegrationError('기존 주기준 원본이 변경됐습니다.')
            raw, structure = read_source(path)
            if not raw.columns.is_unique or structure['duplicate_header_names']:
                raise IntegrationError('중복 의미 열은 수동 검토가 필요합니다.')
            values = pd.DataFrame({c:numeric_view(raw[c])[0] for c in raw if c!='수집일'})
            index = parse_weeks(raw['수집일']) if scale=='weekly' else parse_clock(raw['수집일'],scale)
            valid_index = index.notna()
            values.index = pd.Index(index, name='timestamp' if scale!='weekly' else 'week')
            values = values.loc[valid_index.to_numpy()].sort_index()
            relative = path.relative_to(root).as_posix()
            source = dict(path=relative, sha256=sha256(path), bytes=path.stat().st_size, **structure,
                          identity_scope='official_metadata_and_folder_only', farm=identity.farm, cycle=identity.cycle, crop=identity.crop)
            bundle['sources'][scale], bundle['frames'][scale], bundle['raw'][scale] = source, values, raw
            inventory.append(dict(farm_id=fid, scale=scale, **source))
            if scale!='weekly':
                expected_freq = pd.Timedelta(hours=1) if scale=='hourly' else pd.Timedelta(days=1)
                diffs = pd.Series(values.index).sort_values().diff().dropna()
                expected = int((values.index.max()-values.index.min())/expected_freq)+1 if len(values) else 0
                timing.append(dict(farm_id=fid, scale=scale, rows=len(raw), columns=len(raw.columns), bytes=path.stat().st_size,
                    start=str(values.index.min()), end=str(values.index.max()), invalid_timestamp=int((~valid_index).sum()),
                    duplicate_timestamp=int(values.index.duplicated().sum()), originally_ordered=bool(index[valid_index].is_monotonic_increasing),
                    expected_grid_records=expected, absent_grid_records=expected-values.index.nunique(),
                    gap_events=int((diffs>expected_freq).sum()), max_gap_hours=float(diffs.max()/pd.Timedelta(hours=1)) if len(diffs) else None,
                    interval_median_hours=float(diffs.median()/pd.Timedelta(hours=1)) if len(diffs) else None,
                    time_zone='원문 미기재; 연구용 시계는 Asia/Seoul 가정, UTC 변환 없음',
                    raw_sensor_or_aggregate='시간/일 기준 내보내기; 그 이전 센서 주기·집계/가중치 미확인',
                    recorded_unit='환경 헤더에 단위 없음', facility_type=meta['facility']))
                quality.extend(audit_quality(values, raw, scale, fid, codes))
        growth_entry = next(x for x in manifest['files'] if x['farm_id']==fid and x['kind']=='growth')
        gp = resolve_manifest_source(root,growth_entry['path'])
        if sha256(gp)!=growth_entry['sha256']:
            raise IntegrationError('기존 생육 원본이 변경됐습니다.')
        bundle['growth'], _ = read_source(gp)
        bundle['sources']['growth'] = dict(growth_entry,path=gp.relative_to(root).as_posix())
        bundles[fid] = bundle
    return bundles, pd.DataFrame(inventory), pd.DataFrame(timing), pd.DataFrame(quality), codes


def compare_aggregate(aggregated, provided, counts, *, farm_id, route, method, anchor, source, keys):
    result = []
    cols=aggregated.columns.intersection(provided.columns)
    pred,ref=aggregated.reindex(provided.index)[cols],provided[cols]
    both=pred.notna() & ref.notna(); diff=(pred-ref).where(both)
    absolute=diff.abs(); n=both.sum(); nref=ref.count()
    mae=absolute.mean(); rmse=np.sqrt((diff**2).mean()); maximum=absolute.max()
    exact=(absolute<=1e-9).sum(); rounded=(absolute<=TOLERANCE).sum()
    missing=(pred.isna() & ref.isna()).sum(); unmatched=(ref.notna() & pred.isna()).sum()
    scales=ref.quantile(.75)-ref.quantile(.25); informative=ref.nunique()>=3
    # 가중 일→주 후보의 counts는 시간 가중치이다. 자료 포함률 분모/분자는 모두 원 입력 레코드 수로 계산한다.
    used=source.loc[pd.Index(keys).isin(provided.index),cols].count(); totals=source[cols].count()
    group_counts=counts[cols].reindex(provided.index).mean()
    for col in cols:
        valid=int(n[col]); scale=float(scales[col])
        result.append(dict(farm_id=farm_id, route=route, variable=col, category=category(col), method=method,
            anchor_id=anchor['anchor_id'] if anchor else 'calendar_day',
            period_origin=str(anchor['origin'].date()) if anchor else None, first_week=anchor['first_week'] if anchor else None,
            target_rows=len(ref), target_valid=int(nref[col]), comparable=valid,
            both_missing=int(missing[col]), unmatched_provided=int(unmatched[col]),
            mae=float(mae[col]) if valid else None, rmse=float(rmse[col]) if valid else None,
            max_abs_error=float(maximum[col]) if valid else None,
            exact_rate=float(exact[col]/valid) if valid else None,
            within_rounding_tolerance_rate=float(rounded[col]/valid) if valid else None,
            normalized_mae_by_target_iqr=float(mae[col]/scale) if valid and scale>0 else None,
            value_comparison_coverage=float(valid/nref[col]) if nref[col] else None,
            source_value_inclusion=float(used[col]/totals[col]) if totals[col] else None,
            mean_group_valid_count=float(group_counts[col]),
            group_count_unit='available_hour_weights' if 'weighted_by_available_hours' in route else 'source_records',
            informative_target=bool(informative[col]), tolerance=TOLERANCE,
            status='numeric_reproduction_candidate_not_official_definition'))
    return result


def cross_validate(bundle, private):
    h,d,w = (bundle['frames'][s] for s in ('hourly','daily','weekly'))
    if h.index.has_duplicates or d.index.has_duplicates or w.index.has_duplicates:
        return pd.DataFrame(), pd.DataFrame(), dict(status='blocked_duplicate_time_or_week')
    anchors = anchor_candidates(d.index.min(), int(w.index.min()))
    methods = ['mean','median','min','max','first','last','sum','positive_change_sum','circular_mean']
    records = []
    day_key = h.index.normalize()
    for method in methods:
        eligible=[c for c in h.columns.intersection(d.columns) if method in aggregation_rules(c)['candidate_methods'].split(';')]
        if not eligible:continue
        aggregated = aggregate(h[eligible], day_key, method)
        records.extend(compare_aggregate(aggregated,d,h.groupby(day_key).count(),farm_id=bundle['farm_id'],
            route='hourly_to_daily',method=method,anchor=None,source=h,keys=day_key))
    for anchor in anchors:
        for route, source in [('daily_to_weekly', d),('hourly_to_weekly',h)]:
            key = week_keys(source.index,anchor)
            counts = source.groupby(key).count()
            for method in methods:
                eligible=[c for c in source.columns.intersection(w.columns) if method in aggregation_rules(c)['candidate_methods'].split(';')]
                if not eligible:continue
                aggregated = aggregate(source[eligible],key,method)
                records.extend(compare_aggregate(aggregated,w,counts,farm_id=bundle['farm_id'],
                    route=route,method=method,anchor=anchor,source=source,keys=key))
        # 원시 샘플 가중치가 아니라 확보된 시간 레코드 수로 가중한 추가 연구 후보.
        common=h.columns.intersection(d.columns).intersection(w.columns)
        hour_counts=h[common].groupby(day_key).count().reindex(d.index)
        weights=hour_counts.where(d[common].notna())
        dk=week_keys(d.index,anchor)
        numerator=(d[common]*weights).groupby(dk).sum(min_count=1)
        denominator=weights.groupby(dk).sum(min_count=1)
        weighted=numerator/denominator.mask(denominator==0)
        records.extend(compare_aggregate(weighted,w,denominator,farm_id=bundle['farm_id'],
            route='daily_to_weekly_weighted_by_available_hours',method='mean',anchor=anchor,source=d[common],keys=dk))
    comparisons = pd.DataFrame(records)
    # 근접 숫자만으로 공식 정의를 선언하지 않는다. 정보 있는 여러 열의 재현/포함률을 함께 요약한다.
    candidate_rows = comparisons[(comparisons.route=='hourly_to_weekly') & (comparisons.method=='mean') &
                                 comparisons.informative_target & (comparisons.comparable>=3)]
    ranking = candidate_rows.groupby(['anchor_id','period_origin','first_week'],dropna=False).agg(
        informative_variables=('variable','count'), mean_match_rate=('within_rounding_tolerance_rate','mean'),
        mean_coverage=('value_comparison_coverage','mean'), mean_iqr_error=('normalized_mae_by_target_iqr','mean')).reset_index()
    eligible = ranking[(ranking.informative_variables>=3) & (ranking.mean_coverage>=.9)]
    selected = eligible[eligible.mean_match_rate >= eligible.mean_match_rate.max()-1e-12].copy() if len(eligible) else eligible.copy()
    selected['accepted_as_official'] = False
    periods = []
    for _, candidate in selected.iterrows():
        origin = pd.Timestamp(candidate.period_origin)
        for number in w.index:
            start = origin+pd.Timedelta(days=7*(int(number)-int(candidate.first_week)))
            end=start+pd.Timedelta(days=7)
            part=h[(h.index>=start)&(h.index<end)]
            grid=pd.date_range(start,end,freq='h',inclusive='left')
            within_span=int(((grid>=h.index.min())&(grid<=h.index.max())).sum())
            periods.append(dict(anchor_id=candidate.anchor_id,week=int(number),period_start=start,
                period_end=end,expected_full_week_hours=168,observed_timestamp_records=len(part),
                outside_export_span_hours=168-within_span,absent_timestamps_inside_export_span=within_span-len(part),
                partial_export_edge=bool(start<h.index.min() or end>h.index.max()+pd.Timedelta(hours=1)),
                valid_counts_by_variable=json.dumps(part.count().to_dict(),ensure_ascii=False),
                status='empirical_period_candidate_not_official'))
    period_table = pd.DataFrame(periods)
    comparisons.to_csv(private/'aggregation_comparisons.csv',index=False,encoding='utf-8-sig')
    ranking.to_csv(private/'week_anchor_candidates.csv',index=False,encoding='utf-8-sig')
    period_table.to_csv(private/'provided_week_period_candidates.csv',index=False,encoding='utf-8-sig')
    return comparisons, period_table, dict(status='numeric_candidates_evaluated', selected_candidates=selected.to_dict('records'),
                                          official_method_confirmed=False)


def supply_diagnostics(bundle):
    result=[]
    for scale in ('hourly','daily','weekly'):
        frame=bundle['frames'][scale]
        for name in frame:
            if not any(t in name for t in ('공급량','배액량')):
                continue
            v=frame[name]
            diff=v.diff()
            frequency=pd.Timedelta(hours=1) if scale=='hourly' else pd.Timedelta(days=1)
            zeros=longest_run(v,frame.index,lambda x:x==0,frequency) if scale!='weekly' else None
            adjacent=frame.index.to_series().diff().eq(frequency) if scale!='weekly' else pd.Series(False,index=frame.index)
            result.append(dict(farm_id=bundle['farm_id'],scale=scale,variable=name,valid=int(v.notna().sum()),
                missing=int(v.isna().sum()),zeros=int(v.eq(0).sum()),positive=int(v.gt(0).sum()),
                negative_changes=int(diff.lt(0).sum()),positive_changes=int(diff.gt(0).sum()),
                contiguous_negative_changes=int((diff.lt(0)&adjacent).sum()) if scale!='weekly' else None,
                negative_changes_across_clock_gaps=int((diff.lt(0)&~adjacent).sum()) if scale!='weekly' else None,
                longest_contiguous_zero_records=zeros,raw_unit='미기재',target_denominator='미확인',
                is_counter='미확인: 감소/리셋 후보만 탐색, 순간/누적 판정 안 함',
                zero_meaning='실제 무급액/미수집/상위 집계 가공 구분 불가',service_use_allowed=False))
    return result
