"""현재 Python으로 별도 커널을 띄워 노트북 3개를 순서대로 실행/저장."""
from pathlib import Path
import json
import os
import platform
import sys
import tempfile
from importlib.metadata import version

import nbformat
from nbclient import NotebookClient

ROOT = Path(__file__).resolve().parents[1]


def main():
    reports = ROOT / "reports"
    reports.mkdir(exist_ok=True)
    results = []
    # OS 기본 프로필 경로에 커널 등록/접속 파일을 영구 저장하지 않는다.
    with tempfile.TemporaryDirectory(prefix="smartfarm-notebooks-") as tmp:
        tmp = Path(tmp)
        kernel = tmp / "kernels" / "project_python"
        kernel.mkdir(parents=True)
        (kernel / "kernel.json").write_text(json.dumps({
            "argv": [sys.executable, "-m", "ipykernel_launcher", "-f", "{connection_file}"],
            "display_name": "Project Python", "language": "python"}), encoding="utf-8")
        os.environ["JUPYTER_PATH"] = str(tmp)
        os.environ["JUPYTER_RUNTIME_DIR"] = str(tmp / "runtime")
        os.environ["JUPYTER_CONFIG_DIR"] = str(tmp / "jupyter_config")
        os.environ["IPYTHONDIR"] = str(tmp / "ipython")
        os.environ["MPLCONFIGDIR"] = str(tmp / "matplotlib")
        for name in ["01_preprocessing.ipynb", "02_benchmark_eda.ipynb", "03_reference_comparison.ipynb"]:
            path = ROOT / "notebooks" / name
            notebook = nbformat.read(path, as_version=4)
            nbformat.validate(notebook)
            client = NotebookClient(notebook, timeout=240, kernel_name="project_python",
                                    resources={"metadata": {"path": str(ROOT)}}, allow_errors=False)
            client.execute()
            # 제출물의 kernelspec은 일반 Python/Colab 호환 이름을 유지한다.
            nbformat.write(notebook, path)
            errors = sum(o.output_type == "error" for c in notebook.cells if c.cell_type == "code" for o in c.outputs)
            result = {"notebook": name, "executed_code_cells": sum(c.cell_type == "code" and c.execution_count is not None for c in notebook.cells), "errors": errors}
            results.append(result)
            print(json.dumps(result, ensure_ascii=False), flush=True)
    environment = {"python": platform.python_version(), "platform": platform.system(),
                   "packages": {p: version(p) for p in ["pandas","numpy","matplotlib","nbformat","nbclient","ipykernel"]}}
    (reports / "execution_environment.json").write_text(json.dumps(environment, ensure_ascii=False, indent=2), encoding="utf-8")
    (reports / "notebook_execution.json").write_text(json.dumps(results, ensure_ascii=False, indent=2), encoding="utf-8")


if __name__ == "__main__":
    main()
