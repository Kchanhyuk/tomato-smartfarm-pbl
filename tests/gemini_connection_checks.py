"""실제 SDK 오류/HTTP 직렬화도 MockTransport로 검증. 실제 API는 호출하지 않는다."""
from contextlib import redirect_stdout,redirect_stderr
from dataclasses import replace
from io import StringIO
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest.mock import Mock,patch
import json
import logging
import unittest
import httpx
from google import genai
from google.genai import errors
from streamlit.testing.v1 import AppTest
from src.chatbot_gemini import GeminiSettings,settings_from,sdk_generate,validate_response,call_gemini,response_schema
from src.gemini_connection import (safe_error,quiet_sdk,REQUEST_PROFILE,EmptyGeminiResponse)
from src.gemini_diagnostics import (STAGES,load_diagnostic_settings,run_diagnostics,diagnostic_packet,public_model)
from scripts.diagnose_gemini import main

ROOT=Path(__file__).resolve().parents[1]
SETTINGS=GeminiSettings('dummy-not-real-secret','gemini-3.5-flash-lite',True,True)

class GeminiConnectionTests(unittest.TestCase):
    def client(self):
        client=Mock();client.__enter__=Mock(return_value=client);client.__exit__=Mock(return_value=False)
        models=[SimpleNamespace(name='models/gemini-3.5-flash-lite',supported_actions=['generateContent','countTokens']),
                SimpleNamespace(name='models/gemini-3.8-flash',supported_actions=['generateContent']),
                SimpleNamespace(name='models/gemini-paid-pro',supported_actions=['generateContent']),
                SimpleNamespace(name='tunedModels/private-person',supported_actions=['generateContent'])]
        client.models.list.return_value=SimpleNamespace(page=models)
        client.models.generate_content.side_effect=[SimpleNamespace(text='OK'),SimpleNamespace(text='{"ok":true}')]
        return client

    def apierror(self,code=400,status='INVALID_ARGUMENT',reason=None,field=None):
        details=[]
        if reason:details.append({'@type':'type.googleapis.com/google.rpc.ErrorInfo','reason':reason,'metadata':{'key':SETTINGS.api_key}})
        if field:details.append({'@type':'type.googleapis.com/google.rpc.BadRequest','fieldViolations':[{'field':field,'description':SETTINGS.api_key}]})
        return errors.ClientError(code,{'error':{'code':code,'status':status,'message':SETTINGS.api_key,'details':details}})

    def test_01_real_sdk_400_and_404_are_separate_without_message_leak(self):
        a=safe_error(self.apierror());b=safe_error(self.apierror(404,'NOT_FOUND'))
        self.assertEqual(a['error_type'],'invalid_request');self.assertEqual(b['error_type'],'model_or_endpoint_not_found')
        self.assertEqual(a['http_code'],400);self.assertEqual(b['api_status'],'NOT_FOUND')
        self.assertNotIn(SETTINGS.api_key,json.dumps([a,b]));self.assertNotIn('모델/요청 미지원',a['message'])

    def test_02_400_invalid_api_key_and_preconditions_are_distinguished(self):
        a=safe_error(self.apierror(reason='API_KEY_INVALID'));b=safe_error(self.apierror(status='FAILED_PRECONDITION'))
        self.assertEqual(a['error_type'],'authentication');self.assertEqual(a['reason_codes'],['API_KEY_INVALID'])
        self.assertEqual(b['error_type'],'precondition')

    def test_03_badrequest_field_names_only_and_unknown_metadata_withheld(self):
        error=self.apierror(reason='API_KEY_SERVICE_BLOCKED',field='generationConfig.responseJsonSchema.additionalProperties')
        result=safe_error(error)
        self.assertEqual(set(result['request_fields']),{'generationConfig','responseJsonSchema','additionalProperties'})
        self.assertNotIn(SETTINGS.api_key,str(result))
        other=safe_error(self.apierror(reason=SETTINGS.api_key,field='private.'+SETTINGS.api_key))
        self.assertFalse(other['reason_codes']);self.assertFalse(other['request_fields'])

    def test_04_timeout_server_sdk_and_response_errors_are_separate(self):
        for exc,kind,phase in [(TimeoutError('secret'),'timeout',None),(OSError('secret'),'network',None),
            (self.apierror(503,'UNAVAILABLE'),'server',None),(ImportError('secret'),'sdk_unavailable',None),
            (ValueError('secret'),'sdk_request_validation','request'),(ValueError('secret'),'response_validation','response')]:
            self.assertEqual(safe_error(exc,phase=phase)['error_type'],kind)

    def test_05_empty_http_200_is_not_reported_as_model_unsupported(self):
        result=safe_error(EmptyGeminiResponse('MAX_TOKENS'))
        self.assertEqual(result['http_code'],200);self.assertEqual(result['error_type'],'empty_response')
        self.assertEqual(result['finish_reason'],'MAX_TOKENS')

    def test_06_settings_normalize_prefix_whitespace_and_env_precedes_secrets(self):
        settings=settings_from({'GEMINI_API_KEY':' env-dummy ','GEMINI_MODEL':' models/gemini-3.8-flash ',
            'GEMINI_API_ENABLED':' true ','GEMINI_FREE_TIER_CONFIRMED':'TRUE'},
            {'GEMINI_API_KEY':'secret-dummy','GEMINI_MODEL':'gemini-3.5-flash-lite'})
        self.assertEqual(settings.api_key,'env-dummy');self.assertEqual(settings.model,'gemini-3.8-flash');self.assertTrue(settings.available)
        self.assertNotIn('env-dummy',repr(settings))

    def test_07_project_secrets_and_invalid_toml_are_safe(self):
        with TemporaryDirectory() as folder:
            path=Path(folder)/'.streamlit/secrets.toml';path.parent.mkdir()
            path.write_text('GEMINI_API_KEY="'+SETTINGS.api_key+'"\nGEMINI_MODEL="models/gemini-3.8-flash"\nGEMINI_API_ENABLED=true\nGEMINI_FREE_TIER_CONFIRMED=true',encoding='utf-8')
            settings,info=load_diagnostic_settings(folder,env={})
            self.assertTrue(settings.available);self.assertEqual(info['key_source'],'project_secrets')
            self.assertNotIn(SETTINGS.api_key,str(info))
            path.write_text('GEMINI_API_KEY="'+SETTINGS.api_key,encoding='utf-8')
            settings,info=load_diagnostic_settings(folder,env={})
            self.assertEqual(info['secrets_status'],'invalid_or_unreadable');self.assertFalse(info['api_key_configured'])

    def test_08_unknown_model_value_and_other_google_key_are_not_output(self):
        with TemporaryDirectory() as folder:
            settings,info=load_diagnostic_settings(folder,env={'GEMINI_MODEL':SETTINGS.api_key,'GOOGLE_API_KEY':SETTINGS.api_key})
            report=run_diagnostics(settings,configuration=info)
            self.assertNotIn(SETTINGS.api_key,json.dumps(report));self.assertTrue(info['other_google_api_key_present'])

    def test_09_local_diagnostics_do_not_construct_client_or_call_network(self):
        factory=Mock(side_effect=AssertionError('진단 기본은 오프라인'))
        report=run_diagnostics(SETTINGS,client_factory=factory)
        factory.assert_not_called();self.assertEqual(report['actual_requests'],0)
        self.assertTrue(report['local']['sdk_interface_compatible']);self.assertEqual(report['local']['runtime']['sdk_version'],'2.34.0')

    def test_10_network_flag_and_free_enabled_settings_all_required(self):
        factory=Mock(side_effect=AssertionError('외부 금지'))
        for settings,approved in ((SETTINGS,False),(replace(SETTINGS,enabled=False),True),
            (replace(SETTINGS,free_tier_confirmed=False),True),(replace(SETTINGS,api_key=''),True),
            (replace(SETTINGS,model='gemini-paid-pro'),True)):
            report=run_diagnostics(settings,stages=STAGES,approved=approved,client_factory=factory)
            self.assertEqual(report['actual_requests'],0);self.assertTrue(all(s['status']=='blocked' for s in report['steps']))
        factory.assert_not_called()

    def test_11_mocked_all_stages_use_only_selected_free_model_and_fixed_tests(self):
        client=self.client();factory=Mock(return_value=client);chat=Mock(return_value='{"selected_ids":["diagnostic_public_source"]}')
        report=run_diagnostics(SETTINGS,stages=STAGES,approved=True,client_factory=factory,chat_transport=chat)
        self.assertTrue(all(s['status']=='ok' for s in report['steps']));self.assertEqual(report['actual_requests'],4)
        self.assertTrue(report['local']['live_model_access_verified']);self.assertFalse(report['local']['live_account_tier_verified'])
        self.assertEqual(report['steps'][0]['selected_model']['model_id'],SETTINGS.model)
        self.assertNotIn('private-person',str(report));self.assertNotIn(SETTINGS.api_key,str(report))
        self.assertTrue(all(c.kwargs['model']==SETTINGS.model for c in client.models.generate_content.call_args_list))
        self.assertTrue(all('non-sensitive' in c.kwargs['contents'].lower() for c in client.models.generate_content.call_args_list))

    def test_12_selected_model_not_on_first_page_is_queried_without_switching(self):
        client=self.client();client.models.list.return_value=SimpleNamespace(page=[])
        client.models.get.return_value=SimpleNamespace(name='models/'+SETTINGS.model,supported_actions=['generateContent'])
        report=run_diagnostics(SETTINGS,stages=['models'],approved=True,client_factory=Mock(return_value=client))
        client.models.get.assert_called_once_with(model=SETTINGS.model)
        self.assertEqual(report['actual_requests'],2);self.assertTrue(report['steps'][0]['generate_content_advertised'])

    def test_13_auth_and_quota_errors_stop_remaining_stages(self):
        for code,status in ((401,'UNAUTHENTICATED'),(403,'PERMISSION_DENIED'),(429,'RESOURCE_EXHAUSTED')):
            client=self.client();client.models.list.side_effect=self.apierror(code,status)
            chat=Mock(side_effect=AssertionError('후속 호출 금지'))
            report=run_diagnostics(SETTINGS,stages=STAGES,approved=True,client_factory=Mock(return_value=client),chat_transport=chat)
            self.assertEqual(report['actual_requests'],1)
            self.assertTrue(all(s['status']=='not_run' for s in report['steps'][1:]));chat.assert_not_called()

    def test_14_invalid_json_and_empty_text_are_reported_at_their_stage(self):
        client=self.client();client.models.generate_content.side_effect=[SimpleNamespace(text=None,candidates=[]),SimpleNamespace(text='not json')]
        report=run_diagnostics(SETTINGS,stages=['text','json'],approved=True,client_factory=Mock(return_value=client))
        self.assertEqual(report['steps'][0]['error_type'],'empty_response');self.assertEqual(report['steps'][1]['error_type'],'response_validation')

    def test_15_cli_default_and_stage_without_approval_are_offline(self):
        with (patch('src.gemini_diagnostics._default_factory',side_effect=AssertionError('오프라인 기본')),
             patch('scripts.diagnose_gemini.load_diagnostic_settings',return_value=(SETTINGS,{}))):
            output=StringIO()
            with redirect_stdout(output):code=main([])
            self.assertEqual(code,0);self.assertEqual(json.loads(output.getvalue())['actual_requests'],0)
            output=StringIO()
            with redirect_stdout(output):code=main(['--all'])
            self.assertEqual(code,1);self.assertNotIn(SETTINGS.api_key,output.getvalue())

    def test_16_sdk_real_http_serialization_is_offline_and_single_call(self):
        captures=[]
        def handler(request):
            captures.append((request.url.path,json.loads(request.content)))
            return httpx.Response(200,json={'candidates':[{'content':{'role':'model','parts':[{'text':'{"selected_ids":["diagnostic_public_source"]}'}]},
                'finishReason':'CONTINUATION','continuationToken':'dGVzdA=='}]})
        real=genai.Client
        def factory(**kwargs):
            kwargs['http_options'].httpx_client=httpx.Client(transport=httpx.MockTransport(handler))
            return real(**kwargs)
        with patch('socket.socket.connect',side_effect=AssertionError('외부 소켓 금지')),patch('google.genai.Client',side_effect=factory):
            text=sdk_generate(SETTINGS,diagnostic_packet())
        self.assertEqual(len(captures),1);validate_response(text,['diagnostic_public_source'])
        path,body=captures[0]
        self.assertEqual(path,'/v1beta/models/'+SETTINGS.model+':generateContent')
        generation=body['generationConfig'];self.assertNotIn('temperature',generation)
        schema=generation['responseJsonSchema'];self.assertNotIn('additionalProperties',schema)
        self.assertNotIn('minItems',schema['properties']['selected_ids']);self.assertNotIn('automaticContinuation',generation)

    def test_17_real_http_mock_400_preserves_only_safe_diagnostics(self):
        error=self.apierror(field='generationConfig.responseJsonSchema')
        client=self.client();client.models.generate_content.side_effect=error
        report=run_diagnostics(SETTINGS,stages=['json'],approved=True,client_factory=Mock(return_value=client))
        self.assertEqual(report['steps'][0]['http_code'],400)
        self.assertIn('responseJsonSchema',report['steps'][0]['request_fields']);self.assertNotIn(SETTINGS.api_key,str(report))

    def test_18_sdk_debug_child_loggers_are_silenced_and_restored(self):
        logger=logging.getLogger('google.genai._api_client');buffer=StringIO();handler=logging.StreamHandler(buffer)
        before=(logger.disabled,logger.level,logger.propagate);logger.addHandler(handler);logger.setLevel(logging.DEBUG)
        try:
            with quiet_sdk():logger.warning(SETTINGS.api_key)
            self.assertEqual(buffer.getvalue(),'')
            self.assertEqual((logger.disabled,logger.level,logger.propagate),(before[0],logging.DEBUG,before[2]))
        finally:logger.removeHandler(handler);logger.disabled=before[0];logger.setLevel(before[1]);logger.propagate=before[2]

    def test_19_minimal_schema_keeps_strict_local_response_validation(self):
        schema=response_schema(['x']);self.assertEqual(schema['properties']['selected_ids']['items']['enum'],['x'])
        for raw in ('{"selected_ids":[]}','{"selected_ids":["x"],"extra":1}','{"selected_ids":["x","x"]}'):
            with self.assertRaises(ValueError):validate_response(raw,['x'])

    def test_20_ui_shows_configured_model_sdk_and_safe_http_error(self):
        with patch('src.chatbot_ui._settings',return_value=SETTINGS),patch('src.chatbot_gemini.sdk_generate',side_effect=self.apierror(field='generationConfig.responseJsonSchema')):
            app=AppTest.from_file(str(ROOT/'app.py'),default_timeout=45);app.session_state['menu']='AI 농업 챗봇';app.run()
            self.assertTrue(any(SETTINGS.model in c.value and 'SDK 2.34.0' in c.value for c in app.caption))
            app.button(key='chat_suggest_1').click().run();app.checkbox(key='chat_external_approval').check().run()
            app.button(key='chat_gemini_send').click().run()
            self.assertEqual(len(app.exception),0);status=app.session_state['chat_pending']['gemini_status']
            self.assertEqual(status['requested_model'],SETTINGS.model);self.assertEqual(status['http_code'],400)
            self.assertTrue(any('HTTP 400' in c.value for c in app.caption));self.assertNotIn(SETTINGS.api_key,str([x.value for x in app.caption]))

    def test_21_malformed_error_fields_cannot_escape_error_handler(self):
        error=self.apierror();error.status={'not':'a string'};error.details={'error':{'details':[{'reason':{'not':'string'},'fieldViolations':[{'field':123}]}]}}
        self.assertEqual(safe_error(error)['error_type'],'invalid_request')

    def test_22_cli_bad_argument_does_not_echo_mistaken_secret(self):
        error=StringIO()
        with redirect_stderr(error),self.assertRaises(SystemExit):main(['--model',SETTINGS.api_key])
        self.assertNotIn(SETTINGS.api_key,error.getvalue());self.assertIn('--help',error.getvalue())

if __name__=='__main__':unittest.main()
