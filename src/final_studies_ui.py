"""최종 연구 사례를 기존 화면 내부에서 명시적으로 실행한다. 외부 API 사용 없음."""
from pathlib import Path
import pandas as pd
import plotly.express as px
import streamlit as st
from .final_studies import weekly_replay,growth_type,top_references,prepare_hourly,risk_events,recent_risks,GROWTH
from .benchmark import LABELS,UNITS,STAGES,STAGE_IDS

def weekly_panel(root):
    with st.expander('최종 보고서 · 조사 시점별 생산량 연구 재현',expanded=False):
        st.caption('보고서 원 코드 숫자 척도와 mm→cm 교정 결과를 분리합니다. 기간·급액 대상 미확인으로 실제 주별/총수확량으로 확정하지 않습니다.')
        source=st.radio('연구 입력 자료',['저장된 혜리 연구 사례','CSV 업로드'],key='final_yield_source')
        upload=st.file_uploader('주별 연구 CSV',type='csv',key='final_yield_csv') if source=='CSV 업로드' else None
        ack=st.checkbox('실제 농가 운영 예측이 아닌 단위 오류·외삽을 포함할 수 있는 연구 재현임을 확인했습니다.',key='final_yield_ack')
        if st.button('조사 시점별 연구 계산',disabled=not ack,key='final_yield_run'):
            try:
                if source=='CSV 업로드':
                    if upload is None:raise ValueError('CSV를 선택하세요.')
                    try:d=pd.read_csv(upload,encoding='utf-8-sig')
                    except UnicodeDecodeError:upload.seek(0);d=pd.read_csv(upload,encoding='cp949')
                else:d=pd.read_csv(next((Path(root)/'data/team_data/model_2').glob('*.csv')))
                tables=[]
                for corrected in [False,True]:
                    result=weekly_replay(root,d,confirmed=ack,correct_units=corrected);tables.append(result)
                    st.write('화방높이 mm→cm 교정' if corrected else '원 코드 숫자 척도 재현 (단위 미교정)')
                    st.write(f"전체 {len(result)}행 · 계산 {result['원 모델 출력'].notna().sum()}행 · 제외 {result['원 모델 출력'].isna().sum()}행")
                    st.caption(f"0절단 연구 출력 합계: {result['보고서 방식 0절단 출력'].sum():.4f} · 실제 총생산량 kg 아님")
                    st.dataframe(result,hide_index=True,width='stretch')
                    plot=result.copy();plot['조사 순서']=range(1,len(plot)+1)
                    st.plotly_chart(px.line(plot,x='조사 순서',y=['원 모델 출력','보고서 방식 0절단 출력'],markers=True),width='stretch')
                st.download_button('단위 처리별 연구 결과 CSV',pd.concat(tables).to_csv(index=False).encode('utf-8-sig'),'weekly_research.csv','text/csv')
            except (ValueError,FileNotFoundError,StopIteration) as exc:st.error(str(exc) or '연구 입력 자료 미확보')

def growth_panels(root,frame):
    from .growth_research import load_growth_bundle
    bundle=load_growth_bundle(root)
    if bundle.ready:
        with st.expander('최종 발표 · 동일 평가 방식의 분류 모델 비교'):
            evaluation=bundle.evaluation
            original=evaluation['experiments']['original_cohort_centering']
            rows=[{'모델':'다수 클래스 기준선','Accuracy':max(evaluation['class_counts'].values())/sum(evaluation['class_counts'].values())}]
            rows.extend({'모델':name,**{k:v for k,v in values.items() if k in ['accuracy','precision','recall','f1']}} for name,values in original.items())
            # Preserve metric names consistently across the baseline and fitted models.
            rows[0]['accuracy']=rows[0].pop('Accuracy')
            st.dataframe(pd.DataFrame(rows),hide_index=True,width='stretch')
            st.plotly_chart(px.bar(pd.DataFrame(rows),x='모델',y='accuracy',range_y=[0,1]),width='stretch')
            st.caption('기준선은 동일 평가 코호트의 다수 클래스 비율입니다. 조건 평균 방식과 학습 시기 평균 방식의 평가는 기존 상세 영역에서 따로 확인하세요.')
    with st.expander('최종 보고서 · 규칙 기반 생육 유형 (RF와 별도)',expanded=False):
        st.caption('같은 시기·동일 조건 칸의 생산량 최대 기준 행들을 사용합니다. ±1.5 SD는 조원 연구 규칙이며 실제 정상·이상 정답이 아닙니다.')
        if st.checkbox('규칙 기반 연구 입력 활성화',key='final_rule_enable'):
            stage=st.selectbox('규칙 연구 생육 시기',STAGE_IDS,format_func=lambda x:STAGES[STAGE_IDS.index(x)],index=None,key='final_growth_stage')
            values={k:st.number_input(f'{LABELS[k]} ({UNITS[k]})',value=None,key='final_rule_'+k) for k in GROWTH}
            if st.button('규칙 연구 분류',key='final_rule_run'):
                if frame is None or stage is None:st.info('기준표와 생육 시기를 확인하세요.')
                else:
                    top=top_references(frame,stage);label,z=growth_type(values,top)
                    st.write(label);st.write({'참고 행 수':len(top),'z값':z})
        st.caption('결측·표준편차 0은 판정 보류. 보고서의 8농가 번호와 기존 F01~F09는 대응 근거 없이 합치지 않습니다. v3 원본 노트북·보고서의 26개 파일 묶음은 미확보입니다.')
    with st.expander('최종 보고서 · 시간별 병·장해 위험 환경 연구',expanded=False):
        st.warning('발병 진단이 아닙니다. 상대습도는 잎 젖음을 대신한 탐색 조건이며 센서 필터·지속시간·등급에는 임의 연구 기준이 포함됩니다.')
        cases=sorted((Path(root)/'reports/smartfarmkorea_private/multiscale_5_4C/plastic').glob('*/provided_hourly_numeric.csv'))
        choice=st.selectbox('시간 기록 연구 자료',['업로드',*[p.parent.name for p in cases]],key='final_sensor_source')
        st.caption('F 가명은 기존 프로젝트의 매칭 기준입니다. 최종 진단 보고서의 농가 1~8 번호와 동일하다고 확정하지 않습니다. 유리 온실은 제외합니다.')
        upload=st.file_uploader('시간별 센서 CSV (수집일·내부-내부온도·내부-내부습도)',type='csv',key='final_sensor_csv') if choice=='업로드' else None
        bridge=st.checkbox('3시간 이하 값 결측 보간 민감도 분석 (원본 보존·누락 시각은 연결하지 않음)',key='final_sensor_bridge')
        if st.button('시간 기록 연구 분석',key='final_sensor_run'):
            if upload is None and choice=='업로드':st.info('시간 기록을 업로드하세요. 평균 환경값으로 지속시간을 계산하지 않습니다.')
            else:
                try:
                    if choice!='업로드':d=pd.read_csv(next(p for p in cases if p.parent.name==choice))
                    else:
                        try:d=pd.read_csv(upload,encoding='utf-8-sig')
                        except UnicodeDecodeError:upload.seek(0);d=pd.read_csv(upload,encoding='cp949')
                    h,quality=prepare_hourly(d,bridge=bridge);fixed=risk_events(h);original=risk_events(h,original_day_bug=True)
                    st.write(quality);st.caption('사용 가능 비율: '+format(quality['valid']/max(quality['hours'],1),'.1%'))
                    st.write('낮 조건 누락 원 코드 / 낮 조건 수정 이벤트 수',len(original),len(fixed))
                    st.dataframe(fixed,hide_index=True,width='stretch')
                    actions={'잎곰팡이병':'잎 젖음과 하엽 상태를 관찰하고 야간 제습·순환팬 운전을 검토',
                        '점무늬병':'실제 반점·잎 젖음을 확인하고 야간 제습·순환팬 운전을 검토',
                        '잿빛곰팡이병':'시든 꽃잎과 상처·결로를 확인하고 위생관리·제습을 검토',
                        '잎마름역병':'실제 증상과 배수 상태를 확인하고 과습 방지 방법을 검토',
                        '낮 고온':'일사·온도 기록과 장치 상태를 확인하고 한낮 차광·환기를 검토',
                        '밤 고온':'외기온·결로 조건을 확인한 뒤 해 진 후 환기 가능성을 검토',
                        '저온 장해':'실제 최저온·생육 단계를 확인한 뒤 보온커튼·난방 운전을 검토'}
                    for name in fixed['유형'].unique():st.write(name+' · '+actions[name])
                    st.caption('조원 최종 보고서 코드4의 관리 방향을 조건부 점검으로 제시합니다. 재배 방식·생육 단계·외기 조건을 확인한 뒤 적용하며 농약 처방이나 자동 제어 명령이 아닙니다.')
                    if len(h):st.dataframe(recent_risks(fixed,h.index[-1]+pd.Timedelta(hours=1)),hide_index=True,width='stretch')
                    for variable,unit in [('temperature','℃'),('humidity','%')]:
                        st.plotly_chart(px.line(h.reset_index(),x=h.index.name or 'index',y=variable,render_mode='svg',labels={variable:unit}),width='stretch')
                    st.download_button('위험 환경 구간 CSV',fixed.to_csv(index=False).encode('utf-8-sig'),'environment_events.csv','text/csv')
                except (ValueError,KeyError) as exc:st.error(str(exc))

def comparison_confirmation(record):
    if record is None:return
    from .benchmark import METRICS
    from .farm_session import checkpoint_farm
    with st.expander('비교가 보류되나요? 적용 자료의 단위·측정 정의 확인'):
        st.caption('표준 CSV 열 이름만으로 단위·집계 정의를 확인했다고 간주하지 않습니다. 아래 확인은 이 적용 자료에만 저장됩니다.')
        rev=str(st.session_state.get('input_revision',0))
        ok=st.checkbox('표시 단위와 실제 측정 단위가 같습니다',value=st.session_state.get('units_confirmed',False),key='final_compare_units_'+rev)
        confirmed=st.multiselect('집계 기간·측정 정의까지 일치하거나 테스트에서 동일하다고 가정한 항목',METRICS,default=st.session_state.get('confirmed_variables',[]),format_func=lambda x:LABELS[x],key='final_compare_definitions_'+rev)
        if st.button('이 적용 자료의 비교 확인 저장',key='final_compare_apply'):
            from .farm_session import apply_farm
            context=st.session_state.get('applied_farm_context')
            chosen=st.session_state.get('chosen_reference_id')
            apply_farm(st.session_state,record,confirmed,ok)
            st.session_state['chosen_reference_id']=chosen
            if context is not None:
                from .farm_context import bind_context
                bind_context(st.session_state,record,context.get('values'))
            checkpoint_farm(st.session_state);st.rerun()
