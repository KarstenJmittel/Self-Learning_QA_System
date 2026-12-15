from pathlib import Path

from core.parser import parse_project_directory
from core.report_generator import (
    generate_json_report,
    generate_markdown_report,
    generate_pdf_report,
)
from core.static_analyzer import run_static_analysis

DEMO_DIR = Path(__file__).resolve().parent.parent / "sample_buggy_project"


def test_parse_demo_project():
    parsed = parse_project_directory(
        DEMO_DIR, project_name="sample_buggy_project", source_type="demo"
    )
    rel_paths = [f.relative_path for f in parsed.files]
    assert "billing.py" in rel_paths
    assert "reporting.py" in rel_paths
    assert "test_billing.py" in rel_paths
    assert parsed.dependencies == ["pytest"]
    stubs = [(rel, fn.name) for rel, fn in parsed.incomplete_functions]
    assert ("billing.py", "refund_transaction") in stubs


def test_static_analysis_detects_seeded_defects():
    result = run_static_analysis(DEMO_DIR)
    assert result.errors == []
    assert result.total_ruff > 0
    assert result.total_bandit > 0
    assert result.total_duplication > 0
    assert result.maintainability_grade in {"A", "B", "C"}


def test_report_generators_output_valid_formats():
    parsed = parse_project_directory(
        DEMO_DIR, project_name="sample_buggy_project", source_type="demo"
    )
    static_res = run_static_analysis(DEMO_DIR)

    md = generate_markdown_report(
        project=parsed,
        static_result=static_res,
        llm_findings=[],
        before_sandbox=None,
        after_sandbox=None,
        applied_fix=None,
    )
    js = generate_json_report(
        project=parsed,
        static_result=static_res,
        llm_findings=[],
        before_sandbox=None,
        after_sandbox=None,
        applied_fix=None,
    )
    pdf = generate_pdf_report(
        project=parsed,
        static_result=static_res,
        llm_findings=[],
        before_sandbox=None,
        after_sandbox=None,
        applied_fix=None,
    )

    assert "sample_buggy_project" in md
    assert '"project"' in js
    assert pdf.startswith(b"%PDF")
