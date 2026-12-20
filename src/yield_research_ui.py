"""5-6 테스트 전용 수확량 연구 페이지. 적용 농가와 테스트 초안/결과를 분리한다."""
from dataclasses import asdict
import json

import pandas as pd
import plotly.graph_objects as go
import streamlit as st

from .benchmark import LABELS
from .factor_research import fixed_text
from .yield_research import (FEATURES, ASSUMPTION, load_yield_bundle, runtime_status, prepare_test_input,
    input_domain, predict_research_test, training_statistics, distribution_figures, evaluation_table, farm_readiness)


def _remember_test():
    keys = [*['yield_test_'+k for k in FEATURES], 'yield_test_height_unit', 'yield_test_assumption']
    st.session_state['yield_test_draft'] = {k:st.session_state.get(k) for k in keys}
    st.session_state.pop('yield_test_result',None)


def _reset_test():
    for key in [*['yield_test_'+k for k in FEATURES], 'yield_test_height_unit', 'yield_test_assumption']:
        st.session_state.pop(key,None)
    st.session_state.pop('yield_test_draft',None)
    st.session_state.pop('yield_test_result',None)


def render_yield_research(root, go_to):
    from .research_flow_ui import yield_main
    return yield_main(root,go_to)
    from .final_studies_ui import weekly_panel
    weekly_panel(root)
    st.title('수확량 예측')
    st.caption('혜리님의 3변수 선형회귀 · 저장된 연구 결과 및 테스트 전용 시연')
    bundle = load_yield_bundle(root)
    if not bundle.ready:
        st.error(bundle.message)
        st.info('모델 생성기를 자동 실행하지 않습니다. 다른 메뉴의 입력·기준 비교는 계속 사용할 수 있습니다.')
        return
    meta, evaluation = bundle.metadata,bundle.evaluation
    runtime_ready, runtime_message = runtime_status(bundle)
    st.info('연구용 테스트 전용 · 실제 농가 추론 제한 · service_use_allowed=false')
    cols = st.columns(2)
    cols[0].metric('학습 기준표 행 수',str(meta['data']['rows'])+'행')
    cols[1].metric('입력 변수 수',str(len(FEATURES))+'개')
    cols = st.columns(2)
    metrics = evaluation['random_kfold']['pooled']
    cols[0].metric('MAE · 기준표 무작위 CV',f"{metrics['mae']:.6f}",help='kg/3.3㎡ 척도. 생산량 집계 기간은 미확인입니다.')
    cols[1].metric('R² · 기준표 무작위 CV',f"{metrics['r2']:.6f}",help='결정계수이며 예측 정확도 백분율이 아닙니다.')
    st.caption(f"{meta['algorithm']} · {meta['data']['cells']}개 환경 조건 구간 · 초기 제외/필수3변수 완전사례 · "
               'KFold(5, shuffle=True, random_state=42)의 전체 보류 예측 합산(pooled). 실제 농가 외부 검증 결과가 아닙니다.')
    st.caption('학습·평가 출처: '+meta['provenance']['data_source'])
    st.caption('저장 상태: '+meta['status']+' · 버전 '+meta['model_version']+' · '+runtime_message)
    if not runtime_ready:
        st.warning(runtime_message)

    direct, applied = st.tabs(['테스트용 직접 입력','현재 적용 농가 자료 확인'])
    request = None
    with direct:
        st.warning('실제 농가 입력이 아닌 모델 기능 확인용입니다. 적용 농가 자료를 자동으로 복사하거나 예측하지 않습니다.')
        draft = st.session_state.get('yield_test_draft',{})
        raw={}
        for spec in meta['input_schema']:
            key=spec['name']
            if key=='inflorescence_height':
                height_unit=st.selectbox('화방높이 입력 단위',['cm','mm'],
                    index=['cm','mm'].index(draft.get('yield_test_height_unit') or 'cm'),
                    key='yield_test_height_unit',on_change=_remember_test,
                    help='mm 선택 시 공식 길이 단위 변환(mm÷10→cm)을 한 번만 적용합니다.')
            unit = height_unit if key=='inflorescence_height' else spec['unit']
            widget='yield_test_'+key
            raw[key]=st.number_input(f'{LABELS[key]} ({unit}) · 필수',value=draft.get(widget),step=.1,
                key=widget,on_change=_remember_test,help=spec['definition'])
        units={s['name']:s['unit'] for s in meta['input_schema']}
        units['inflorescence_height']=height_unit
        domain=None
        if all(v is not None for v in raw.values()):
            try:
                request=prepare_test_input(raw,units,bundle)
                domain,message=input_domain(bundle,request)
                (st.caption if domain=='within_domain' else st.warning)(message)
                if height_unit=='mm':
                    st.caption(f'단위 변환: 화방높이 {raw["inflorescence_height"]:g} mm → {request.values[2]:g} cm. 줄기굵기 mm·급액량 숫자 척도는 유지합니다.')
            except ValueError as exc:
                st.error(str(exc))
        else:
            st.caption('필수3변수를 입력하면 학습 범위와 조합 범위를 확인합니다. 빈 값/0은 자동 대체하지 않습니다.')
        acknowledged=st.checkbox(ASSUMPTION,value=bool(draft.get('yield_test_assumption',False)),
            key='yield_test_assumption',on_change=_remember_test)
        st.button('연구용 테스트 입력 초기화',key='yield_test_reset',on_click=_reset_test)
        if st.button('연구용 테스트 예측 실행',type='primary',key='yield_test_run',
                     disabled=not(runtime_ready and request is not None and domain=='within_domain' and acknowledged)):
            response=predict_research_test(root,request,assumptions_confirmed=acknowledged)
            st.session_state['yield_test_result']=(request,bundle.fingerprint,response)
        saved=st.session_state.get('yield_test_result')
        if saved is not None and saved[0]==request and saved[1]==bundle.fingerprint and acknowledged:
            response=saved[2]
            if response.status=='research_only':
                st.metric('연구용 모델 출력',fixed_text(response.output['value'])+' kg/3.3㎡')
                st.caption('생산량 집계 기간 미확인 · 주별/월별/누적/온실 전체 예상 수확량이나 기대 수익으로 해석할 수 없습니다.')
                st.caption('모델 버전 '+response.model_version+' · 학습 관측 범위/조합 내부 테스트 · 검증된 예측구간/신뢰도는 제공하지 않습니다.')
                for warning in response.output['warnings']:
                    st.warning(warning)
                st.dataframe(pd.DataFrame([{'입력 변수':LABELS[k],'모델 입력값':response.output['inputs'][k],
                    '모델 단위':response.output['units'][k]} for k in FEATURES]),hide_index=True,width='stretch')
                st.download_button('연구용 테스트 결과 JSON 다운로드',
                    data=json.dumps(asdict(response),ensure_ascii=False,indent=2).encode('utf-8'),
                    file_name='yield_research_test_result.json',mime='application/json',key='yield_test_download')
            else:
                st.error(response.message)
        st.subheader('학습 기준표 분포와 테스트 입력 위치')
        stats=training_statistics(bundle).rename(columns={'label':'변수','unit':'단위','minimum':'최솟값',
            'q1':'1사분위수','median':'중앙값','q3':'3사분위수','maximum':'최댓값'})
        st.dataframe(stats.drop(columns='variable'),hide_index=True,width='stretch')
        for key,fig in distribution_figures(bundle,request):
            st.plotly_chart(fig,width='stretch',key='yield_distribution_'+key,config={'displaylogo':False})
        st.caption('상자는1·3사분위수, 중앙선은 중앙값, 양 끝은 최솟값·최댓값입니다. 학습 관측 범위는 재배 적정/정상 범위가 아닙니다. '
                   '관측3변수 조합의 볼록껍질 검사는 외삽 제한을 위한 연구 정책이며 실제 성능을 보증하지 않습니다.')
    with applied:
        record=st.session_state.get('farm_record')
        if record:
            st.write(record.label+' · '+record.input_kind)
        else:
            st.info('현재 적용한 농가 자료가 없습니다. 연구 테스트 입력과 별도로 관리합니다.')
        readiness=farm_readiness(record,bundle,units_confirmed=st.session_state.get('units_confirmed',False),
            confirmed_variables=st.session_state.get('confirmed_variables',[]))
        st.dataframe(readiness.astype(str),hide_index=True,width='stretch')
        st.caption('사용자 확인은 공식 정의 확인을 대신하지 않습니다. 급액량의 측정 대상·집계와 생산량 기간이 미확인이므로 '
                   '3변수가 모두 있어도 실제 농가 추론은 실행하지 않습니다. 단위 환산·값 보정·0 대체를 하지 않습니다.')
        st.button('농가 데이터 입력으로 이동',key='yield_farm_input',on_click=go_to,args=('농가 데이터 입력',))

    st.subheader('저장된 기준표 교차검증 결과')
    scheme=st.selectbox('평가 방식',['random','group'],format_func=lambda s:'기존 행 무작위 KFold' if s=='random' else '추가 조건 구간 GroupKFold',key='yield_evaluation_scheme')
    table=evaluation_table(bundle,scheme)
    st.dataframe(table.rename(columns={'mae':'MAE','rmse':'RMSE','r2':'R²'}),hide_index=True,width='stretch')
    fig=go.Figure(go.Bar(x=table['모델'],y=table.mae,text=table.mae.map(lambda v:f'{v:.3f}'),
        marker_color=['#21876C','#87998F'],hovertemplate='%{x}<br>MAE %{y:.6f}<extra></extra>'))
    fig.update_layout(height=300,margin=dict(l=10,r=10,t=20,b=65),yaxis_title='MAE (kg/3.3㎡ · 기간 미확인)',
        paper_bgcolor='white',plot_bgcolor='#F5F8F5')
    st.plotly_chart(fig,width='stretch',key='yield_evaluation_chart',config={'displaylogo':False})
    st.caption('각 표/그래프는 같은 분할 방식의 pooled 지표끼리만 비교합니다. 평균 예측은 각 훈련 폴드의 목표 평균을 사용합니다. '
               'R²는 정확도 백분율이 아니며 GroupKFold도 실제 농가 독립성이나 외부 성능을 보증하지 않습니다.')
    with st.expander('산점도·잔차 그래프 제공 상태'):
        st.info('개별 행의 교차검증 보류 예측값(OOF)이 저장되지 않아 산점도·잔차 그래프는 미제공입니다. '
                '전체 학습 데이터에 적합한 모델의 예측값으로 대신하지 않으며 이번 단계에서는 재학습하지 않습니다.')
    with st.expander('회귀식·상세 검증·출처 및 한계'):
        st.write('원 단위 선형회귀 · '+bundle.coefficients['equation'])
        st.write('절편 · '+str(bundle.coefficients['intercept']))
        equation='연구 출력 = '+format(bundle.coefficients['intercept'],'.8g')
        for term in bundle.coefficients['coefficients']:
            equation+=f" {term['coefficient']:+.8g} × {LABELS[term['variable']]}"
        st.write(equation)
        st.dataframe(pd.DataFrame([{'입력 변수':LABELS[r['variable']],'계수':r['coefficient'],
            '입력 단위':r['input_unit'],'계수 단위':r['coefficient_unit']} for r in bundle.coefficients['coefficients']]),
            hide_index=True,width='stretch')
        st.caption('목표 단위는 kg/3.3㎡이고 기간은 미확인입니다. 회귀계수는 농가 관리 처방이 아닙니다. 결측 대체·스케일링·0 절단은 없습니다.')
        st.write('기존 무작위 KFold 폴드별 평가')
        st.dataframe(pd.DataFrame(evaluation['random_kfold']['folds']),hide_index=True,width='stretch')
        st.write('기존 폴드 평균 지표 · '+str(evaluation['random_kfold']['mean_fold']))
        st.caption('상단 pooled 지표와 폴드 평균은 집계 방식이 다릅니다. 같은 조건 구간이 무작위 분할의 훈련·검증에 겹치며 '
                   '전체 자료를 본 뒤 변수를 선택한 한계가 있습니다.')
        st.write('추가 중첩 그룹 검증 · '+str(evaluation['nested_group_cv']['pooled']))
        st.caption(evaluation['nested_group_cv']['caveat']+' 선택 변수 집합이 달라 저장된 최종3변수 모델의 성능으로 대체하지 않습니다.')
        for line in meta['limitations']:
            st.write('• '+line)
        st.caption('추가 확인: '+' / '.join(meta['unknowns']))
        st.caption('학습/평가 출처: '+meta['provenance']['data_source'])
