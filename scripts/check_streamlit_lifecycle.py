"""자가 실행한 headless 서버만 시작/종료. 실제 Gemini·브라우저/기존 사용자 서버에 접근하지 않음."""
import argparse
import json
import os
from pathlib import Path
import signal
import socket
import subprocess
import sys
import time
from urllib.request import urlopen

def main():
    parser=argparse.ArgumentParser();parser.add_argument('bundle');parser.add_argument('--output',required=True)
    args=parser.parse_args();root=Path(args.bundle).resolve();out=Path(args.output).resolve();out.parent.mkdir(parents=True,exist_ok=True)
    rows=[]
    for cycle in range(2):
        with socket.socket() as sock:sock.bind(('127.0.0.1',0));port=sock.getsockname()[1]
        env={k:v for k,v in os.environ.items() if not k.startswith('GEMINI_')};env['PYTHONUTF8']='1';env['MPLBACKEND']='Agg'
        log_path=out.parent/('server_cycle_'+str(cycle)+'.log')
        with log_path.open('w',encoding='utf-8') as log:
            start=time.perf_counter();flags=subprocess.CREATE_NEW_PROCESS_GROUP if os.name=='nt' else 0
            proc=subprocess.Popen([sys.executable,'-X','utf8','-I','-B','-m','streamlit','run','app.py','--server.headless','true',
                '--server.port',str(port),'--browser.gatherUsageStats','false'],cwd=root,env=env,stdout=log,stderr=log,creationflags=flags,
                start_new_session=os.name!='nt')
            status=None;homepage=None;boot=None;stop_method='not_started'
            try:
                deadline=time.monotonic()+30
                while time.monotonic()<deadline:
                    if proc.poll() is not None:break
                    try:
                        with urlopen(f'http://127.0.0.1:{port}/_stcore/health',timeout=1) as response:
                            if response.status==200:status=200;break
                    except OSError:pass
                    time.sleep(.2)
                boot=time.perf_counter()-start
                try:
                    with urlopen(f'http://127.0.0.1:{port}/',timeout=2) as response:homepage=response.status
                except OSError:pass
            finally:
                stopping=time.perf_counter()
                if proc.poll() is None:
                    try:
                        proc.send_signal(signal.CTRL_BREAK_EVENT if os.name=='nt' else signal.SIGINT)
                        proc.wait(timeout=8);stop_method='process_group_interrupt'
                    except (OSError,subprocess.TimeoutExpired):
                        proc.terminate();stop_method='terminate_after_interrupt_unavailable'
                        try:proc.wait(timeout=5)
                        except subprocess.TimeoutExpired:proc.kill();proc.wait(timeout=5);stop_method='kill_after_terminate_timeout'
                stop_seconds=time.perf_counter()-stopping
        text=log_path.read_text(encoding='utf-8',errors='replace')
        rows.append(dict(cycle=cycle+1,health_http=status,homepage_http=homepage,boot_seconds=round(boot,3),
            stop_seconds=round(stop_seconds,3),stop_method=stop_method,exit_code=proc.returncode,
            winerror_10054_observed='10054' in text,external_api_calls=0))
    result=dict(passed=all(r['health_http']==r['homepage_http']==200 for r in rows),cycles=rows,
        platform=sys.platform,websocket_browser_tested=False,linux_tested=False)
    out.write_text(json.dumps(result,ensure_ascii=False,indent=2),encoding='utf-8');print(json.dumps(result,ensure_ascii=False,indent=2))
if __name__=='__main__':main()
