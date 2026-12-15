"""AST-based Python project parser supporting local folders, uploads, and GitHub URLs."""

from __future__ import annotations

import ast
import re
import shutil
import subprocess
import tempfile
import zipfile
from pathlib import Path
from typing import Iterable

from pydantic import BaseModel, Field

IGNORED_DIRS = {".venv", "venv", "__pycache__", ".git", ".pytest_cache", ".ruff_cache", "node_modules"}


class FunctionInfo(BaseModel):
    name: str
    lineno: int
    end_lineno: int | None = None
    args: list[str] = Field(default_factory=list)
    is_async: bool = False
    is_incomplete: bool = False
    docstring: str | None = None


class ClassInfo(BaseModel):
    name: str
    lineno: int
    methods: list[str] = Field(default_factory=list)


class ParsedFile(BaseModel):
    relative_path: str
    absolute_path: str
    line_count: int
    functions: list[FunctionInfo] = Field(default_factory=list)
    classes: list[ClassInfo] = Field(default_factory=list)
    imports: list[str] = Field(default_factory=list)
    syntax_error: str | None = None


class ParsedProject(BaseModel):
    project_name: str
    root_dir: str
    source_type: str
    is_temp_copy: bool = False
    files: list[ParsedFile] = Field(default_factory=list)
    dependencies: list[str] = Field(default_factory=list)

    @property
    def total_functions(self) -> int:
        return sum(len(f.functions) for f in self.files)

    @property
    def total_classes(self) -> int:
        return sum(len(f.classes) for f in self.files)

    @property
    def incomplete_functions(self) -> list[tuple[str, FunctionInfo]]:
        results: list[tuple[str, FunctionInfo]] = []
        for f in self.files:
            for fn in f.functions:
                if fn.is_incomplete:
                    results.append((f.relative_path, fn))
        return results


def _is_incomplete_body(body: list[ast.stmt]) -> bool:
    """Detect stub functions that only contain docstring/pass/Ellipsis/NotImplementedError."""
    meaningful = []
    for stmt in body:
        if isinstance(stmt, ast.Expr) and isinstance(stmt.value, ast.Constant):
            if isinstance(stmt.value.value, str) or stmt.value.value is Ellipsis:
                continue
        meaningful.append(stmt)

    if not meaningful:
        return True

    if len(meaningful) == 1:
        only = meaningful[0]
        if isinstance(only, ast.Pass):
            return True
        if isinstance(only, ast.Raise) and only.exc is not None:
            exc = only.exc
            if isinstance(exc, ast.Name) and exc.id == "NotImplementedError":
                return True
            if isinstance(exc, ast.Call) and isinstance(exc.func, ast.Name) and exc.func.id == "NotImplementedError":
                return True
    return False


def _parse_python_file(file_path: Path, root_dir: Path) -> ParsedFile:
    source = file_path.read_text(encoding="utf-8", errors="replace")
    rel_path = file_path.relative_to(root_dir).as_posix()
    lines = source.splitlines()

    parsed = ParsedFile(
        relative_path=rel_path,
        absolute_path=str(file_path),
        line_count=len(lines),
    )

    try:
        tree = ast.parse(source, filename=rel_path)
    except SyntaxError as exc:
        parsed.syntax_error = f"Line {exc.lineno}: {exc.msg}"
        return parsed

    imports: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                imports.add(alias.name.split(".")[0])
        elif isinstance(node, ast.ImportFrom) and node.module:
            imports.add(node.module.split(".")[0])

    for node in tree.body:
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            parsed.functions.append(
                FunctionInfo(
                    name=node.name,
                    lineno=node.lineno,
                    end_lineno=getattr(node, "end_lineno", None),
                    args=[arg.arg for arg in node.args.args],
                    is_async=isinstance(node, ast.AsyncFunctionDef),
                    is_incomplete=_is_incomplete_body(node.body),
                    docstring=ast.get_docstring(node),
                )
            )
        elif isinstance(node, ast.ClassDef):
            methods = [
                n.name
                for n in node.body
                if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))
            ]
            parsed.classes.append(
                ClassInfo(name=node.name, lineno=node.lineno, methods=methods)
            )

    parsed.imports = sorted(imports)
    return parsed


def _parse_requirements(root_dir: Path) -> list[str]:
    req_file = root_dir / "requirements.txt"
    if not req_file.is_file():
        return []
    deps: list[str] = []
    for raw_line in req_file.read_text(encoding="utf-8", errors="replace").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#") or line.startswith("-"):
            continue
        pkg = re.split(r"[<>=!~;\[]", line, maxsplit=1)[0].strip()
        if pkg:
            deps.append(pkg)
    return deps


def _iter_python_files(root_dir: Path) -> Iterable[Path]:
    for path in sorted(root_dir.rglob("*.py")):
        if any(part in IGNORED_DIRS for part in path.parts):
            continue
        yield path


def parse_project_directory(
    project_dir: str | Path,
    *,
    project_name: str | None = None,
    source_type: str = "local",
    is_temp_copy: bool = False,
) -> ParsedProject:
    """Parse all Python files and requirements.txt inside a directory."""
    root = Path(project_dir).resolve()
    if not root.is_dir():
        raise FileNotFoundError(f"Project directory not found: {root}")

    parsed_files = [_parse_python_file(p, root) for p in _iter_python_files(root)]
    deps = _parse_requirements(root)

    return ParsedProject(
        project_name=project_name or root.name,
        root_dir=str(root),
        source_type=source_type,
        is_temp_copy=is_temp_copy,
        files=parsed_files,
        dependencies=deps,
    )


def _safe_extract_zip(zip_path: Path, dest_dir: Path) -> None:
    """Extract a zip archive while preventing ZipSlip path traversal."""
    dest_resolved = dest_dir.resolve()
    with zipfile.ZipFile(zip_path, "r") as zf:
        for member in zf.infolist():
            target = (dest_resolved / member.filename).resolve()
            if not str(target).startswith(str(dest_resolved)):
                raise ValueError(f"Unsafe path in zip archive: {member.filename}")
        zf.extractall(dest_resolved)


def load_from_uploaded_files(uploaded_files: list) -> ParsedProject:
    """Load an uploaded .zip archive or one/more .py/requirements.txt files into a temp dir."""
    if not uploaded_files:
        raise ValueError("No files were uploaded.")

    temp_dir = Path(tempfile.mkdtemp(prefix="aiqa_upload_"))
    try:
        if len(uploaded_files) == 1 and uploaded_files[0].name.lower().endswith(".zip"):
            zip_file = uploaded_files[0]
            zip_path = temp_dir / "upload.zip"
            zip_path.write_bytes(zip_file.getvalue())
            extract_dir = temp_dir / "extracted"
            extract_dir.mkdir(parents=True, exist_ok=True)
            _safe_extract_zip(zip_path, extract_dir)
            zip_path.unlink(missing_ok=True)

            entries = [p for p in extract_dir.iterdir() if p.name != "__MACOSX"]
            project_root = entries[0] if len(entries) == 1 and entries[0].is_dir() else extract_dir
            project_name = Path(zip_file.name).stem
        else:
            project_root = temp_dir / "project"
            project_root.mkdir(parents=True, exist_ok=True)
            for uf in uploaded_files:
                safe_name = Path(uf.name).name
                (project_root / safe_name).write_bytes(uf.getvalue())
            project_name = "uploaded_project"

        return parse_project_directory(
            project_root,
            project_name=project_name,
            source_type="upload",
            is_temp_copy=True,
        )
    except Exception:
        shutil.rmtree(temp_dir, ignore_errors=True)
        raise


def load_from_github_url(repo_url: str) -> ParsedProject:
    """Shallow-clone a public GitHub repository into an isolated temp directory."""
    url = repo_url.strip()
    if not re.match(r"^https://github\.com/[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+(?:\.git)?/?$", url):
        raise ValueError("Please enter a valid https://github.com/<owner>/<repo> URL.")

    temp_dir = Path(tempfile.mkdtemp(prefix="aiqa_github_"))
    clone_dir = temp_dir / "repo"
    try:
        proc = subprocess.run(
            ["git", "clone", "--depth", "1", url, str(clone_dir)],
            capture_output=True,
            text=True,
            timeout=45,
            check=False,
        )
        if proc.returncode != 0:
            raise RuntimeError(f"git clone failed: {proc.stderr.strip() or proc.stdout.strip()}")

        repo_name = url.rstrip("/").split("/")[-1].removesuffix(".git")
        return parse_project_directory(
            clone_dir,
            project_name=repo_name,
            source_type="github",
            is_temp_copy=True,
        )
    except Exception:
        shutil.rmtree(temp_dir, ignore_errors=True)
        raise
