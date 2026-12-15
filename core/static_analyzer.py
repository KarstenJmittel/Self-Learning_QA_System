"""Static analysis runner using ruff, bandit, radon, and pylint."""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path
from typing import Any

from pydantic import BaseModel, Field

from core.parser import IGNORED_DIRS


class StaticAnalysisResult(BaseModel):
    ruff_issues: list[dict[str, Any]] = Field(default_factory=list)
    bandit_issues: list[dict[str, Any]] = Field(default_factory=list)
    duplication_issues: list[dict[str, Any]] = Field(default_factory=list)
    maintainability: dict[str, Any] = Field(default_factory=dict)
    complexity: list[dict[str, Any]] = Field(default_factory=list)
    errors: list[str] = Field(default_factory=list)

    @property
    def total_ruff(self) -> int:
        return len(self.ruff_issues)

    @property
    def total_bandit(self) -> int:
        return len(self.bandit_issues)

    @property
    def total_duplication(self) -> int:
        return len(self.duplication_issues)

    @property
    def average_mi(self) -> float:
        return float(self.maintainability.get("average_mi", 0.0))

    @property
    def maintainability_grade(self) -> str:
        return str(self.maintainability.get("grade", "N/A"))


def _mi_to_grade(mi: float) -> str:
    if mi >= 20:
        return "A"
    if mi >= 10:
        return "B"
    return "C"


def _run_tool(cmd: list[str], cwd: Path, timeout: int = 30) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        cmd,
        cwd=str(cwd),
        capture_output=True,
        text=True,
        timeout=timeout,
        check=False,
    )


def _collect_py_files(root: Path) -> list[str]:
    files: list[str] = []
    for path in sorted(root.rglob("*.py")):
        if any(part in IGNORED_DIRS for part in path.parts):
            continue
        files.append(path.relative_to(root).as_posix())
    return files


def run_static_analysis(project_dir: str | Path) -> StaticAnalysisResult:
    """Run ruff, bandit, radon, and pylint duplicate-code on the target project."""
    root = Path(project_dir).resolve()
    result = StaticAnalysisResult()
    py_files = _collect_py_files(root)
    if not py_files:
        result.errors.append("No Python files found to analyze.")
        return result

    py_exe = sys.executable

    try:
        proc = _run_tool(
            [py_exe, "-m", "ruff", "check", "--select", "E,F,W,B,S", "--output-format", "json", "."],
            cwd=root,
        )
        if proc.stdout.strip():
            raw_ruff = json.loads(proc.stdout)
            for item in raw_ruff:
                loc = item.get("location") or {}
                filename = item.get("filename", "")
                try:
                    rel = Path(filename).resolve().relative_to(root).as_posix()
                except Exception:
                    rel = Path(filename).name
                result.ruff_issues.append(
                    {
                        "file": rel,
                        "line": loc.get("row", 0),
                        "code": item.get("code", ""),
                        "message": item.get("message", ""),
                    }
                )
    except Exception as exc:
        result.errors.append(f"ruff failed: {exc}")

    try:
        proc = _run_tool(
            [py_exe, "-m", "bandit", "-r", ".", "-f", "json", "-q"],
            cwd=root,
        )
        if proc.stdout.strip():
            raw_bandit = json.loads(proc.stdout)
            for item in raw_bandit.get("results", []):
                filename = item.get("filename", "")
                rel = filename.lstrip("./").lstrip(".\\")
                result.bandit_issues.append(
                    {
                        "file": rel,
                        "line": item.get("line_number", 0),
                        "test_id": item.get("test_id", ""),
                        "severity": item.get("issue_severity", "MEDIUM"),
                        "confidence": item.get("issue_confidence", "MEDIUM"),
                        "message": item.get("issue_text", ""),
                    }
                )
    except Exception as exc:
        result.errors.append(f"bandit failed: {exc}")

    try:
        mi_proc = _run_tool([py_exe, "-m", "radon", "mi", "-j", "."], cwd=root)
        if mi_proc.stdout.strip():
            raw_mi = json.loads(mi_proc.stdout)
            file_scores: dict[str, dict[str, Any]] = {}
            scores: list[float] = []
            for fname, info in raw_mi.items():
                if isinstance(info, dict) and "mi" in info:
                    mi_val = round(float(info["mi"]), 2)
                    scores.append(mi_val)
                    file_scores[fname] = {"mi": mi_val, "rank": info.get("rank", _mi_to_grade(mi_val))}
            avg_mi = round(sum(scores) / len(scores), 2) if scores else 0.0
            result.maintainability = {
                "files": file_scores,
                "average_mi": avg_mi,
                "grade": _mi_to_grade(avg_mi) if scores else "N/A",
            }
    except Exception as exc:
        result.errors.append(f"radon mi failed: {exc}")

    try:
        cc_proc = _run_tool([py_exe, "-m", "radon", "cc", "-j", "."], cwd=root)
        if cc_proc.stdout.strip():
            raw_cc = json.loads(cc_proc.stdout)
            for fname, blocks in raw_cc.items():
                if isinstance(blocks, list):
                    for blk in blocks:
                        result.complexity.append(
                            {
                                "file": fname,
                                "name": blk.get("name", ""),
                                "type": blk.get("type", ""),
                                "lineno": blk.get("lineno", 0),
                                "complexity": blk.get("complexity", 0),
                                "rank": blk.get("rank", "A"),
                            }
                        )
    except Exception as exc:
        result.errors.append(f"radon cc failed: {exc}")

    try:
        pylint_proc = _run_tool(
            [
                py_exe,
                "-m",
                "pylint",
                "--disable=all",
                "--enable=duplicate-code",
                "--output-format=json",
                *py_files,
            ],
            cwd=root,
        )
        if pylint_proc.stdout.strip():
            raw_pylint = json.loads(pylint_proc.stdout)
            items = raw_pylint.get("messages", []) if isinstance(raw_pylint, dict) else raw_pylint
            for item in items:
                result.duplication_issues.append(
                    {
                        "file": item.get("path", ""),
                        "line": item.get("line", 0),
                        "symbol": item.get("symbol", "duplicate-code"),
                        "message": item.get("message", ""),
                    }
                )
    except Exception as exc:
        result.errors.append(f"pylint failed: {exc}")

    return result
