"""공개 단일 서버의 모든 세션이 공유하는 보수적 호출 상한. 질문/키는 보관하지 않음."""
from collections import deque
from datetime import datetime,timezone
from hashlib import sha256
import os
from threading import RLock
import time

class SharedBudget:
    def __init__(self):self._lock=RLock();self._states={}
    def reserve(self,key,model,*,now=None,day=None):
        now=time.monotonic() if now is None else now
        day=day or datetime.now(timezone.utc).date().isoformat()
        if model not in ('gemini-3.5-flash-lite','gemini-3.8-flash'):return False
        rpm,daily=(10,100) if model=='gemini-3.5-flash-lite' else (4,12)
        # 모델별 분리 계수. 비밀정보 원문은 저장하지 않는다.
        identity=(sha256(key.encode()).digest(),model)
        with self._lock:
            # 키 교체가 반복돼도 상태 메모리를 제한하며 자동 우회 대신 차단한다.
            if identity not in self._states and len(self._states)>=8:return False
            state=self._states.setdefault(identity,dict(day=day,count=0,recent=deque()))
            if day!=state['day']:state.update(day=day,count=0)
            recent=state['recent']
            while recent and now-recent[0]>=60:recent.popleft()
            if len(recent)>=rpm or state['count']>=daily:return False
            recent.append(now);state['count']+=1
            return True

SERVER_BUDGET=SharedBudget()

def reserve_server_call(settings):
    if os.environ.get('GEMINI_SHARED_BUDGET_ENABLED','').lower()!='true':return True
    return SERVER_BUDGET.reserve(settings.api_key,settings.model)

LIMIT_MESSAGE='서버 전체 무료 호출 보호 한도에 도달했습니다. 로컬 상담을 이용하세요. 자동 재시도하지 않습니다.'
