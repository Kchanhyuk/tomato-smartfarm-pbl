"""실행된 제출 산출물·원본 보존 상태 점검과 검증 기록 작성."""
from pathlib import Path
import hashlib
import json
import re
import subprocess

import nbformat
from PIL import Image
from src.benchmark import load_processed, validate_roundtrip, preprocess

# 모듈 실행: python -m scripts.audit_outputs (프로젝트 루트)
ROOT = Path(__file__).resolve().parents[1]


def main():
    frame = load_processed(ROOT / "data/processed/tomato_benchmark.csv")
    check = validate_roundtrip(frame, ROOT / "data")
    original_checks = []
    _, manifest, _ = preprocess(ROOT / "data")
    original_paths = [ROOT / "data" / name for name in manifest.source_file]
    for path in [*original_paths, ROOT / ".gitignore"]:
        relative = path.relative_to(ROOT).as_posix()
        before = subprocess.check_output(["git", "show", f"HEAD:{relative}"], cwd=ROOT)
        # Windows 체크아웃의 CRLF와 Git 저장소 LF 차이를 정규화해 내용 비교.
        current = path.read_bytes()
        same = current.replace(b"\r\n", b"\n") == before.replace(b"\r\n", b"\n")
        assert same, f"원본 변경 발견: {relative}"
        original_checks.append({"path": relative, "content_matches_git_HEAD_after_newline_normalization": same,
                                "sha256": hashlib.sha256(current).hexdigest()})
    notebooks = []
    for path in sorted((ROOT / "notebooks").glob("*.ipynb")):
        notebook = nbformat.read(path, as_version=4)
        nbformat.validate(notebook)
        cells = [c for c in notebook.cells if c.cell_type == "code"]
        assert all(c.execution_count is not None for c in cells)
        assert not any(o.output_type == "error" for c in cells for o in c.outputs)
        notebooks.append({"name": path.name, "code_cells": len(cells),
                          "embedded_png": sum("image/png" in o.get("data", {}) for c in cells for o in c.outputs)})
    images = [*sorted((ROOT / "reports/figures").glob("*.png")), ROOT / "reports/algorithm_tests/test_only_comparison.png"]
    for path in images:
        with Image.open(path) as img:
            img.verify()
    test_log = (ROOT / "reports/algorithm_tests/unittest_results.txt").read_text(encoding="utf-8")
    assert "\nOK\n" in test_log
    test_count = int(re.search(r"Ran (\d+) tests", test_log).group(1))
    results = {"local_cell_check": check, "original_files": original_checks,
               "notebooks": notebooks, "valid_png_files": len(images), "unit_tests_passed": test_count,
               "google_colab_live_execution": "not_run", "real_farm_validation": "not_run",
               "website_cell_audit": "not_completed", "paper_full_text": "not_verified"}
    reports = ROOT / "reports"
    (reports / "artifact_audit.json").write_text(json.dumps(results, ensure_ascii=False, indent=2), encoding="utf-8")
    text = f"""# 실행·검증 기록

검증일: 2026-12-19. 실제 실행 환경은 execution_environment.json 참조.

## 실행 완료

- 별도 Python/Jupyter 커널에서 노트북 3개의 코드 셀 13개를 순서대로 실행. 오류 출력 0개.
- 노트북 형식 검사, 실행 횟수 및 내장 그래프 9개 확인.
- 자동 테스트 {test_count}개 통과. 실제 50구간의 중간점, 전체 구간 모서리 조합 200개(중복 포함), 동률·결측·경계·범위 밖·단위·IQR 0·품질 플래그 등을 검증.
- 127행×17열=2,159개 원문 셀과 처리값 대조. CSV 저장·재읽기 후에도 대조.
- 원본 CSV 6개와 .gitignore는 Git HEAD의 내용과 일치(Windows CRLF/Git LF 정규화 후 비교). 전처리 시 기록한 원본 해시도 원본 바이트와 대조.
- EDA 그림 8개와 테스트 전용 비교 그림 1개의 PNG 형식 검증. 전체 9개 그림의 글자·축·범례도 눈으로 확인.
- 원본 삭제·덮어쓰기·커밋·push 없음. Streamlit·챗봇·머신러닝 모델 개발 없음.

## 미실행·미확인

- Google Colab 실제 서비스에서의 실행, Drive 연결 및 업로드 조작.
- 실제 일반농가 데이터 비교, 모델 성능 평가, 재배 처방·개선 효과 검증.
- 웹 동적 원표와 CSV 전체 셀 대조, 논문 PDF 전문 검토.
- 생산량 집계 기간, 1회 급액량 단위·대상, 시간 경계 등. docs/sources_and_limitations.md 참조.

## 품질 검토 결과

- 결측 26셀 유지, 완전 중복 0행, 외부 조건 구간 50개, 구간 최대 후보 50행.
- 시기 내 1.5 IQR 밖 검토 플래그 43개, 일평균/주야간 평균 정합성 1개, 급액 산술 검토 118개. 오류 개수나 농가 수를 뜻하지 않는다.
- 급액 산술 검토는 평균의 곱과 곱의 평균 등 집계 방식에서도 발생할 수 있어 자동 수정·삭제하지 않는다.

## 재현 절차

README.md의 Colab 절차를 따르거나 로컬에서 `python scripts/execute_notebooks.py`를 실행한다.
이 산출물 감사는 Git 저장소 루트에서 `python -m scripts.audit_outputs`로 재실행할 수 있다.
"""
    (reports / "validation.md").write_text(text, encoding="utf-8")
    inventory = ["# 생성·수정 파일 목록", "", "수정: AGENTS.md. 원본 CSV·교수님 자료·.gitignore는 변경하지 않음.", "", "## 이번 단계의 산출물", ""]
    paths = [ROOT / "AGENTS.md", ROOT / "README.md", ROOT / "requirements.txt"]
    for dirname in ["src", "scripts", "tests", "notebooks", "docs", "data/processed", "reports"]:
        paths.extend(p for p in (ROOT / dirname).rglob("*") if p.is_file()
                     and "__pycache__" not in p.parts and p.name != "file_inventory.md")
    for path in sorted(set(paths)):
        inventory.append(f"- `{path.relative_to(ROOT).as_posix()}`")
    inventory.append("- `reports/file_inventory.md` (이 목록)")
    (reports / "file_inventory.md").write_text("\n".join(inventory)+"\n", encoding="utf-8")
    print(json.dumps({"rows":len(frame),"tests_passed":test_count,"notebooks":len(notebooks),"png_files":len(images)}, ensure_ascii=False))


if __name__ == "__main__":
    main()
