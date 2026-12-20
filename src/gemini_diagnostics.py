"""명시적 승인 시 비민감 고정 테스트만 사용하는 단계별 Gemini 연결 진단."""
from dataclasses import replace
import inspect
import json
import os
from pathlib import Path
import re
import tomllib
from .chatbot_gemini import (FREE_MODELS,GeminiSettings,settings_from,settings_status,OutboundPacket,
    PUBLIC_TITLE,PUBLIC_URL,sdk_generate,validate_response)
from .gemini_connection import runtime_info,client_options,response_text,safe_error,quiet_sdk

STAGES=('models','text','json','chatbot')
TEXT_PROMPT='This is a non-sensitive connectivity test. Reply with only OK.'
JSON_PROMPT='Non-sensitive connectivity test. Return the JSON object with ok set to true.'

def read_project_secrets(root):
    path=Path(root)/'.streamlit/secrets.toml'
    if not path.is_file():return {},'absent'
    try:
        data=tomllib.loads(path.read_text(encoding='utf-8-sig'))
        keys=('GEMINI_API_KEY','GEMINI_MODEL','GEMINI_API_ENABLED','GEMINI_FREE_TIER_CONFIRMED')
        return {k:data[k] for k in keys if k in data},'loaded'
    except (OSError,UnicodeError,tomllib.TOMLDecodeError):return {},'invalid_or_unreadable'

def load_diagnostic_settings(root,env=None,model=None):
    env=os.environ if env is None else env;secrets,status=read_project_secrets(root)
    settings=settings_from(env,secrets)
    if model is not None:
        candidate=settings_from({'GEMINI_MODEL':model}).model
        if candidate not in FREE_MODELS:raise ValueError('진단 요청 모델은 검토된 무료 모델 ID만 허용합니다.')
        settings=replace(settings,model=candidate)
    def source(name):return 'environment' if name in env else 'project_secrets' if name in secrets else 'default_or_unset'
    info=dict(api_key_configured=bool(settings.api_key),key_source=source('GEMINI_API_KEY'),
        model=settings.model if settings.model in FREE_MODELS else '<not_allowlisted>',
        model_source='command_line' if model is not None else source('GEMINI_MODEL'),
        api_enabled=settings.enabled,free_tier_confirmed=settings.free_tier_confirmed,
        secrets_status=status,environment_precedence=True,global_streamlit_secrets_checked=False,
        other_google_api_key_present=bool(env.get('GOOGLE_API_KEY')),
        enterprise_environment_present=any(str(env.get(k,'')).lower()=='true' for k in ('GOOGLE_GENAI_USE_ENTERPRISE','GOOGLE_GENAI_USE_VERTEXAI')),
        developer_api_explicit=True)
    return settings,info

def local_diagnostics(settings,configuration=None):
    info=runtime_info();sdk_shape=False
    try:
        from google import genai
        from google.genai import types
        sdk_shape=all(k in inspect.signature(genai.Client).parameters for k in ('api_key','http_options','vertexai','enterprise')) and 'automatic_continuation' in types.GenerateContentConfig.model_fields
    except (ImportError,AttributeError,TypeError):pass
    return dict(configuration=configuration or dict(api_key_configured=bool(settings.api_key),
        model=settings.model if settings.model in FREE_MODELS else '<not_allowlisted>',
        api_enabled=settings.enabled,free_tier_confirmed=settings.free_tier_confirmed),
        runtime=info,sdk_interface_compatible=sdk_shape,status=settings_status(settings),
        live_account_tier_verified=False,live_model_access_verified=False)

def diagnostic_packet():
    return OutboundPacket('general',('온도 관리',),(
        dict(knowledge_id='diagnostic_public_source',document=PUBLIC_TITLE,publisher='농촌진흥청',year=2020,
             pdf_pages=[41],url=PUBLIC_URL,verified=True,body_withheld=True),),context_identity='non_sensitive_diagnostic')

def public_model(model):
    name=getattr(model,'name',None)
    if not isinstance(name,str) or not re.fullmatch(r'models/gemini-[a-z0-9.-]{1,80}',name):return None
    actions=getattr(model,'supported_actions',None) or []
    actions=[a for a in actions if isinstance(a,str) and re.fullmatch('[A-Za-z]{1,50}',a)]
    return dict(model_id=name.removeprefix('models/'),resource_name=name,supported_actions=actions,
        request_allowlisted=name.removeprefix('models/') in FREE_MODELS)

def _default_factory(settings):
    from google import genai
    return genai.Client(api_key=settings.api_key,**client_options())

def run_diagnostics(settings,*,stages=(),approved=False,configuration=None,client_factory=None,chat_transport=None):
    if any(stage not in STAGES for stage in stages):raise ValueError('지원하지 않는 진단 단계입니다.')
    report=dict(local=local_diagnostics(settings,configuration),steps=[],network_requested=bool(stages),
        network_approved=approved is True,actual_requests=0,payload_kind='fixed_non_sensitive_test_only',
        farm_data_used=False,knowledge_body_used=False)
    if not stages:return report
    if approved is not True or not settings.available:
        report['steps']=[dict(stage=s,status='blocked',message='--allow-network 및 키/활성/무료 확인 설정이 모두 필요합니다.') for s in stages]
        return report
    factory=client_factory or _default_factory;blocked=None
    for stage in dict.fromkeys(stages):
        if blocked:
            report['steps'].append(dict(stage=stage,status='not_run',message='이전 인증/권한/한도 오류로 후속 요청을 보류합니다.'));continue
        phase='request'
        try:
            with quiet_sdk():
                if stage=='chatbot':
                    report['actual_requests']+=1
                    packet=diagnostic_packet();raw=(chat_transport or sdk_generate)(settings,packet)
                    phase='response'
                    ids=validate_response(raw,['diagnostic_public_source'])
                    item=dict(stage=stage,status='ok',http_code=200,valid_source_ids=True,selected_count=len(ids))
                else:
                    with factory(settings) as client:
                        if stage=='models':
                            report['actual_requests']+=1
                            pager=client.models.list(config={'query_base':True,'page_size':100})
                            models=[p for m in pager.page if (p:=public_model(m))]
                            selected=next((m for m in models if m['model_id']==settings.model),None)
                            if selected is None:
                                report['actual_requests']+=1
                                selected=public_model(client.models.get(model=settings.model))
                            item=dict(stage=stage,status='ok',http_code=200,models=models,listing_scope='first_page_only',
                                selected_model=selected,generate_content_advertised=bool(selected and 'generateContent' in selected['supported_actions']))
                        else:
                            from google.genai import types
                            kwargs=dict(max_output_tokens=256,automatic_continuation=False,
                                automatic_function_calling=types.AutomaticFunctionCallingConfig(disable=True))
                            prompt=TEXT_PROMPT
                            if stage=='json':
                                kwargs.update(response_mime_type='application/json',response_json_schema={
                                    'type':'object','properties':{'ok':{'type':'boolean'}},'required':['ok']})
                                prompt=JSON_PROMPT
                            report['actual_requests']+=1
                            response=client.models.generate_content(model=settings.model,contents=prompt,config=types.GenerateContentConfig(**kwargs))
                            phase='response'
                            text=response_text(response)
                            if stage=='json':
                                parsed=json.loads(text)
                                if not isinstance(parsed,dict) or set(parsed)!={'ok'} or parsed['ok'] is not True:raise ValueError('진단 JSON 불일치')
                            item=dict(stage=stage,status='ok',http_code=200,text_received=True,
                                valid_json=stage=='json',response_body_withheld=True)
            report['steps'].append(item)
        except Exception as exc:
            error=safe_error(exc,phase=phase);report['steps'].append(dict(stage=stage,status='error',**error))
            if error['http_code'] in (401,403,429):blocked=True
    # 이 명령이 현재 세션에서 직접 요청한 모델만 기록한다. 원문/예외/키/사용자 경로는 포함하지 않는다.
    report['requested_model']=settings.model;report['local']['live_model_access_verified']=any(
        s['status']=='ok' and s['stage'] in ('text','json','chatbot') for s in report['steps'])
    return report
