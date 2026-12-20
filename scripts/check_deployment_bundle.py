"""-I 별도 프로세스에서 허용 사본만 import. 연구 체크아웃/키/모델 접근 없이 AppTest."""
import argparse
from dataclasses import asdict
import json
import os
from pathlib import Path
import sys
import time
from unittest.mock import patch

def main():
    parser=argparse.ArgumentParser();parser.add_argument('bundle');parser.add_argument('--report',required=True)
    args=parser.parse_args();bundle=Path(args.bundle).resolve();start=time.perf_counter()
    for key in list(os.environ):
        if key.startswith('GEMINI_'):del os.environ[key]
    os.environ['MPLBACKEND']='Agg'
    sys.path.insert(0,str(bundle))
    import src
    if not Path(src.__file__).resolve().is_relative_to(bundle):raise RuntimeError('격리 import 실패')
    import psutil
    from streamlit.testing.v1 import AppTest
    from src.benchmark import STAGES
    menus=('종합 대시보드','농가 데이터 입력','우수농가 환경 비교','수확량 영향 요인 분석','수확량 예측','생육 이상 진단','환경관리 개선안','AI 농업 챗봇')
    timings=[];errors=[];proc=psutil.Process();peak=proc.memory_info().rss;cpu=proc.cpu_times()
    with patch('google.genai.Client',side_effect=AssertionError('실제 API 금지')):
        app=AppTest.from_file(str(bundle/'app.py'),default_timeout=45);app.run()
        boot=time.perf_counter()-start
        for menu in menus:
            t=time.perf_counter();app.button(key='nav_'+menu).click().run()
            errors.extend(str(e.message) for e in app.exception);timings.append(dict(menu=menu,seconds=round(time.perf_counter()-t,3)))
            peak=max(peak,proc.memory_info().rss)
        # 승인된 기존 입력 fixture와 같은 단위/척도의 UI 테스트, 원본 농가 자료가 아님.
        app.button(key='nav_농가 데이터 입력').click().run();app.text_input(key='manual_label').set_value('배포 검증용 테스트')
        if app.checkbox(key='public_upload_ack').value or len(app.get('file_uploader')):raise AssertionError('공개 업로드 사전 확인 실패')
        if len(app.radio(key='csv_kind').options)!=1:raise AssertionError('공개 시연 자료 구분 제한 실패')
        app.checkbox(key='public_upload_ack').check().run()
        if len(app.get('file_uploader'))!=1:raise AssertionError('선언 후 업로더 표시 실패')
        app.selectbox(key='manual_stage').set_value(STAGES[3]);app.button(key='manual_next').click().run()
        app.number_input(key='manual_solar').set_value(1400);app.number_input(key='manual_outside').set_value(5)
        app.button(key='manual_next').click().run();app.number_input(key='manual_day_temperature').set_value(23)
        app.button(key='manual_next').click().run();app.button(key='manual_next').click().run();app.button(key='manual_next').click().run()
        app.checkbox(key='manual_review').check().run();app.button(key='apply_manual').click().run()
        record=app.session_state['farm_record']
        for menu in menus:
            app.button(key='nav_'+menu).click().run();errors.extend(str(e.message) for e in app.exception)
            if app.session_state['farm_record']!=record:raise AssertionError('적용 자료 손실')
            peak=max(peak,proc.memory_info().rss)
        app.chat_input(key='chat_question').set_value('야간 온도 관리 방법은?').run()
        message=app.session_state['chat_messages'][-1]
        if not message['answer']['references']:raise AssertionError('허용 요약 로컬 상담 실패')
        if message.get('generation'):raise AssertionError('키 없는 환경의 외부 요청')
        errors.extend(str(e.message) for e in app.exception)
    elapsed=time.perf_counter()-start;cpu_after=proc.cpu_times()
    result=dict(passed=not errors,errors=errors,python=sys.version.split()[0],platform=sys.platform,
        isolated_source_root=True,original_assets_available=False,api_key_removed=True,external_api_calls=0,
        menus_checked=8,applied_record_preserved=True,local_consultation=True,test_only_upload_gate=True,initial_app_seconds=round(boot,3),
        total_seconds=round(elapsed,3),sampled_peak_rss_mib=round(peak/1024**2,1),
        cpu_seconds=round(cpu_after.user+cpu_after.system-cpu.user-cpu.system,3),menu_timings=timings,
        dependencies='existing_Python312_packages_shared_no_clean_install',linux_execution=False,browser_visual_verified=False)
    Path(args.report).write_text(json.dumps(result,ensure_ascii=False,indent=2),encoding='utf-8')
    print(json.dumps({k:v for k,v in result.items() if k not in ('errors','menu_timings')},ensure_ascii=False,indent=2))
    return 0 if result['passed'] else 1
if __name__=='__main__':raise SystemExit(main())
