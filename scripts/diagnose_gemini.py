"""로컬 점검이 기본. --allow-network와 단계 선택 시에만 비민감 API 진단 실행."""
import argparse
import json
from pathlib import Path
import sys
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from src.gemini_diagnostics import STAGES,load_diagnostic_settings,run_diagnostics

class SafeArgumentParser(argparse.ArgumentParser):
    def error(self,message):
        # 잘못 붙여넣은 인자에 키가 있어도 argparse 원문 오류를 출력하지 않는다.
        self.exit(2,'진단 옵션을 확인하세요. --help로 사용법을 확인할 수 있습니다. 키는 인자가 아닌 환경변수로 설정하세요.\n')

def main(argv=None):
    parser=SafeArgumentParser(description=__doc__)
    parser.add_argument('--allow-network',action='store_true',help='이 명령의 비민감 외부 진단 요청에 명시적으로 동의')
    parser.add_argument('--stage',action='append',choices=STAGES,default=[],help='models/text/json/chatbot; 반복 지정 가능')
    parser.add_argument('--all',action='store_true',help='4단계 모두 선택. --allow-network 없이는 호출하지 않음')
    parser.add_argument('--model',choices=('gemini-3.5-flash-lite','gemini-3.8-flash'),help='이 실행에만 사용할 무료 후보; 자동 전환 없음')
    args=parser.parse_args(argv)
    try:
        settings,info=load_diagnostic_settings(ROOT,model=args.model)
        report=run_diagnostics(settings,stages=STAGES if args.all else args.stage,
            approved=args.allow_network,configuration=info)
        print(json.dumps(report,ensure_ascii=False,indent=2))
        if any(s['status'] in ('error','blocked','not_run') for s in report['steps']):return 1
        return 0
    except KeyboardInterrupt:
        print('{"status":"cancelled","message":"진단을 중지했습니다."}');return 130
    except Exception:
        # 설정 파싱/SDK 오류 원문에 비밀이나 사용자 경로가 포함될 수 있어 원문을 출력하지 않는다.
        print('{"status":"local_error","message":"설정/SDK를 확인할 수 없습니다. 로컬 환경 점검부터 확인하세요."}');return 2
if __name__=='__main__':raise SystemExit(main())
