from __future__ import annotations

import re
import shutil
import subprocess
import tempfile
from pathlib import Path

from pydantic import BaseModel

from core.parser import IGNORED_DIRS

SANDBOX_IMAGE = "ai-qa-sandbox"
SANDBOX_TIMEOUT_SECONDS = 30


class SandboxResult(BaseModel):
    returncode: int
    passed: int = 0
    failed: int = 0
    errors: int = 0
    skipped: int = 0
    coverage_percent: float | None = None
    timed_out: bool = False
    tracebacks: str = ""
    raw_output: str = ""
    error_message: str | None = None

    @property
    def all_passed(self) -> bool:
        return (
            not self.timed_out
            and self.error_message is None
            and self.returncode == 0
            and self.failed == 0
            and self.errors == 0
        )


def _ignore_copy(_dir: str, names: list[str]) -> set[str]:
    return {n for n in names if n in IGNORED_DIRS}


def _parse_pytest_counts(output: str) -> tuple[int, int, int, int]:
    passed = failed = errors = skipped = 0
    for count_str, label in re.findall(r"(\d+)\s+(passed|failed|errors?|skipped)", output):
        val = int(count_str)
        if label == "passed":
            passed = val
        elif label == "failed":
            failed = val
        elif label.startswith("error"):
            errors = val
        elif label == "skipped":
            skipped = val
    return passed, failed, errors, skipped


def _parse_coverage_percent(output: str) -> float | None:
    match = re.search(r"^TOTAL\s+\d+\s+\d+\s+(\d+)%", output, flags=re.MULTILINE)
    if match:
        return float(match.group(1))
    return None


def _extract_tracebacks(output: str) -> str:
    if "FAILURES" in output:
        idx = output.find("FAILURES")
        return output[idx:].strip()
    if "ERRORS" in output:
        idx = output.find("ERRORS")
        return output[idx:].strip()
    return ""


def run_tests_in_sandbox(
    project_dir: str | Path,
    *,
    patched_files: dict[str, str] | None = None,
    extra_files: dict[str, str] | None = None,
    image_name: str = SANDBOX_IMAGE,
    timeout_seconds: int = SANDBOX_TIMEOUT_SECONDS,
) -> SandboxResult:
    source_root = Path(project_dir).resolve()
    if not source_root.is_dir():
        return SandboxResult(
            returncode=-1,
            error_message=f"Project directory not found: {source_root}",
        )

    with tempfile.TemporaryDirectory(prefix="aiqa_sandbox_") as tmp_dir:
        sandbox_root = Path(tmp_dir) / "workspace"
        shutil.copytree(source_root, sandbox_root, ignore=_ignore_copy)

        if patched_files:
            for rel_path, content in patched_files.items():
                target = (sandbox_root / rel_path).resolve()
                if not str(target).startswith(str(sandbox_root.resolve())):
                    raise ValueError(f"Unsafe patch path: {rel_path}")
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_text(content, encoding="utf-8")

        if extra_files:
            for rel_path, content in extra_files.items():
                target = (sandbox_root / rel_path).resolve()
                if not str(target).startswith(str(sandbox_root.resolve())):
                    raise ValueError(f"Unsafe extra file path: {rel_path}")
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_text(content, encoding="utf-8")

        mount_path = str(sandbox_root.resolve())
        bootstrap_cmd = (
            "cat <<'EOF' > /tmp/_aiqa_mock.py\n"
            "import importlib.abc\n"
            "import importlib.machinery\n"
            "import sys\n"
            "import types\n"
            "from pathlib import Path\n"
            "from unittest.mock import MagicMock\n\n"
            "class _MockModule(types.ModuleType):\n"
            "    def __getattr__(self, name):\n"
            "        if name.startswith('__') and name.endswith('__'):\n"
            "            raise AttributeError(name)\n"
            "        m = MagicMock()\n"
            "        setattr(self, name, m)\n"
            "        return m\n\n"
            "class _FallbackFinder(importlib.abc.MetaPathFinder, importlib.abc.Loader):\n"
            "    def find_spec(self, fullname, path, target=None):\n"
            "        top = fullname.split('.')[0]\n"
            "        if (Path('/workspace') / top).exists() or (Path('/workspace') / f'{top}.py').exists():\n"
            "            return None\n"
            "        return importlib.machinery.ModuleSpec(fullname, self, is_package=True)\n"
            "    def create_module(self, spec):\n"
            "        mod = _MockModule(spec.name)\n"
            "        mod.__path__ = []\n"
            "        return mod\n"
            "    def exec_module(self, module):\n"
            "        pass\n\n"
            "sys.meta_path.append(_FallbackFinder())\n"
            "EOF\n"
            "PYTHONPATH=/workspace:/tmp pytest -p _aiqa_mock -o cache_dir=/tmp/.pytest_cache "
            "--cov=. --cov-report=term-missing -v --tb=short"
        )
        cmd = [
            "docker",
            "run",
            "--rm",
            "--network",
            "none",
            "--read-only",
            "--tmpfs",
            "/tmp:size=32m",
            "--memory",
            "256m",
            "--cpus",
            "0.5",
            "--user",
            "65534:65534",
            "--cap-drop",
            "ALL",
            "--security-opt",
            "no-new-privileges",
            "-e",
            "COVERAGE_FILE=/tmp/.coverage",
            "-e",
            "PYTHONDONTWRITEBYTECODE=1",
            "-e",
            "HOME=/tmp",
            "-v",
            f"{mount_path}:/workspace:ro",
            "-w",
            "/workspace",
            image_name,
            "sh",
            "-c",
            bootstrap_cmd,
        ]

        try:
            proc = subprocess.run(
                cmd,
                capture_output=True,
                text=True,
                timeout=timeout_seconds,
                check=False,
            )
        except subprocess.TimeoutExpired as exc:
            out = (exc.stdout or "") + "\n" + (exc.stderr or "")
            return SandboxResult(
                returncode=-1,
                timed_out=True,
                raw_output=out.strip(),
                tracebacks="Execution timed out after 30 seconds.",
                error_message="Docker sandbox execution timed out after 30 seconds.",
            )
        except FileNotFoundError:
            return SandboxResult(
                returncode=-1,
                error_message="Docker CLI not found. Ensure Docker Desktop is installed and running.",
            )

        combined = "\n".join(part for part in [proc.stdout, proc.stderr] if part).strip()
        passed, failed, errors, skipped = _parse_pytest_counts(combined)
        cov = _parse_coverage_percent(combined)
        tracebacks = _extract_tracebacks(combined)

        err_msg = None
        if proc.returncode != 0 and passed == 0 and failed == 0 and errors == 0 and skipped == 0:
            err_msg = combined or f"Docker exited with code {proc.returncode}"

        return SandboxResult(
            returncode=proc.returncode,
            passed=passed,
            failed=failed,
            errors=errors,
            skipped=skipped,
            coverage_percent=cov,
            tracebacks=tracebacks,
            raw_output=combined,
            error_message=err_msg,
        )
