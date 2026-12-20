"""5-5 저장된 연구 결과 조회 화면. 농가별 추론과 모델 역직렬화는 제공하지 않는다."""
import json
from pathlib import Path

import pandas as pd
import streamlit as st

from .benchmark import LABELS
from .factor_research import (load_research, effect_figure, statistics_table, download_csv,
                              number_text, fixed_text, interval_text, review_text, farm_context,
                              farm_difference_display)


def render_factor_research(root, frame, go_to):
    st.title('수확량 영향 요인 분석')
    st.caption('농촌진흥청 기준표 기반 · 승현님의 환경 요인 회귀분석 연구 결과')
    result = load_research(root)
    if not result.ready:
        st.error(result.message)
        st.info('연구 결과 조회를 보류합니다. 농가 입력 및 기존 기준 비교 기능은 계속 사용할 수 있습니다.')
        return
    analysis, meta = result.analysis, result.metadata
    st.info('연구 결과 조회 가능 · 개별 농가의 수확량 추론·재배 처방은 제공하지 않습니다.')
    st.caption('동일한 생육 시기·누적일사량·외기기온 조건 구간 안의 통계적 관계입니다. 인과관계가 아니며 실제 농가 외부 검증은 미완료입니다.')
    for columns in [list(zip(st.columns(2), [('분석 행 수', str(analysis['analysis_rows'])+'행'),
                                            ('분석 환경 조건 구간 수', str(analysis['analysis_cells'])+'개')])),
                    list(zip(st.columns(2), [('within R²', f"{analysis['within_r2']:.4f}"),
                                            ('LOCO R²', f"{analysis['loco']['within_r2']:.4f}")]))]:
        for col, (label, value) in columns:
            help_text = {'within R²':'동일 환경 조건 구간 내 설명력입니다.',
                         'LOCO R²':'환경 조건 구간을 하나씩 보류한 구간 단위 검증 결과입니다.'}.get(label)
            col.metric(label, value, help=help_text)
            if help_text:
                col.caption(help_text)
    st.caption(f"전체 기준표 {analysis['source_rows']}행·{analysis['source_cells']}구간 중 최종 조건 내 분석 "
               f"{analysis['analysis_rows']}행·{analysis['analysis_cells']}구간입니다. 행 수는 농가 수가 아닙니다. "
               'R²와 LOCO는 기준표 내부 검증 결과이며 실제 농가 예측 정확도가 아닙니다.')
    st.subheader('환경 요인과 생산량의 조건 내 관계')
    if frame is not None:
        with st.expander('최종 보고서 · 동일 조건 내 상위/하위 기준 그룹'):
            keys=['stage_id','solar_radiation_lower','solar_radiation_upper','outside_temperature_lower','outside_temperature_upper']
            complete=frame.dropna(subset=['yield','day_temperature','night_temperature','day_humidity','co2','irrigation_ec','irrigation_ph','irrigation_count'])
            grouped=complete.groupby(keys)['yield']
            repeated=grouped.transform('count').gt(1)
            upper=complete[repeated&complete['yield'].eq(grouped.transform('max'))]
            lower=complete[repeated&complete['yield'].eq(grouped.transform('min'))]
            st.dataframe(pd.DataFrame([{'항목':LABELS[k],'상위 그룹 평균':upper[k].mean(),'하위 그룹 평균':lower[k].mean()} for k in ['irrigation_count','day_humidity']]),hide_index=True,width='stretch')
            st.caption('비교 상대가 있는 조건 칸의 관측된 기준 행 평균입니다. 동률은 모두 보존합니다. 그룹 평균의 특징이며 증감 처방·인과효과가 아닙니다.')
    sort_absolute = st.toggle('효과 절댓값 순으로 정렬', value=True, key='factor_sort_absolute')
    st.plotly_chart(effect_figure(analysis, sort_absolute=sort_absolute), width='stretch',
                    key='factor_effect_chart', config={'displaylogo': False})
    st.caption('막대는 조건 내 1SD 효과, 선분은 같은 척도의 부트스트랩 95% 신뢰구간입니다. '
               '생산량의 집계 기간은 미확인입니다. 절댓값은 관리 우선순위가 아니며 '
               '양의 관계는 증가 권고, 음의 관계는 감소 권고를 뜻하지 않습니다.')

    with st.expander('통계 분석표 및 CSV 다운로드'):
        table = statistics_table(analysis)
        shown = table.copy()
        shown['연구 해석 분류']=[
            '유의' if r['p_value'] is not None and r['p_value']<.05 and r['ci95_lower'] is not None and r['ci95_upper'] is not None and r['ci95_lower']*r['ci95_upper']>0
            else '경향' if r['p_value'] is not None and r['p_value']<.1 else '불분명'
            for r in analysis['within_coefficients']]
        for col in ('회귀계수(표준화)', '1SD 효과', '1SD 크기(원 단위)', '표준오차(군집)',
                    'p값(군집)', '95% CI 하한(부트스트랩)', '95% CI 상한(부트스트랩)', 'VIF'):
            shown[col] = shown[col].map(lambda v: number_text(None if pd.isna(v) else v))
        st.dataframe(shown, hide_index=True, width='stretch')
        st.download_button('통계 분석표 CSV 다운로드', data=download_csv(analysis),
            file_name='environmental_factor_research_statistics.csv', mime='text/csv', key='factor_csv')
        st.caption('저장된 회귀계수 자체가 1SD당 효과이므로 두 열은 동일합니다. SD를 다시 곱하지 않습니다. '
                   '표준오차·p값은 조건 군집 방식, 신뢰구간은 조건 부트스트랩 방식으로 계산되어 판단이 다를 수 있습니다. '
                   'CSV는 표시 반올림 전 정밀도를 보존하며 농가 입력값을 포함하지 않습니다.')

    st.subheader('변수별 상세 확인')
    rows = {r['variable']: r for r in analysis['within_coefficients']}
    key = st.selectbox('환경 변수 선택', list(rows), format_func=lambda k: rows[k]['original_name'], key='factor_variable')
    row = rows[key]
    with st.container(border=True):
        st.markdown(f"**기준표 전체 연구 결과 · {row['original_name']} ({row['input_unit']})**")
        st.write('1SD 효과 추정값 · '+fixed_text(row['coefficient'], signed=True)+' kg/3.3㎡')
        sd_unit = '%p' if key == 'day_humidity' else row['input_unit']
        st.write('조건 내 1SD 크기 · '+fixed_text(row['one_sd'])+' '+sd_unit)
        st.write('부트스트랩 95% 신뢰구간 · '+interval_text(row, decimals=3)+' kg/3.3㎡ (동일 1SD 척도)')
        st.caption(review_text(row))
    record = st.session_state.get('farm_record')
    with st.container(border=True):
        st.markdown('**현재 적용 농가의 참고 기준 편차 · 연구 계수와 별개 정보**')
        if record is not None:
            st.write(f'{record.label} · {record.input_kind}')
        detail = farm_context(frame, record, key, candidate_id=st.session_state.get('chosen_reference_id'),
            confirmed_variables=st.session_state.get('confirmed_variables', []),
            units_confirmed=st.session_state.get('units_confirmed', False))
        st.write(f"현재값 · {detail['current']}")
        st.write(f"농촌진흥청 참고 기준 · {detail['reference']}")
        difference, status = farm_difference_display(detail, key)
        st.write(f"차이(현재−기준) · {difference}")
        st.caption(status)
        if detail['chosen'] is not None:
            st.caption('현재 비교 기준 · '+detail['chosen'])
        st.caption('확인된 단위·집계 정의에 한해 공통 비교 함수로 계산합니다. 계수에 편차를 곱해 수확량 증감이나 처방을 만들지 않습니다.')
        st.button('농가 데이터 입력으로 이동', key='factor_input', on_click=go_to, args=('농가 데이터 입력',))
        st.button('참고 기준 및 상세 비교 보기', key='factor_comparison', on_click=go_to, args=('우수농가 환경 비교',))

    with st.expander('분석 방법·검증·민감도 및 한계'):
        st.markdown('**조건 내 분석과 LOCO**')
        st.write(meta['algorithm'])
        st.write(analysis['loco']['interpretation'])
        st.write('LOCO 보류 조건 구간 수 · '+str(analysis['loco']['held_out_cells']))
        st.caption('조건 평균을 제거한 변수의 SD(ddof=1)를 사용한 표준화 계수입니다. '
                   '단위가 서로 다른 원 변수의 회귀계수를 그대로 섞은 그래프가 아닙니다. 생산량의 집계 기간은 미확인입니다.')
        st.write(analysis['methodology']['covariance'])
        st.markdown('**다중공선성(VIF)**')
        vif = pd.DataFrame(analysis['vif']).rename(columns={'variable':'환경 변수', 'value':'VIF'})
        vif['환경 변수'] = vif['환경 변수'].map(lambda k: LABELS.get(k, k))
        st.dataframe(vif, hide_index=True, width='stretch')
        st.markdown('**민감도 분석 · 기존 저장 결과**')
        st.dataframe(pd.DataFrame([{'실험': s['name'], '분석 행': s['rows'], '조건 구간': s['cells'],
                                    'within R²': s['within_r2']} for s in analysis['sensitivity']]),
                     hide_index=True, width='stretch')
        sensitivity = pd.DataFrame([{'실험': s['name'], '환경 변수': r['original_name'],
            '표준화 계수': number_text(r['coefficient']), 'p값': number_text(r['p_value'])}
            for s in analysis['sensitivity'] for r in s['coefficients']])
        st.dataframe(sensitivity, hide_index=True, width='stretch')
        st.markdown('**외부 환경 조건 회귀 · 조건 내 효과와 별도 분석**')
        external = pd.DataFrame(analysis['external_coefficients']).rename(columns={
            'term':'항', 'coefficient':'계수', 'standard_error':'표준오차', 'p_value':'p값',
            'ci95_lower':'95% CI 하한', 'ci95_upper':'95% CI 상한', 'coefficient_unit':'계수 단위',
            'one_sd':'1SD 크기', 'input_unit':'입력 단위', 'ci_method':'구간 방법', 'ci_degrees_of_freedom':'자유도'})
        # 수치와 결측 상태 문자열이 섞이지 않도록 표시용 표에서만 정형화한다.
        for column in external:
            external[column] = external[column].map(lambda v: '미확인' if pd.isna(v) else
                number_text(v) if isinstance(v, (int, float)) else str(v))
        st.dataframe(external, hide_index=True, width='stretch')
        st.caption(analysis['methodology']['external_ci'])
        st.markdown('**출처·버전·적용 한계**')
        st.write(meta['provenance']['data_source'])
        st.link_button('농촌진흥청 생산성향상모델 원출처', meta['provenance']['data_source_url'])
        st.caption(f"모델 식별자 {meta['model_id']} · 버전 {meta['model_version']} · 담당 {meta['owner']} · 상태 {meta['status']}")
        st.caption('service_use_allowed=false · farm_inference=false · 등록된 내부 JSON/CSV만 읽으며 학습·추론은 실행하지 않습니다.')
        for limitation in analysis['limitations']:
            st.write('• '+limitation)
        st.write('미확인 사항 · '+' / '.join(meta['unknowns']))
        st.caption('p값만으로 관리 중요도를 판정하지 않습니다. 신뢰구간의 0 포함 여부도 농가 정상/부진이나 농업적 적정 범위를 뜻하지 않습니다.')

    with st.expander('실제 농가 자료의 활용 범위'):
        # 공개 검증 보고서의 규모만 읽는다. private 산출물/식별키/관측 행은 로드하지 않는다.
        try:
            summary = json.loads((Path(root)/'reports/smartfarmkorea_multiscale_execution.json').read_text(encoding='utf-8'))['summary']
            st.write(f"별도 스마트팜코리아 연구: 비닐 온실 {int(summary['plastic_farms'])}곳 · "
                     f"연구용 통합 {int(summary['primary_7d_rows'])}개 조사행 · EDA 그림 {int(summary['figures'])}개")
        except (OSError, ValueError, KeyError, TypeError):
            st.caption('별도 실제 농가 연구의 규모 요약은 현재 확인할 수 없습니다.')
        st.caption('이 연구 결과는 실제 농가 자료로 재적합한 결과가 아닙니다. 실제 수확량 정답이 없어 외부 예측 성능은 평가하지 않았습니다. '
                   '이 화면에서 개별 농가의 원시 기록·식별정보를 자동으로 열거나 공개하지 않습니다.')
