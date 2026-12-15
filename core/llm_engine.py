"""Gemini LLM engine using google-genai SDK with structured JSON output and self-learning memory."""

from __future__ import annotations

import json
import os
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Literal

from dotenv import load_dotenv
from google import genai
from google.genai import types
from pydantic import BaseModel, Field

load_dotenv()

DEFAULT_MODEL = os.getenv("GEMINI_MODEL", "gemini-3.5-flash-lite")
FALLBACK_MODELS = ["gemini-3.5-flash-lite", "gemini-3.5-flash", "gemini-2.5-pro"]
DEFAULT_MEMORY_PATH = Path(__file__).resolve().parent.parent / "memory" / "fix_history.json"


class FindingItem(BaseModel):
    file: str
    line: int | None = None
    category: Literal["Logical Bug", "Security Weakness", "Incomplete Code", "Code Quality"]
    severity: Literal["High", "Medium", "Low"]
    title: str
    root_cause: str
    recommendation: str


class FindingsResponse(BaseModel):
    findings: list[FindingItem] = Field(default_factory=list)


class GeneratedTestsResponse(BaseModel):
    test_filename: str = "test_ai_generated.py"
    test_code: str
    covered_scenarios: list[str] = Field(default_factory=list)


class FixSuggestionResponse(BaseModel):
    target_file: str
    bug_pattern: str
    root_cause: str
    explanation: str
    patched_code: str


def _get_client() -> genai.Client:
    load_dotenv()
    api_key = os.getenv("GEMINI_API_KEY", "").strip()
    if not api_key or api_key == "your_key_here":
        raise RuntimeError(
            "GEMINI_API_KEY is not configured. Add a valid key to your .env file."
        )
    return genai.Client(api_key=api_key)


def _generate_with_retry(
    client: genai.Client,
    contents: str,
    config: types.GenerateContentConfig,
):
    """Call Gemini with short backoff on 503/429 and model fallback on transient unavailability."""
    models = list(dict.fromkeys([DEFAULT_MODEL, *FALLBACK_MODELS]))
    last_exc: Exception | None = None
    for model_name in models:
        for attempt in range(2):
            try:
                return client.models.generate_content(
                    model=model_name,
                    contents=contents,
                    config=config,
                )
            except Exception as exc:
                last_exc = exc
                msg = str(exc)
                if "503" in msg or "429" in msg or "UNAVAILABLE" in msg:
                    time.sleep(2 * (attempt + 1))
                    continue
                if "404" in msg or "NOT_FOUND" in msg:
                    break
                raise
    raise last_exc if last_exc is not None else RuntimeError("Gemini request failed.")


def load_fix_history(memory_path: Path = DEFAULT_MEMORY_PATH) -> list[dict]:
    """Load verified bug-fix history from JSON."""
    if not memory_path.is_file():
        return []
    try:
        data = json.loads(memory_path.read_text(encoding="utf-8"))
        return data if isinstance(data, list) else []
    except Exception:
        return []


def retrieve_relevant_fixes(
    query_text: str,
    memory_path: Path = DEFAULT_MEMORY_PATH,
    limit: int = 3,
) -> list[dict]:
    """Retrieve the most relevant past verified bug-fix patterns as few-shot context."""
    history = load_fix_history(memory_path)
    if not history:
        return []

    query_tokens = {tok.lower() for tok in query_text.split() if len(tok) > 2}
    scored: list[tuple[int, int, dict]] = []
    for idx, item in enumerate(history):
        haystack = " ".join(
            str(item.get(k, ""))
            for k in ("bug_pattern", "root_cause", "explanation", "target_file")
        ).lower()
        overlap = sum(1 for tok in query_tokens if tok in haystack)
        scored.append((overlap, idx, item))

    scored.sort(key=lambda pair: (pair[0], pair[1]), reverse=True)
    return [item for _, _, item in scored[:limit]]


def save_verified_fix(
    *,
    target_file: str,
    bug_pattern: str,
    root_cause: str,
    explanation: str,
    patched_code: str,
    memory_path: Path = DEFAULT_MEMORY_PATH,
) -> dict:
    """Persist a sandbox-verified fix into memory/fix_history.json."""
    memory_path.parent.mkdir(parents=True, exist_ok=True)
    history = load_fix_history(memory_path)
    entry = {
        "timestamp_utc": datetime.now(timezone.utc).isoformat(),
        "target_file": target_file,
        "bug_pattern": bug_pattern,
        "root_cause": root_cause,
        "explanation": explanation,
        "code_preview": patched_code[:600],
        "verified_in_sandbox": True,
    }
    history.append(entry)
    memory_path.write_text(json.dumps(history, indent=2), encoding="utf-8")
    return entry


def _format_few_shot_context(relevant_fixes: list[dict]) -> str:
    if not relevant_fixes:
        return "No prior verified fixes in memory yet."
    blocks = []
    for idx, fix in enumerate(relevant_fixes, start=1):
        blocks.append(
            f"Past Verified Fix #{idx}:\n"
            f"- File: {fix.get('target_file')}\n"
            f"- Bug Pattern: {fix.get('bug_pattern')}\n"
            f"- Root Cause: {fix.get('root_cause')}\n"
            f"- Fix Explanation: {fix.get('explanation')}"
        )
    return "\n\n".join(blocks)


def _read_project_sources(project_dir: Path, max_chars: int = 24000) -> str:
    chunks: list[str] = []
    total = 0
    for path in sorted(project_dir.rglob("*.py")):
        if any(part in {".venv", "venv", "__pycache__", ".git"} for part in path.parts):
            continue
        rel = path.relative_to(project_dir).as_posix()
        content = path.read_text(encoding="utf-8", errors="replace")
        block = f"### FILE: {rel}\n```python\n{content}\n```\n"
        if total + len(block) > max_chars:
            break
        chunks.append(block)
        total += len(block)
    return "\n".join(chunks)


def analyze_project_findings(
    project_dir: str | Path,
    static_summary: dict,
    memory_path: Path = DEFAULT_MEMORY_PATH,
) -> list[dict]:
    """Use Gemini structured JSON output to detect logical and security bugs."""
    client = _get_client()
    root = Path(project_dir).resolve()
    sources = _read_project_sources(root)
    few_shot = _format_few_shot_context(
        retrieve_relevant_fixes(json.dumps(static_summary), memory_path=memory_path)
    )

    prompt = (
        "You are a senior software security and QA engineer. Analyze the Python project below.\n"
        "Identify logical bugs, security weaknesses, incomplete functions, and maintainability issues.\n"
        "For each finding, assign severity High, Medium, or Low, explain the likely root cause, "
        "and provide a concrete recommendation.\n\n"
        f"Static Analysis Summary:\n{json.dumps(static_summary, indent=2)}\n\n"
        f"Self-Learning Memory (Past Verified Fixes):\n{few_shot}\n\n"
        f"Project Source Files:\n{sources}"
    )

    response = _generate_with_retry(
        client,
        contents=prompt,
        config=types.GenerateContentConfig(
            response_mime_type="application/json",
            response_schema=FindingsResponse,
            temperature=0.2,
        ),
    )
    parsed = FindingsResponse.model_validate_json(response.text)
    return [item.model_dump() for item in parsed.findings]


def generate_unit_tests(
    project_dir: str | Path,
    findings: list[dict] | None = None,
) -> GeneratedTestsResponse:
    """Generate additional pytest unit tests covering edge cases and incomplete functions."""
    client = _get_client()
    root = Path(project_dir).resolve()
    sources = _read_project_sources(root)

    prompt = (
        "You are a Python QA automation engineer. Write additional pytest unit tests for this project.\n"
        "Requirements:\n"
        "- Target edge cases (empty inputs, negative values, boundary values) and incomplete functions.\n"
        "- Import directly from the project modules as they exist in the workspace root.\n"
        "- Do NOT use network calls or external services.\n"
        "- Return valid, runnable pytest code in `test_code`.\n\n"
        f"Known Findings:\n{json.dumps(findings or [], indent=2)}\n\n"
        f"Project Source Files:\n{sources}"
    )

    response = _generate_with_retry(
        client,
        contents=prompt,
        config=types.GenerateContentConfig(
            response_mime_type="application/json",
            response_schema=GeneratedTestsResponse,
            temperature=0.2,
        ),
    )
    return GeneratedTestsResponse.model_validate_json(response.text)


def suggest_fix_for_failures(
    project_dir: str | Path,
    target_file: str,
    pytest_tracebacks: str,
    findings: list[dict] | None = None,
    memory_path: Path = DEFAULT_MEMORY_PATH,
) -> FixSuggestionResponse:
    """Analyze failed pytest tracebacks and return a complete patched file."""
    client = _get_client()
    root = Path(project_dir).resolve()
    target_path = (root / target_file).resolve()
    original_code = target_path.read_text(encoding="utf-8", errors="replace")

    few_shot = _format_few_shot_context(
        retrieve_relevant_fixes(pytest_tracebacks, memory_path=memory_path)
    )

    prompt = (
        "You are a senior Python engineer fixing bugs in a module.\n"
        "Analyze the failed pytest tracebacks, static/AI findings, and past verified fixes.\n"
        "Return the COMPLETE corrected Python file in `patched_code` (not a partial snippet).\n"
        "Fix all logical bugs, security flaws (remove hardcoded secrets/eval/SQL concatenation), "
        "and implement any incomplete stub functions cleanly.\n\n"
        f"Target File: {target_file}\n"
        f"Original Code:\n```python\n{original_code}\n```\n\n"
        f"Failed Pytest Tracebacks:\n{pytest_tracebacks}\n\n"
        f"AI/Static Findings:\n{json.dumps(findings or [], indent=2)}\n\n"
        f"Self-Learning Memory (Past Verified Fixes):\n{few_shot}"
    )

    response = _generate_with_retry(
        client,
        contents=prompt,
        config=types.GenerateContentConfig(
            response_mime_type="application/json",
            response_schema=FixSuggestionResponse,
            temperature=0.1,
        ),
    )
    return FixSuggestionResponse.model_validate_json(response.text)
