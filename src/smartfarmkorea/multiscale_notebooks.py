"""관측값/그림이 출력되는 노트북은 기존 Git 제외 폴더에 생성한다."""
from pathlib import Path
import nbformat as nbf

CONFIG='''from pathlib import Path
import sys, os, tempfile
MOUNT_GOOGLE_DRIVE = False
if MOUNT_GOOGLE_DRIVE:
    from google.colab import drive
    drive.mount('/content/drive')
PROJECT_ROOT = Path('/content/drive/MyDrive/smartfarm-data-science') if MOUNT_GOOGLE_DRIVE else None
if PROJECT_ROOT is None:
    PROJECT_ROOT = next((p for p in [Path.cwd(), *Path.cwd().parents] if (p/'src/smartfarmkorea/multiscale.py').exists()), None)
if PROJECT_ROOT is None:
    raise FileNotFoundError('프로젝트 루트를 지정하세요.')
sys.path.insert(0, str(PROJECT_ROOT))
cache = tempfile.TemporaryDirectory(prefix='farm-analysis-font-')
os.environ['MPLCONFIGDIR'] = cache.name
PRIVATE = PROJECT_ROOT/'reports/smartfarmkorea_private/multiscale_5_4C'
from src.smartfarmkorea.audit import sha256
protected = [p for d in ('data','models','notebooks/team_models') for p in (PROJECT_ROOT/d).rglob('*') if p.is_file()]
before = {p:sha256(p) for p in protected}
print('실제 농가 분석: 개별 값/그림을 포함하므로 이 노트북은 비공개 Git 제외 경로에 저장합니다.')'''


def create_notebooks(root,private):
    private=Path(private); folder=private/'notebooks';folder.mkdir(parents=True,exist_ok=True)
    paths=[]
    definitions=[('06_multiscale_validation.ipynb',[
        nbf.v4.new_markdown_cell('''# 06. 다중 시간 단위 검증과 연구 기간 통합
목적: 실제 시간/일/주 내보내기의 집계 후보를 비교하고 공식 정의와 연구 가정을 구분한다.
출처: 스마트팜코리아 2024 토마토9농가 XLSX36개, 공식 HWPX, 5-4A/B 출처/검증 기록.
농가별 연구 기간은 조사 당일을 제외한 이전7일, 1일/14일을 민감도로 사용한다. 시간대/시간 라벨 구간은 연구 가정이다. 모델 학습/추론·수확량 성능 계산은 하지 않는다.
Colab: 권한을 확인한 원본/비공개 캐시와src·reports매핑·models메타데이터를 같은 구조로 준비하고 필요하면 `%pip install -r /content/drive/MyDrive/smartfarm-data-science/requirements-data-audit.txt` 후 아래 설정을 바꾼다. 실제 Colab 직접 실행은 미검증이다.'''),
        nbf.v4.new_code_cell(CONFIG),
        nbf.v4.new_markdown_cell('''## 감사·집계·통합 재현
모든9농가의 시간·일·주 집계 후보를 계산한다. 비닐8곳만1/7/14일 과거 기간으로 통합하고 유리는 별도 관리한다. 원본/빈값/0은 보존한다. 같은 주차의 실제 의미를 확정하지 않는다. 실행에는 몇 분이 걸릴 수 있다.'''),
        nbf.v4.new_code_cell('''from src.smartfarmkorea.multiscale_workflow import run_analysis
result = run_analysis(PROJECT_ROOT, PRIVATE/'notebook_run', create_plots=False)
print({k:result[k] for k in ('hourly_records','daily_records','primary_7d_rows','hourly_daily_mean_weighted_rounding_match','official_integrated_rows')})'''),
        nbf.v4.new_markdown_cell('''## 실행 결과와 해석
집계 오차/일치율은 제공 내보내기의 수치 재현이며 센서 정확도나 수확량 모델 성능이 아니다. 양쪽 결측은 일치율 분모에서 제외한다. 주차 경계 후보의 동률을 보존하며 숫자가 가까워도 공식 방식이라고 확정하지 않는다.'''),
        nbf.v4.new_code_cell('''import pandas as pd
from IPython.display import display
comparison = pd.read_csv(PRIVATE/'notebook_run/aggregation_method_comparison.csv')
display(comparison.groupby(['route','method']).agg(variable_comparisons=('variable','count'), average_coverage=('value_comparison_coverage','mean'), average_rounding_match=('within_rounding_tolerance_rate','mean')))
display(pd.read_csv(PRIVATE/'notebook_run/research_integration_summary.csv'))
display(pd.read_csv(PRIVATE/'notebook_run/supply_counter_diagnostics.csv'))'''),
        nbf.v4.new_markdown_cell('''## 한계와 검증
0의 의미·급액 단위/대상·누적 초기화·센서 원시 가중치·실제 자료 이용가능시각·완숙 품종/생육 시기는 미확인이다. 현재 연구 기간은 원 시각의 조사 이후 환경을 제외하지만 실시간 제공 지연까지 검증한 것은 아니다. 원본과 모델 해시를 대조하고 서비스 허용false를 유지한다.'''),
        nbf.v4.new_code_cell('''assert before == {p:sha256(p) for p in protected}
assert result['primary_7d_rows'] > 0 and result['official_integrated_rows'] == 0
assert not result['service_use_allowed'] and not result['models_retrained']
print('연구 통합·원본/모델 보존 검증 통과. 공식 통합/현장 성능 검증은 아님.')''')]),
      ('07_actual_farm_eda.ipynb',[
        nbf.v4.new_markdown_cell('''# 07. 실제 농가 환경·생육 EDA
목적: 시간/일/주 환경·생육, 공급/배액, 분포/결측, 농가 내 탐색적 상관과 비닐8농가 특성을 살펴본다.
출처와 준비: 06과 동일한 스마트팜코리아 실제 자료/정의서/5-4A 맥락. 데이터와 그림은 개별 농가 값이므로 이 실행 결과를 공개 저장소에 올리지 않는다. 기간/유효 관측/단위 한계는 docs/farm_data_processing_guide.md를 따른다. 06 실행과 독립적으로 실행할 수 있다.'''),
        nbf.v4.new_code_cell(CONFIG),
        nbf.v4.new_code_cell('''from src.smartfarmkorea.multiscale import load_multiscale
from src.smartfarmkorea.farm_analysis import ResearchWindow, integrate_window, correlations
from src.smartfarmkorea.farm_plots import plot_farm, plot_cohort
bundles, inventory, timing, quality, codes = load_multiscale(PROJECT_ROOT)
plots = PRIVATE/'notebook_eda'
figures = []
for fid,bundle in bundles.items():
    corr = None
    if bundle['facility'] == 'plastic':
        joined = integrate_window(bundle, ResearchWindow(7))
        _,corr,_ = correlations(joined['data'],fid)
    figures += plot_farm(bundle, plots/('glass' if bundle['facility']=='glass' else 'plastic')/fid, corr)
figures += plot_cohort(bundles, plots/'cohort')
print('생성한 그림 수:',len(figures))'''),
        nbf.v4.new_markdown_cell('''## 시간별/일별/주별 변화·생육·급배액·상관
다른 단위는 분리된 축을 사용하며 누락 시각은 선의 공백으로 표시한다. 아래는 사이트 두 번째 농가(가명F03)와 비닐 코호트의 실제 분석 그림이다. 단위 미기재/장기 센서 결측과 연구 시계 가정을 함께 해석한다.'''),
        nbf.v4.new_code_cell('''from IPython.display import display, Image
for name in ('hourly_environment.png','daily_environment.png','weekly_environment.png','growth_by_survey_week.png','monthly_missingness.png','supply_drainage_records.png','environment_growth_correlation.png'):
    display(Image(filename=str(plots/'plastic/F03'/name)))
display(Image(filename=str(plots/'cohort/plastic_farm_descriptive_comparison.png')))'''),
        nbf.v4.new_markdown_cell('''## 해석·한계·검증
센서별0/결측과 계절/품종/시설·측정 기간이 다르다. 반복 관측과 중첩 연구 기간은 독립 표본이 아니며, 상관계수를 인과효과나 수확량 관련성으로 해석하지 않는다. p값/수확량 성능/정상·부진/병해 판정을 만들지 않는다. 원자료와 모델 가중치는 보존하며 실제 Colab·현장 성능 검증은 미검증이다.'''),
        nbf.v4.new_code_cell('''assert before == {p:sha256(p) for p in protected}
assert len(figures)>0 and all(Path(p).is_file() for p in figures)
print('실제 자료 EDA 그림 생성 및 원본/모델 해시 검증 통과')''')])]
    for name,cells in definitions:
        path=folder/name
        if not path.exists():
            nb=nbf.v4.new_notebook(cells=cells)
            nb.metadata.kernelspec=dict(display_name='Python 3',language='python',name='python3')
            nbf.validate(nb);nbf.write(nb,path)
        paths.append(path)
    return paths
