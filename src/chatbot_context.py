"""세션의 최종 적용 자료를 기존6단계 함수로 읽는다. 추론·위젯·디스크 저장 없음."""
from dataclasses import asdict
from .farm_context import applied_context,context_identity
from .farm_research_bridge import linked_results
from .management import build_check,load_knowledge,research_links
from .management_evidence import load_evidence
from .decision_support import build_support
from .management_decisions import refine_support
from .farm_management_integration import integrate_management
from .research_scenarios import fingerprint
from .chatbot_knowledge import load_corpus

def build_chat_context(root,frame,state):
    record=state.get('farm_record');knowledge=load_knowledge(root);evidence=load_evidence(root);links=research_links(root)
    corpus=load_corpus(root,knowledge,evidence,links);ctx=applied_context(state,record)
    options=dict(candidate_id=state.get('chosen_reference_id'),confirmed_variables=state.get('confirmed_variables',()),
                 units_confirmed=state.get('units_confirmed',False))
    report=build_check(frame,record,knowledge=knowledge,links=links,**options)
    args={k:v for k,v in options.items() if k!='candidate_id'}
    support=refine_support(build_support(report,knowledge,links,record,**args),report,evidence,ctx,**args)
    results=linked_results(state,links,frame)
    analysis=integrate_management(report,support,ctx,links,record,results)
    identity=fingerprint(dict(record=context_identity(record,state.get('input_revision',0)),
        candidate=state.get('chosen_reference_id'),confirmed=sorted(state.get('confirmed_variables',())),
        units=state.get('units_confirmed',False),context=asdict(ctx),corpus=corpus.fingerprint,
        results=results,analysis_identity=analysis['identity']))
    from .research_flow import validated_links,study_references
    flow=validated_links(root,state,frame);studies=study_references(state)
    identity=fingerprint(dict(base=identity,local_flow=flow,study_references=studies))
    return dict(record=record,corpus=corpus,analysis=analysis,identity=identity,local_flow_results=flow,local_study_references=studies,
        units_confirmed=state.get('units_confirmed',False),confirmed_variables=tuple(state.get('confirmed_variables',())))
