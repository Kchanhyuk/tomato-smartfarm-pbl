"""문자 TF-IDF에 질문의 시간대·복합 주제 제약을 더한다. 관리 우선순위 점수가 아니다."""
import re
from sklearn.feature_extraction.text import TfidfVectorizer
from sklearn.metrics.pairwise import cosine_similarity

def intent_groups(question,previous_topics=()):
    from .chatbot_knowledge import normalize,topics_for
    q=normalize(question);groups=list(topics_for(question))
    if any(w in q for w in ('병해','장해','곰팡이','배꼽썩음','열과','병든','증상')):
        groups.insert(0,'disease')
        if not any(w in q for w in ('생육','초세','생장','줄기','화방','착과','개화')):
            groups=[g for g in groups if g!='growth']
    if not groups:groups=list(previous_topics)
    return list(dict.fromkeys(groups))

def retrieve_focused(corpus,question,*,limit=4,previous_topics=()):
    from .chatbot_knowledge import normalize
    docs=list(corpus.documents)
    if not docs:return []
    q=normalize(question);groups=intent_groups(question,previous_topics)
    if not groups:return []
    night=any(w in q for w in ('야간','새벽','밤'));day=any(w in q for w in ('주간','한낮','낮 온도','낮온도'))
    disease='disease' in groups;research='research' in groups
    query=' '.join([q]*3)+ ' '+' '.join(groups)
    texts=[normalize(d.topic+' '+d.body+' '+d.scope) for d in docs]
    vector=TfidfVectorizer(analyzer='char_wb',ngram_range=(2,4),sublinear_tf=True)
    matrix=vector.fit_transform(texts);scores=cosine_similarity(vector.transform([query]),matrix)[0]
    memberships={};rank=[]
    for i,d in enumerate(docs):
        variables=set(d.variables);topic=normalize(d.topic)
        is_disease=any(w in topic for w in ('병','곰팡이','장해','배꼽썩음','열과'))
        if d.source_type=='team_research' and not research:continue
        if is_disease and not disease:continue
        if night and not day and variables=={'day_temperature'}:continue
        if night and not day and d.knowledge_id=='management:soil_temperature':continue
        if day and not night and variables and variables<= {'night_temperature','dawn_temperature'}:continue
        if any(w in q for w in ('양액','수경','급액 ec','급액ec')) and d.knowledge_id in ('public_rda_soil_2018','management:soil_water_stage','management:water_calcium'):continue
        match=set()
        if any('temperature' in k for k in variables):match.add('temperature')
        if 'day_humidity' in variables:match.add('humidity')
        if 'co2' in variables:match.add('co2')
        if variables & {'growth_length','stem_diameter','inflorescence_height'}:match.add('growth')
        if any(k.startswith('irrigation') for k in variables):match.add('irrigation')
        if is_disease:match.add('disease')
        if d.source_type=='team_research':match.add('research')
        if not match.intersection(groups):continue
        score=float(scores[i])+2*len(match.intersection(groups))
        if night:
            score+=7 if variables and variables<= {'night_temperature','dawn_temperature'} else 1 if 'night_temperature' in variables else 0
        if day:score+=7 if variables=={'day_temperature'} else 0
        if 'co2' in groups and ('co2' in q or '이산화탄소' in q):score+=5 if 'co2' in topic or '이산화탄소' in topic else 0
        if '생육 균형' in q or '생육균형' in q or '초세' in q:score+=5 if '균형' in topic or 'growth_balance' in d.knowledge_id else 0
        if '배꼽썩음' in q:score+=10 if d.knowledge_id=='rda2020_check_ber' else 4 if d.knowledge_id=='management:water_calcium' else 0
        memberships[d.knowledge_id]=match;rank.append((score,d))
    rank.sort(key=lambda v:(-v[0],v[1].knowledge_id))
    selected=[];seen=set();limit=max(1,min(limit,4))
    if 'temperature' in groups and not night and not day:
        preferred=['management:day_temperature']
        if 'humidity' in groups:preferred.append('management:air_humidity')
        preferred.append('management:night_temperature')
        available={d.knowledge_id:d for _,d in rank}
        for identity in preferred:
            if identity in available:selected.append(available[identity]);seen.add(identity)
            if len(selected)>=limit:return selected
    # 복합 질문의 각 주제에 최소 한 항목을 배정한 뒤 나머지를 채운다.
    for group in groups:
        if any(group in memberships[d.knowledge_id] for d in selected):continue
        candidate=next((d for _,d in rank if group in memberships[d.knowledge_id] and d.knowledge_id not in seen),None)
        if candidate:selected.append(candidate);seen.add(candidate.knowledge_id)
        if len(selected)>=limit:return selected
    if '병해' in q and '생리장해' in q:
        for words in (('곰팡이','병해'),('배꼽썩음','생리장해','열과')):
            candidate=next((d for _,d in rank if any(w in d.topic for w in words) and d.knowledge_id not in seen),None)
            if candidate:selected.append(candidate);seen.add(candidate.knowledge_id)
            if len(selected)>=limit:return selected
    for _,d in rank:
        if d.knowledge_id not in seen:selected.append(d);seen.add(d.knowledge_id)
        if len(selected)>=limit:break
    return selected
