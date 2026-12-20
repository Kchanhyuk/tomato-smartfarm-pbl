"""기존 19개 분석 테스트와 별도 웹 테스트·분석 산출물 보존을 기록한다."""
from pathlib import Path
import hashlib
import importlib.metadata
import io
import json
import os
import sys
import tempfile
import unittest
from urllib.request import urlopen

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0,str(ROOT))


def main():
    # 테스트가 원본/기존 노트북/처리 데이터/EDA 산출물을 변경하지 않는지 확인한다.
    protected = []
    for directory in ["data", "notebooks", "src"]:
        protected.extend(p for p in (ROOT/directory).rglob('*') if p.is_file() and '__pycache__' not in p.parts)
    protected.extend(p for p in (ROOT/'reports').rglob('*') if p.is_file()
                     and p.suffix in {'.csv','.png'} and '__pycache__' not in p.parts)
    baseline = {p:hashlib.sha256(p.read_bytes()).hexdigest() for p in protected}
    results, logs = [], []
    with tempfile.TemporaryDirectory(prefix='smartfarm-web-check-') as tmp:
        previous = os.environ.get('MPLCONFIGDIR')
        os.environ['MPLCONFIGDIR'] = tmp
        try:
            suites = [
                ('benchmark',unittest.defaultTestLoader.discover(str(ROOT/'tests'), pattern='test_*.py',top_level_dir=str(ROOT))),
                ('web',unittest.defaultTestLoader.loadTestsFromName('tests.web_checks')),
                ('dashboard',unittest.defaultTestLoader.loadTestsFromName('tests.dashboard_checks')),
                ('visualization',unittest.defaultTestLoader.loadTestsFromName('tests.visualization_checks')),
                ('input',unittest.defaultTestLoader.loadTestsFromName('tests.input_checks')),
            ]
            for name,suite in suites:
                stream = io.StringIO()
                outcome = unittest.TextTestRunner(stream=stream,verbosity=2).run(suite)
                results.append(dict(suite=name,tests=outcome.testsRun,failures=len(outcome.failures),
                                    errors=len(outcome.errors),skipped=len(outcome.skipped),passed=outcome.wasSuccessful()))
                logs.append(f'=== {name} ===\n{stream.getvalue()}')
                print(json.dumps(results[-1]),flush=True)
        finally:
            if previous is None:
                os.environ.pop('MPLCONFIGDIR',None)
            else:
                os.environ['MPLCONFIGDIR'] = previous
    assert all(hashlib.sha256(p.read_bytes()).hexdigest()==digest for p,digest in baseline.items())
    health = 'not_checked'
    # 원격 접속이나 외부 게시 없이 현재 로컬 개발 서버만 확인한다.
    if '--check-server' in sys.argv:
        with urlopen('http://127.0.0.1:8501/_stcore/health',timeout=10) as response:
            assert response.status == 200
            health = {'status':response.status,'body':response.read().decode()}
        with urlopen('http://127.0.0.1:8501/',timeout=10) as response:
            assert response.status == 200
    result = dict(suites=results,protected_files_unchanged=True,protected_file_count=len(baseline),
                  packages={name:importlib.metadata.version(name) for name in ['streamlit','pandas','numpy','matplotlib','plotly']},
                  local_server_health=health,
                  colab_execution='사용자 확인: 노트북 3개 전체 및 기존 19개 테스트 통과',
                  live_browser_visual_test='not_run: stage 4 PC/mobile layout and interaction remain unverified',
                  actual_farm_validation='not_run')
    (ROOT/'reports/web_test_results.json').write_text(json.dumps(result,ensure_ascii=False,indent=2),encoding='utf-8')
    (ROOT/'reports/web_test_results.txt').write_text('\n'.join(logs),encoding='utf-8')
    assert results[0]['tests']==19
    if not all(r['passed'] and not r['skipped'] for r in results):
        raise SystemExit('웹 검증 실패: reports/web_test_results.txt 확인')


if __name__=='__main__':
    main()
