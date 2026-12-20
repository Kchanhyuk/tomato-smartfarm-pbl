"""8-2 전체 기존478개+인계3개. 이전 보고서 대신 새 경로에 기록한다."""
from contextlib import redirect_stdout,redirect_stderr
import json
from pathlib import Path
import sys
import unittest
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT))
from scripts.validate_farm_management import SUITES_ALL
from scripts.validate_factor_research import digest,git_state
from scripts.snapshot_deployment import AUTHORIZED,PRIVATE
from scripts.build_deployment_bundle import validate_bundle
def main():
    out=PRIVATE.parent/'deployment_8_2';out.mkdir(exist_ok=True)
    initial=git_state();baseline=json.loads((PRIVATE/'baseline.json').read_text(encoding='utf-8'));results=[]
    with (out/'tests.log').open('w',encoding='utf-8') as log,redirect_stdout(log),redirect_stderr(log):
        for name in [*SUITES_ALL,'chatbot_checks','gemini_connection_checks','chatbot_generation_checks','chatbot_quality_checks','deployment_checks','deployment_handoff_checks']:
            r=unittest.TextTestRunner(stream=log,verbosity=2).run(unittest.defaultTestLoader.loadTestsFromName('tests.'+name))
            results.append(dict(suite=name,count=r.testsRun,passed=r.wasSuccessful(),failures=len(r.failures),errors=len(r.errors),skipped=len(r.skipped)))
    changed=[p for p,h in baseline.items() if p not in AUTHORIZED and (not (ROOT/p).is_file() or digest(ROOT/p)!=h)]
    manifest=validate_bundle(ROOT/'build/deployment/tomato-smartfarm-pbl-8-2')
    report=dict(stage='8-2',total=sum(r['count'] for r in results),tests=results,protected_changes=changed,
        git_unchanged=initial==git_state(),bundle_files=len(manifest['files'])+1,linux_verified=False,live_api_calls=0,
        commit_push_deploy=False,passed=all(r['passed'] and not r['skipped'] for r in results) and not changed and initial==git_state())
    (ROOT/'reports/deployment_handoff_validation.json').write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding='utf-8')
    print(json.dumps({k:v for k,v in report.items() if k!='tests'},ensure_ascii=False,indent=2))
    return 0 if report['passed'] else 1
if __name__=='__main__':raise SystemExit(main())
