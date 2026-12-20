"""파일명/확장자 호환성: 임시 원본 환경마다 기존 전체 테스트 19개 실행.

Windows에서도 glob은 대소문자를 구분하도록 하여 Colab/Linux의 검색 조건을 재현한다.
실제 Google Drive 또는 Linux 커널을 실행하는 도구는 아니다.
"""
from pathlib import Path
import hashlib
import fnmatch
import io
import json
import sys
import tempfile
import unicodedata
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from src.benchmark import preprocess
from tests import test_benchmark


def main():
    _, manifest, _ = preprocess(ROOT / "data")
    original_paths = [ROOT / "data" / name for name in manifest.source_file]
    preserved = {path: path.read_bytes() for path in original_paths}
    baseline = ROOT / "data/processed/tomato_benchmark.csv"
    preserved[baseline] = baseline.read_bytes()
    variants = [
        ("nfc_upper", "NFC", ".CSV"), ("nfc_lower", "NFC", ".csv"),
        ("nfd_upper", "NFD", ".CSV"), ("nfd_lower", "NFD", ".csv"),
        ("nfd_mixed_case", "NFD", "mixed"), ("mixed_unicode_and_case", "mixed", "mixed"),
    ]
    original_glob = Path.glob

    def case_sensitive_glob(path, pattern, **kwargs):
        if pattern == "*.CSV":
            return (p for p in path.iterdir() if fnmatch.fnmatchcase(p.name, pattern))
        return original_glob(path, pattern, **kwargs)

    results, logs = [], []
    for title, form, extension in variants:
        with tempfile.TemporaryDirectory(prefix="smartfarm-source-compat-") as tmp:
            project = Path(tmp) / unicodedata.normalize("NFD", "검증프로젝트")
            data = project / "data"
            (data / "processed").mkdir(parents=True)
            for i, path in enumerate(original_paths):
                norm = ("NFC" if i % 2 == 0 else "NFD") if form == "mixed" else form
                suffix = [".CSV", ".csv", ".CsV"][i % 3] if extension == "mixed" else extension
                (data / (unicodedata.normalize(norm, path.stem) + suffix)).write_bytes(preserved[path])
            # 기존 저장 결과를 대조 대상으로 사용하며 현재 함수로 기대값을 재생성하지 않는다.
            (data / "processed/tomato_benchmark.csv").write_bytes(preserved[baseline])
            snapshot = {p.name: p.read_bytes() for p in data.iterdir() if p.is_file()}
            stream = io.StringIO()
            with patch.object(test_benchmark, "ROOT", project), patch.object(Path, "glob", case_sensitive_glob):
                # Linux와 같은 확장자 대소문자 구분이 적용되는지 확인한다.
                expected_upper = sum(name.endswith(".CSV") for name in snapshot)
                assert len(list(data.glob("*.CSV"))) == expected_upper
                suite = unittest.defaultTestLoader.loadTestsFromTestCase(test_benchmark.BenchmarkTests)
                outcome = unittest.TextTestRunner(stream=stream, verbosity=2).run(suite)
            assert snapshot == {p.name: p.read_bytes() for p in data.iterdir() if p.is_file()}
            assert (data / "processed/tomato_benchmark.csv").read_bytes() == preserved[baseline]
            result = dict(variant=title, tests_run=outcome.testsRun,
                          failures=len(outcome.failures), errors=len(outcome.errors), passed=outcome.wasSuccessful())
            results.append(result)
            logs.append(f"=== {title} ===\n{stream.getvalue()}")
            print(json.dumps(result, ensure_ascii=False), flush=True)
    assert all(path.read_bytes() == content for path, content in preserved.items())
    reports = ROOT / "reports"
    (reports / "filename_compatibility_tests.txt").write_text("\n".join(logs), encoding="utf-8")
    audit = {"variants": results, "case_sensitive_glob": True,
             "original_and_processed_bytes_unchanged": True,
             "preserved_file_sha256": {p.relative_to(ROOT).as_posix(): hashlib.sha256(b).hexdigest()
                                       for p, b in preserved.items()},
             "live_google_colab_execution": "not_run"}
    (reports / "filename_compatibility_tests.json").write_text(json.dumps(audit, ensure_ascii=False, indent=2), encoding="utf-8")
    if not all(result["passed"] and result["tests_run"] == 19 for result in results):
        raise SystemExit("파일명 호환성 검증 실패: reports/filename_compatibility_tests.txt 확인")


if __name__ == "__main__":
    main()
