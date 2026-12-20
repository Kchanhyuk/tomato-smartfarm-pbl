"""실행: streamlit run app.py"""
import os
os.environ["GEMINI_SHARED_BUDGET_ENABLED"] = "true"
from io import BytesIO
from pathlib import Path

import pandas as pd
import streamlit as st

from src.benchmark import (preprocess, select_reference, quality_report, STAGES, STAGE_IDS,
                           METRICS, LABELS, UNITS, SPECS, SOURCE_URL)
from src.web_service import (INPUT_KINDS, STATUS_LABELS, SELECTION_LABELS, validate_input,
    read_farm_csv, csv_template, analyse_input, display_comparison, comparison_chart_data)
from src.model_contracts import MODEL_INFO, model_status
from src.dashboard_view import dashboard_summary
from src.factor_research import load_research, FACTOR_MENU
from src.factor_research_ui import render_factor_research
from src.yield_research import YIELD_MENU, yield_dashboard_status
from src.yield_research_ui import render_yield_research
from src.growth_research import GROWTH_MENU, growth_dashboard_status
from src.growth_research_ui import render_growth_research
from src.management import MANAGEMENT_MENU
from src.management_ui import render_management
from src.chatbot_ui import render_chatbot,CHAT_MENU
from src.farm_session import ensure_farm_session,checkpoint_farm,apply_farm
from src.deployment_profile import configure_public_runtime
from src.comparison_visuals import GROUPS, radar_data, radar_figure, raw_figures, readable_table

ROOT = Path(__file__).resolve().parent
MENUS = ["종합 대시보드", "농가 데이터 입력", "우수농가 환경 비교", *MODEL_INFO,
         "환경관리 개선안", "AI 농업 챗봇"]
MENU_GROUPS = {
    "종합 현황": [("종합 대시보드", ":material/dashboard:")],
    "데이터 관리": [("농가 데이터 입력", ":material/edit_note:")],
    "데이터 분석": [("우수농가 환경 비교", ":material/compare_arrows:"),
                 ("수확량 영향 요인 분석", ":material/analytics:"),
                 ("수확량 예측", ":material/monitoring:"),
                 ("생육 이상 진단", ":material/health_and_safety:")],
    "농가 관리 지원": [("환경관리 개선안", ":material/eco:"),
                      ("AI 농업 챗봇", ":material/chat:")],
}
st.set_page_config(page_title="토마토 환경관리 | 스마트팜 데이터과학", page_icon="🌱",
                   layout="wide", initial_sidebar_state="expanded")
st.markdown("""<style>
/* 헤더는 숨기지 않는다. 고정 높이를 주지 않고 상단 여백·줄바꿈만 보완한다. */
.stApp {font-family:"Pretendard","Noto Sans KR","Malgun Gothic",sans-serif;}
.block-container {max-width:1280px;padding-top:4.75rem;padding-bottom:3rem;}
h1 {letter-spacing:-.025em;line-height:1.3;overflow-wrap:anywhere;}
.st-key-service_notice {border-color:#DCE9E0;border-radius:12px;background:#FFFFFF;}
.st-key-service_notice p {line-height:1.65;white-space:normal;overflow-wrap:anywhere;}
[data-testid="stMetric"] {background:#FFFFFF;border:1px solid #DCE9E0;border-radius:12px;padding:16px;}
[data-testid="stSidebar"] {border-right:1px solid #DCE9E0;}
/* 메뉴 영역에만 적용: 본문·입력 폼·사이드바의 기본 스크롤은 유지한다. */
.st-key-sidebar_navigation {gap:.65rem;flex-shrink:0;}
.st-key-sidebar_navigation [class*="st-key-nav_group_"] {gap:.4rem;flex-shrink:0;}
/* 작은 창에서도 제목/버튼을 압축하지 않고 사이드바 스크롤로 넘긴다. */
.st-key-sidebar_navigation [data-testid="stElementContainer"],
.st-key-sidebar_navigation [data-testid="stVerticalBlock"] {flex-shrink:0;}
.st-key-sidebar_navigation .sidebar-group-title {
    display:block;margin:0 0 .25rem;padding:.25rem .2rem .65rem;
    font-size:.8rem;font-weight:600;line-height:1.5;
    color:#52665A;white-space:normal;overflow-wrap:anywhere;
}
.st-key-sidebar_navigation button {
    min-height:2.1rem;padding:.25rem .65rem;
    justify-content:flex-start;text-align:left;
}
.st-key-sidebar_navigation button p {font-size:.9rem;line-height:1.4;text-align:left;white-space:normal;}
.st-key-sidebar_navigation button > div {justify-content:flex-start;width:100%;}
a {color:#16A34A;}
@media(max-width:768px){.block-container{padding-left:1rem;padding-right:1rem;padding-top:4.75rem;}h1{font-size:1.8rem;}}
</style>""", unsafe_allow_html=True)


def go_to(menu):
    st.session_state["menu"] = menu


def apply_record(record, confirmed, units_confirmed):
    apply_farm(st.session_state,record,confirmed,units_confirmed)


def field_label(key):
    return f"{LABELS[key]} ({UNITS[key]})"


def confirmation_help():
    st.caption("단위만 같아도 비교 가능한 것은 아닙니다. 집계 기간·측정 위치·주야간 시간 정의까지 확인한 항목만 선택하세요. 테스트 입력은 동일하다고 가정한 항목을 선택할 수 있습니다.")
    st.caption("생산량 집계 기간, 급액량의 주당·면적당 기준 및 ‘1회 급액량’ 단위는 아직 미확인입니다. 근거 확보 전에는 비교 확인 항목에 넣지 마세요.")


def render_input(frame=None):
    from src.input_ui import render_input_ui
    render_input_ui(frame, apply_record, go_to)


def render_chart(comparison):
    chart = comparison_chart_data(comparison)
    if chart.empty:
        st.info("정규화하여 표시할 항목이 없습니다. 아래 표에서 결측·단위·집계 정의 상태를 확인하세요.")
        return
    chart['차이 단위']=chart['단위'].where(chart['항목'].ne(LABELS['day_humidity']),'%p')
    st.vega_lite_chart(chart, {
        "layer": [{"mark": {"type": "bar", "cornerRadiusEnd": 3}},
                  {"transform": [{"filter": {"field": "방향", "equal": "기준과 같음"}}],
                   "mark": {"type": "point", "filled": True, "size": 70, "shape": "diamond"}}],
        "encoding": {
            "x": {"field": "정규화 편차", "type": "quantitative", "title": "(현재값 − 기준값) ÷ 같은 생육 시기 기준표 IQR"},
            "y": {"field": "항목", "type": "nominal", "sort": None, "title": None,
                  "axis": {"labelLimit": 0, "labelPadding": 10, "labelOverlap": False}},
            "color": {"field": "방향", "type": "nominal", "scale": {"domain": ["기준보다 높음", "기준보다 낮음", "기준과 같음"], "range": ["#21876C", "#537CB3", "#87998F"]}, "legend": {"orient": "bottom"}},
            "tooltip": [{"field": field, "type": "quantitative" if field in ["현재값", "기준값", "차이", "정규화 편차"] else "nominal"} for field in chart.columns]},
        "height": max(190, len(chart)*40),
    }, width="stretch")
    st.caption("양수는 기준보다 높음, 음수는 낮음입니다. 좋고 나쁨이나 관리 우선순위를 뜻하지 않습니다. IQR은 적정 범위·허용오차가 아닙니다.")


def dashboard_candidate(selection):
    """전체 후보를 남기고 사용자의 선택만 세션에 보존한다."""
    ids = selection.candidates.reference_id.tolist()
    chosen = st.session_state.get('chosen_reference_id')
    if chosen not in ids:
        chosen = None
    if len(ids)>1:
        labels = {r.reference_id: f"일사량 {r.raw_solar_radiation} · 외기 {r.raw_outside_temperature}℃ · {r.reference_id}"
                  for _,r in selection.candidates.iterrows()}
        st.warning(f'비교 기준 후보 {len(ids)}개 · 임의로 선택하지 않습니다.')
        chosen = st.selectbox('비교 기준 후보 선택',ids,index=ids.index(chosen) if chosen in ids else None,
                              placeholder='비교할 후보를 선택하세요',format_func=labels.get,
                              key=f"candidate_{st.session_state.get('input_revision',0)}")
        st.session_state['chosen_reference_id'] = chosen
    return chosen


def render_management_cards(summary):
    """대시보드와 상세 비교에 동일한 6개 카드/표시값을 사용한다."""
    for start in (0,2,4):
        cols = st.columns(2)
        for col,card in zip(cols,summary['cards'][start:start+2]):
            with col,st.container(border=True):
                st.markdown(f"**{card['label']}**")
                st.write('현재값 · '+card['current'])
                st.write('참고 기준 · '+card['reference'])
                st.write('차이 · '+card['difference'])
                st.caption(card['status']+' · '+card['direction'])
    st.caption('습도 차이는 퍼센트포인트(%p)입니다. 높고 낮음은 방향이며 좋음/나쁨·정상/부진 판정이 아닙니다.')


def render_dashboard(frame):
    st.title('종합 대시보드')
    research = load_research(ROOT)
    yield_status, yield_message = yield_dashboard_status(ROOT)
    growth_status, growth_message = growth_dashboard_status(ROOT)
    record = st.session_state.get('farm_record')
    selection, chosen, comparison = None, None, None
    if record is not None and frame is not None:
        selection = select_reference(frame,record.stage_id,record.solar_radiation,record.outside_temperature)
        if record.input_kind == INPUT_KINDS[0]:
            st.warning('테스트 입력 · 실제 농가 데이터가 아닙니다.')
        else:
            st.info('사용자 제공 농가 자료 · 현장 및 원자료 대조 전입니다.')
    with st.container(border=True):
        st.subheader(record.label if record else '농가 데이터 입력 대기')
        left,right = st.columns(2)
        left.write('**작물** · 완숙토마토')
        left.write('**시설 유형** · 비닐 온실')
        left.write('**생육 시기** · '+(STAGES[STAGE_IDS.index(record.stage_id)] if record else '입력 대기'))
        right.write('**적용 자료** · '+(record.input_kind if record else '데이터 입력 대기'))
        analysis_status = right.empty()
        reference_status = right.empty()
    if selection is not None:
        chosen_input = dashboard_candidate(selection)
        selection,chosen,comparison = analyse_input(frame,record,candidate_id=chosen_input,
            confirmed_variables=st.session_state.get('confirmed_variables',[]),
            units_confirmed=st.session_state.get('units_confirmed',False))
        if chosen:
            st.caption(f'적용 기준: {chosen} · '+('복수 후보 중 사용자 선택' if len(selection.candidates)>1 else '동일 구간 최대 생산량 기준'))
        elif selection.candidates.empty:
            st.info('해당 조건의 비교 기준이 없습니다. 최근접 기준을 자동 적용하지 않습니다.')
        else:
            st.info('기준 선택 대기 · 후보를 선택한 뒤 비교합니다.')
    else:
        st.info('농가 데이터를 적용하면 이 화면에서 기준 비교를 확인할 수 있습니다.')
    analysis_status.write('**분석 상태** · '+('기준 비교 적용' if chosen else '기준 확인 필요' if record else '농가 분석 대기')
                          +' · '+('연구 결과 조회 가능' if research.ready else '연구 결과 확인 필요')+' · 농가별 추론 미연동')
    reference_status.write('**기준 선정** · '+('사용자 후보 선택 완료 · 원래 경계/동률 정보 유지' if chosen and len(selection.candidates)>1 else '단일 기준 선정 완료' if chosen else SELECTION_LABELS[selection.status] if selection else '기준 검색 대기'))
    if comparison is None:
        # 빈 표는 화면 구조 유지용이다. 농가/기준 수치를 생성하지 않는다.
        comparison = pd.DataFrame(columns=['variable','status','scaled_difference','label','current','reference','unit','difference'])
    summary = dashboard_summary(record,comparison,chosen_id=chosen,selection_status=selection.status if selection else None)
    st.subheader('핵심 분석 현황')
    metrics = [('예상 수확량',yield_status),('생육 이상 진단 결과',growth_status),
               ('비교 가능한 환경·생육 항목 수',str(summary['comparable_count'])+'개' if summary['comparable_count'] is not None else '분석 대기'),
               ('주요 환경관리 요인','연구 결과 조회 가능' if research.ready else '연구 결과 확인 필요')]
    for start in (0,2):
        cols = st.columns(2)
        for col,(label,value) in zip(cols,metrics[start:start+2]):
            col.metric(label,value)
    st.caption('비교 가능한 항목 수는 생산량을 제외한 환경·생육·급액 항목 중 원 단위 차이 계산이 가능한 항목입니다. IQR이 없어도 원 단위 비교가 가능하면 포함합니다.')
    st.caption('환경 요인 회귀분석은 기준표 전체의 연구 결과입니다. 개별 농가의 최적 관리 요인이나 관리 우선순위가 확정된 것은 아닙니다.')
    st.caption('수확량 예측은 연구 기능의 제공 상태만 표시합니다. 테스트 출력값을 현재 농가의 예상 수확량으로 적용하지 않습니다.')
    st.caption('분류 카드는 대리 라벨 연구 기능의 상태입니다. 실제 농가의 생육 이상·병해 진단 결과를 표시하지 않습니다.')
    st.subheader('주요 환경 관리 항목')
    render_management_cards(summary)
    st.subheader('기준 대비 환경·생육 편차')
    if chosen is not None:
        render_chart(comparison[comparison.variable.ne('yield')])
        if comparison.reference_review_rules.ne('').any():
            st.warning('선택한 기준에 검토 사항이 있습니다. 상세 비교에서 출처·품질 플래그를 확인하세요.')
        with st.expander('현재 비교값과 상태 확인'):
            st.dataframe(display_comparison(comparison),hide_index=True,width='stretch')
    else:
        st.info('데이터 입력 대기' if record is None else '기준 선택 후 그래프 표시' if selection is not None and not selection.candidates.empty else '비교 불가 · 기준 없음')
    st.button('상세 비교 결과 보기',on_click=go_to,args=('우수농가 환경 비교',),key='dashboard_detail',width='stretch')
    st.button('농가 데이터 입력으로 이동',on_click=go_to,args=('농가 데이터 입력',),key='dashboard_input',width='stretch')
    st.subheader('환경관리 및 AI 서비스')
    for name in [*MODEL_INFO,'환경관리 개선안','AI 농업 챗봇']:
        with st.container(border=True):
            st.markdown(f'**{name}**')
            st.caption(growth_message if name == GROWTH_MENU else yield_message if name == YIELD_MENU else (research.message if research.ready else '연구 결과 확인 필요 · 농가별 추론 미제공')
                       if name == FACTOR_MENU else '모델 연동 예정' if name in MODEL_INFO else
                       '참고 기준·문헌 기반 점검 가능 · 자동 처방 미제공' if name == MANAGEMENT_MENU else '로컬 상담 가능 · 선택적 Gemini · 실제 농가 자료 외부 전송 제한')
            st.button(name+' 화면으로 이동',key=f'dashboard_link_{name}',on_click=go_to,args=(name,))
    st.caption('기준표 생산량은 예상 수확량이 아닙니다. 상담은 근거와 적용 조건을 구분하며 실제 농가 추론·자동 제어를 제공하지 않습니다.')


def render_results(frame, dashboard):
    from src.final_studies_ui import comparison_confirmation
    comparison_confirmation(st.session_state.get('farm_record'))
    if dashboard:
        render_dashboard(frame)
        return
    st.title("종합 대시보드" if dashboard else "우수농가 환경 비교")
    record = st.session_state.get("farm_record")
    if record is None:
        st.info("아직 적용한 농가 데이터가 없습니다. 생육 시기와 외부 환경을 입력해 비교를 시작하세요.")
        cols = st.columns(3)
        cols[0].metric("현재 농가 자료", "입력 대기")
        cols[1].metric("비교 기준표", f"{len(frame)}행" if frame is not None else '자료 미제공')
        cols[2].metric("농가별 모델 추론", "미연동")
        st.caption("127행은 농가 관측 표본 수가 아니라 기준표의 행 수입니다.")
        st.button("농가 데이터 입력으로 이동", on_click=go_to, args=("농가 데이터 입력",), key="go_input")
        return
    if frame is None:
        st.write(record.label+' · '+record.input_kind)
        st.info('비교 기준 자료가 이 실행 구성에 없어 비교를 보류합니다. 적용한 입력값은 유지됩니다.')
        st.button('농가 데이터 입력으로 이동',on_click=go_to,args=('농가 데이터 입력',),key='go_input')
        return
    if record.input_kind == INPUT_KINDS[0]:
        st.warning("테스트 입력 · 실제 농가 데이터가 아닙니다. 아래 결과는 비교 기능 확인용입니다.")
    else:
        st.info("사용자가 제공한 자료입니다. 농가 현장·원자료 대조 검증은 완료되지 않았습니다.")
    st.write(f"**{record.label}** · {STAGES[STAGE_IDS.index(record.stage_id)]} · 비닐 온실")
    st.caption('적용 자료: '+record.input_kind+' · 작물: 완숙토마토')
    st.caption(f"검색 조건: 누적일사량 {record.solar_radiation:g} J/cm²/day · 외기기온 {record.outside_temperature:g}℃")
    selection = select_reference(frame, record.stage_id, record.solar_radiation, record.outside_temperature)
    st.subheader(SELECTION_LABELS[selection.status])
    st.caption(selection.message)
    chosen = st.session_state.get("chosen_reference_id")
    ids = selection.candidates.reference_id.tolist()
    if chosen not in ids:
        chosen = None
    if len(ids) > 1:
        st.warning(f"{selection.interval_count}개 구간에서 {len(ids)}개 최대 생산량 후보를 찾았습니다. 후보를 하나 선택하면 해당 기준과 비교합니다.")
        candidate_labels = {row.reference_id: f"일사량 {row.raw_solar_radiation} · 외기 {row.raw_outside_temperature}℃ · 생산량 {row['yield']:g} kg/3.3㎡ · {row.reference_id}"
                            for _, row in selection.candidates.iterrows()}
        chosen = st.selectbox("비교 기준 후보 선택", ids, index=ids.index(chosen) if chosen in ids else None,
            placeholder="선정 근거를 확인한 후 후보를 선택하세요", format_func=candidate_labels.get,
            key=f"candidate_{st.session_state.get('input_revision',0)}")
        st.session_state["chosen_reference_id"] = chosen
    if not selection.candidates.empty:
        candidate_table = selection.candidates[["reference_id", "raw_solar_radiation", "raw_outside_temperature", "yield", "source_file", "source_row"]].copy()
        candidate_table.columns = ["기준 ID", "누적일사량 구간", "외기기온 구간", "구간 최대 생산량 (kg/3.3㎡)", "원본 파일", "원본 행"]
        with st.expander("기준 후보와 선정 근거", expanded=not dashboard or len(ids)>1):
            st.write("양끝을 포함해 두 환경 조건에 맞는 모든 행을 검색하고, 동일 구간의 최대 생산량 행을 후보로 남겼습니다. 경계 중복·동률 후보는 버리지 않았습니다.")
            st.dataframe(candidate_table, hide_index=True, width="stretch")
            st.caption(f"검색된 원래 행 {len(selection.matched)}개 · 구간 {selection.interval_count}개 · 최대 후보 {len(ids)}개. 생산량은 예측값이 아니며 집계 기간은 미확인입니다.")
            st.link_button("농촌진흥청 원출처", SOURCE_URL)
    if selection.candidates.empty:
        st.info("비교할 기준이 없습니다. 임의의 기준이나 최근접 값을 적용하지 않았습니다.")
        return
    selection, chosen, comparison = analyse_input(frame, record, candidate_id=chosen,
        confirmed_variables=st.session_state.get("confirmed_variables", []),
        units_confirmed=st.session_state.get("units_confirmed", False))
    if chosen is None:
        st.info("복수 후보 중 하나를 선택하면 값과 편차를 표시합니다.")
        return
    st.caption(f"현재 비교 기준: {chosen}" + (" · 사용자가 복수 후보 중 선택" if len(ids)>1 else " · 단일 구간 최대 생산량 행"))
    st.subheader('주요 환경 관리 항목')
    render_management_cards(dashboard_summary(record,comparison,chosen_id=chosen,selection_status=selection.status))
    if dashboard:
        cols = st.columns(2)
        for i, key in enumerate(["daily_temperature", "day_humidity", "co2", "night_temperature"]):
            row = comparison[comparison.variable.eq(key)].iloc[0]
            with cols[i % 2]:
                st.metric(LABELS[key], "미입력" if pd.isna(row.current) else f"{row.current:g} {UNITS[key]}")
                st.caption(("기준 결측" if pd.isna(row.reference) else f"참고 기준 {row.reference:g} {UNITS[key]}") + f" · {STATUS_LABELS[row.status]}")
    flags = quality_report(frame)
    flags = flags[flags.reference_id.eq(chosen)]
    if not flags.empty:
        st.warning("선택한 기준값에 집계 방식 또는 분포 검토 사항이 있습니다. 원값은 보존했으며 오류로 확정한 것은 아닙니다.")
        with st.expander("기준값 검토 사항 보기"):
            details = flags[["variable", "detail"]].copy()
            details["variable"] = details.variable.map(LABELS).fillna(details.variable)
            details.columns = ["항목", "검토 내용"]
            st.dataframe(details, hide_index=True, width="stretch")
    st.subheader("기준 대비 환경·생육 편차")
    render_chart(comparison)
    st.caption('툴팁의 단위는 측정 단위이며 습도 차이는 %p입니다. 0 편차는 마름모로 표시합니다.')
    st.subheader('환경·생육 특성 레이더')
    radar,offset,reason = radar_data(frame,record.stage_id,comparison)
    fig = radar_figure(radar,offset)
    if fig is None:
        st.info(reason)
    else:
        st.plotly_chart(fig,width='stretch',key='comparison_radar')
        st.caption('표시 척도: 이동된 IQR 척도. 그래프 크기·면적은 농가의 우수성·건강 점수가 아닙니다. 면적/모양으로 다른 농가나 입력을 비교하지 마세요.')
        with st.expander('레이더 정규화와 제외 항목'):
            st.write(f'현재 표시의 공통 이동량 c = {offset:.6g}')
            st.write('z=(값−동일 시기 기준표 중앙값)/IQR, c=1−min(0,표시하는 모든 z), 반경=z+c. 현재값과 기준값에 같은 c를 적용하며 값을 자르지 않습니다.')
            st.write('IQR 0/결측·단위/집계 미확인·생산량은 제외합니다. 3항목 미만이면 차트를 표시하지 않습니다. 축 순서와 선택 항목·이동량에 따라 모양이 바뀝니다.')
            excluded=comparison.loc[~comparison.variable.isin(radar.variable),['label','status']].copy()
            excluded['status']=excluded.status.map(STATUS_LABELS)
            excluded.columns=['제외 항목','비교 상태 (비교 가능이어도 IQR 0/생산량 제외)']
            st.dataframe(excluded,hide_index=True,width='stretch')
    st.subheader('실제 측정값과 참고 기준')
    for group in GROUPS:
        with st.expander(group+' 실제값 그래프',expanded=group=='온실 환경'):
            figures=raw_figures(comparison,group)
            if not figures:
                st.info('단위·집계 정의가 확인된 비교 가능 항목이 없습니다.')
            for index,(unit,figure) in enumerate(figures):
                st.caption(f'공통 측정 단위: {unit}'+(' · 습도 차이는 %p' if unit=='%' else ''))
                st.plotly_chart(figure,width='stretch',key=f'raw_{group}_{index}')
    st.subheader('항목별 상세 비교')
    group=st.selectbox('상세 비교 항목 분류',['전체',*GROUPS],key='comparison_group')
    table = display_comparison(comparison)
    filtered=table if group=='전체' else table.loc[comparison.variable.isin(GROUPS[group]).to_numpy()]
    st.dataframe(readable_table(filtered), hide_index=True, width="stretch", column_config={
        "현재값": st.column_config.NumberColumn(format="%.2f"), "기준값": st.column_config.NumberColumn(format="%.2f"),
        "차이(현재-기준)": st.column_config.NumberColumn(format="%+.2f"), "정규화 편차": st.column_config.NumberColumn(format="%+.3f")})
    st.caption("표의 빈 수치는 계산하지 않은 값입니다. 현재값 미입력, 기준 결측, 단위/집계 정의 미확인은 서로 다른 상태로 표시합니다.")
    download_table = table.assign(자료구분=record.input_kind, 기준ID=chosen)
    st.download_button("비교표 CSV 다운로드", download_table.to_csv(index=False).encode("utf-8-sig"), "environment_comparison.csv", "text/csv", key="download_comparison")
    if not dashboard:
        with st.expander("기존 분석 코드로 인쇄용 그래프 만들기"):
            if st.button("인쇄용 그래프 생성", key="print_figure"):
                import matplotlib
                matplotlib.use("Agg")
                import matplotlib.pyplot as plt
                from src.plots import configure_plotting, plot_comparison
                font = configure_plotting()
                kind = "알고리즘 검증용 테스트 입력" if record.input_kind == INPUT_KINDS[0] else "실제 농가"
                fig = plot_comparison(comparison, input_kind=kind)
                st.caption("노트북과 같은 src/plots.py 함수를 사용합니다." + (" 한글 글꼴이 없으면 그래프 축은 영문으로 표시됩니다." if font is None else ""))
                st.pyplot(fig, width="stretch")
                content = BytesIO(); fig.savefig(content, format="png", bbox_inches="tight"); plt.close(fig)
                st.download_button("그래프 PNG 다운로드", content.getvalue(), "comparison.png", "image/png", key="download_figure")
    st.info("선정 기준은 생산성 향상을 위한 참고치입니다. 환경을 기준과 같게 조정해도 같은 생산량이 보장되지 않으며 정상/부진 판정도 아닙니다.")


def render_preparation(menu):
    st.title(menu)
    if menu in MODEL_INFO:
        owner, expected = MODEL_INFO[menu]
        status = model_status(menu)
        st.info(status.message)
        st.write(f"담당: **{owner}**")
        st.write(f"연결 후 제공할 정보: {expected}")
        st.caption("현재 예측값·성능 수치·정상/부진 결과는 제공하지 않습니다.")
    elif menu == "환경관리 개선안":
        st.info("준비 중 · 농촌진흥청 토마토 재배법 문서를 확보하고 근거를 확인한 뒤 연결합니다.")
        st.write("분석 결과와 기준 편차에 문서명·페이지·절·적용 생육 조건을 연결할 예정입니다.")
        st.caption("현재 자동 개선안이나 환경 설정 처방을 생성하지 않습니다.")
    else:
        st.info("준비 중 · 재배법 문서 검색과 분석 결과 해석을 연결할 예정입니다.")
        st.write("확인 가능한 근거를 인용하고, 자료가 없는 질문에는 불확실성을 표시하도록 준비합니다.")
        st.caption("현재 챗봇 공급자·API·검색 시스템은 연결하지 않았습니다.")


def main():
    ensure_farm_session(st.session_state)
    try:restricted=configure_public_runtime(ROOT)
    except ValueError as exc:
        st.error(str(exc));return
    if st.session_state.get("menu") not in MENUS:
        st.session_state["menu"] = MENUS[0]
    menu = st.session_state["menu"]
    with st.sidebar:
        st.markdown("## 토마토 환경관리")
        st.caption("완숙토마토 · 비닐 온실")
        with st.container(key="sidebar_navigation"):
            for index, (group, items) in enumerate(MENU_GROUPS.items()):
                with st.container(key=f"nav_group_{index}"):
                    st.markdown(f'<div class="sidebar-group-title" role="heading" aria-level="3">{group}</div>', unsafe_allow_html=True)
                    for name, icon in items:
                        active = menu == name
                        st.button(name, icon=icon, key=f"nav_{name}", width="stretch",
                                  type="primary" if active else "secondary", on_click=go_to, args=(name,),
                                  help="현재 화면" if active else f"{name} 화면으로 이동")
        st.divider()
        st.caption("스마트팜 데이터과학 AIX-PBL · PoC")
        st.caption("환경 요인 연구 조회 · 농가별 추론 미연동")
    with st.container(border=True, key="service_notice"):
        st.caption("연구용 서비스 · 실제 농가 자료는 별도 연구에 보관하며 자동 적용하지 않습니다. 현재 적용 입력은 원자료 대조 전이며 테스트 입력과 구분합니다.")
        applied=st.session_state.get('farm_record')
        if applied:st.caption('현재 적용 자료: '+applied.label+' · '+applied.input_kind+' · '+STAGES[STAGE_IDS.index(applied.stage_id)])
        if restricted:st.info('공개 검토용 제한 구성 · 기준표/조원 모델/비공개 문헌 제외 · 입력·허용 요약 상담 가능 · 실제 농가 추론 미제공')
    try:
        if restricted:raise FileNotFoundError('공개 이용 권한 확인 전 기준표를 배포 구성에서 제외했습니다.')
        frame, _, _ = preprocess(ROOT / "data")
    except (ValueError, OSError) as exc:
        if restricted:st.info('비교 기준 미제공 · 입력 자료는 유지하며 기준 비교를 보류합니다.')
        else:st.error(f"비교 기준 데이터를 읽을 수 없습니다: {exc}")
        frame = None
    if menu == FACTOR_MENU:
        render_factor_research(ROOT, frame, go_to)
    elif menu == YIELD_MENU:
        render_yield_research(ROOT, go_to)
    elif menu == GROWTH_MENU:
        render_growth_research(ROOT, frame, go_to)
    elif menu == MANAGEMENT_MENU:
        render_management(ROOT, frame, go_to)
    elif menu == CHAT_MENU:
        render_chatbot(ROOT,frame,go_to)
    elif menu == "농가 데이터 입력":
        render_input(frame)
    elif menu in ["종합 대시보드", "우수농가 환경 비교"]:
        render_results(frame, dashboard=menu == "종합 대시보드")
    else:
        render_preparation(menu)
    checkpoint_farm(st.session_state)
    st.divider()
    st.caption("농촌진흥청 생산성향상모델 기준표를 활용합니다. 수치 차이는 참고 정보이며 학습된 예측·진단이나 인과효과를 의미하지 않습니다.")


if __name__ == "__main__":
    main()
