"""Quality report generator producing downloadable Markdown and JSON reports."""

from __future__ import annotations

import json
from datetime import datetime, timezone
from typing import Any

from fpdf import FPDF

from core.parser import ParsedProject
from core.sandbox import SandboxResult
from core.static_analyzer import StaticAnalysisResult


def build_report_dict(
    *,
    project: ParsedProject,
    static_result: StaticAnalysisResult | None,
    llm_findings: list[dict[str, Any]] | None,
    before_sandbox: SandboxResult | None,
    after_sandbox: SandboxResult | None,
    applied_fix: dict[str, Any] | None,
) -> dict[str, Any]:
    """Assemble all QA metrics and findings into a structured dictionary."""
    return {
        "generated_at_utc": datetime.now(timezone.utc).isoformat(),
        "project": {
            "name": project.project_name,
            "source_type": project.source_type,
            "files_count": len(project.files),
            "functions_count": project.total_functions,
            "classes_count": project.total_classes,
            "dependencies": project.dependencies,
        },
        "static_analysis": static_result.model_dump() if static_result else None,
        "llm_findings": llm_findings or [],
        "sandbox_before": before_sandbox.model_dump() if before_sandbox else None,
        "sandbox_after": after_sandbox.model_dump() if after_sandbox else None,
        "applied_fix": applied_fix,
    }


def generate_json_report(**kwargs: Any) -> str:
    """Return a formatted JSON quality report."""
    payload = build_report_dict(**kwargs)
    return json.dumps(payload, indent=2)


def generate_markdown_report(
    *,
    project: ParsedProject,
    static_result: StaticAnalysisResult | None,
    llm_findings: list[dict[str, Any]] | None,
    before_sandbox: SandboxResult | None,
    after_sandbox: SandboxResult | None,
    applied_fix: dict[str, Any] | None,
) -> str:
    """Return a formatted Markdown quality report."""
    now_str = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
    lines: list[str] = [
        f"# AI Quality Assurance Report: `{project.project_name}`",
        f"_Generated: {now_str}_",
        "",
        "## 1. Project Overview",
        f"- **Source:** {project.source_type}",
        f"- **Python Files:** {len(project.files)}",
        f"- **Functions / Classes:** {project.total_functions} / {project.total_classes}",
        f"- **Dependencies:** {', '.join(project.dependencies) if project.dependencies else 'None detected'}",
        "",
    ]

    if static_result:
        lines.extend(
            [
                "## 2. Static Analysis & Code Quality Metrics",
                f"- **Ruff Lint/Bug Issues:** {static_result.total_ruff}",
                f"- **Bandit Security Issues:** {static_result.total_bandit}",
                f"- **Pylint Duplicate Code Blocks:** {static_result.total_duplication}",
                f"- **Maintainability Index (Avg):** {static_result.average_mi} (Grade: **{static_result.maintainability_grade}**)",
                "",
            ]
        )

    if llm_findings:
        lines.append("## 3. AI Logical & Security Findings")
        for idx, item in enumerate(llm_findings, start=1):
            sev = item.get("severity", "Medium")
            file_name = item.get("file", "unknown")
            title = item.get("title", "Issue")
            root_cause = item.get("root_cause", "")
            lines.append(f"{idx}. **[{sev}] `{file_name}` — {title}**")
            if root_cause:
                lines.append(f"   - Root cause: {root_cause}")
        lines.append("")

    lines.append("## 4. Sandbox Test Results (Before vs. After)")
    if before_sandbox:
        cov_b = f"{before_sandbox.coverage_percent}%" if before_sandbox.coverage_percent is not None else "N/A"
        lines.append(
            f"- **Before Fix:** {before_sandbox.passed} passed, {before_sandbox.failed} failed, "
            f"{before_sandbox.errors} errors | Coverage: **{cov_b}**"
        )
    else:
        lines.append("- **Before Fix:** Not executed")

    if after_sandbox:
        cov_a = f"{after_sandbox.coverage_percent}%" if after_sandbox.coverage_percent is not None else "N/A"
        lines.append(
            f"- **After Fix:** {after_sandbox.passed} passed, {after_sandbox.failed} failed, "
            f"{after_sandbox.errors} errors | Coverage: **{cov_a}**"
        )
    else:
        lines.append("- **After Fix:** Not executed")
    lines.append("")

    if applied_fix:
        lines.extend(
            [
                "## 5. AI-Suggested Fix Summary",
                f"- **Target File:** `{applied_fix.get('target_file', 'N/A')}`",
                f"- **Explanation:** {applied_fix.get('explanation', '')}",
                f"- **Verified in Sandbox:** {'Yes' if after_sandbox and after_sandbox.all_passed else 'No'}",
                "",
            ]
        )

    return "\n".join(lines)


def _latin1(text: str) -> str:
    return (
        text.replace("\u2014", "-")
        .replace("\u2013", "-")
        .replace("\u2018", "'")
        .replace("\u2019", "'")
        .replace("\u201c", '"')
        .replace("\u201d", '"')
        .encode("latin-1", "replace")
        .decode("latin-1")
    )


def generate_pdf_report(
    *,
    project: ParsedProject,
    static_result: StaticAnalysisResult | None,
    llm_findings: list[dict[str, Any]] | None,
    before_sandbox: SandboxResult | None,
    after_sandbox: SandboxResult | None,
    applied_fix: dict[str, Any] | None,
) -> bytes:
    """Render a clean, human-readable PDF quality assurance report."""
    pdf = FPDF()
    pdf.set_auto_page_break(auto=True, margin=15)
    pdf.add_page()

    now_str = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
    pdf.set_font("Helvetica", "B", 16)
    pdf.cell(0, 10, _latin1(f"AI Quality Assurance Report: {project.project_name}"), new_x="LMARGIN", new_y="NEXT")
    pdf.set_font("Helvetica", "", 10)
    pdf.set_text_color(100, 116, 139)
    pdf.cell(0, 6, _latin1(f"Generated: {now_str}"), new_x="LMARGIN", new_y="NEXT")
    pdf.set_text_color(15, 23, 42)
    pdf.ln(4)

    def _section(title: str) -> None:
        pdf.set_font("Helvetica", "B", 12)
        pdf.set_fill_color(241, 245, 249)
        pdf.cell(0, 8, _latin1(title), fill=True, new_x="LMARGIN", new_y="NEXT")
        pdf.ln(2)
        pdf.set_font("Helvetica", "", 10)

    def _line(text: str) -> None:
        pdf.multi_cell(0, 6, _latin1(text), new_x="LMARGIN", new_y="NEXT")

    _section("1. Project Overview")
    _line(f"Source: {project.source_type}")
    _line(f"Python Files: {len(project.files)} | Functions: {project.total_functions} | Classes: {project.total_classes}")
    deps = ", ".join(project.dependencies) if project.dependencies else "None detected"
    _line(f"Dependencies: {deps}")
    pdf.ln(3)

    if static_result:
        _section("2. Static Analysis & Code Quality Metrics")
        _line(f"Ruff Lint/Bug Issues: {static_result.total_ruff}")
        _line(f"Bandit Security Issues: {static_result.total_bandit}")
        _line(f"Pylint Duplicate Code Blocks: {static_result.total_duplication}")
        _line(f"Maintainability Index (Avg): {static_result.average_mi} (Grade: {static_result.maintainability_grade})")
        pdf.ln(3)

    if llm_findings:
        _section("3. AI Logical & Security Findings")
        for idx, item in enumerate(llm_findings, start=1):
            sev = item.get("severity", "Medium")
            file_name = item.get("file", "unknown")
            title = item.get("title", "Issue")
            root_cause = item.get("root_cause", "")
            _line(f"{idx}. [{sev}] {file_name} - {title}")
            if root_cause:
                _line(f"   Root cause: {root_cause}")
        pdf.ln(3)

    _section("4. Sandbox Test Results (Before vs. After)")
    if before_sandbox:
        cov_b = f"{before_sandbox.coverage_percent}%" if before_sandbox.coverage_percent is not None else "N/A"
        _line(
            f"Before Fix: {before_sandbox.passed} passed, {before_sandbox.failed} failed, "
            f"{before_sandbox.errors} errors | Coverage: {cov_b}"
        )
    else:
        _line("Before Fix: Not executed")

    if after_sandbox:
        cov_a = f"{after_sandbox.coverage_percent}%" if after_sandbox.coverage_percent is not None else "N/A"
        _line(
            f"After Fix: {after_sandbox.passed} passed, {after_sandbox.failed} failed, "
            f"{after_sandbox.errors} errors | Coverage: {cov_a}"
        )
    else:
        _line("After Fix: Not executed")
    pdf.ln(3)

    if applied_fix:
        _section("5. AI-Suggested Fix Summary")
        _line(f"Target File: {applied_fix.get('target_file', 'N/A')}")
        _line(f"Explanation: {applied_fix.get('explanation', '')}")
        verified = "Yes" if after_sandbox and after_sandbox.all_passed else "No"
        _line(f"Verified in Sandbox: {verified}")

    return bytes(pdf.output())
