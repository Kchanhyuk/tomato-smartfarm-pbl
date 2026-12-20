"""선택된 한 농가만 5-4B 재현/대조. 개별 행 결과는 지정한 비공개 경로에만 쓴다."""
from pathlib import Path
import json

import numpy as np
import pandas as pd

from .audit import json_write, read_source, sha256, numeric_view
from .integration import (SourceIdentity, JoinContract, IntegrationError, prepare_source,
    integrate_sources, reproduce_row_order, research_week_number_candidate, add_unit_views, model_input_review)
from ..artifacts.team_data_review import read_team_farm


def load_target(root):
    root = Path(root)
    audit_private = root / 'reports/smartfarmkorea_private'
    manifest = json.loads((audit_private / 'source_manifest.json').read_text(encoding='utf-8'))
    prior = json.loads((audit_private / 'hyeri_comparison.json').read_text(encoding='utf-8'))
    if not prior['matched_by_values_and_official_second_card']:
        raise IntegrationError('5-4A의 농가 특정 근거가 확인되지 않습니다.')
    target = prior['matching_farm_id']
    entries = [x for x in manifest['files'] if x['farm_id'] == target]
    if len(entries) != 2 or {x['kind'] for x in entries} != {'environment', 'growth'}:
        raise IntegrationError('대상 농가의 환경/생육 원본 한 쌍이 필요합니다.')
    cache_path = audit_private / 'official_metadata.json'
    if sha256(cache_path) != manifest['cache_sha256']:
        raise IntegrationError('5-4A 공식 메타데이터 스냅샷이 변경됐습니다. 원인 검토가 필요합니다.')
    cache = json.loads(cache_path.read_text(encoding='utf-8'))
    card = [c for c in cache['cards'] if c['page'] == 1 and c['position'] == 2]
    if len(card) != 1:
        raise IntegrationError('공식 두 번째 카드 출처를 확인할 수 없습니다.')
    specs, frames, identities, prepared = {}, {}, {}, {}
    for entry in entries:
        path = (root / entry['path']).resolve()
        raw_root = (root / 'data/smartfarmkorea/raw').resolve()
        if not path.is_relative_to(raw_root) or path.parent.name != entry['folder_identifier']:
            raise IntegrationError('원본 경로/폴더 식별 맥락이 다릅니다.')
        if sha256(path) != entry['sha256']:
            raise IntegrationError('5-4A 이후 대상 원본 해시가 변경됐습니다.')
        meta = entry['official_metadata']
        attr = card[0]['attributes']
        if not (meta['verified'] and meta['facility'] == 'plastic' and
                entry['folder_identifier'] == attr['data-fclt-id'] and
                meta['cycle'] == attr['data-cssn-sn'] and meta['crop_code'] == attr['data-item-cd']):
            raise IntegrationError('대상 농가/작기/품목/비닐 시설의 출처 맥락이 다릅니다.')
        kind = entry['kind']
        identity = SourceIdentity(entry['folder_identifier'], str(meta['cycle']), str(meta['crop_code']),
                                  '5-4A manifest와 공식 2024 토마토 목록 첫 페이지 두 번째 카드 대조')
        frames[kind], _ = read_source(path)
        prepared[kind] = prepare_source(frames[kind], kind, identity,
                                        source_path=entry['path'], source_hash=entry['sha256'])
        specs[kind], identities[kind] = entry, identity
    old, header, encoding = read_team_farm(root)
    if sha256(root / manifest['team_source']['path']) != manifest['team_source']['sha256']:
        raise IntegrationError('대조할 기존 통합 CSV가 5-4A 출처와 다릅니다.')
    mapping = pd.read_csv(root / 'reports/smartfarmkorea_variable_mapping.csv')
    mapping = mapping[mapping.farm_id == target].copy()
    for common, field, target_unit in [('growth_length', '생장길이(mm)', 'cm'),
                                      ('inflorescence_height', '화방높이(mm)', 'cm'),
                                      ('stem_diameter', '줄기직경(mm)', 'mm')]:
        row = mapping[mapping.common_variable == common]
        if len(row) != 1 or row.iloc[0].recorded_unit != 'mm' or row.iloc[0].definition_unit != 'mm' or row.iloc[0].rda_unit != target_unit:
            raise IntegrationError('5-4A 공식 정의서/단위 매핑이 일치하지 않습니다: ' + field)
    return dict(target=target, sources=specs, frames=frames, prepared=prepared,
                old=old, old_header=header, old_encoding=encoding, mapping=mapping)


def raw_projection(joined, growth_columns, environment_columns, *, include_week=False):
    out = {}
    for i, column in enumerate(growth_columns):
        # 빈 원 헤더는 대조용 pandas 표시명으로만 정리한다.
        label = f'Unnamed: {i}' if column == '' else column
        out[label] = joined['growth__' + column].reset_index(drop=True)
    for column in environment_columns:
        if column == '수집일' and not include_week:
            continue
        out[column] = joined['environment__' + column].reset_index(drop=True)
    return pd.DataFrame(out)


def equal_cells(left, right):
    if left.shape != right.shape or list(left.columns) != list(right.columns):
        raise IntegrationError('대조할 변수/크기가 다릅니다.')
    result = pd.DataFrame(False, index=left.index, columns=left.columns)
    def missing(frame):
        return frame.isna() | frame.astype('string').apply(lambda c: c.str.strip().isin(['', '-', 'NA', 'N/A', 'NaN', 'nan']))
    # XLSX 빈 문자열과 CSV를 읽어 얻은 NaN은 대조에서 같은 결측으로 취급한다.
    # 원 문자열/관측값/원본 파일은 바꾸지 않는다.
    missing_both = missing(left) & missing(right)
    for column in left:
        a, b = left[column], right[column]
        numeric_a = pd.to_numeric(a, errors='coerce')
        numeric_b = pd.to_numeric(b, errors='coerce')
        numeric = numeric_a.notna() & numeric_b.notna()
        result[column] = missing_both[column] | (a.astype('string').eq(b.astype('string')).fillna(False))
        result.loc[numeric, column] = np.isclose(numeric_a[numeric].astype(float), numeric_b[numeric].astype(float), atol=1e-9, rtol=0)
    return result, missing_both


def comparison_stats(old, projection, env_columns, *, mode, row_keys=None):
    if row_keys is None:
        n = min(len(old), len(projection))
        a, b = old.iloc[:n].reset_index(drop=True), projection.iloc[:n].reset_index(drop=True)
        excluded = len(old) - n
    else:
        a = old.iloc[row_keys].reset_index(drop=True)
        b = projection.reset_index(drop=True)
        n, excluded = len(a), len(old) - len(a)
    b = b.reindex(columns=a.columns)
    eq, missing = equal_cells(a, b)
    env_eq, env_missing = eq[env_columns], missing[env_columns]
    return dict(mode=mode, output_rows=len(projection), existing_rows_compared=n,
                existing_rows_not_compared=excluded, extra_output_rows=max(0, len(projection) - n),
                all_columns_equal_rows=int(eq.all(axis=1).sum()), all_columns_different_rows=int((~eq.all(axis=1)).sum()),
                environmental_equal_rows=int(env_eq.all(axis=1).sum()),
                environmental_different_rows=int((~env_eq.all(axis=1)).sum()),
                environment_cells=int(env_eq.size), environment_equal_including_missing=int(env_eq.sum().sum()),
                environment_both_missing=int(env_missing.sum().sum()),
                environment_equal_observed=int((env_eq & ~env_missing).sum().sum()),
                environment_different_cells=int((~env_eq).sum().sum()),
                per_variable={c: dict(equal_including_missing=int(env_eq[c].sum()), both_missing=int(env_missing[c].sum()),
                                      different=int((~env_eq[c]).sum())) for c in env_columns})


def candidate_difference(old, candidate, replay, env_columns, quality):
    old_key = pd.DataFrame({'date': pd.to_datetime(old['조사일'], errors='raise'), 'week': old['주차'],
                            'old_row': np.arange(len(old)) + 2})
    valid = old_key.dropna(subset=['date', 'week'])
    if valid.duplicated(['date', 'week']).any():
        raise IntegrationError('기존 CSV의 조사일/주차 키가 중복됩니다.')
    linked = candidate.merge(valid, left_on=['growth_date', 'growth_week'], right_on=['date', 'week'],
                             validate='one_to_one', how='left')
    if linked.old_row.isna().any():
        raise IntegrationError('기존 CSV와 후보의 생육 조사 키가 일치하지 않습니다.')
    details, rows = [], []
    old_rows = []
    for _, row in linked.iterrows():
        old_i = int(row.old_row) - 2
        old_rows.append(old_i)
        old_trace = replay[replay.growth_source_row == row.growth_source_row]
        if len(old_trace) != 1:
            raise IntegrationError('행순서 재현본에서 조사 원본 행을 유일하게 찾지 못했습니다.')
        old_trace = old_trace.iloc[0]
        unequal = []
        for field in env_columns:
            previous_raw, value_raw = old.iloc[old_i][field], row['environment__' + field]
            parsed, _, invalid = numeric_view(pd.Series([previous_raw, value_raw]))
            if invalid.any():
                raise IntegrationError('환경 값 대조에 숫자 형식 오류가 있습니다.')
            previous, value = parsed.iloc[0], parsed.iloc[1]
            if pd.isna(previous) and pd.isna(value):
                status = 'both_missing'
            elif pd.isna(previous):
                status = 'missing_previous'
            elif pd.isna(value):
                status = 'missing_candidate'
            else:
                status = 'equal_numeric' if np.isclose(float(previous), float(value), atol=1e-9, rtol=0) else 'different_numeric'
            if status not in ('both_missing', 'equal_numeric'):
                unequal.append(field)
            unit = quality[quality.variable == field]
            details.append(dict(old_csv_row=old_i + 2, growth_source_row=row.growth_source_row,
                survey_date=row.growth_date, growth_week=row.growth_week,
                replay_environment_week=old_trace.environment_week, candidate_environment_week=row.environment_week,
                replay_environment_source_row=old_trace.environment_source_row,
                candidate_environment_source_row=row.environment_source_row,
                variable=field, previous_value=previous, candidate_value=value,
                previous_raw_value=previous_raw, candidate_raw_value=value_raw,
                delta=(float(value) - float(previous)) if pd.notna(previous) and pd.notna(value) else None,
                recorded_unit='미기재', definition_candidate_unit=unit.iloc[0].definition_unit if len(unit) == 1 else '미확인',
                status=status, temporal_semantics='같은 주차 번호 가정; 실제 집계 기간은 미확인'))
        if unequal:
            rows.append(dict(old_csv_row=old_i + 2, growth_source_row=row.growth_source_row,
                survey_date=row.growth_date, growth_week=row.growth_week,
                replay_environment_week=old_trace.environment_week, candidate_environment_week=row.environment_week,
                environment_week_number_shift=int(row.environment_week - old_trace.environment_week),
                different_variables=len(unequal), variables=';'.join(unequal),
                cause_status='행순서 결합의 주차 번호 이동 재현; 실제 집계 시각/처리 코드 미확인'))
    return pd.DataFrame(details), pd.DataFrame(rows), old_rows


def write_csv(path, frame):
    frame.to_csv(path, index=False, encoding='utf-8-sig')


def run_integration_review(root, private):
    root, private = Path(root), Path(private)
    private.mkdir(parents=True, exist_ok=True)
    if not private.resolve().is_relative_to((root / 'reports/smartfarmkorea_private').resolve()):
        raise IntegrationError('개별 행 산출물은 기존 Git 제외 경로 아래에만 저장합니다.')
    target = load_target(root)
    g, e = target['prepared']['growth'], target['prepared']['environment']
    gf, ef, old = target['frames']['growth'], target['frames']['environment'], target['old']
    env_columns = [c for c in ef if c != '수집일']
    untrimmed = reproduce_row_order(g, e, trim_before_first_growth_week=False)
    replay = reproduce_row_order(g, e, trim_before_first_growth_week=True)
    untrimmed_raw = raw_projection(untrimmed, gf.columns, ef.columns)
    replay_raw = raw_projection(replay, gf.columns, ef.columns)
    replay_stats = comparison_stats(old, replay_raw, env_columns, mode='row_order_trim_from_first_growth_week')
    if not (replay_stats['output_rows'] == len(old) and replay_stats['all_columns_equal_rows'] == len(old)):
        raise IntegrationError('기존 통합본 전체 재현이 일치하지 않습니다. 결과를 확정하지 않습니다.')
    # 저장 헤더도 기존 CSV의 중복/빈 헤더를 재현하되 원본 파일에는 쓰지 않는다.
    replay_raw.to_csv(private / 'legacy_row_order_replay.csv', header=target['old_header'], index=False, encoding='utf-8-sig')
    replay_units = add_unit_views(replay)
    write_csv(private / 'legacy_row_order_trace_and_units.csv', replay_units)
    write_csv(private / 'row_order_without_trimming.csv', untrimmed)
    candidate_result = research_week_number_candidate(g, e)
    candidate = add_unit_views(candidate_result.data)
    write_csv(private / 'week_number_candidate.csv', candidate)
    write_csv(private / 'candidate_unmatched_environment.csv', candidate_result.pending_environment)
    write_csv(private / 'candidate_unmatched_growth.csv', candidate_result.pending_growth)
    confirmed = integrate_sources(g, e, JoinContract(strategy='same_week'))
    write_csv(private / 'confirmed_integration.csv', candidate.iloc[0:0])
    write_csv(private / 'pending_growth.csv', confirmed.pending_growth)
    write_csv(private / 'pending_environment.csv', confirmed.pending_environment)
    write_csv(private / 'legacy_undated_rows.csv', old[old['조사일'].isna()])
    write_csv(private / 'legacy_replay_excluded_environment.csv', e[e.environment_week < g.growth_week.min()])
    quality = pd.read_csv(root / 'reports/smartfarmkorea_data_quality.csv')
    quality = quality[(quality.farm_id == target['target']) & (quality.kind == 'environment')]
    cells, mismatches, old_rows = candidate_difference(old, candidate, replay, env_columns, quality)
    write_csv(private / 'difference_cells.csv', cells)
    write_csv(private / 'mismatched_investigations.csv', mismatches)
    projection = raw_projection(candidate, gf.columns, ef.columns)
    candidate_stats = comparison_stats(old, projection, env_columns, mode='research_same_week_number', row_keys=old_rows)
    # 같은 날짜/기간/작기 주차는 원본의 근거 부족으로 미산출한다.
    blocked = {strategy: integrate_sources(g, e, JoinContract(strategy=strategy)).status
               for strategy in ('same_week', 'same_date', 'survey_period', 'cycle_week')}
    metadata = json.loads((root / 'models/yield_prediction/metadata.json').read_text(encoding='utf-8'))
    reviews = dict(legacy_replay=model_input_review(replay_units, metadata),
                   research_week_number_candidate=model_input_review(candidate, metadata))
    json_write(private / 'model_input_reviews.json', reviews)
    json_write(private / 'confirmed_status.json', dict(status=confirmed.status,
                reason=confirmed.diagnostics['reason'], confirmed_rows=0, operational_default=None, service_use_allowed=False))
    unit_dictionary = target['mapping'].copy()
    unit_dictionary['conversion_applied_here'] = unit_dictionary.common_variable.isin(['growth_length', 'inflorescence_height', 'stem_diameter'])
    write_csv(private / 'variable_dictionary.csv', unit_dictionary)
    # 개별 날짜/수치를 싣지 않는 집계 보고용 객체.
    summary = dict(stage='5-4B', target=target['target'], farms_integrated=1, environment_rows=len(e), growth_rows=len(g),
        existing_csv_rows=len(old), existing_csv_columns=len(old.columns), environment_variables=len(env_columns),
        row_order_without_trimming=comparison_stats(old, untrimmed_raw, env_columns, mode='row_order_no_trimming'),
        row_order_reproduction=replay_stats, week_number_candidate=candidate_stats,
        candidate_status=candidate_result.status, confirmed_status=confirmed.status, confirmed_rows=0,
        blocked_strategies=blocked, operational_default=None,
        candidate_unmatched_growth=len(candidate_result.pending_growth), candidate_unmatched_environment=len(candidate_result.pending_environment),
        excluded_environment_in_replay=int((e.environment_week < g.growth_week.min()).sum()),
        replay_environment_only_rows=int(replay.growth_source_row.isna().sum()),
        existing_undated_rows=int(old['조사일'].isna().sum()),
        growth_missing_weeks=sorted(set(range(int(g.growth_week.min()), int(g.growth_week.max()) + 1)) - set(g.growth_week)),
        mismatch_rows=len(mismatches), mismatch_cells=int((cells.status == 'different_numeric').sum()),
        mismatch_week_number_shifts=sorted(set(mismatches.environment_week_number_shift.tolist())),
        model_input_reviews=reviews, service_use_allowed=False, model_inference=False, model_training=False,
        week_definition_confirmed=False, environment_periods_known=False, time_leakage_checked=False,
        actual_model_metrics_computed=False, other_farms_integrated=False, ui_changed=False,
        source_manifest_sha256=sha256(root / 'reports/smartfarmkorea_private/source_manifest.json'))
    json_write(private / 'summary.json', summary)
    json_write(private / 'sources.json', target['sources'])
    return summary
