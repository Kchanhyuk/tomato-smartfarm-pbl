"""6단계 직접 입력 및 기존 계약의 CSV 입력 UI."""
import hashlib
from dataclasses import asdict
import pandas as pd
import streamlit as st
from .benchmark import STAGES,STAGE_IDS,METRICS,LABELS,UNITS,SPECS
from .web_service import INPUT_KINDS,read_farm_csv,csv_template,analyse_input,STATUS_LABELS,SELECTION_LABELS
from .input_workflow import STEPS,STEP_FIELDS,empty_draft,validate_step,draft_record
from .comparison_visuals import GROUPS
from .farm_context import bind_context,validate_context,read_context_csv,extended_template,OPTIONS as CONTEXT_OPTIONS,LABELS as CONTEXT_LABELS,CHECKS
from .farm_context_ui import render_context_input,preview_context
from .farm_session import clear_farm
from pathlib import Path
from .deployment_profile import public_profile

WIDGET_KEYS={'solar_radiation':'manual_solar','outside_temperature':'manual_outside','input_kind':'input_kind'}

def reset_draft():
    for key in list(st.session_state):
        if key.startswith('manual_'):
            del st.session_state[key]
    st.session_state['manual_draft']=empty_draft()
    st.session_state.pop('input_kind',None)


def clear_applied():
    """초안 초기화와 구분되는 기존 적용 자료 삭제 기능."""
    clear_farm(st.session_state)


def edit_csv():
    st.session_state['csv_review']=False


def remember(field):
    draft=st.session_state['manual_draft']
    key=WIDGET_KEYS.get(field,'manual_'+field)
    value=st.session_state[key]
    if field in draft:
        draft[field]=value
    else:
        draft['values'][field]=value
    step=st.session_state.get('manual_step',0)
    st.session_state['manual_completed']=[s for s in st.session_state.get('manual_completed',[]) if s<step]
    st.session_state['manual_applied']=False
    st.session_state['manual_review']=False
    st.session_state.pop('manual_error',None)


def move_step(direction):
    step=st.session_state.get('manual_step',0)
    if direction>0:
        try:
            validate_step(st.session_state['manual_draft'],step)
        except ValueError as exc:
            st.session_state['manual_error']=str(exc)+' 새 입력은 적용되지 않았습니다.'
            return
        st.session_state['manual_completed']=sorted(set(st.session_state.get('manual_completed',[])+[step]))
    st.session_state['manual_step']=max(0,min(5,step+direction))
    st.session_state.pop('manual_error',None)


def definitions():
    st.caption('단위 외 집계 기간·측정 위치·시간 정의까지 대조한 항목만 선택하세요. 테스트는 동일하다고 가정한 항목을 선택합니다.')
    st.caption('생산량 집계 기간, 급액량의 주당·면적당 기준, 1회 급액량 단위는 미확인입니다. 근거 확보 전 비교 확인 항목에 넣지 마세요.')


def numeric_field(key,draft):
    unit=UNITS[key]
    required=key in ('solar_radiation','outside_temperature')
    value=draft[key] if key in draft else draft['values'][key]
    options={}
    if 'temperature' not in key: options['min_value']=0.0
    if key=='day_humidity': options['max_value']=100.0
    if key=='irrigation_ph': options['max_value']=14.0
    note=next(s[3] for s in SPECS if s[1]==key)
    st.number_input(f'{LABELS[key]} ({unit}) · '+('필수' if required else '선택'),value=value,step=.1,
                    key=WIDGET_KEYS.get(key,'manual_'+key),on_change=remember,args=(key,),help=note,**options)


def preview(frame,record,confirmed,units_ok):
    with st.expander('농가 기본정보',expanded=True):
        st.write(f'{record.label} · 완숙토마토 · 비닐 온실')
        st.write(STAGES[STAGE_IDS.index(record.stage_id)]+' · '+record.input_kind)
    with st.expander('외부 환경',expanded=True):
        st.write(f'누적일사량 {record.solar_radiation:g} J/cm²/day · 외기기온 {record.outside_temperature:g}℃')
    if frame is None:
        selection=None;comparison=pd.DataFrame(columns=['variable','status'])
        st.caption('기준 자료 미제공 · 입력 확인·최종 적용은 가능하며 기준 비교는 보류합니다.')
    else:
        selection,chosen,comparison=analyse_input(frame,record,confirmed_variables=confirmed,units_confirmed=units_ok)
        st.caption('기준 검색 미리보기: '+SELECTION_LABELS[selection.status]+' · 마지막 적용 자료/후보를 변경하지 않습니다.')
    for group,keys in GROUPS.items():
        rows=[]
        for key in keys:
            matched=comparison[comparison.variable.eq(key)]
            status=STATUS_LABELS[matched.iloc[0].status] if not matched.empty else '기준 선택 대기' if selection is not None and not selection.candidates.empty else '비교 기준 없음'
            value=record.values.get(key)
            rows.append({'항목':LABELS[key],'입력값':'미입력' if value is None else f'{value:g}',
                         '단위':UNITS[key],'입력 상태':'미입력 (선택 항목)' if value is None else '입력됨','비교 상태':status})
        with st.expander(group,expanded=True):
            st.dataframe(pd.DataFrame(rows),hide_index=True,width='stretch')


def render_input_ui(frame,apply_record,go_to):
    st.title('농가 데이터 입력')
    restricted=public_profile(Path(__file__).resolve().parents[1])
    kinds=INPUT_KINDS[:1] if restricted else INPUT_KINDS
    if restricted:st.info('공개 시연은 가상 테스트 자료만 사용하세요. 입력/업로드는 외부 호스팅 서버로 전송됩니다. 개인정보·실제 농가명/원본은 입력하지 마세요.')
    st.caption('임시 입력은 같은 세션의 단계/메뉴 이동과 화면 재실행 동안 유지됩니다. 브라우저 새로고침·세션 종료·서버 재시작 후 복원은 보장하지 않습니다. DB/원본 CSV에 저장하지 않습니다.')
    applied=st.session_state.get('farm_record')
    if applied:
        st.success('마지막 적용 자료 유지 중 · '+applied.label+' · '+applied.input_kind)
        with st.expander('마지막 적용값 확인 (아래 입력 초안과 별도)',expanded=False):
            st.write(STAGES[STAGE_IDS.index(applied.stage_id)]+f' · 일사량 {applied.solar_radiation:g} J/cm²/day · 외기 {applied.outside_temperature:g}℃')
            st.table([{'항목':LABELS[k],'적용값':v if v is not None else '미입력','단위':UNITS[k]} for k,v in applied.values.items()])
            st.caption('CSV 업로더가 비어 있어도 최종 적용값은 남아 있습니다. 새 초안은 최종 적용할 때만 분석에 반영됩니다.')
    st.session_state.setdefault('manual_draft',empty_draft())
    manual,upload=st.tabs(['직접 입력','CSV 업로드'])
    with manual:
        draft=st.session_state['manual_draft']
        step=st.session_state.get('manual_step',0)
        done=st.session_state.get('manual_completed',[])
        st.progress(len(done)/6,text=f'STEP {step+1:02d} / 06 · {STEPS[step]}')
        with st.expander('전체 단계와 진행 상태'):
            for i,name in enumerate(STEPS):
                st.write(f'{i+1:02d}. {name} · '+('현재 단계' if i==step else '완료' if i in done else '진행 전'))
        st.button('전체 입력 초기화',key='manual_reset',on_click=reset_draft,
                  help='직접 입력 초안만 비웁니다. 마지막으로 적용한 농가와 분석 결과는 유지합니다.')
        st.subheader(f'STEP {step+1:02d}. {STEPS[step]}')
        if step==0:
            st.text_input('입력 이름 또는 농가명 (선택)',value=draft['label'],key='manual_label',on_change=remember,args=('label',))
            st.caption('작물: 완숙토마토 · 시설: 비닐 온실')
            st.radio('자료 구분',kinds,index=kinds.index(draft['input_kind']) if draft['input_kind'] in kinds else 0,key='input_kind',horizontal=True,on_change=remember,args=('input_kind',))
            st.selectbox('생육 시기 · 필수',STAGES,index=STAGES.index(draft['stage']) if draft['stage'] in STAGES else None,
                         placeholder='생육 시기를 선택하세요',key='manual_stage',on_change=remember,args=('stage',))
            render_context_input()
        elif step<5:
            cols=st.columns(2)
            for i,key in enumerate(STEP_FIELDS[step]):
                with cols[i%2]: numeric_field(key,draft)
            if step==1:
                st.caption('표시 단위로 입력하세요. 외기기온의 평균/최고/최저 구분 및 일사량 집계 기간을 원자료와 대조하세요.')
        else:
            numeric_field('yield',draft)
            definitions()
            st.multiselect('집계 기간·측정 정의를 확인한 항목',METRICS,default=draft['confirmed'],
                           format_func=lambda k:f'{LABELS[k]} ({UNITS[k]})',key='manual_confirmed',on_change=remember,args=('confirmed',))
            try:
                record=draft_record(draft)
                preview(frame,record,draft['confirmed'],True)
                context=validate_context(st.session_state.get('manual_context_draft'))
                preview_context(context)
                st.checkbox('전체 입력값과 자료 구분을 확인했습니다',key='manual_review')
                if st.button('최종 입력 적용',type='primary',key='apply_manual'):
                    if not st.session_state.get('manual_review',False):
                        st.session_state['manual_error']='전체 입력값과 자료 구분을 확인한 뒤 적용해 주세요.'
                    else:
                        apply_record(record,draft['confirmed'],True)
                        bind_context(st.session_state,record,asdict(context))
                        st.session_state['manual_applied']=True
                        st.session_state['manual_completed']=list(range(6))
                        st.session_state.pop('manual_error',None)
                        st.success('입력을 적용했습니다. 새 자료 기준으로 비교 후보를 다시 선정합니다.')
            except ValueError as exc:
                st.error(str(exc)+' 이전 단계에서 입력을 수정해 주세요.')
        if st.session_state.get('manual_error'):st.error(st.session_state['manual_error'])
        left,right=st.columns(2)
        left.button('이전 단계',key='manual_previous',disabled=step==0,on_click=move_step,args=(-1,))
        if step<5:right.button('다음 단계',key='manual_next',type='primary',on_click=move_step,args=(1,))
        if st.session_state.get('manual_applied'):
            st.info('적용 완료 · 입력값을 수정하면 다시 최종 확인 후 적용하세요.')
            st.button('입력값 수정',key='manual_edit',on_click=lambda:st.session_state.update(manual_step=0))
    with upload:
        kind=st.radio('CSV 자료 구분',kinds,key='csv_kind',horizontal=True)
        st.download_button('빈 CSV 양식 다운로드',extended_template(),'farm_input_template.csv','text/csv',key='download_template')
        with st.expander('CSV 열 이름·단위·생육 시기 안내'):
            st.dataframe(pd.DataFrame([{'CSV 열':k,'항목':LABELS[k],'단위':UNITS[k],
                                      '입력 구분':'필수' if k in ('solar_radiation','outside_temperature') else '선택'}
                                     for k in ['solar_radiation','outside_temperature',*METRICS]]),hide_index=True,width='stretch')
            st.dataframe(pd.DataFrame({'stage_id':STAGE_IDS,'생육 시기':STAGES}),hide_index=True,width='stretch')
            st.caption('stage_id(생육 시기)는 필수, label(입력 이름)은 선택입니다. UTF-8/BOM·CP949, 한국어/NFC/NFD 헤더 지원. 단위 행 없이 최대 1,000행/5MB. 빈 값과 -는 결측입니다.')
            st.table([{'선택 열':'context_'+k,'항목':CONTEXT_LABELS[k],'선택값':' / '.join(o)} for k,o in CONTEXT_OPTIONS.items()])
            st.table([{'선택 열':'context_'+k,'항목':label,'선택값':'true / false (빈 값은 미확인)'} for k,label in CHECKS.items()])
            st.caption('기존 CSV도 그대로 지원합니다. context_ 선택 열은 위 코드 또는 한국어 선택명을 사용하며 확인 열(context_confirmed 등)은 true/false입니다. 누락한 조건은 추정하지 않습니다.')
        upload_allowed=not restricted or st.checkbox('이 파일은 개인정보·실제 농가 자료가 없는 가상 테스트 CSV이며 호스팅 서버 전송을 확인했습니다.',key='public_upload_ack')
        file=st.file_uploader('농가 데이터 CSV',type=['csv'],key='farm_csv') if upload_allowed else None
        if file is not None:
            try:
                content=file.getvalue()
                records,contexts=read_context_csv(content,input_kind=kind)
                signature=hashlib.sha256(content).hexdigest()
                if st.session_state.get('csv_signature')!=signature:
                    for k in ('csv_row','csv_units','csv_confirmed','csv_review'):st.session_state.pop(k,None)
                    st.session_state['csv_signature']=signature
                    st.session_state.pop('csv_selected_signature',None)
                st.dataframe(pd.DataFrame([{'입력 이름':r.label,'시기':STAGES[STAGE_IDS.index(r.stage_id)],'일사량':r.solar_radiation,'외기기온':r.outside_temperature} for r in records]),hide_index=True,width='stretch')
                index=st.selectbox('비교할 데이터 행',range(len(records)),format_func=lambda i:f'{i+1}번째 데이터 · {records[i].label}',key='csv_row')
                if st.session_state.get('csv_selected_signature')!=(signature,index,kind):
                    for k in ('csv_units','csv_confirmed','csv_review'):st.session_state.pop(k,None)
                    st.session_state['csv_selected_signature']=(signature,index,kind)
                definitions()
                units=st.checkbox('선택 행의 단위가 양식과 같음을 확인했습니다',key='csv_units')
                confirmed=st.multiselect('CSV에서 집계 기간·측정 정의를 확인한 항목',METRICS,format_func=lambda k:LABELS[k],key='csv_confirmed')
                preview(frame,records[index],confirmed,units)
                preview_context(contexts[index])
                review=st.checkbox('선택 행의 전체 입력값과 자료 구분을 확인했습니다',key='csv_review')
                if st.button('선택한 CSV 행 적용',type='primary',key='apply_csv'):
                    if not review:st.error('선택 행의 전체 입력값을 확인한 뒤 적용해 주세요.')
                    else:
                        apply_record(records[index],confirmed,units)
                        bind_context(st.session_state,records[index],asdict(contexts[index]))
                        st.session_state['manual_applied']=False
                        st.session_state['csv_applied_signature']=(signature,index,kind)
                        st.success('선택한 CSV 행을 적용했습니다. 단위 미확인 항목은 비교를 보류합니다.')
                if st.session_state.get('csv_applied_signature')==(signature,index,kind):
                    st.button('입력값 수정',key='csv_edit',on_click=edit_csv)
                    st.caption('다른 행을 선택하거나 수정한 CSV를 다시 업로드한 뒤 확인·적용하세요. 파일의 수치는 원본 CSV 편집기에서 수정하며, 다시 적용하기 전 분석 자료는 유지됩니다.')
            except ValueError as exc:st.error(str(exc))
    if st.session_state.get('farm_record') is not None:
        st.caption('분석 화면은 마지막으로 적용한 자료만 사용합니다. 초안 수정/초기화로 분석 결과는 바뀌지 않습니다.')
        st.button('종합 대시보드로 이동',key='input_dashboard',on_click=go_to,args=('종합 대시보드',))
        st.button('우수농가 환경 비교로 이동',key='go_compare',on_click=go_to,args=('우수농가 환경 비교',))
        st.button('적용한 자료 지우기',key='clear_record',on_click=clear_applied,
                  help='현재 분석에 적용한 자료와 기준 후보를 지웁니다. 직접 입력 초안은 유지합니다.')
