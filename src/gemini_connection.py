"""키·응답 원문을 노출하지 않는 Gemini 요청/오류 공통 처리."""
from contextlib import contextmanager
import importlib.metadata
import logging
import re
import sys
import threading

_LOG_LOCK=threading.RLock()

REQUEST_PROFILE='generate-content-minimal-v2'
API_VERSION='v1beta'
ENDPOINT='https://generativelanguage.googleapis.com'
SAFE_STATUSES={'INVALID_ARGUMENT','NOT_FOUND','PERMISSION_DENIED','UNAUTHENTICATED','RESOURCE_EXHAUSTED',
 'FAILED_PRECONDITION','INTERNAL','UNAVAILABLE','DEADLINE_EXCEEDED','UNIMPLEMENTED'}
SAFE_REASONS={'API_KEY_INVALID','API_KEY_EXPIRED','API_KEY_SERVICE_BLOCKED','API_KEY_HTTP_REFERRER_BLOCKED',
 'API_KEY_IP_ADDRESS_BLOCKED','SERVICE_DISABLED','CONSUMER_INVALID','BILLING_DISABLED','PROJECT_DELETED',
 'MODEL_NOT_FOUND','MODEL_NOT_SUPPORTED','UNSUPPORTED_METHOD','RATE_LIMIT_EXCEEDED','QUOTA_EXCEEDED'}
SAFE_FIELDS={'model','contents','generationConfig','responseJsonSchema','responseSchema','tools','toolConfig',
 'temperature','maxOutputTokens','systemInstruction','thinkingConfig','additionalProperties','minItems','maxItems'}

def sdk_version():
    try:return importlib.metadata.version('google-genai')
    except importlib.metadata.PackageNotFoundError:return 'not_installed'

def runtime_info():
    return dict(python_version='.'.join(map(str,sys.version_info[:3])),virtual_environment=sys.prefix!=sys.base_prefix,
        sdk_version=sdk_version(),python_312=sys.version_info[:2]==(3,12),api_method='models.generate_content',
        api_version=API_VERSION,endpoint=ENDPOINT,request_profile=REQUEST_PROFILE)

@contextmanager
def quiet_sdk():
    """호출/진단 구간의 SDK·HTTP 디버그 로그를 끈다. 예외는 정제된 필드로만 해석한다."""
    with _LOG_LOCK:
        names=('google.genai','google_genai','google.auth','httpx','httpcore')
        descendants=[name for name in list(logging.Logger.manager.loggerDict) if any(name.startswith(root+'.') for root in names)]
        saved=[]
        try:
            for name in (*names,*descendants):
                logger=logging.getLogger(name);saved.append((logger,logger.disabled,logger.level,logger.propagate))
                logger.disabled=True;logger.setLevel(logging.CRITICAL+1);logger.propagate=False
            yield
        finally:
            for logger,disabled,level,propagate in saved:
                logger.disabled=disabled;logger.setLevel(level);logger.propagate=propagate

def client_options():
    from google.genai import types
    return dict(enterprise=False,vertexai=False,http_options=types.HttpOptions(base_url=ENDPOINT,
        api_version=API_VERSION,timeout=15000,retry_options=types.HttpRetryOptions(attempts=1)))

def chat_config(system,schema):
    from google.genai import types
    # 도구는 비활성. temperature 강제/고급 사고 옵션을 추가하지 않고 모델 기본 동작을 사용한다.
    return types.GenerateContentConfig(system_instruction=system,response_mime_type='application/json',
        response_json_schema=schema,max_output_tokens=256,tools=[],
        automatic_function_calling=types.AutomaticFunctionCallingConfig(disable=True),automatic_continuation=False)

class EmptyGeminiResponse(Exception):
    def __init__(self,finish_reason='UNKNOWN'):
        self.finish_reason=finish_reason if finish_reason in {'STOP','MAX_TOKENS','SAFETY','RECITATION','OTHER','UNKNOWN','CONTINUATION'} else 'UNKNOWN'

def response_text(response):
    text=getattr(response,'text',None)
    if isinstance(text,str) and text.strip():return text
    candidates=getattr(response,'candidates',None) or []
    reason=getattr(candidates[0],'finish_reason',None) if candidates else None
    reason=getattr(reason,'value',reason)
    raise EmptyGeminiResponse(reason)

def safe_error(exc,*,phase=None):
    """APIError.details의 message/metadata/URL/예외 문자열은 절대 반환하지 않는다."""
    raw_code=getattr(exc,'code',None)
    if raw_code is None:raw_code=getattr(exc,'status_code',None)
    if raw_code is None:raw_code=getattr(getattr(exc,'response',None),'status_code',None)
    try:code=int(raw_code) if raw_code is not None and not isinstance(raw_code,bool) else None
    except (ValueError,TypeError):code=None
    if code is not None and not 100<=code<=599:code=None
    details=getattr(exc,'details',None)
    if isinstance(details,list) and len(details)==1:details=details[0]
    error=details.get('error',details) if isinstance(details,dict) else {}
    if not isinstance(error,dict):error={}
    status=getattr(exc,'status',None) or error.get('status')
    status=status if isinstance(status,str) and status in SAFE_STATUSES else None
    reasons=[];fields=[]
    for detail in error.get('details',[]) if isinstance(error.get('details'),list) else []:
        if not isinstance(detail,dict):continue
        reason=detail.get('reason')
        if isinstance(reason,str) and reason in SAFE_REASONS:reasons.append(reason)
        violations=detail.get('fieldViolations',[])
        for violation in violations if isinstance(violations,list) else []:
            if not isinstance(violation,dict):continue
            raw=violation.get('field','')
            if not isinstance(raw,str):continue
            tokens=set(re.split(r'[^A-Za-z]+',raw))
            # 문자열 전체를 출력하지 않고 알려진 요청 필드명만 선택한다.
            for f in SAFE_FIELDS:
                snake=re.sub(r'(?<!^)(?=[A-Z])','_',f).lower()
                if f in tokens or snake in raw.split('.'):fields.append(f)
    if isinstance(exc,EmptyGeminiResponse):
        kind='empty_response';message='API 응답에 사용할 텍스트가 없습니다. 출력 제한·안전 차단·finish reason을 확인하세요.';code=200
    elif code==400 and any(r in reasons for r in ('API_KEY_INVALID','API_KEY_EXPIRED')):
        kind='authentication';message='인증 오류(400) · API 키 유효성/만료를 확인하세요. 모델 미지원이나 JSON 형식 오류와 구분합니다.'
    elif code==400 and status=='FAILED_PRECONDITION':
        kind='precondition';message='프로젝트·지역·무료 이용 사전조건 오류(400) · 조건을 확인하세요. 결제/유료 전환은 하지 않습니다.'
    elif code==400:
        kind='invalid_request';message='요청 형식/옵션 오류(400 INVALID_ARGUMENT) · 모델 미지원과 구분하여 JSON 스키마·요청 필드를 확인하세요.'
    elif code==404:
        kind='model_or_endpoint_not_found';message='모델/엔드포인트를 찾을 수 없음(404) · 정확한 모델 ID·API 버전·generateContent 미지원 여부를 확인하세요.'
    elif code in (401,403):
        kind='authentication' if code==401 else 'permission';message=f'인증/권한 오류({code}) · 키·프로젝트/API 접근 제한을 확인하세요.'
    elif code==429:
        kind='quota';message='무료 호출 한도/자원 제한(429) · 유료 전환 없이 로컬 상담을 이용하세요.'
    elif code in (408,504):
        kind='timeout';message='API 요청 시간 초과 · 자동 재시도 없이 로컬 상담을 제공합니다.'
    elif code is not None and code>=500:
        kind='server';message='Google API 서버 오류 · 자동 재시도 없이 로컬 상담을 제공합니다.'
    elif isinstance(exc,(ValueError,TypeError)):
        if phase=='request':
            kind='sdk_request_validation';message='SDK 요청 구성/호환성 검증 실패 · requirements-chatbot.txt와 요청 옵션을 확인하세요.'
        else:
            kind='response_validation';message='출처/응답 형식 검증 실패 · 생성 응답을 사용하지 않고 로컬 근거를 제공합니다.'
    elif isinstance(exc,ImportError):
        kind='sdk_unavailable';message='Gemini SDK를 불러올 수 없습니다. Python3.12 가상환경/requirements-chatbot.txt를 확인하세요.'
    elif isinstance(exc,TimeoutError) or type(exc).__name__ in ('ReadTimeout','ConnectTimeout','WriteTimeout','PoolTimeout','TimeoutException'):
        kind='timeout';message='시간 초과 · 자동 재시도 없이 로컬 상담을 제공합니다.'
    elif isinstance(exc,OSError) or type(exc).__name__ in ('ConnectError','NetworkError','ProxyError','RemoteProtocolError'):
        kind='network';message='네트워크/API 연결 오류 · 자동 재시도 없이 로컬 상담을 제공합니다.'
    else:
        kind='network_or_timeout';message='시간 초과 또는 네트워크/API 오류 · 재시도 없이 로컬 상담을 제공합니다.'
    return dict(error_type=kind,http_code=code,api_status=status,reason_codes=sorted(set(reasons)),
        request_fields=sorted(set(fields)),finish_reason=getattr(exc,'finish_reason',None) if isinstance(exc,EmptyGeminiResponse) else None,
        message=message)
