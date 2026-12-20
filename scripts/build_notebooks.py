"""분석 노트북 원본 제작 도구. 출력 저장은 execute_notebooks.py가 담당한다."""
from pathlib import Path
import textwrap
import nbformat as nbf

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "notebooks"
OUT.mkdir(exist_ok=True)


def md(text):
    return nbf.v4.new_markdown_cell(textwrap.dedent(text).strip())


def code(text):
    return nbf.v4.new_code_cell(textwrap.dedent(text).strip())


INTRO = """
## 데이터 출처와 해석 원칙

- [농촌진흥청 생산성향상모델](https://adp.rda.go.kr/portal/pub/idc/tomatoModel.do), 완숙토마토·비닐 온실·생육상태별 최적생산량. 사용자 확인에 따른 수작업 CSV 6개이다.
- [데이터 개요](https://adp.rda.go.kr/portal/pub/idc/tomatoData.do)
- 류수현·이혜림·심준용(2024), [모델 개발 논문](https://doi.org/10.22716/sckt.2024.12.3.002). 학회 페이지 초록·서지정보를 확인했으며 PDF 전문 검토는 미완료이다.
- 원본 수집일은 미확인, 출처 검토일은 2026-12-19이다. 웹 동적 표와 CSV 개별 셀의 전수 대조는 미완료이다.
- **127개 행은 기준표 행이다. 독립적인 농가 관측 표본이 아니다.** 일반농가 관측·라벨·모델 성능 데이터는 포함하지 않는다. 기준값은 절대적 최적값이나 정상/부진 정답이 아니다.
"""

SETUP = """
from pathlib import Path
import os, sys, importlib.util

# Colab: Drive에 프로젝트 폴더를 올린 후 True로 바꾼다.
MOUNT_GOOGLE_DRIVE = False
PROJECT_ROOT = None  # 예: Path('/content/drive/MyDrive/smartfarm-data-science')
if MOUNT_GOOGLE_DRIVE:
    from google.colab import drive
    drive.mount('/content/drive')

candidates = ([Path(PROJECT_ROOT)] if PROJECT_ROOT is not None else []) + [
    Path.cwd(), Path.cwd().parent, Path('/content/smartfarm-data-science'),
    Path('/content/drive/MyDrive/smartfarm-data-science')]
ROOT = next((p.resolve() for p in candidates if (p/'src/benchmark.py').is_file() and (p/'data').is_dir()), None)
if ROOT is None:
    raise FileNotFoundError('data/와 src/를 같은 프로젝트 폴더에 업로드하고 PROJECT_ROOT를 지정하세요. README.md 참고.')
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
needed = ['pandas', 'numpy', 'matplotlib']
missing = [p for p in needed if importlib.util.find_spec(p) is None]
if missing:
    raise ImportError(f'누락 패키지 {missing}. 별도 셀에서 %pip install -r "{ROOT / "requirements.txt"}" 실행 후 다시 시작하세요.')
import numpy as np
import pandas as pd
import matplotlib.pyplot as plt
from IPython.display import display, Markdown
from src.benchmark import (preprocess, validate_roundtrip, interval_maxima, quality_report,
    METRICS, STAGES, STAGE_IDS, LABELS, UNITS, GROUP, select_reference, compare_farm, load_processed)
from src.plots import configure_plotting, plot_eda, plot_comparison, save_figures
print('한글 글꼴:', configure_plotting() or '없음: 그래프 축은 영문 키로 대체')
REPORTS = ROOT / 'reports'; REPORTS.mkdir(exist_ok=True)
PROCESSED = ROOT / 'data/processed'; PROCESSED.mkdir(parents=True, exist_ok=True)
DOCS = ROOT / 'docs'; DOCS.mkdir(exist_ok=True)
"""


def write(name, cells):
    notebook = nbf.v4.new_notebook(cells=cells, metadata={
        "kernelspec": {"display_name": "Python 3", "language": "python", "name": "python3"},
        "language_info": {"name": "python"},
        "colab": {"provenance": []}})
    nbf.validate(notebook)
    nbf.write(notebook, OUT / name)


write("01_preprocessing.ipynb", [
    md("# 01. 기준 데이터 전처리와 원자료 대조\n\n목적: 원본을 보존하고 구간·결측·출처를 추적할 수 있는 공통 기준표와 데이터 사전을 만든다."),
    md(INTRO),
    md("## 실행 준비\n\nREADME.md의 Colab 업로드/Drive 경로 설정을 따른다. 아래 셀은 운영체제의 특정 로컬 경로를 사용하지 않는다. 원본 CSV를 덮어쓰지 않고 `data/processed`, `docs`, `reports`에 파생 결과를 저장한다."),
    code(SETUP),
    md("## 방법\n\nUTF-8 BOM·17열·동일 헤더/단위 행을 검사한다. 단위 행을 관측 행에서 제외하고, 원문과 원본 행 번호/해시를 보존한다. 천 단위 쉼표를 제거해 수치화하고 두 범위 변수는 하한·상한을 각각 저장한다. `-`는 NaN이며 보간·0 대체·이상치 삭제는 하지 않는다. 시설 유형은 사용자 확인에 따라 비닐 온실로 추가한다."),
    code("""
    frame, manifest, dictionary = preprocess(ROOT/'data')
    display(manifest.drop(columns=['sha256']))
    print('통합 구조:', frame.shape)
    display(frame[['reference_id','stage','facility_label',*METRICS]].head())
    display(frame.dtypes.rename('dtype').to_frame())
    display(dictionary)
    """),
    md("## 검증과 품질 검토\n\n전처리 후 모든 원문 셀과 수치/구간을 재대조하고 저장 후 다시 읽어 대조한다. 이는 **로컬 CSV와 처리 결과의 대조**이며 원사이트 전사 정확성의 검증은 아니다. IQR 검토는 시기별 4행 이상·IQR>0일 때만 수행한다. 물리적 범위, 주야간 평균, 급액 산술 점검도 검토 플래그로만 남긴다."),
    code("""
    import json
    check = validate_roundtrip(frame, ROOT/'data')
    assert len(frame) == 127
    assert frame.reference_id.is_unique
    assert all(frame[k].le(frame[k.replace('_lower','_upper')]).all()
               for k in ['solar_radiation_lower','outside_temperature_lower'])
    display(pd.DataFrame({'rows':frame.groupby('stage_id').size().reindex(STAGE_IDS)}))
    display(frame[METRICS].isna().sum().rename('missing_cells').to_frame())
    flags = quality_report(frame)
    display(flags.groupby('rule').size().rename('flag_count').to_frame())
    display(flags[flags.rule.eq('temperature_consistency')])
    display(flags.head(20))
    print('검토 플래그는 원값을 변경하지 않습니다.')
    """),
    code("""
    frame.to_csv(PROCESSED/'tomato_benchmark.csv', index=False, encoding='utf-8-sig')
    manifest.to_csv(PROCESSED/'source_manifest.csv', index=False, encoding='utf-8-sig')
    dictionary.to_csv(DOCS/'data_dictionary.csv', index=False, encoding='utf-8-sig')
    maxima = interval_maxima(frame)
    maxima.to_csv(PROCESSED/'interval_max_candidates.csv', index=False, encoding='utf-8-sig')
    flags.to_csv(REPORTS/'quality_flags.csv', index=False, encoding='utf-8-sig')
    reloaded = load_processed(PROCESSED/'tomato_benchmark.csv')
    saved_check = validate_roundtrip(reloaded, ROOT/'data')
    pd.testing.assert_frame_equal(frame, reloaded, check_dtype=False)
    print('메모리 검증:', check, '\\n저장/재읽기 검증:', saved_check)
    result = dict(rows=len(frame), columns=len(frame.columns), original_cells_checked=check['original_cells_checked'],
                  missing_cells=int(frame[METRICS].isna().sum().sum()),
                  duplicate_payload_rows=int(frame.duplicated([*GROUP,*METRICS], keep=False).sum()),
                  condition_rectangles=len(frame[GROUP].drop_duplicates()),
                  maximum_candidate_rows=len(maxima), local_source_roundtrip='passed', saved_csv_roundtrip='passed',
                  website_cell_audit='not_completed', paper_full_text='not_verified')
    (REPORTS/'preprocessing_validation.json').write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding='utf-8')
    # Markdown 데이터 사전도 같은 스키마에서 생성한다.
    text = '# 데이터 사전\\n\\n원자료 문자열은 raw_ 열에 보존한다. 시설 정보는 사용자 확인에 근거한다.\\n\\n'
    text += '| 변수 | 원 변수명 | 원 단위 | 표시 단위 | 자료형 | 의미/미확인 사항 |\\n|---|---|---|---|---|---|\\n'
    for _, row in dictionary.iterrows():
        text += '| ' + ' | '.join(str(row[k]).replace('|','/') for k in ['variable','original_name','original_unit','display_unit','dtype','note']) + ' |\\n'
    text += '\\n결측 처리: 수치 NaN, 원문 결측 기호 유지. 농가·구역 ID와 관측시각은 원자료에 없으므로 생성하지 않는다.\\n'
    (DOCS/'data_dictionary.md').write_text(text, encoding='utf-8')
    """),
    md("## 결과 해석 및 한계\n\n6개 파일 127행을 삭제·복제 없이 통합한다. 생육 초기 1행의 생육·급액 결측은 비교 불가로 남는다. 생산량 집계 기간 및 급액량 단위/대상은 미확인이며 확정하지 않는다. 급액 산술 불일치는 평균의 집계 방식으로도 생길 수 있다. 플래그 수는 오류 개수나 부진 농가 수가 아니다. 자세한 출처·한계는 `docs/sources_and_limitations.md`에 기록했다."),
])

write("02_benchmark_eda.ipynb", [
    md("# 02. 기준표 탐색적 데이터 분석\n\n목적: 시기별 기준표의 구성·결측·수치 분포·외부 조건 범위와 탐색적 관계를 설명한다. 학습/검증 데이터 분리나 머신러닝 학습은 수행하지 않는다."),
    md(INTRO), code(SETUP),
    code("""
    frame, manifest, dictionary = preprocess(ROOT/'data')
    print(validate_roundtrip(frame, ROOT/'data'))
    display(frame.dtypes.rename('dtype').to_frame())
    counts = frame.groupby('stage_id').size().reindex(STAGE_IDS).rename('reference_rows')
    missing = frame[METRICS].isna().sum().rename('missing_cells').to_frame()
    missing['missing_percent'] = missing.missing_cells/len(frame)*100
    stats = frame[METRICS].describe().T
    stage_stats = frame.groupby('stage_id')[METRICS].agg(['count','mean','median','min','max']).reindex(STAGE_IDS)
    pairs = frame.groupby([*GROUP]).size().rename('rows').reset_index()
    maxima = interval_maxima(frame)
    yield_stage = frame.groupby('stage_id')['yield'].agg(['count','min','median','max']).reindex(STAGE_IDS)
    display(counts.to_frame()); display(missing); display(stats); display(stage_stats); display(yield_stage); display(pairs)
    counts.to_csv(REPORTS/'stage_counts.csv', encoding='utf-8-sig')
    missing.to_csv(REPORTS/'missing_summary.csv', encoding='utf-8-sig')
    stats.to_csv(REPORTS/'descriptive_statistics.csv', encoding='utf-8-sig')
    stage_stats.to_csv(REPORTS/'stage_statistics.csv', encoding='utf-8-sig')
    pairs.to_csv(REPORTS/'interval_distribution.csv', index=False, encoding='utf-8-sig')
    yield_stage.to_csv(REPORTS/'stage_yield_summary.csv', encoding='utf-8-sig')
    """),
    md("## 시각화 방법과 주의사항\n\n행 수 막대그래프, 결측 히트맵, 시기별 중앙값과 표 내 최솟값~최댓값 선그래프, 생산량 상자그림과 전체 점, 외부 조건 사각 구간 분포, 산점도, Spearman 히트맵, 구간별 최대 후보 산점도를 표시한다. 최솟값~최댓값은 적정 범위가 아니다."),
    code("""
    figures = plot_eda(frame)
    save_figures(figures, REPORTS/'figures')
    for name, fig in figures.items():
        print(name); display(fig); plt.close(fig)
    """),
    md("## 주요 환경·생육·생산량의 탐색적 관계\n\n아래 상관은 기준표의 순위 관계로 계절·외부 조건·선택 구조의 영향을 포함한다. 인과효과, 농가 모집단의 상관, 머신러닝 성능의 근거가 아니다. p값·회귀모델·생산량 증가 보장은 제시하지 않는다. 결측은 쌍별로 제외하며 유효한 쌍 수도 기록한다."),
    code("""
    corr = frame[METRICS].corr(method='spearman', min_periods=3)
    present = frame[METRICS].notna().astype(int)
    pair_counts = present.T.dot(present)
    display(corr); display(pair_counts)
    corr.to_csv(REPORTS/'spearman_reference_only.csv', encoding='utf-8-sig')
    pair_counts.to_csv(REPORTS/'correlation_pair_counts.csv', encoding='utf-8-sig')
    # 시기가 섞인 상관의 한계를 검토하도록 시기 내 상관도 기록한다(초기 1행 제외).
    within = []
    for sid in STAGE_IDS:
        part = frame[frame.stage_id.eq(sid)]
        if len(part) >= 3:
            c = part[METRICS].corr(method='spearman', min_periods=3)
            within.append(c.assign(stage_id=sid).rename_axis('variable').reset_index())
    pd.concat(within, ignore_index=True).to_csv(REPORTS/'spearman_within_stage.csv', index=False, encoding='utf-8-sig')
    """),
    code("""
    day_stats = frame.groupby('stage_id')[['daily_temperature','day_humidity','co2']].median().reindex(STAGE_IDS)
    lines = ['# EDA 주요 결과', '', '이 결과는 기준표의 기술통계이며 실제 농가의 성능·인과 효과가 아니다.', '',
             '## 시기별 행 수/생산량 (kg/3.3m², 집계 기간 미확인)', '', '```', yield_stage.to_string(), '```', '',
             '## 시기별 환경 중앙값 (전체 기준 행; 권장 설정 평균 아님)', '', '```', day_stats.to_string(), '```', '',
             '## 결측 셀', '', '```', missing.to_string(), '```', '',
             f'외부 환경 사각 구간 {len(pairs)}개, 구간 최대 생산량 후보 {len(maxima)}행(동률 유지).',
             '시기별 외부 환경 구간 수: '+str(pairs.groupby('stage_id').size().reindex(STAGE_IDS).to_dict()), '',
             '전체 기준값 분포와 구간별 최대 후보를 구분했다. 초기 1행은 분포 추정에 부족하다.',
             '표에 없는 환경 조합은 관측되지 않은 실제 농가라는 뜻이 아니라 비교 기준 미제공 상태다.',
             '시기별 행 수·구간 수가 달라 전체 평균/상관은 농가 모집단 통계가 아니다.',
             '일일 평균온도 중앙값은 초기 25.50℃, 1~2월 16.85℃, 7~8월 24.80℃이다. 같은 농가의 계절 변화가 아니라 시기별 기준표 요약이다.',
             '생산량 기준값 전체 범위는 0.3~5.3 kg/3.3m²이며 집계 기간 미확인으로 월간/주간 수량이라고 해석하지 않는다.',
             '급액 1회량은 9행 결측으로 가장 많다. 초기 생육/급액은 비교 가능한 값 자체가 없다.',
             '기온·습도 등 변화는 기준표 구성의 차이이며 실제 농가의 시간적 변화나 최적 관리 효과가 아니다.',
             '품질 플래그 및 미확인 의미는 docs/sources_and_limitations.md와 reports/quality_flags.csv 참조.']
    summary = '\\n'.join(lines)
    (REPORTS/'eda_summary.md').write_text(summary, encoding='utf-8')
    display(Markdown(summary))
    assert counts.sum() == len(frame)
    assert int(missing.missing_cells.sum()) == 26
    assert (pair_counts.to_numpy() <= len(frame)).all()
    print('EDA 집계 검산 통과. 실제 농가 분석·모델 성능 검증은 수행하지 않음.')
    """),
    md("## 한계와 검증\n\n전체 기준 행/구간별 최대 후보를 구분하고, 행 수·결측 수·상관의 유효 쌍 수를 검산했다. 구간 중간값을 농가 관측치로 만들지 않았다. 연결선의 시기는 연속 시계열이 아니며 min-max 음영은 적정 범위·신뢰구간이 아니다. 미래 실제 농가 데이터는 별도의 EDA와 데이터 의존성을 고려한 검증이 필요하다."),
])

write("03_reference_comparison.ipynb", [
    md("# 03. 비교 기준 선택과 환경 비교 기능\n\n목적: 향후 웹서비스에서 재사용할 검색·선정·편차·상태 처리를 검증한다. **아래 모든 입력은 알고리즘 테스트이며 실제 농가 데이터가 아니다.**"),
    md(INTRO), code(SETUP),
    md("## 선정 규칙\n\n1. 생육 시기·시설 일치 → 2. 두 환경 구간 양끝 포함 검색 → 3. 동일 구간 생산량 최대 행 → 4. 동률·경계 중복 모두 보존. 매칭 없음은 비교 불가이며 최근접/외삽을 적용하지 않는다. 경계 중복에서는 구간마다 최대 후보를 유지하고 자동으로 하나를 고르지 않는다."),
    code("""
    frame, _, _ = preprocess(ROOT/'data')
    test_cases = [
        ('일반 구간 검색 테스트', 'mid_01_02', 1400, 5),
        ('경계 중복 테스트', 'mid_11_12', 1110, 11.2),
        ('비교 불가 테스트', 'early', 9000, 25),
        ('입력 누락 테스트', 'early', None, 25),
    ]
    for title, stage, solar, outside in test_cases:
        result = select_reference(frame, stage, solar, outside)
        print('알고리즘 테스트:', title, result.status, result.message,
              '| 매칭 행:',len(result.matched),'| 구간:',result.interval_count,'| 단일 ID:',result.selected_id)
        display(result.candidates[['reference_id','stage',*GROUP[2:],'yield']])
    """),
    md("## 알고리즘 테스트용 비교 입력\n\n기준표에서 얻은 값과 작은 변화값을 사용해 산술을 검증한다. 실제 농가 자료가 아니며 일반농가 현황/개선 효과를 나타내지 않는다. 여기서 단위와 집계 의미를 같다고 가정하는 것은 테스트 전용이다. 실제 농가 입력에서는 원자료 의미 확인이 필요하다. 미확인 항목은 비교 보류, NaN은 결측이며 0 편차가 아니다."),
    code("""
    selected = select_reference(frame, 'mid_01_02', 1400, 5)
    ref = selected.candidates.iloc[0]
    TEST_ONLY_CURRENT = {
        'daily_temperature': float(ref.daily_temperature)+.5,
        'night_temperature': float(ref.night_temperature)-.5,
        'day_humidity': float(ref.day_humidity)+2,
        'co2': float(ref.co2)+20,
    }
    comparison = compare_farm(frame, selected, TEST_ONLY_CURRENT, units=UNITS,
                              confirmed_variables=TEST_ONLY_CURRENT)
    print('알고리즘 검증용 테스트 입력 / 실제 농가 아님:', TEST_ONLY_CURRENT)
    display(comparison)
    flags = quality_report(frame)
    print('선정 후보의 품질 검토 플래그 (원값 보존):')
    display(flags[flags.reference_id.isin(selected.candidates.reference_id)])
    fig = plot_comparison(comparison, input_kind='알고리즘 검증용 테스트 입력')
    test_dir = REPORTS/'algorithm_tests'; test_dir.mkdir(exist_ok=True)
    fig.savefig(test_dir/'test_only_comparison.png', bbox_inches='tight')
    display(fig); plt.close(fig)
    comparison.to_csv(test_dir/'test_only_comparison.csv', index=False, encoding='utf-8-sig')
    # 단위만 일치하고 집계 정의 미확인인 경우: 편차를 계산하지 않는다.
    pending = compare_farm(frame, selected, TEST_ONLY_CURRENT, units=UNITS)
    assert pending.difference.isna().all()
    display(pending[pending.variable.isin(TEST_ONLY_CURRENT)])
    """),
    md("## 정규화 선택 이유\n\n원 단위 차이 `현재-기준`과 `(현재-기준)/동일 시기 기준표 IQR`을 병기한다. 온도·pH 등에 일괄 백분율을 적용하지 않는다. IQR은 허용오차나 최적 범위가 아니며 위험/관리 우선순위 점수가 아니다. IQR이 0/결측이면 정규화하지 않는다. 표에는 원 값과 단위·누락 상태를 모두 남기고 그래프에 없는 항목을 0으로 보이지 않게 한다."),
    md("## 자동 검증\n\n원본 전수 셀 대조, 실제 모든 구간 중간점, 실제 모든 구간 모서리, 동률용 최소 fixture, 음수 외기기온·결측·숫자 오류·시설 오류·범위 밖·IQR 0·단위 및 의미 미확인·후보별 결과 보존을 검사한다. 동률 fixture는 테스트 메모리에서만 복제하며 분석/학습 데이터로 저장하지 않는다."),
    code("""
    import unittest, io
    suite = unittest.defaultTestLoader.discover(str(ROOT/'tests'), pattern='test_*.py', top_level_dir=str(ROOT))
    buffer = io.StringIO()
    test_result = unittest.TextTestRunner(stream=buffer, verbosity=2).run(suite)
    log = buffer.getvalue()
    print(log)
    (REPORTS/'algorithm_tests'/'unittest_results.txt').write_text(log, encoding='utf-8')
    assert test_result.wasSuccessful(), '테스트 실패: 위 로그 확인'
    print('기능 검증 통과. 실제 농가 검증·머신러닝 성능 평가·재배 처방 검증과 구분합니다.')
    """),
    md("## 결과 해석·한계·다음 단계\n\n검색 실패와 모호성을 숨기지 않고 후보별 결과를 제공한다. 현재는 실제 농가 자료가 없어 실제 비교 결과를 제시하지 않는다. 생산량 집계 기간/급액 단위 등 의미를 확인하고 실제 농가 데이터를 확보한 뒤, 해당 변수의 단위·기간·측정 정의를 대조해 비교를 실행해야 한다. 이후 웹 화면을 연결하며 모델은 조원 제공 결과와 입력 계약을 확인한 후 통합한다."),
])
print("노트북 3개 제작 완료 (아직 실행 전)")
