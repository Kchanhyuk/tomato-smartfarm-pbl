"""기존 해시 검증된 지식·저장 연구의 로컬 검색. 원문/개별 관측을 복제하지 않는다."""
from dataclasses import dataclass,asdict
import re
import unicodedata
from sklearn.feature_extraction.text import TfidfVectorizer
from sklearn.metrics.pairwise import cosine_similarity
from .benchmark import LABELS
from .management import load_knowledge,research_links,citation
from .management_evidence import load_evidence
from .management_decisions import source_text
from .research_scenarios import fingerprint

TOPICS={
 'temperature':('온도','주야간','야간','새벽','밤','난방','보온','덥','춥','고온','저온'),
 'humidity':('습도','결로','환기','잎 물기','곰팡이','다습'),
 'co2':('co2','이산화탄소','광','일사','햇빛','차광'),
 'growth':('생육','초세','생장','줄기','화방','착과','개화','과실','배꼽썩음','열과','병해','생리장해','증상'),
 'irrigation':('급액','관수','양액','배액','배지','근권','ec','ph','물관리','수분'),
 'research':('모델','예측','수확량','생산량','회귀','분류','확률','연구','정확도','성능'),
}
TOPIC_NAMES={'temperature':'온도 관리','humidity':'습도·환기 관리','co2':'광·CO₂ 관리','growth':'생육·착과 관리','irrigation':'급액·근권 관리','research':'연구 결과 해석'}

def normalize(text):
    text=unicodedata.normalize('NFKC',str(text)).casefold()
    return re.sub(r'\s+',' ',text).strip()

def topics_for(question):
    text=normalize(question)
    return tuple(k for k,words in TOPICS.items() if any(normalize(w) in text for w in words))

def expanded(text):
    topics=topics_for(text)
    return normalize(text)+' '+' '.join(' '.join(TOPICS[t]) for t in topics)

@dataclass(frozen=True)
class ChatDocument:
    knowledge_id:str
    topic:str
    body:str
    variables:tuple
    source_type:str
    document:str
    publisher:str
    year:int|None
    location:str
    url:str
    scope:str
    limitations:str
    source_hash:str
    verified:bool=True
    publication_allowed:bool=False

    def metadata(self):return {k:v for k,v in asdict(self).items() if k!='body'}

@dataclass(frozen=True)
class Corpus:
    documents:tuple
    fingerprint:str
    notices:tuple=()

def load_corpus(root,knowledge=None,evidence=None,links=None):
    knowledge=knowledge or load_knowledge(root);evidence=evidence or load_evidence(root);links=links or research_links(root)
    docs=[];notices=[]
    for i in knowledge.items if knowledge.status=='ready' else ():
        docs.append(ChatDocument(i['knowledge_id'],i['topic'],i['summary']+' '+i['field_checks'],tuple(i['variables']),
            'official',i['source_document'],'농촌진흥청',2020,citation(i),i['source_url'],
            i['cultivation_method']+' · '+i['growth_stage']+' · '+i['applicability'],i['limitations'],i['source_sha256']))
    for i in evidence.items if evidence.status=='ready' else ():
        # 문헌 수치의 일반화/명령을 피하고 검증 범위·조건을 함께 검색한다.
        body=i['topic']+' · '+i['scope']+' · '+i['limitations']
        if i['bounds'] is not None:body+=f" 문헌의 조건별 참고: {i['bounds'][0]:g}–{i['bounds'][1]:g} {i['unit']} (농가 설정값/위험 경계 아님)."
        docs.append(ChatDocument('management:'+i['id'],i['topic'],body,tuple(i['variables']),'official',
            i['source_document'],'농촌진흥청',2020,source_text(i),i['source_url'],
            i['scope']+' · 적용 조건 '+str(i['conditions']),i['limitations'],i['source_sha256']))
    if knowledge.status!='ready':notices.append(knowledge.message)
    if evidence.status!='ready':notices.append(evidence.message)
    factor=links['factor']
    if factor.ready:
        for r in factor.analysis['within_coefficients']:
            body=(f"{LABELS[r['variable']]}: 기준표 동일 조건 내1SD 효과 {r['coefficient']} {r['coefficient_unit']}; "
                  f"95% CI [{r['ci95_lower']}, {r['ci95_upper']}]. 인과효과·농가별 증감량이 아니며 CI와 불확실성을 함께 확인합니다.")
            docs.append(ChatDocument('research:factor:'+r['variable'],LABELS[r['variable']]+' 회귀 연구',body,(r['variable'],),
                'team_research','승현 · 저장 환경 요인 회귀 연구','조원 연구',None,'기준표 조건 내 회귀 · 저장 분석 결과','',
                '농촌진흥청 기준표 내부 연구; 독립 농가 표본 아님','실제 농가 외부 검증 미완료; 인과효과/처방 아님',fingerprint(factor.analysis)))
    y=links['yield_model']
    if y.ready:
        metrics=y.evaluation['random_kfold']['pooled']
        body=(f"혜리의 선형회귀: 입력 {', '.join(LABELS[s['name']] for s in y.metadata['input_schema'])}. "
              f"기준표 무작위 CV MAE {metrics['mae']}, R² {metrics['r2']}. R²는 정확도 백분율이 아닙니다. "
              '급액량 측정 대상·생산량 기간 미확인으로 실제 농가 추론은 제한합니다.')
        docs.append(ChatDocument('research:yield','수확량 예측 연구',body,tuple(s['name'] for s in y.metadata['input_schema']),
            'team_research','혜리 · 저장 수확량 예측 연구','조원 연구',None,'무작위 CV pooled; 그룹/중첩 평가와 구분','',
            '기준표 내부 연구','농가 예측 성능 아님; service_use_allowed=false',y.fingerprint))
    g=links['growth']
    if g.ready:
        body='민성의 RF 두 방식은 조건 평균과 고정 시기 평균을 명시적으로 선택합니다. 클래스는 생산량 순위 대리 라벨입니다. 실제 질병·생육장해 발생 여부나 확률이 아닙니다. 운영 기본 모델은 없습니다.'
        docs.append(ChatDocument('research:growth','생육 이상 대리 분류 연구',body,tuple(g.features),'team_research',
            '민성 · 저장 생산량 순위 대리 분류 연구','조원 연구',None,'조건 그룹 평가; 두 전처리 방식 구분','',
            '기준표 생산량 순위 대리 라벨','실제 진단/병해 확률 아님; service_use_allowed=false',g.fingerprint))
    # 검증된 기존 카탈로그만 사용. HWP/PDF 중복과 조원 미검증 임계값은 추가하지 않는다.
    seen=set();unique=[]
    for doc in docs:
        identity=(doc.source_hash,normalize(doc.body))
        if doc.verified and identity not in seen:seen.add(identity);unique.append(doc)
    if not unique:
        # 공개 검토 패키지에 기존 비공개 지식/모델이 없을 때도 허용된 요약으로 로컬 상담.
        from .chatbot_rights import load_external_knowledge
        external=load_external_knowledge(root)
        unique=list(external['documents'])
        if unique:notices.append('공개 이용 조건 검토 요약만 사용합니다. 기존 PDF/연구 근거는 이 구성에 없습니다.')
    return Corpus(tuple(unique),fingerprint([asdict(d) for d in unique]),tuple(notices))

def retrieve(corpus,question,*,limit=4,previous_topics=()):
    from .chatbot_retrieval import retrieve_focused
    return retrieve_focused(corpus,question,limit=limit,previous_topics=previous_topics)
