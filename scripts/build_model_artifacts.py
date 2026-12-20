"""5-4 산출물 재생성. --validate는 기존 63개와 별도 저장 검증을 새 기록에 남긴다."""
from pathlib import Path
import argparse
import io
import json
import os
import sys
import tempfile
import unittest

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from src.artifacts.build import build_artifacts,write_json
from src.artifacts.runtime import file_hash


def protected_snapshot():
    paths=[ROOT/'app.py',ROOT/'requirements.txt',ROOT/'requirements-model-review.txt',ROOT/'.streamlit/config.toml']
    for name in ('data','notebooks','src','tests','reports'):
        paths.extend(p for p in (ROOT/name).rglob('*') if p.is_file()
                     and '__pycache__' not in p.parts and '.ipynb_checkpoints' not in p.parts
                     and 'model_storage' not in p.parts)
    return {p.relative_to(ROOT).as_posix():file_hash(p) for p in paths}


def validate():
    suites=[('benchmark',unittest.defaultTestLoader.discover(str(ROOT/'tests'),pattern='test_*.py',top_level_dir=str(ROOT))),
            *[(name,unittest.defaultTestLoader.loadTestsFromName(module)) for name,module in
              [('web','tests.web_checks'),('dashboard','tests.dashboard_checks'),
               ('visualization','tests.visualization_checks'),('input','tests.input_checks'),
               ('audit','tests.model_review_checks'),('artifacts','tests.model_artifact_checks')]]]
    outcomes=[]
    logs=[]
    with tempfile.TemporaryDirectory(prefix='artifact-validation-') as temp:
        previous=os.environ.get('MPLCONFIGDIR')
        os.environ['MPLCONFIGDIR']=temp
        try:
            for name,suite in suites:
                stream=io.StringIO()
                result=unittest.TextTestRunner(stream=stream,verbosity=2).run(suite)
                item=dict(suite=name,tests=result.testsRun,failures=len(result.failures),errors=len(result.errors),
                          skipped=len(result.skipped),passed=result.wasSuccessful())
                outcomes.append(item)
                logs.append(name+'\n'+stream.getvalue())
                print(json.dumps(item),flush=True)
        finally:
            if previous is None:os.environ.pop('MPLCONFIGDIR',None)
            else:os.environ['MPLCONFIGDIR']=previous
    report=ROOT/'reports/model_storage'
    write_json(report/'test_results.json',outcomes)
    (report/'test_results.txt').write_text('\n'.join(logs),encoding='utf-8')
    if sum(s['tests'] for s in outcomes[:-1])!=63 or not all(s['passed'] and not s['skipped'] for s in outcomes):
        raise RuntimeError('검증 실패: reports/model_storage/test_results.txt를 확인하세요.')
    return outcomes


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--validate',action='store_true')
    args=parser.parse_args()
    before=protected_snapshot()
    result=build_artifacts(ROOT)
    if args.validate:result['tests']=validate()
    after=protected_snapshot()
    if before!=after:
        raise RuntimeError('기존 데이터/노트북/웹 코드/검증 기록이 변경되었습니다.')
    result['protected_files_unchanged']=True
    result['protected_file_count']=len(before)
    report=ROOT/'reports/model_storage'
    write_json(report/'preserved_files.json',before)
    write_json(report/'build.json',result)
    print(json.dumps(dict(files=result['files'],protected_files=len(before),preserved=True,
                          service_integration=result['service_integration']),ensure_ascii=False),flush=True)


if __name__=='__main__':main()
