"""발표용 분석 흐름. 기존 모델·검증 함수만 호출하며 계산을 재정의하지 않는다."""
from dataclasses import asdict
from pathlib import Path
from io import BytesIO
import hashlib,json
import pandas as pd
import plotly.express as px
import streamlit as st
from .benchmark import LABELS,UNITS,STAGES,STAGE_IDS
from .research_scenarios import fingerprint
from .research_flow import save,current,linked,invalidate,draft_from_farm,association,identity
from .yield_research import FEATURES,ASSUMPTION,load_yield_bundle,prepare_test_input,input_domain,predict_research_test,training_statistics,evaluation_table
from .growth_research import load_growth_bundle,VARIANTS,prepare_growth_input,growth_input_domain,predict_growth_test,confusion_figure,inspect_growth_model,importance_figure,metrics_table
from .farm_research_bridge import exact_conditions
from .final_studies import weekly_replay,GROWTH,growth_type,top_references,prepare_hourly,risk_events,recent_risks

GREEN=['#14532D','#537CB3','#87998F']

def read_csv(raw):
    for encoding in ['utf-8-sig','cp949']:
        try:return pd.read_csv(BytesIO(raw),encoding=encoding)
        except UnicodeDecodeError:pass
    raise ValueError('UTF-8 또는 CP949 CSV를 사용하세요.')

def init_session():
    stamp=identity(st.session_state)
    if st.session_state.get('flow_farm_identity')!=stamp:
        for item in st.session_state.get('flow_results',{}).values():item['selected']=False
        for key in list(st.session_state):
            if key.startswith('wf_link_'):st.session_state.pop(key,None)
        st.session_state['flow_farm_identity']=stamp

def reset(prefix,kind):
    for k in list(st.session_state):
        if k.startswith(prefix):st.session_state.pop(k,None)
    invalidate(st.session_state,kind)

def load_inputs(keys,prefix,kind,values):
    for k in keys:
        value=values.get(k)
        st.session_state[prefix+k]=None if value is None or pd.isna(value) else float(value)
    st.session_state[prefix+'ack']=False
    invalidate(st.session_state,kind)

def load_farm(keys,prefix,kind):
    try:
        load_inputs(keys,prefix,kind,draft_from_farm(st.session_state,keys))
        if kind in ('rf','rule'):st.session_state[prefix+'stage']=st.session_state['farm_record'].stage_id
    except ValueError as exc:st.session_state['flow_notice']=str(exc)

def notice():
    if st.session_state.get('flow_notice'):st.warning(st.session_state.pop('flow_notice'))

def result_view(kind,item):
    if not item:return
    st.success('연구 계산 완료 · 입력·모델이 같으면 메뉴 이동/다운로드 후에도 유지됩니다.')
    if kind=='rf':
        st.metric('생산량 순위 대리 클래스',str(item['payload']['predicted_class']))
        st.write('대리 클래스 확률',{str(k):f'{v:.2%}' for k,v in item['payload']['class_probabilities'].items()})
    elif kind=='rule':st.write(item['payload'])
    with st.expander('실제 전달 입력·모델 출력 상세'):
        st.write(item['payload'])
    if item['association']==identity(st.session_state):
        def select():item['selected']=st.session_state['wf_link_'+kind]
        st.checkbox('이 테스트 자료의 환경관리·로컬 상담에 연구 참고로 연결',value=item['selected'],key='wf_link_'+kind,on_change=select)
    else:st.caption('독립 연구 사례입니다. 현재 자료·단위·기간·참조와 일치하지 않아 현재 농가 결과에 연결하지 않습니다.')
    st.download_button('연구 결과 JSON 다운로드',json.dumps(item,ensure_ascii=False,default=str,indent=2).encode('utf-8'),kind+'_research.json','application/json',key='wf_json_'+kind)

def yield_main(root,go_to):
    st.title('수확량 예측');init_session()
    st.caption('연구용 출력 · 실제 농가 추론 제한 · service_use_allowed=false')
    b=load_yield_bundle(root)
    if not b.ready:st.error(b.message);return
    direct,weekly,cases=st.tabs(['현재 자료 활용','주별 생산량 예측','기존 연구 사례'])
    with direct:
        p='wf_y_';notice()
        c=st.columns(2)
        c[0].button('현재 테스트 자료 불러오기',on_click=load_farm,args=(FEATURES,p,'yield'),key='wf_y_load')
        c[1].button('검증용 예시 불러오기',on_click=load_inputs,args=(FEATURES,p,'yield',b.training.iloc[0][list(FEATURES)].to_dict()),key='wf_y_example')
        values={k:st.number_input(f'{LABELS[k]} ({next(s["unit"] for s in b.metadata["input_schema"] if s["name"]==k)})',value=None,key=p+k,on_change=invalidate,args=(st.session_state,'yield')) for k in FEATURES}
        units={s['name']:s['unit'] for s in b.metadata['input_schema']}
        ack=st.checkbox(ASSUMPTION,key=p+'ack')
        request=None;domain=None
        bounds=[]
        for k in FEATURES:
            lo,hi=b.training[k].min(),b.training[k].max();v=values[k]
            bounds.append({'변수':LABELS[k],'현재값':v,'관측 최솟값':lo,'관측 최댓값':hi,'상태':'미입력' if v is None else '범위 내' if lo<=v<=hi else '학습 범위 밖'})
        st.dataframe(pd.DataFrame(bounds),hide_index=True,width='stretch')
        try:
            request=prepare_test_input(values,units,b);domain,message=input_domain(b,request)
            (st.caption if domain=='within_domain' else st.warning)(message)
        except ValueError as exc:st.info(str(exc))
        st.caption('범위 밖 값을 임의로 보정하지 않습니다. 실제 단위·원 기록을 재확인하거나 검증용 기준표 예시를 불러오세요. 관측 범위는 재배 적정 범위가 아닙니다.')
        if st.button('연구용 예측 실행',key='wf_y_run',disabled=not(ack and request and domain=='within_domain')):
            response=predict_research_test(root,request,assumptions_confirmed=True)
            if response.status=='research_only':save(st.session_state,'yield',fingerprint(values),response.output,model=b.fingerprint,association=association(st.session_state,values,FEATURES))
            else:st.error(response.message)
        st.button('입력 초기화',on_click=reset,args=(p,'yield'),key='wf_y_reset')
        item=current(st.session_state,'yield',fingerprint(values),b.fingerprint) if ack else None
        if item:st.metric('모델 연구 출력',f"{item['payload']['value']:.3f} kg/3.3㎡ · 기간 미확인")
        result_view('yield',item)
    with weekly:weekly_main(root,b,case_only=False)
    with cases:weekly_main(root,b,case_only=True)
    with st.expander('모델 성능·학습 분포·교차검증·회귀식·출처'):
        st.dataframe(evaluation_table(b),hide_index=True,width='stretch')
        st.caption('전체 보류 예측 pooled 지표와 평균 fold 지표는 다릅니다. 실제 농가 성능이 아니며 R²는 정확도 백분율이 아닙니다.')
        st.write(b.evaluation['random_kfold']['mean_fold']);st.dataframe(training_statistics(b).rename(columns={'label':'변수','unit':'단위','minimum':'최솟값','maximum':'최댓값','median':'중앙값','q1':'1사분위수','q3':'3사분위수'}),hide_index=True)
        st.write(b.coefficients['equation']);st.write(b.metadata['limitations'])

def weekly_main(root,b,*,case_only):
    prefix='wf_case_' if case_only else 'wf_week_';kind='weekly_case' if case_only else 'weekly_upload'
    raw=None
    if case_only:
        paths=list((Path(root)/'data/team_data/model_2').glob('*.csv'))
        if not paths:st.info('기존 연구 CSV 미확보');return
        raw=paths[0].read_bytes();st.caption('혜리 연구 사례 · 현재 적용 농가와 별도. 버튼 실행은 단위·기간 미확인 연구 재현에 동의하는 것입니다.')
    else:
        f=st.file_uploader('주별 연구 CSV 업로드',type='csv',key=prefix+'file')
        if f:st.session_state[prefix+'raw']=f.getvalue()
        raw=st.session_state.get(prefix+'raw')
        st.caption('필수 열: 양액-(양액)공급량, 줄기직경(mm), 화방높이(mm). 실제 생산량으로 검증된 모델이 아닙니다.')
    signature=fingerprint({'data':hashlib.sha256(raw).hexdigest() if raw else None,'model':b.fingerprint})
    if st.button('기존 연구 사례 실행' if case_only else '주별 연구 재현 실행',key=prefix+'run',disabled=raw is None):
        try:
            d=read_csv(raw)
            tables=[weekly_replay(root,d,confirmed=True,correct_units=x) for x in (False,True)]
            save(st.session_state,kind,signature,tables,model=b.fingerprint)
        except (ValueError,KeyError) as exc:st.error(str(exc))
    item=current(st.session_state,kind,signature,b.fingerprint)
    if not item:return
    tables=item['payload'];table=tables[1]
    for col,label,n in zip(st.columns(3),['전체 조사 수','계산 수','제외 수'],[len(table),table['원 모델 출력'].notna().sum(),table['원 모델 출력'].isna().sum()]):col.metric(label,int(n))
    for name,t in zip(['원 코드 척도 (단위 미교정)','화방높이 mm→cm 교정'],tables):
        st.write(name);st.metric('0절단 잠정 출력 합계',f"{t['보고서 방식 0절단 출력'].sum():.4f}")
        st.caption('실제 총수확량 아님 · 급액량 0·학습 범위 이탈·기간/측정 정의 미확인')
        plot=t.copy();axis=None
        if '조사일' in plot:
            plot['조사일']=pd.to_datetime(plot['조사일'],errors='coerce');axis='조사일'
        elif '주차' in plot:axis='주차'
        if axis:
            fig=px.line(plot.sort_values(axis),x=axis,y='보고서 방식 0절단 출력',markers=True,color_discrete_sequence=GREEN,labels={'보고서 방식 0절단 출력':'연구용 모델 출력'})
            st.plotly_chart(fig,width='stretch',key=prefix+name)
        st.write('학습 개별 범위 이탈/미입력',int((~t['학습 범위']).sum()))
        rows=[]
        for k in FEATURES:
            lo,hi=b.training[k].min(),b.training[k].max()
            rows.append({'항목':LABELS[k],'학습 최솟값':lo,'학습 최댓값':hi,'미입력 수':int(t[k].isna().sum()),'범위 이탈 수':int((t[k].notna()&~t[k].between(lo,hi)).sum())})
        st.dataframe(pd.DataFrame(rows),hide_index=True,width='stretch')
        st.dataframe(t.rename(columns=LABELS),hide_index=True,width='stretch')
    st.download_button('시점별 연구 결과 CSV',pd.concat(tables).rename(columns=LABELS).to_csv(index=False).encode('utf-8-sig'),'weekly_research.csv','text/csv',key=prefix+'csv')

def growth_main(root,frame,go_to):
    st.title('생육 이상 진단');init_session();notice()
    st.caption('RF 대리 분류·규칙 연구 유형·위험 환경은 서로 다른 결과입니다. 실제 발병 진단이 아닙니다.')
    b=load_growth_bundle(root)
    if not b.ready:st.error(b.message);return
    rf,rule,risk=st.tabs(['랜덤 포레스트 연구용 분류','규칙 기반 생육 유형','병·장해 위험 환경 분석'])
    with rf:rf_main(root,frame,b)
    with rule:rule_main(frame)
    with risk:risk_main(root)

def rf_main(root,frame,b):
    p='wf_rf_';keys=tuple(b.features)
    variant=st.selectbox('연구 모델 선택',list(VARIANTS),index=None,format_func=VARIANTS.get,key=p+'variant')
    st.button('현재 테스트 자료 불러오기',on_click=load_farm,args=(keys,p,'rf'),key=p+'load')
    if not variant:st.info('조건 평균과 시기 평균을 혼용하지 않습니다. 모델을 명시적으로 선택하세요.');return
    stage=st.selectbox('생육 시기',STAGE_IDS,index=None,format_func=lambda x:STAGES[STAGE_IDS.index(x)],key=p+'stage')
    subset=b.training[b.training.stage_id.eq(stage)]
    options=subset.condition_id.drop_duplicates().tolist()
    condition=st.selectbox('정확한 환경 조건',options,index=None,key=p+'condition') if variant=='original_condition_centering' else None
    record=st.session_state.get('farm_record');matching=exact_conditions(frame,record)
    if matching:st.caption('현재 자료에 정확히 대응하는 조건: '+' / '.join(matching))
    sample=(subset[subset.condition_id.eq(condition)] if condition else subset).dropna(subset=list(keys))
    if len(sample):st.button('학습 기준표 검증 예시 불러오기',on_click=load_inputs,args=(keys,p,'rf',sample.iloc[0][list(keys)].to_dict()),key=p+'example')
    values={k:st.number_input(f'{LABELS[k]} ({UNITS[k]})',value=None,key=p+k,on_change=invalidate,args=(st.session_state,'rf')) for k in keys}
    ack=st.checkbox('생산량 순위 대리 라벨의 연구 분류이며 실제 질병·생육 이상 확률이 아님을 확인합니다.',key=p+'ack')
    signature=fingerprint(dict(values=values,variant=variant,stage=stage,condition=condition));req=None;domain=None
    try:
        req=prepare_growth_input(b,variant,stage,condition,values,{k:UNITS[k] for k in keys});domain,message=growth_input_domain(b,req)
        (st.caption if domain=='within_domain' else st.warning)(message)
    except ValueError as exc:st.info(str(exc))
    if st.button('연구용 분류 실행',key=p+'run',disabled=not(req and domain=='within_domain' and ack)):
        response=predict_growth_test(root,req,assumptions_confirmed=True)
        if response.status=='research_only':save(st.session_state,'rf',signature,response.output,model=b.fingerprint,association=association(st.session_state,values,keys,stage=stage,condition=condition,conditions=matching))
        else:st.error(response.message)
    result_view('rf',current(st.session_state,'rf',signature,b.fingerprint) if ack else None)
    with st.expander('모델별 성능·혼동행렬·변수 중요도·전처리 한계'):
        table=metrics_table(b).copy()
        for key in ['accuracy','precision','recall','f1']:
            if key in table:table[key]=table[key].map(lambda x:f'{x:.2%}')
        st.dataframe(table.rename(columns={'accuracy':'정확도','precision':'정밀도','recall':'재현율','f1':'F1 점수'}),hide_index=True)
        metrics=b.variants[variant]['metrics']
        for col,k,label in zip(st.columns(4),['accuracy','precision','recall','f1'],['정확도','정밀도','재현율','F1 점수']):col.metric(label,f'{metrics[k]:.2%}')
        st.plotly_chart(confusion_figure(b,variant),width='stretch')
        if st.button('저장 변수 중요도 조회',key=p+'importance'):
            response=inspect_growth_model(root,variant)
            st.session_state['flow_importance']=(variant,b.fingerprint,response)
        importance=st.session_state.get('flow_importance')
        if importance and importance[:2]==(variant,b.fingerprint) and importance[2].status=='research_info':
            st.plotly_chart(importance_figure(importance[2].output),width='stretch')
        st.write(b.metadata['limitations'])

def rule_main(frame):
    p='wf_rule_';st.button('현재 테스트 자료 불러오기',on_click=load_farm,args=(GROWTH,p,'rule'),key=p+'load')
    stage=st.selectbox('규칙 참고 생육 시기',STAGE_IDS,index=None,format_func=lambda x:STAGES[STAGE_IDS.index(x)],key=p+'stage')
    values={k:st.number_input(f'{LABELS[k]} ({UNITS[k]})',value=None,key=p+k,on_change=invalidate,args=(st.session_state,'rule')) for k in GROWTH}
    model=fingerprint(frame.to_csv(index=False)) if frame is not None else 'missing';sig=fingerprint(dict(values=values,stage=stage))
    if st.button('규칙 기반 생육 유형 분석',key=p+'run'):
        if frame is None or stage is None:st.info('기준표와 생육 시기를 확인하세요.')
        else:
            label,z=growth_type(values,top_references(frame,stage));save(st.session_state,'rule',sig,dict(유형=label,z값={LABELS[k]:v for k,v in z.items()},생육시기=stage),model=model,association=association(st.session_state,values,GROWTH,stage=stage) if z else None)
    result_view('rule',current(st.session_state,'rule',sig,model))
    st.caption('±1.5 표본 표준편차, 웃자람→세력 약화→과번무→생장 정체→정상 순서. 결측·0 SD는 보류. 실제 정상·이상 정답이 아닙니다.')

def risk_main(root):
    p='wf_risk_';cases=sorted((Path(root)/'reports/smartfarmkorea_private/multiscale_5_4C/plastic').glob('*/provided_hourly_numeric.csv'))
    choice=st.selectbox('시간 기록 자료',['CSV 업로드',*[x.parent.name for x in cases]],key=p+'source')
    raw=None
    if choice=='CSV 업로드':
        f=st.file_uploader('시간별 센서 CSV',type='csv',key=p+'file')
        if f:st.session_state[p+'raw']=f.getvalue()
        raw=st.session_state.get(p+'raw')
    else:raw=next(x for x in cases if x.parent.name==choice).read_bytes()
    bridge=st.checkbox('3시간 이하 값 결측 보간 민감도 분석',key=p+'bridge')
    sig=fingerprint(dict(data=hashlib.sha256(raw).hexdigest() if raw else None,bridge=bridge));model=hashlib.sha256((Path(__file__).parent/'final_studies.py').read_bytes()).hexdigest()
    if st.button('시간별 위험 환경 분석',key=p+'run',disabled=raw is None):
        try:
            h,q=prepare_hourly(read_csv(raw),bridge=bridge);ev=risk_events(h)
            save(st.session_state,'risk',sig,dict(hourly=h,quality=q,events=ev,case=choice),model=model)
        except (ValueError,KeyError) as exc:st.error(str(exc))
    item=current(st.session_state,'risk',sig,model)
    if item:
        data=item['payload'];h=data['hourly'];q=data['quality'];ev=data['events']
        for col,label,n in zip(st.columns(3),['전체 시간','유효 시간','분석 가능 비율'],[q['hours'],q['valid'],format(q['valid']/max(q['hours'],1),'.1%')]):col.metric(label,n)
        st.dataframe(ev,hide_index=True)
        if len(h):st.dataframe(recent_risks(ev,h.index[-1]+pd.Timedelta(hours=1)),hide_index=True)
        for k,label,unit in [('temperature','내부 온도','℃'),('humidity','내부 습도','%')]:
            plot=h[[k]].reset_index();plot.columns=['측정 시각',label]
            st.plotly_chart(px.line(plot,x='측정 시각',y=label,render_mode='svg',color_discrete_sequence=GREEN,labels={label:label+' ('+unit+')'}),width='stretch')
        st.download_button('위험 환경 구간 CSV',ev.to_csv(index=False).encode('utf-8-sig'),'risk_events.csv','text/csv')
        def select_reference():item['reference_selected']=st.session_state['wf_risk_reference']
        st.checkbox('현재 농가 결과와 분리하여 환경관리·로컬 상담의 독립 연구 참고로 선택',value=item.get('reference_selected',False),key='wf_risk_reference',on_change=select_reference)
        st.caption('독립 시간 기록 사례입니다. 현재 적용 자료에 농가 식별/분석 기간이 없어 동일성을 확인할 수 없으므로 현재 농가 결과로 자동 연결하지 않습니다.')
    st.caption('환경 위험 조건이지 발병 기록이 아닙니다. 센서 필터·지속시간·등급 일부는 조원 임의 연구 기준입니다. 실제 누락 시각은 연속구간을 끊습니다.')

def management_results(root,frame):
    from .research_flow import validated_links,study_references
    results=validated_links(root,st.session_state,frame)
    with st.expander('명시적으로 연결한 유효 연구 결과',expanded=bool(results)):
        if not results:st.info('현재 테스트 자료·측정 정의·기준과 일치하여 선택된 결과가 없습니다.')
        for kind,item in results.items():st.write(kind+' · 연구 참고');st.write(item['payload'])
        for kind,item in study_references(st.session_state).items():
            st.write('별도로 선택한 독립 시간 기록 연구 · 현재 농가 분석에 합산하지 않습니다.');st.write(item)
        if st.session_state.get('flow_results',{}).get('risk'):st.caption('독립 시간 기록 연구는 진단 페이지에 보존됩니다. 현재 농가와 기간·자료 동일성이 확인되지 않아 종합 판단에는 사용하지 않습니다.')
