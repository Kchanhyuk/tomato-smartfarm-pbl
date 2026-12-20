"""주기준 XLSX/공식 HWPX의 재현 가능한 품질 감사. 원 수치는 변경하지 않는다."""
from collections import Counter
from pathlib import Path
import hashlib
import json
import re
import subprocess
import unicodedata
import warnings
import zipfile
import xml.etree.ElementTree as ET

import numpy as np
import pandas as pd
from openpyxl import load_workbook

NS = {'h': 'http://www.hancom.co.kr/hwpml/2011/paragraph'}
GROWTH_FIELDS = ['초장(mm)', '생장길이(mm)', '엽수(개)', '엽장(mm)', '엽폭(mm)',
                 '줄기직경(mm)', '화방높이(mm)', *[f'화방착과수{i}(개)' for i in (1, 2, 3)]]
SOURCE_URL = 'https://smartfarmkorea.net/datamart/fclty/list.do?menuId=M11040101'


def nfc(value):
    return unicodedata.normalize('NFC', str(value))


def sha256(path):
    h = hashlib.sha256()
    with Path(path).open('rb') as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b''):
            h.update(chunk)
    return h.hexdigest()


def json_write(path, data):
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    Path(path).write_text(json.dumps(data, ensure_ascii=False, indent=2, allow_nan=False), encoding='utf-8')


def discover(root):
    """NFC는 검색에만 사용하고 실제 경로는 보존한다. 확장자 대소문자도 허용한다."""
    root = Path(root)
    groups = []
    for folder in sorted((p for p in root.iterdir() if p.is_dir()), key=lambda p: nfc(p.name)):
        files = [p for p in folder.iterdir() if p.is_file() and p.suffix.lower() in ('.xlsx', '.csv')]
        if not files:
            continue
        pair = {}
        for kind, token in [('environment', '환경정보'), ('growth', '생육정보')]:
            matched = [p for p in files if token in nfc(p.name)]
            if len(matched) != 1:
                raise ValueError(f'환경/생육 자료는 폴더별 각 1개가 필요합니다: {kind}, 발견 {len(matched)}')
            pair[kind] = matched[0]
        groups.append((folder, pair))
    if not groups:
        raise ValueError('검토할 환경/생육 원본 쌍이 없습니다.')
    return groups


def read_source(path):
    path = Path(path)
    if path.suffix.lower() != '.xlsx':
        raise ValueError('이번 감사는 확인된 주기준 XLSX 구조 전용입니다. 원시 CSV는 별도 구조 검토가 필요합니다.')
    with warnings.catch_warnings(record=True) as caught:
        warnings.simplefilter('always')
        book = load_workbook(path, read_only=True, data_only=True)
        names = book.sheetnames
        if len(names) != 1:
            book.close()
            raise ValueError('다중 시트는 조용히 생략하지 않습니다. 구조를 확인하세요.')
        rows = list(book[names[0]].values)
        book.close()
    if not rows:
        raise ValueError('헤더가 없는 빈 XLSX입니다.')
    headers = list(rows[0])
    # pandas와 같은 표시용 중복 열 이름. 원 헤더는 별도로 보존한다.
    counts = Counter()
    labels = []
    for i, header in enumerate(headers):
        name = nfc(header) if header is not None else f'Unnamed: {i}'
        count = counts[name]
        labels.append(f'{name}.{count}' if count else name)
        counts[name] += 1
    frame = pd.DataFrame(rows[1:], columns=labels)
    return frame, dict(sheet_names=names, raw_headers=headers,
                       duplicate_header_names=[str(h) for h, c in Counter(headers).items() if h is not None and c > 1],
                       blank_header_count=sum(h is None for h in headers),
                       read_warnings=sorted(set(str(w.message) for w in caught)),
                       encoding='해당 없음: ZIP/OOXML 바이너리; 내부 XML 선언별 인코딩',
                       format='XLSX', rows=len(frame), columns=len(frame.columns))


def definition_tables(path):
    """HWPX 본문 XML의 표만 읽는다. 샘플 농가 식별값은 공개 산출물에 내보내지 않는다."""
    codes, schema = [], []
    with zipfile.ZipFile(path) as archive:
        sections = sorted(n for n in archive.namelist() if re.fullmatch(r'Contents/section\d+\.xml', n))
        for section in sections:
            for table_id, table in enumerate(ET.fromstring(archive.read(section)).findall('.//h:tbl', NS)):
                rows = [[''.join(c.itertext()).strip() for c in row.findall('h:tc', NS)]
                        for row in table.findall('h:tr', NS)]
                if not rows:
                    continue
                locator = f'{section} table {table_id}'
                if rows[0][:3] == ['항목명', '항목크기', '항목구분']:
                    kind = 'environment' if any(r[0] == '수집일자' for r in rows[1:]) else 'growth'
                    schema.extend(dict(kind=kind, field=r[0], dtype=r[1], required=r[2], locator=locator)
                                  for r in rows[1:] if len(r) == 4)
                elif rows[0][:3] == ['단체표준 분류명', '단체표준 항목명', '단체표준 항목2명']:
                    codes.extend(dict(category=r[0], item=r[1], item2=r[2], name=r[3], unit=r[4], locator=locator,
                                      required='측정 항목별 필수/선택 지정 없음', meaning='항목명 수준; 상세 조사/집계 방법 없음')
                                 for r in rows[1:] if len(r) == 5)
    if not codes or not schema:
        raise ValueError('예상한 공식 정의서 표를 찾지 못했습니다.')
    return pd.DataFrame(codes), pd.DataFrame(schema)


PREFIX_CATEGORY = {'내부': 'internalenvironment', '외부': 'externalenvironment',
                   '토양': 'rootzoneenvironment', '양액': 'watercultureenvironment'}
ALIASES = {'엽장': '옆장', '엽폭': '옆폭', '엽수': '옆수',
           '누적일사량(가공_내부)': '누적일사량'}


def resolve_field(field, kind, codes):
    if kind == 'environment':
        prefix, _, name = field.partition('-')
        subset = codes[codes.category == PREFIX_CATEGORY.get(prefix)]
        header_unit = '미기재'
    else:
        match = re.fullmatch(r'(.+)\((.+)\)', field)
        name, header_unit = match.groups() if match else (field, '미기재')
        subset = codes
    original_name = name
    name = ALIASES.get(name, name)
    if re.fullmatch(r'화방착과수\d+', name):
        name = '화방착과수n'
    found = subset[subset.name == name]
    row = found.iloc[0] if len(found) == 1 else None
    note = '명칭/분류로 추정 대응; 내보내기에 표준 코드·단위 열 없음' if kind == 'environment' else '헤더 단위와 정의서 대조'
    if original_name in ALIASES:
        note += '; 명칭 차이 별도 보존(원 헤더 수정 없음)'
    return dict(standard_category=row.category if row is not None else '미확인',
                standard_item=row.item if row is not None else '미확인',
                standard_item2=row.item2 if row is not None else '',
                definition_unit=row.unit if row is not None else '정의서 대응 없음',
                recorded_unit=header_unit,
                unit_check=('기재 없음: 불일치 여부 확인 불가' if kind == 'environment' else
                            ('일치' if row is not None and header_unit == row.unit else '미확인/명칭 대응 검토')),
                definition_locator=row.locator if row is not None else '없음', unit_note=note)


def numeric_view(series):
    """감사용 사본만 파싱. 원본·입력 DataFrame은 수정하지 않는다."""
    text = series.astype('string').str.strip()
    missing = series.isna() | text.isin(['', '-', 'NA', 'N/A', 'NaN', 'nan'])
    numeric = pd.to_numeric(text.mask(missing).str.replace(',', '', regex=False), errors='coerce')
    nonfinite = numeric.notna() & ~np.isfinite(numeric.astype(float))
    invalid = (~missing & numeric.isna()) | nonfinite
    return numeric.mask(nonfinite).astype(float), missing.fillna(True), invalid.fillna(False)


def weeks(series):
    extracted = series.astype('string').str.extract(r'^\s*(\d+)(?:주차)?\s*$', expand=False)
    return pd.to_numeric(extracted, errors='coerce')


def week_summary(series):
    w = weeks(series)
    unique = sorted(set(int(v) for v in w.dropna()))
    gaps = sorted(set(range(min(unique), max(unique) + 1)) - set(unique)) if unique else []
    return dict(week_min=min(unique) if unique else None, week_max=max(unique) if unique else None,
                week_missing_between=';'.join(map(str, gaps)), week_unparseable=int(w.isna().sum()),
                duplicate_weeks=int(w.dropna().duplicated().sum()), week_ordered=bool(w.dropna().is_monotonic_increasing),
                week_nonpositive=int((w <= 0).sum()))


def physical_flags(values, field):
    """정의가 확인된 경우에 한한 수치 점검. 적정 범위/병해/정상 판정이 아니다."""
    v = values.dropna()
    result = {'negative_count': int((v < 0).sum()), 'physical_review_count': 0, 'review_rule': '개별 생리적 적정 범위는 설정하지 않음'}
    if any(k in field for k in ['내부습도', '외부습도', '지습', '수분함량']):
        result.update(physical_review_count=int(((v < 0) | (v > 100)).sum()),
                      review_rule='백분율로 확인된 경우에 한해 0~100 밖; 수분함량 실제 단위는 미확인')
    elif 'PH' in field.upper():
        result.update(physical_review_count=int(((v < 0) | (v > 14)).sum()), review_rule='pH 척도 가정 시 0~14 밖 재확인; 삭제/진단 아님')
    elif not any(k in field for k in ['온도', '이슬점']):
        result.update(physical_review_count=int((v < 0).sum()), review_rule='양/길이/농도 등의 음수 재확인; 단위/기록 정의 우선 확인')
    return result


def quality_table(frame, kind, farm_id, codes):
    fields = [c for c in frame if c != '수집일'] if kind == 'environment' else [c for c in GROWTH_FIELDS if c in frame]
    result = []
    for field in fields:
        value, missing, invalid = numeric_view(frame[field])
        valid = value.dropna()
        q1, q3 = (float(valid.quantile(.25)), float(valid.quantile(.75))) if len(valid) else (None, None)
        iqr = q3 - q1 if q1 is not None else None
        outliers = int(((valid < q1 - 1.5 * iqr) | (valid > q3 + 1.5 * iqr)).sum()) if iqr is not None and iqr > 0 else None
        key = '수집일' if kind == 'environment' else '주차'
        observed_weeks = weeks(frame.loc[value.notna(), key]).dropna()
        valid_week = sorted(set(int(w) for w in observed_weeks))
        observation_gaps = sorted(set(range(valid_week[0], valid_week[-1] + 1)) - set(valid_week)) if valid_week else []
        intervals = np.diff(valid_week)
        runs = (~value.notna()).groupby(value.notna().cumsum()).sum()
        entry = dict(farm_id=farm_id, kind=kind, variable=field, rows=len(frame),
                     dtype=str(frame[field].dtype), missing_count=int(missing.sum()), invalid_numeric_count=int(invalid.sum()),
                     nonmissing_numeric_count=len(valid), zero_count=int((valid == 0).sum()),
                     zero_fraction=float((valid == 0).mean()) if len(valid) else None,
                     min=float(valid.min()) if len(valid) else None, q1=q1,
                     median=float(valid.median()) if len(valid) else None, q3=q3,
                     max=float(valid.max()) if len(valid) else None, iqr=iqr, tukey_review_count=outliers,
                     observation_week_min=valid_week[0] if valid_week else None,
                     observation_week_max=valid_week[-1] if valid_week else None,
                     missing_observation_weeks=';'.join(map(str, observation_gaps)),
                     longest_missing_export_row_run=int(runs.max()) if len(runs) else 0,
                     observed_interval_weeks_min=float(min(intervals)) if len(intervals) else None,
                     observed_interval_weeks_median=float(np.median(intervals)) if len(intervals) else None,
                     observed_interval_weeks_max=float(max(intervals)) if len(intervals) else None,
                     record_granularity='주기준 내보내기(집계 함수 미확인)' if kind == 'environment' else '날짜/주차별 요약 형태(표본 집계 미확인)',
                     sensor_cadence='미확인: 센서별 원시 시각/ID 없음', multiple_sensors='미확인: 동일 항목 내 센서ID 없음',
                     fractional_count=int((~np.isclose(valid % 1, 0)).sum()) if '(개)' in field else None,
                     repeated_values_count=int(valid.duplicated().sum()),
                     duplicate_key_value_rows=int(frame[[key, field]].duplicated().sum()),
                     review_interpretation='수치 점검 후보; 기록 오류/생육 이상으로 확정하지 않음')
        entry.update(resolve_field(field, kind, codes))
        entry.update(physical_flags(value, field))
        result.append(entry)
    return pd.DataFrame(result)


def metadata_for(folder, cache):
    matches = [c for c in cache.get('cards', []) if c['attributes'].get('data-fclt-id') == nfc(folder.name)]
    if len(matches) != 1:
        return dict(verified=False, facility='미확인', crop='미확인', cycle='미확인', crop_code='미확인',
                    region='미확인', cultivation='미확인', advertised_samples=None, advertised_environment_devices=None,
                    advertised_growth_weeks=None, advertised_shipment_records=None)
    card = matches[0]
    a, text = card['attributes'], card['text']
    facility = 'plastic' if '#비닐' in text else ('glass' if '#유리' in text else '미확인')
    methods = [m for m in ['고설베드', '수경', '스탠딩거터', '양액', '토경', '행잉거터'] if '#' + m in text]
    def number(pattern):
        m = re.search(pattern, text)
        return int(m[1].replace(',', '')) if m else None
    return dict(verified=True, facility=facility, crop=a.get('data-item-nm'), cycle=a.get('data-cssn-sn'),
                crop_code=a.get('data-item-cd'), cycle_year=a.get('data-mng-yr'), region=a.get('data-ctpv-nm'),
                greenhouse_shape=a.get('data-strct-nm'), cultivation='/'.join(methods),
                advertised_samples=number(r'생육 (\d+) 개 표본'),
                advertised_environment_devices=number(r'환경 (\d+) 개 장비'),
                advertised_growth_weeks=number(r'개 표본 (\d+) 주차'),
                advertised_shipment_records=number(r'출하량 (\d+) 건'), page=card['page'], position=card['position'],
                metadata_basis='공식 목록 농가 코드/작기/품목 대조; XLSX 본문에는 해당 키 없음')


def summarize_pair(farm_id, pair, frames, structures, metadata):
    env, growth = frames['environment'], frames['growth']
    date_raw = growth['조사일']
    date = pd.to_datetime(date_raw, errors='coerce')
    dates = date.dropna()
    gaps = dates.sort_values().diff().dt.days.dropna()
    all_fields = [c for frame in frames.values() for c in frame]
    yield_fields = [c for c in all_fields if any(k in c for k in ('생산량', '수확량', '출하량'))]
    labels = [c for c in all_fields if any(k in c for k in ('병해', '병충', '해충', '생육이상', '정상', '부진', '장해', '진단'))]
    summary = dict(farm_id=farm_id, environment_format='XLSX', growth_format='XLSX',
                   environment_rows=len(env), environment_columns=len(env.columns),
                   growth_rows=len(growth), growth_columns=len(growth.columns),
                   environment_bytes=pair['environment'].stat().st_size, growth_bytes=pair['growth'].stat().st_size,
                   metadata_verified=metadata['verified'], facility_type=metadata['facility'], crop=metadata['crop'],
                   variety='완숙 여부/품종 미확인', cycle_year=metadata.get('cycle_year', '미확인'),
                   # 실제 농가·작기 식별키는 비공개 manifest에만 기록한다.
                   farm_code='비공개 manifest 참조', cycle_number='비공개 manifest 참조' if metadata['verified'] else '미확인',
                   item_code=metadata['crop_code'], region='비공개 manifest 참조', cultivation=metadata['cultivation'],
                   metadata_basis=metadata.get('metadata_basis', '사용자: 2024 토마토 9농가; 개별 메타 미확인'),
                   pair_key_check='같은 폴더/공식 목록 대조; 본문 키로 검증 불가',
                   environment_start_date='미확인: 주차만 있음', environment_end_date='미확인: 주차만 있음',
                   growth_start_date=str(dates.min().date()) if len(dates) else '미확인',
                   growth_end_date=str(dates.max().date()) if len(dates) else '미확인',
                   growth_missing_date=int(date_raw.isna().sum()), invalid_date=int((date_raw.notna() & date.isna()).sum()),
                   duplicate_dates=int(dates.duplicated().sum()), date_ordered=bool(dates.is_monotonic_increasing),
                   survey_gap_days=';'.join(map(str, sorted(set(int(d) for d in gaps)))),
                   survey_gap_min_days=float(gaps.min()) if len(gaps) else None,
                   survey_gap_max_days=float(gaps.max()) if len(gaps) else None,
                   exported_sample_count='미확인: 표본번호 없음', repeated_sample_survey='미확인: 표본번호 없음',
                   advertised_sample_count=metadata.get('advertised_samples'),
                   advertised_growth_weeks=metadata.get('advertised_growth_weeks'),
                   advertised_environment_devices=metadata.get('advertised_environment_devices'),
                   advertised_shipment_records=metadata.get('advertised_shipment_records'),
                   actual_yield_in_export=bool(yield_fields), observed_abnormality_label_in_export=bool(labels),
                   actual_yield_fields=';'.join(yield_fields), diagnosis_label_fields=';'.join(labels),
                   environment_duplicate_rows=int(env.duplicated().sum()), growth_duplicate_rows=int(growth.duplicated().sum()),
                   duplicate_growth_measurements=int(growth[GROWTH_FIELDS].duplicated().sum()),
                   growth_blank_headers=structures['growth']['blank_header_count'],
                   growth_duplicate_headers=';'.join(structures['growth']['duplicate_header_names']),
                   undefined_auxiliary_columns=';'.join(c for c in growth if c.startswith(('SKIP', 'Unnamed:'))),
                   encoding='XLSX; CSV 문자 인코딩 해당 없음', sensor_cadence='미확인', service_use_allowed=False)
    for kind, series in [('environment', env['수집일']), ('growth', growth['주차'])]:
        summary.update({f'{kind}_{k}': v for k, v in week_summary(series).items()})
    return summary


def hyeri_comparison(team, farms, official_cache):
    """기존 CSV를 교체/재생성하지 않고 날짜/주차와 저장 수치의 일치 개수만 센다."""
    dated = team[team['조사일'].notna()].copy()
    expected_cards = [c for c in official_cache.get('cards', []) if c['page'] == 1 and c['position'] == 2]
    candidates = []
    for farm_id, folder, frames in farms:
        growth = frames['growth']
        left = dated[['조사일', '주차', *GROWTH_FIELDS]].copy()
        right = growth[['조사일', '주차', *GROWTH_FIELDS]].copy()
        for df in (left, right):
            df['조사일'] = pd.to_datetime(df['조사일'], errors='coerce')
            df['주차'] = pd.to_numeric(df['주차'], errors='coerce')
        # 중복 키를 임의로 집계하지 않는다.
        if left.duplicated(['조사일', '주차']).any() or right.duplicated(['조사일', '주차']).any():
            raise ValueError('날짜/주차 중복: 원본 대조 정책 검토 필요')
        matched = left.merge(right, on=['조사일', '주차'], suffixes=('_team', '_source'))
        cells_equal = {c: int(np.isclose(pd.to_numeric(matched[c + '_team'], errors='coerce').astype(float),
                                       pd.to_numeric(matched[c + '_source'], errors='coerce').astype(float),
                                       atol=1e-9, rtol=0, equal_nan=True).sum()) for c in GROWTH_FIELDS}
        candidates.append(dict(farm_id=farm_id, matched_dates_and_weeks=len(matched),
                               measurement_cells_equal=cells_equal,
                               official_second_card_match=bool(expected_cards and expected_cards[0]['attributes']['data-fclt-id'] == folder.name)))
    perfect = [c for c in candidates if c['matched_dates_and_weeks'] == len(dated) and
               all(v == len(dated) for v in c['measurement_cells_equal'].values())]
    result = dict(team_rows=len(team), team_columns=len(team.columns), dated_rows=len(dated),
                  undated_rows=int(team['조사일'].isna().sum()), candidates=candidates,
                  matching_farm_id=perfect[0]['farm_id'] if len(perfect) == 1 else None,
                  matched_by_values_and_official_second_card=bool(len(perfect) == 1 and perfect[0]['official_second_card_match']),
                  reconstruction_performed=False)
    if len(perfect) != 1:
        return result
    env = next(frames['environment'] for fid, _, frames in farms if fid == perfect[0]['farm_id'])
    source = env.assign(_week=weeks(env['수집일']))
    # 같은 주차 번호의 값만 대조한다. 실제 날짜와 주차 경계의 대응은 미확인이다.
    same_week = dated.merge(source, left_on='주차', right_on='_week', suffixes=('_team', '_source'))
    env_checks = {}
    for col in (c for c in env if c != '수집일' and c in team):
        a, _, _ = numeric_view(same_week[col + '_team'])
        b, _, _ = numeric_view(same_week[col + '_source'])
        both = a.notna() & b.notna()
        env_checks[col] = dict(matched_weeks=len(same_week), both_numeric=int(both.sum()),
                              equal_values=int(np.isclose(a[both], b[both], atol=1e-9, rtol=0).sum()),
                              missing_on_both=int((a.isna() & b.isna()).sum()),
                              missing_only_one=int((a.isna() ^ b.isna()).sum()))
    # 환경 앞부분 제외+행순서 연결 가설을 전체 환경 셀의 일치 개수로 점검한다.
    offset_checks = []
    columns = [c for c in env if c != '수집일' and c in team]
    for start in range(max(0, len(env) - len(team) + 1)):
        block = env.iloc[start:start + len(team)]
        equality = []
        for col in columns:
            a, _, _ = numeric_view(team[col].reset_index(drop=True))
            b, _, _ = numeric_view(block[col].reset_index(drop=True))
            equality.extend(np.isclose(a, b, equal_nan=True, rtol=0, atol=1e-9).tolist())
        offset_checks.append(dict(start_position_zero_based=start, equal_cells=sum(equality), total_cells=len(equality), all_equal=all(equality)))
    supply = '양액-(양액)공급량'
    raw, _, _ = numeric_view(env[supply])
    old, _, _ = numeric_view(team[supply])
    result.update(environment_same_week_checks=env_checks, environment_row_order_hypotheses=offset_checks,
                  supply_zero_count_source=int((raw == 0).sum()), supply_zero_count_team=int((old == 0).sum()),
                  supply_unit='미확인: 정의서 해당 항목 없음; 순간/누적/일합계/대상 모두 미확인',
                  zero_origin='내보낸 환경 자료에도 0이 존재; 실제 무급액/센서·전송 오류/결측 가공 여부 확인 불가')
    return result


def variable_mapping(farms, summaries, codes):
    from src.benchmark import SPECS
    spec = {
        'solar_radiation': ('environment', '외부-누적일사량(가공_외부)', '시간 집계 및 추가 정의 확인 필요', '누적 초기화/집계 방식·일별 기간/누락 일수 확인; 단순 주평균을 일적산으로 대체 금지'),
        'outside_temperature': ('environment', '외부-외부온도', '시간 집계 및 추가 정의 확인 필요', '주 요약의 시간가중/결측·주차 날짜 범위 확인'),
        'yield': ('growth', None, '원자료 없음', '생산량/수확량/출하량 관측 열 없음; RDA kg/3.3m²의 기간도 미확인'),
        'growth_length': ('growth', '생장길이(mm)', '단위 변환 후 사용 가능', 'mm/10→cm 규칙만; 조사 증가량/기간 정의와 표본 집계 확인 전 운영 비교 보류'),
        'stem_diameter': ('growth', '줄기직경(mm)', '직접 사용 가능', 'mm 유지 규칙만; 측정 위치·시점/표본 집계 확인 전 운영 비교 보류'),
        'inflorescence_height': ('growth', '화방높이(mm)', '단위 변환 후 사용 가능', 'mm/10→cm 규칙만; 화방/생장점 측정 정의·시점/표본 집계 확인 전 운영 비교 보류'),
        'daily_temperature': ('environment', '내부-내부온도', '시간 집계 및 추가 정의 확인 필요', '주 요약만으로 일 평균/일 경계를 복원 불가'),
        'day_temperature': ('environment', '내부-내부온도', '비교 불가 또는 근거 부족', '낮 시간 원기록/낮 경계 없음; 주기준은 낮 평균의 주간이 아님'),
        'night_temperature': ('environment', '내부-내부온도', '비교 불가 또는 근거 부족', '밤 시간 원기록/경계 없음'),
        'dawn_temperature': ('environment', '내부-내부온도', '비교 불가 또는 근거 부족', '새벽 시간 원기록/경계 없음'),
        'day_humidity': ('environment', '내부-내부습도', '비교 불가 또는 근거 부족', '주기준 요약을 낮 시간 습도로 대체 금지'),
        'co2': ('environment', '내부-내부CO2', '시간 집계 및 추가 정의 확인 필요', '잔존 의미·측정 시각/집계 확인 필요'),
        'irrigation_count': ('environment', None, '원자료 없음', '급액 이벤트/횟수 원기록 없음; 기간 미확인'),
        'irrigation_ec': ('environment', '양액-(양액)공급EC', '시간 집계 및 추가 정의 확인 필요', '공급 위치·시점/집계 확인; 배액EC 대체 금지'),
        'irrigation_ph': ('environment', '양액-(양액)공급PH', '시간 집계 및 추가 정의 확인 필요', '공급 위치·시점/집계 확인; 배액PH 대체 금지'),
        'irrigation_per_event': ('environment', '양액-(양액)공급량', '비교 불가 또는 근거 부족', 'SF 단위/대상/누적 여부 미확인; RDA cc/day와 1회 명칭 모순 보존'),
        'irrigation_daily': ('environment', '양액-(양액)공급량', '비교 불가 또는 근거 부족', 'SF 단위/대상/누적 여부·RDA 주당/면적당 기준 미확인; 일 합계 자동 환산 금지'),
    }
    records = []
    for farm_id, _, frames in farms:
        facility = next(s['facility_type'] for s in summaries if s['farm_id'] == farm_id)
        for name, common, rda_unit, rda_definition in SPECS:
            kind, field, status, note = spec[common]
            present = field in frames[kind] if field else False
            units = resolve_field(field, kind, codes) if present else {'recorded_unit': '원자료 없음', 'definition_unit': '원자료 없음'}
            conversion = '원값 / 10 → cm (미적용)' if common in ('growth_length', 'inflorescence_height') else ('mm 그대로' if common == 'stem_diameter' else '확정 환산 없음')
            records.append(dict(farm_id=farm_id, facility_type=facility, rda_variable=name, common_variable=common,
                                rda_unit=rda_unit, rda_definition=rda_definition,
                                smartfarmkorea_variable=field or '없음', raw_field_present=present,
                                recorded_unit=units['recorded_unit'], definition_unit=units['definition_unit'],
                                conversion_rule=conversion if present else '미적용: 원자료 없음',
                                definition_match='측정 위치/시간 집계/표본 대상 미확인',
                                aggregation_requirement=note, mapping_status=status if present else '원자료 없음',
                                status_scope='명칭/단위의 대응 가능성; 운영 비교 허용 여부와 별개',
                                comparison_ready=False,
                                restriction=note + ('; 유리 온실은 RDA 비닐 온실 비교 대상 제외' if facility == 'glass' else '; 품종/시설·측정 정의 확인 필요')))
    return pd.DataFrame(records)


def inventory_entry(root, path, info, farm_id, kind, metadata):
    relative = path.relative_to(root).as_posix()
    tracked = subprocess.run(['git', 'ls-files', '--error-unmatch', '--', relative], cwd=root, capture_output=True).returncode == 0
    return dict(farm_id=farm_id, kind=kind, path=relative, filename=path.name,
                sha256=sha256(path), bytes=path.stat().st_size, git_tracked=tracked,
                folder_identifier=path.parent.name, official_metadata=metadata, **info)


def execute_audit(root):
    root = Path(root)
    private = root / 'reports/smartfarmkorea_private'
    cache_path = private / 'official_metadata.json'
    cache = json.loads(cache_path.read_text(encoding='utf-8')) if cache_path.exists() else {}
    hwpx = [p for p in (root / 'docs/data_sources').iterdir() if p.suffix.lower() == '.hwpx' and '정의서' in nfc(p.name)]
    if len(hwpx) != 1:
        raise ValueError('공식 정의서 HWPX 1개를 명확히 지정해야 합니다.')
    codes, schema = definition_tables(hwpx[0])
    farms, summaries, inventory, quality = [], [], [], []
    for i, (folder, pair) in enumerate(discover(root / 'data/smartfarmkorea/raw'), 1):
        farm_id = f'F{i:02d}'
        metadata = metadata_for(folder, cache)
        frames, structures = {}, {}
        for kind, path in pair.items():
            frames[kind], structures[kind] = read_source(path)
            inventory.append(inventory_entry(root, path, structures[kind], farm_id, kind, metadata))
            quality.append(quality_table(frames[kind], kind, farm_id, codes))
        farms.append((farm_id, folder, frames))
        summaries.append(summarize_pair(farm_id, pair, frames, structures, metadata))
    # 기존 조원 CSV는 읽기만 한다. 미확인 환경·생육 결합 자료를 생성하지 않는다.
    team_paths = [p for p in (root / 'data/team_data/model_2').iterdir() if nfc(p.name) == '시설원예_2.csv']
    if len(team_paths) != 1:
        raise ValueError('기존 대조용 CSV를 유일하게 확인할 수 없습니다.')
    team = pd.read_csv(team_paths[0], encoding='utf-8-sig')
    comparison = hyeri_comparison(team, farms, cache)
    json_write(private / 'source_manifest.json', dict(files=inventory,
               definition=dict(path=hwpx[0].relative_to(root).as_posix(), sha256=sha256(hwpx[0]), bytes=hwpx[0].stat().st_size),
               team_source=dict(path=team_paths[0].relative_to(root).as_posix(), sha256=sha256(team_paths[0])),
               official_source_urls=cache.get('source_urls', []), cache_sha256=sha256(cache_path) if cache_path.exists() else None,
               source_csv_18_available=False, actual_format='weekly XLSX 18', permission='미확인'))
    json_write(private / 'hyeri_comparison.json', comparison)
    report = root / 'reports'
    summary = pd.DataFrame(summaries)
    summary.to_csv(report / 'smartfarmkorea_farm_summary.csv', index=False, encoding='utf-8-sig')
    quality = pd.concat(quality, ignore_index=True)
    quality.to_csv(report / 'smartfarmkorea_data_quality.csv', index=False, encoding='utf-8-sig')
    mapping = variable_mapping(farms, summaries, codes)
    mapping.to_csv(report / 'smartfarmkorea_variable_mapping.csv', index=False, encoding='utf-8-sig')
    codes.to_csv(report / 'smartfarmkorea_definition_variables.csv', index=False, encoding='utf-8-sig')
    schema.to_csv(report / 'smartfarmkorea_definition_schema.csv', index=False, encoding='utf-8-sig')
    return summary, quality, mapping, comparison, codes, schema
