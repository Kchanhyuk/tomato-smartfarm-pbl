"""5-7 대리 분류 연구 UI. 실제 농가 입력/기준 후보와 테스트 초안/결과를 분리한다."""
from dataclasses import asdict
import json

import pandas as pd
import streamlit as st

from .benchmark import LABELS,STAGES,STAGE_IDS
from .factor_research import fixed_text
from .yield_research import runtime_status,finite
from .growth_research import (VARIANTS,ASSUMPTION,load_growth_bundle,metrics_table,confusion_figure,
    inspect_growth_model,importance_figure,prepare_growth_input,growth_input_domain,predict_growth_test,
    applied_growth_readiness)


def _save_draft():
    st.session_state['growth_test_draft']={
        'variant':st.session_state.get('growth_variant'),'stage':st.session_state.get('growth_stage'),
        'condition':st.session_state.get('growth_condition'),
        'values':{k[len('growth_value_'):]:v for k,v in st.session_state.items() if k.startswith('growth_value_')},
        'ack':st.session_state.get('growth_assumption',False)}
    st.session_state.pop('growth_test_result',None)


def _model_changed():
    variant=st.session_state.get('growth_variant')
    for key in list(st.session_state):
        if key.startswith('growth_value_') or key in ('growth_stage','growth_condition','growth_sample','growth_assumption'):
            st.session_state.pop(key,None)
    st.session_state['growth_test_draft']={'variant':variant,'stage':None,'condition':None,'values':{},'ack':False}
    st.session_state.pop('growth_test_result',None);st.session_state.pop('growth_importance',None)


def _stage_changed():
    st.session_state.pop('growth_condition',None);st.session_state.pop('growth_sample',None)
    st.session_state['growth_assumption']=False
    _save_draft()


def _condition_changed():
    st.session_state.pop('growth_sample',None)
    st.session_state['growth_assumption']=False
    _save_draft()


def _load_sample(values):
    for key,value in values.items():st.session_state['growth_value_'+key]=float(value) if finite(value) else None
    st.session_state['growth_assumption']=False
    _save_draft()


def _reset_test():
    for key in list(st.session_state):
        if key.startswith('growth_value_') or key in ('growth_stage','growth_condition','growth_sample','growth_assumption','growth_variant'):
            st.session_state.pop(key,None)
    for key in ('growth_test_draft','growth_test_result','growth_importance'):st.session_state.pop(key,None)


def _stage_label(sid):return STAGES[STAGE_IDS.index(sid)]


def render_growth_research(root,frame,go_to):
    from .research_flow_ui import growth_main
    return growth_main(root,frame,go_to)
    from .final_studies_ui import growth_panels
    growth_panels(root,frame)
    st.title('생육 이상 진단')
    st.caption('민성님의 Random Forest 분류 연구 · 생산량 순위 대리 라벨')
    bundle=load_growth_bundle(root)
    if not bundle.ready:
        st.error(bundle.message)
        st.info('연구 결과 표시를 보류하며 자동 재생성/모델 선택/실제 농가 진단을 하지 않습니다.')
        return
    meta=bundle.metadata
    st.info('연구용 모델 · 실제 농가 진단 제한 · service_use_allowed=false · 운영 기본 모델 없음')
    cols=st.columns(2)
    cols[0].metric('학습 기준표 행 수',str(meta['data']['rows'])+'행')
    cols[1].metric('모델 입력 변수 수',str(len(bundle.features))+'개')
    st.caption(f"{meta['data']['cells']}개 조건 구간 · GroupKFold(5) 조건 분리 · 기준표 재구성 실험이며 실제 농가 수나 외부 진단 성능이 아닙니다.")
    classes=bundle.variants['original_condition_centering']['metadata']['output']['classes']
    st.write('대리 클래스 정의 · 0: '+classes['0']+' / 1: '+classes['1'])
    counts=bundle.evaluation['class_counts']
    st.caption(f"클래스별 기준 행 수 · 0: {counts['not_lower']}행 · 1: {counts['lower']}행. "
               '생산량 내림차순 평균 순위가 조건 행 수와 같으면1이며 실제 생육/병해 정답이 아닙니다.')
    st.dataframe(metrics_table(bundle).rename(columns={'accuracy':'Accuracy','precision':'Precision','recall':'Recall','f1':'F1-score'}),
                 hide_index=True,width='stretch')
    draft=st.session_state.get('growth_test_draft',{})
    previous=draft.get('variant')
    variant=st.selectbox('연구 모델을 명시적으로 선택하세요',list(VARIANTS),
        index=list(VARIANTS).index(previous) if previous in VARIANTS else None,
        format_func=VARIANTS.get,placeholder='운영 기본 모델을 자동 선정하지 않습니다',key='growth_variant',on_change=_model_changed)
    if variant:
        vm=bundle.variants[variant]['metadata']; metrics=bundle.variants[variant]['metrics']
        for start in (0,2):
            cols=st.columns(2)
            for col,key,label in zip(cols,('accuracy','precision','recall','f1')[start:start+2],('Accuracy','Precision','Recall','F1-score')[start:start+2]):
                col.metric(label,f"{metrics[key]:.4f}")
        st.caption('Precision/Recall/F1은 대리 클래스1 기준입니다. 같은 선택 모델·평가의 저장 지표와 혼동행렬을 표시합니다.')
        st.plotly_chart(confusion_figure(bundle,variant),width='stretch',key='growth_confusion',config={'displaylogo':False})
        st.subheader('저장 RF의 변수 중요도')
        ready,message=runtime_status(bundle)
        if not ready:st.warning(message)
        if st.button('선택 모델의 저장 중요도 불러오기',key='growth_load_importance',disabled=not ready):
            st.session_state['growth_importance']=(variant,bundle.fingerprint,inspect_growth_model(root,variant))
        saved=st.session_state.get('growth_importance')
        if saved and saved[:2]==(variant,bundle.fingerprint):
            if saved[2].status=='research_info':
                st.plotly_chart(importance_figure(saved[2].output),width='stretch',key='growth_importance_chart',config={'displaylogo':False})
                st.caption(saved[2].message+' · 상관 변수/분할 특성에 영향을 받으며 방향·관리 우선순위·개별 농가 위험 원인이 아닙니다.')
            else:st.error(saved[2].message)
        else:st.caption('명시적으로 불러오면 저장된 전체 학습 모델의 중요도를 확인합니다. 새로운 모델을 학습하지 않습니다.')

    with st.expander('두 전처리 방식·평가의 차이와 한계'):
        st.markdown('**기존 조건 평균 방식**')
        st.write('평가에서는 분할 전 동일 조건 전체 X 평균을 제거하여 보류 행/집단 정보가 사용됐습니다. '
                 '저장 Pipeline은 기존 기준표 조건 평균을 고정하므로 새 입력의 평가·추론 표현이 다를 수 있습니다. '
                 '정확한 저장 조건 키가 필요하며 누락 평균을 임의/최근접 평균으로 대체하지 않습니다.')
        st.markdown('**학습 시기 평균 고정 방식**')
        st.write('추가 민감도 평가에서는 훈련 폴드의 시기 평균만 사용합니다. 저장 Pipeline은 전체 학습 시기 평균을 고정한 별도 표현입니다. '
                 '평가의 미관측 시기 fallback과 달리 저장 Pipeline의 미지원 시기는 거부합니다. 현재 알려진 시기 평균은 모두 확보됐습니다.')
        st.caption('같은 대리 라벨/조건 분할을 사용했어도 전처리와 사용 정보가 다릅니다. 성능 차이를 누수의 양이나 실제 진단 개선으로 해석하거나 운영 모델을 자동 선택하지 않습니다.')
        for v in VARIANTS:
            st.write(VARIANTS[v]+' · '+bundle.variants[v]['metadata']['inference_difference_from_cv'])
            st.dataframe(pd.DataFrame(bundle.variants[v]['metrics']['folds']),hide_index=True,width='stretch')

    direct,applied=st.tabs(['연구용 분류 테스트','현재 적용 농가 상태 확인'])
    with direct:
        if variant is None:
            st.info('연구 모델을 먼저 선택하세요. 테스트를 자동 실행하거나 농가 자료를 가져오지 않습니다.')
        else:
            draft=st.session_state.get('growth_test_draft',{})
            stages=sorted(bundle.training.stage_id.unique(),key=STAGE_IDS.index)
            prior=draft.get('stage')
            stage=st.selectbox('테스트 생육 시기',stages,index=stages.index(prior) if prior in stages else None,
                format_func=_stage_label,placeholder='생육 시기 선택',key='growth_stage',on_change=_stage_changed)
            condition=None
            subset=bundle.training[bundle.training.stage_id.eq(stage)]
            if variant=='original_condition_centering':
                options=subset.condition_id.drop_duplicates().tolist();prior=draft.get('condition')
                condition=st.selectbox('정확한 저장 환경 조건 키',options,index=options.index(prior) if prior in options else None,
                    placeholder='시기·일사·외기 구간을 확인해 선택',key='growth_condition',on_change=_condition_changed,disabled=not bool(options))
                subset=subset[subset.condition_id.eq(condition)]
            else:st.caption('이 방식은 지원 생육 시기 평균을 사용합니다. 조건 키/외부 환경을 추정해서 추가하지 않습니다.')
            reference=condition if variant=='original_condition_centering' else stage
            if reference is not None:
                missing=bundle.variants[variant]['means'].loc[reference].isna()
                if missing.any():st.warning('참조 평균 미확보: '+', '.join(LABELS[k] for k in missing.index[missing])+' · 이 참조의 테스트를 보류합니다.')
            with st.expander('학습 기준표 행으로 기능 확인용 초안 불러오기 · 선택 사항'):
                choices=subset.reference_id.tolist()
                sample=st.selectbox('테스트용 기준표 행',choices,index=None,key='growth_sample',disabled=not bool(choices))
                data=subset.loc[subset.reference_id.eq(sample),list(bundle.features)]
                st.button('선택 기준 행을 테스트 초안에 불러오기',key='growth_load_sample',disabled=data.empty,
                    on_click=_load_sample,args=(data.iloc[0].to_dict() if not data.empty else {},))
                st.caption('이미 학습에 사용한 기준 행의 기능 재현입니다. 새 농가/외부 성능 검증이 아니며 적용 농가 상태를 변경하지 않습니다.')
            values={}; units={s['name']:s['unit'] for s in meta['input_schema']}
            groups={'생육':bundle.features[:3],'온실 환경':bundle.features[3:9],'급액':bundle.features[9:]}
            for group,features in groups.items():
                with st.expander(group+' 입력 · 연구 테스트는 완전 입력',expanded=True):
                    for key in features:
                        spec=next(s for s in meta['input_schema'] if s['name']==key)
                        values[key]=st.number_input(LABELS[key]+' ('+spec['unit']+')',value=draft.get('values',{}).get(key),
                            step=.1,key='growth_value_'+key,on_change=_save_draft,help=spec['definition'])
            st.caption('저장 Pipeline은 결측 대체기를 포함하지만 허용 결측 패턴/최소 관측 수가 미확정이라 웹 테스트는14개 완전 입력만 허용합니다. '
                       '길이는 표시된cm/mm를 사용하며 급액량 원 척도/0을 임의로 환산·대체하지 않습니다.')
            request=None;domain=None
            if stage is not None and (variant!='original_condition_centering' or condition is not None) and all(v is not None for v in values.values()):
                try:
                    request=prepare_growth_input(bundle,variant,stage,condition,values,units)
                    domain,reason=growth_input_domain(bundle,request)
                    (st.caption if domain=='within_domain' else st.warning)(reason)
                except ValueError as exc:st.error(str(exc))
            else:st.caption('모델별 참조와14개 입력을 확인하면 테스트 가능 여부를 표시합니다.')
            ack=st.checkbox(ASSUMPTION,value=bool(draft.get('ack',False)),key='growth_assumption',on_change=_save_draft)
            st.button('분류 테스트 초안 초기화',key='growth_reset',on_click=_reset_test)
            ready,_=runtime_status(bundle)
            if st.button('연구용 분류 실행',key='growth_run',type='primary',disabled=not(ready and ack and domain=='within_domain')):
                response=predict_growth_test(root,request,assumptions_confirmed=ack)
                st.session_state['growth_test_result']=(request,bundle.fingerprint,response)
            saved=st.session_state.get('growth_test_result')
            if saved and saved[0]==request and saved[1]==bundle.fingerprint and ack:
                response=saved[2]
                if response.status=='research_only':
                    result=response.output
                    st.subheader('생산량 순위 대리 라벨의 연구용 분류 결과')
                    st.write('대리 클래스 '+str(result['predicted_class'])+' · '+result['class_meaning'])
                    st.dataframe(pd.DataFrame([{'대리 클래스':str(i),'의미':classes[str(i)],'RF 클래스 확률':result['class_probabilities'][str(i)]} for i in (0,1)]),
                        hide_index=True,width='stretch')
                    st.caption(result['probability_meaning']+' · 실제 질병/생육장해 발생 확률로 해석하지 않습니다.')
                    st.caption('선택 연구 모델 '+VARIANTS[result['variant']]+' · 버전 '+response.model_version)
                    with st.expander('실제 전달 입력·중심화/변환 값'):
                        st.write('생육 시기: '+result['stage_id']+' · 조건 키: '+str(result['condition_id'] or '해당 없음'))
                        st.dataframe(pd.DataFrame([{'변수':LABELS[k],'입력값':result['actual_pipeline_input'][k],
                            '단위':result['units'][k],'중심화 값':result['centered_values'][k],'변환 후 값':result['transformed_values'][k]}
                            for k in bundle.features]),hide_index=True,width='stretch')
                        st.caption('웹 테스트는 완전 입력/확보된 참조만 사용하여 임의 대체가 없습니다. 저장된 대체기/평균을 재학습하지 않습니다.')
                    st.download_button('분류 연구 결과 JSON 다운로드',data=json.dumps(asdict(response),ensure_ascii=False,indent=2).encode('utf-8'),
                        file_name='growth_proxy_research_test.json',mime='application/json',key='growth_download')
                else:st.error(response.message)
    with applied:
        record=st.session_state.get('farm_record')
        if record:st.write(record.label+' · '+record.input_kind)
        else:st.info('현재 적용 농가 자료가 없습니다. 테스트 초안과 별도로 유지합니다.')
        table,selected=applied_growth_readiness(bundle,frame,record,chosen_id=st.session_state.get('chosen_reference_id'),
            units_confirmed=st.session_state.get('units_confirmed',False),confirmed_variables=st.session_state.get('confirmed_variables',[]))
        st.dataframe(table.astype(str),hide_index=True,width='stretch')
        if selected:st.caption('현재 기준 비교 후보: '+selected+' · 분류 테스트 참조로 자동 복사하지 않습니다.')
        st.caption('입력/비교 준비 상태만 확인합니다. 실제 생육 이상 정답·측정 정의·운영 전처리가 미확정이라 실제 농가 추론은 계속 제한합니다.')
        st.button('농가 데이터 입력으로 이동',key='growth_farm_input',on_click=go_to,args=('농가 데이터 입력',))
    with st.expander('출처·공통 한계 및 병장해 문서의 활용 범위'):
        st.write(meta['provenance']['data_source'])
        for line in meta['limitations']:st.write('• '+line)
        st.caption('시기별 생육 참고 통계는 진단 규칙으로 실행하지 않습니다. 조원 병해/생리장해 문서는 보존하며 이 분류와 결합하지 않았습니다. '
                   '개별 농가 원시 기록/식별정보를 자동 공개하지 않습니다. 환경관리 개선안·챗봇은 이번 범위에 포함하지 않습니다.')
