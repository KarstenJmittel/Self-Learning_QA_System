
from __future__ import annotations

import os
from pathlib import Path

import streamlit as st

from core.llm_engine import (
    DEFAULT_MEMORY_PATH,
    analyze_project_findings,
    generate_unit_tests,
    load_fix_history,
    save_verified_fix,
    suggest_fix_for_failures,
)
from core.parser import (
    ParsedProject,
    load_from_github_url,
    load_from_uploaded_files,
    parse_project_directory,
)
from core.report_generator import (
    generate_json_report,
    generate_markdown_report,
    generate_pdf_report,
)
from core.sandbox import SandboxResult, run_tests_in_sandbox
from core.static_analyzer import StaticAnalysisResult, run_static_analysis

APP_ROOT = Path(__file__).resolve().parent
DEMO_PROJECT_DIR = APP_ROOT / "sample_buggy_project"
LOGO_PATH = APP_ROOT / "assets" / "logo.svg"

st.set_page_config(
    page_title="AI QA Platform",
    page_icon=":material/security:",
    layout="wide",
)


def _init_session_state() -> None:
    defaults = {
        "parsed_project": None,
        "static_result": None,
        "llm_findings": None,
        "generated_tests": None,
        "include_generated_tests": False,
        "before_sandbox": None,
        "fix_suggestion": None,
        "after_sandbox": None,
        "memory_saved_msg": None,
    }
    for key, val in defaults.items():
        if key not in st.session_state:
            st.session_state[key] = val


def _reset_analysis_state() -> None:
    for key in (
        "static_result",
        "llm_findings",
        "generated_tests",
        "before_sandbox",
        "fix_suggestion",
        "after_sandbox",
        "memory_saved_msg",
    ):
        st.session_state[key] = None


def _severity_label(sev: str) -> str:
    labels = {"High": "HIGH", "Medium": "MEDIUM", "Low": "LOW"}
    return labels.get(sev, sev.upper())


def _get_relevant_target_files(
    project: ParsedProject,
    before_res: SandboxResult | None,
    static_res: StaticAnalysisResult | None,
    llm_findings: list[dict] | None,
) -> list[str]:
    non_test_files = [
        f.relative_path
        for f in project.files
        if not Path(f.relative_path).name.startswith("test_")
    ] or [f.relative_path for f in project.files]

    tb_text = ""
    if before_res:
        tb_text = before_res.tracebacks or before_res.raw_output or ""

    finding_files: set[str] = set()
    for item in llm_findings or []:
        if item.get("file"):
            finding_files.add(str(item["file"]).replace("\\", "/"))
    if static_res:
        for issue in (*static_res.bandit_issues, *static_res.ruff_issues):
            if issue.get("file"):
                finding_files.add(str(issue["file"]).replace("\\", "/"))

    tb_hits = [p for p in non_test_files if p in tb_text]
    finding_hits = [p for p in non_test_files if p in finding_files and p not in tb_hits]
    filtered = tb_hits + finding_hits
    return filtered or non_test_files


def _render_hero(
    project: ParsedProject | None,
    static_res: StaticAnalysisResult | None,
    before_res: SandboxResult | None,
    after_res: SandboxResult | None,
) -> None:
    steps = [
        ("1. Parse AST", project is not None),
        ("2. Analyze", static_res is not None),
        ("3. Sandbox Test", before_res is not None),
        ("4. Verify & Learn", after_res is not None and after_res.all_passed),
    ]
    pills_html = "".join(
        (
            f'<span style="display:inline-flex;align-items:center;gap:6px;padding:5px 12px;'
            f'border-radius:999px;font-size:12px;font-weight:600;'
            f'background:{"rgba(16,185,129,0.16)" if done else "rgba(148,163,184,0.10)"};'
            f'color:{"#34d399" if done else "#94a3b8"};'
            f'border:1px solid {"rgba(16,185,129,0.35)" if done else "rgba(148,163,184,0.18)"};">'
            f'{"&#10003;" if done else "&#9675;"} {label}</span>'
        )
        for label, done in steps
    )

    st.html(
        f"""
        <div style="
            background: linear-gradient(135deg, rgba(99,102,241,0.16) 0%, rgba(168,85,247,0.10) 45%, rgba(19,25,38,0.95) 100%);
            border: 1px solid rgba(99,102,241,0.28);
            border-radius: 14px;
            padding: 22px 26px;
            margin-bottom: 14px;
            box-shadow: 0 10px 30px rgba(0,0,0,0.28);
        ">
            <div style="display:flex;justify-content:space-between;align-items:center;flex-wrap:wrap;gap:12px;">
                <div>
                    <div style="
                        display:inline-block;
                        font-size:11px;
                        font-weight:700;
                        letter-spacing:0.08em;
                        text-transform:uppercase;
                        color:#a5b4fc;
                        background:rgba(99,102,241,0.18);
                        border:1px solid rgba(99,102,241,0.35);
                        padding:3px 10px;
                        border-radius:999px;
                        margin-bottom:10px;
                    ">Self-Learning QA Engine &middot; Offline Docker Sandbox</div>
                    <h1 style="
                        margin:0;
                        font-size:28px;
                        font-weight:700;
                        letter-spacing:-0.02em;
                        background:linear-gradient(90deg, #f8fafc 0%, #c7d2fe 65%, #e9d5ff 100%);
                        -webkit-background-clip:text;
                        -webkit-text-fill-color:transparent;
                    ">AI Software Testing &amp; Bug Detection</h1>
                    <p style="margin:6px 0 0 0;color:#94a3b8;font-size:14px;">
                        AST inspection, multi-tool static analysis, Gemini root-cause reasoning, and isolated patch verification.
                    </p>
                </div>
                <div style="display:flex;flex-wrap:wrap;gap:8px;align-items:center;">
                    {pills_html}
                </div>
            </div>
        </div>
        """
    )


_init_session_state()

with st.sidebar:
    col_logo, col_title = st.columns([1, 3], vertical_alignment="center")
    with col_logo:
        if LOGO_PATH.is_file():
            st.image(str(LOGO_PATH), width=52)
    with col_title:
        st.html(
            '<div style="font-size:26px;font-weight:800;letter-spacing:-0.02em;color:#f8fafc;line-height:1.1;">AI QA Platform</div>'
        )
    st.caption("Autonomous QA & self-healing sandbox")

    project: ParsedProject | None = st.session_state["parsed_project"]
    with st.container(border=True):
        if project:
            st.badge("Project active", icon=":material/check_circle:", color="green")
            st.markdown(f"**{project.project_name}**")
            st.caption(f"Source: `{project.source_type}` · {len(project.files)} files")
        else:
            st.badge("Awaiting project", icon=":material/pending:", color="gray")
            st.caption("Select a project in Tab 1 to start.")

    if not os.getenv("GEMINI_API_KEY", "").strip() or os.getenv("GEMINI_API_KEY") == "your_key_here":
        entered_key = st.text_input(
            "Gemini API key",
            type="password",
            placeholder="Paste GEMINI_API_KEY...",
            help="Required for AI analysis, test generation, and fix suggestions.",
        )
        if entered_key.strip():
            os.environ["GEMINI_API_KEY"] = entered_key.strip()

_render_hero(
    st.session_state["parsed_project"],
    st.session_state["static_result"],
    st.session_state["before_sandbox"],
    st.session_state["after_sandbox"],
)

tab1, tab2, tab3, tab4 = st.tabs(
    [
        ":material/folder_open: Load project",
        ":material/bug_report: Static & AI analysis",
        ":material/science: Auto-tests & sandbox",
        ":material/build: AI fix, verify & report",
    ]
)

with tab1:
    st.subheader("Load target Python project")
    col_demo, col_upload, col_git = st.columns(3, gap="medium")

    with col_demo:
        with st.container(border=True):
            st.markdown("**:material/play_circle: Demo buggy project**")
            st.caption(
                "Loads `sample_buggy_project/` with seeded logical, security, "
                "duplication, and stub defects."
            )
            if st.button(
                "Load demo buggy project",
                type="primary",
                icon=":material/rocket_launch:",
                width="stretch",
            ):
                try:
                    parsed = parse_project_directory(
                        DEMO_PROJECT_DIR,
                        project_name="sample_buggy_project",
                        source_type="demo",
                        is_temp_copy=False,
                    )
                    st.session_state["parsed_project"] = parsed
                    _reset_analysis_state()
                    st.success("Loaded `sample_buggy_project/` successfully.")
                except Exception as exc:
                    st.error(f"Failed to load demo project: {exc}")

    with col_upload:
        with st.container(border=True):
            st.markdown("**:material/upload_file: Upload `.zip` or `.py`**")
            st.caption("Upload a project archive or individual Python modules.")
            uploaded = st.file_uploader(
                "Upload project files",
                type=["zip", "py", "txt"],
                accept_multiple_files=True,
                label_visibility="collapsed",
            )
            if uploaded and st.button(
                "Parse uploaded files",
                icon=":material/folder_zip:",
                width="stretch",
            ):
                try:
                    parsed = load_from_uploaded_files(uploaded)
                    st.session_state["parsed_project"] = parsed
                    _reset_analysis_state()
                    st.success(f"Loaded `{parsed.project_name}` into isolated temp workspace.")
                except Exception as exc:
                    st.error(f"Upload parsing failed: {exc}")

    with col_git:
        with st.container(border=True):
            st.markdown("**:material/code_blocks: Clone GitHub repository**")
            st.caption("Shallow-clones a public repo into an isolated temp directory.")
            repo_url = st.text_input(
                "GitHub repository URL",
                placeholder="https://github.com/owner/repo",
                label_visibility="collapsed",
            )
            if st.button(
                "Clone & parse repo",
                icon=":material/cloud_download:",
                width="stretch",
            ) and repo_url:
                with st.spinner("Cloning repository into temp folder..."):
                    try:
                        parsed = load_from_github_url(repo_url)
                        st.session_state["parsed_project"] = parsed
                        _reset_analysis_state()
                        st.success(f"Cloned and parsed `{parsed.project_name}`.")
                    except Exception as exc:
                        st.error(f"GitHub clone failed: {exc}")

    project = st.session_state["parsed_project"]
    if project:
        st.space("small")
        m1, m2, m3, m4 = st.columns(4)
        m1.metric("Python files", len(project.files), border=True)
        m2.metric("Functions", project.total_functions, border=True)
        m3.metric("Classes", project.total_classes, border=True)
        m4.metric("Incomplete stubs", len(project.incomplete_functions), border=True)

        if project.dependencies:
            st.caption(f"Detected dependencies (`requirements.txt`): `{'`, `'.join(project.dependencies)}`")
        else:
            st.caption("Detected dependencies: none (`requirements.txt` not found or empty)")

        file_rows = []
        for f in project.files:
            fn_names = [
                f"{fn.name} (stub)" if fn.is_incomplete else fn.name for fn in f.functions
            ]
            file_rows.append(
                {
                    "File": f.relative_path,
                    "Lines": f.line_count,
                    "Functions": ", ".join(fn_names) or "—",
                    "Classes": ", ".join(c.name for c in f.classes) or "—",
                    "Imports": ", ".join(f.imports) or "—",
                    "Syntax error": f.syntax_error or "None",
                }
            )
        st.dataframe(
            file_rows,
            width="stretch",
            hide_index=True,
            alt="Parsed Python files and AST symbols",
        )

with tab2:
    st.subheader("Static analysis & Gemini AI bug detection")
    project = st.session_state["parsed_project"]
    if not project:
        st.warning("Load a project in Tab 1 first.")
    else:
        c1, c2 = st.columns(2)
        with c1:
            if st.button(
                "Run static analysis (Ruff, Bandit, Radon, Pylint)",
                type="primary",
                icon=":material/analytics:",
                width="stretch",
            ):
                with st.spinner("Running static analyzers..."):
                    st.session_state["static_result"] = run_static_analysis(project.root_dir)
        with c2:
            if st.button(
                "Run Gemini logical & security analysis",
                icon=":material/psychology:",
                width="stretch",
            ):
                static_res: StaticAnalysisResult | None = st.session_state["static_result"]
                if static_res is None:
                    static_res = run_static_analysis(project.root_dir)
                    st.session_state["static_result"] = static_res
                summary_payload = {
                    "ruff": static_res.ruff_issues,
                    "bandit": static_res.bandit_issues,
                    "duplication": static_res.duplication_issues,
                    "maintainability": static_res.maintainability,
                }
                with st.spinner("Analyzing code with Gemini and self-learning memory..."):
                    try:
                        st.session_state["llm_findings"] = analyze_project_findings(
                            project.root_dir, summary_payload
                        )
                    except Exception as exc:
                        st.error(f"Gemini analysis failed: {exc}")

        static_res = st.session_state["static_result"]
        llm_findings = st.session_state["llm_findings"] or []

        if static_res:
            total_defects = (
                static_res.total_ruff
                + static_res.total_bandit
                + static_res.total_duplication
                + len(llm_findings)
            )
            sec_issues = static_res.total_bandit + sum(
                1 for f in llm_findings if f.get("category") == "Security Weakness"
            )

            m1, m2, m3, m4 = st.columns(4)
            m1.metric("Total defects", total_defects, border=True)
            m2.metric("Security issues", sec_issues, border=True)
            m3.metric(
                "Maintainability grade",
                f"{static_res.maintainability_grade} ({static_res.average_mi})",
                border=True,
            )
            m4.metric("Code duplication", static_res.total_duplication, border=True)

            if static_res.errors:
                st.warning("Analyzer warnings: " + "; ".join(static_res.errors))

            with st.container(border=True):
                st.markdown("**:material/bar_chart: Defect distribution**")
                chart_data = {
                    "Category": ["Ruff lint", "Bandit security", "Duplicate code", "AI findings"],
                    "Count": [
                        static_res.total_ruff,
                        static_res.total_bandit,
                        static_res.total_duplication,
                        len(llm_findings),
                    ],
                }
                st.bar_chart(
                    chart_data,
                    x="Category",
                    y="Count",
                    height=220,
                    alt="Defect distribution by analyzer category",
                )

            col_sec, col_lint = st.columns(2, gap="medium")
            with col_sec:
                with st.container(border=True):
                    st.markdown("**:material/shield: Security findings (Bandit)**")
                    if static_res.bandit_issues:
                        st.dataframe(
                            static_res.bandit_issues,
                            width="stretch",
                            hide_index=True,
                            alt="Bandit security issues",
                        )
                    else:
                        st.caption("No Bandit security issues detected.")
            with col_lint:
                with st.container(border=True):
                    st.markdown("**:material/rule: Lint & bug patterns (Ruff)**")
                    if static_res.ruff_issues:
                        st.dataframe(
                            static_res.ruff_issues,
                            width="stretch",
                            hide_index=True,
                            alt="Ruff lint and bug issues",
                        )
                    else:
                        st.caption("No Ruff issues detected.")

            col_dup, col_cc = st.columns(2, gap="medium")
            with col_dup:
                with st.container(border=True):
                    st.markdown("**:material/content_copy: Code duplication (Pylint)**")
                    if static_res.duplication_issues:
                        st.dataframe(
                            static_res.duplication_issues,
                            width="stretch",
                            hide_index=True,
                            alt="Pylint duplicate code issues",
                        )
                    else:
                        st.caption("No duplicate code blocks detected.")
            with col_cc:
                with st.container(border=True):
                    st.markdown("**:material/speed: Cyclomatic complexity (Radon)**")
                    if static_res.complexity:
                        st.dataframe(
                            static_res.complexity,
                            width="stretch",
                            hide_index=True,
                            alt="Radon cyclomatic complexity",
                        )
                    else:
                        st.caption("No complexity data available.")

        if llm_findings:
            st.space("small")
            with st.container(border=True):
                st.markdown("**:material/auto_awesome: Gemini AI logical & security findings**")
                display_rows = [
                    {
                        "Severity": _severity_label(item.get("severity", "Medium")),
                        "Category": item.get("category", ""),
                        "File": f"{item.get('file', '')}:{item.get('line') or ''}".rstrip(":"),
                        "Title": item.get("title", ""),
                        "Root cause": item.get("root_cause", ""),
                        "Recommendation": item.get("recommendation", ""),
                    }
                    for item in llm_findings
                ]
                st.dataframe(
                    display_rows,
                    width="stretch",
                    hide_index=True,
                    alt="Gemini AI findings",
                )

with tab3:
    st.subheader("AI test generation & isolated Docker sandbox")
    project = st.session_state["parsed_project"]
    if not project:
        st.warning("Load a project in Tab 1 first.")
    else:
        if st.button(
            "Generate additional pytest cases with Gemini",
            icon=":material/playlist_add_check:",
        ):
            with st.spinner("Generating edge-case and stub unit tests..."):
                try:
                    gen = generate_unit_tests(
                        project.root_dir, st.session_state.get("llm_findings")
                    )
                    st.session_state["generated_tests"] = gen
                except Exception as exc:
                    st.error(f"Test generation failed: {exc}")

        gen_tests = st.session_state["generated_tests"]
        if gen_tests:
            with st.container(border=True):
                st.markdown(f"**Generated test file:** `{gen_tests.test_filename}`")
                if gen_tests.covered_scenarios:
                    st.caption("Scenarios: " + " · ".join(gen_tests.covered_scenarios))
                st.code(gen_tests.test_code, language="python")
                st.session_state["include_generated_tests"] = st.checkbox(
                    "Include AI-generated tests in sandbox run", value=True
                )

        with st.container(border=True):
            st.markdown("**:material/terminal: Isolated sandbox execution**")
            st.caption(
                "Runs `pytest --cov` inside `ai-qa-sandbox` with `--network none --read-only --cap-drop ALL`."
            )
            authorized = st.checkbox(
                "I authorize running tests in an isolated Docker sandbox",
                key="sandbox_auth_tab3",
            )
            if st.button(
                "Run tests in sandbox",
                type="primary",
                icon=":material/play_arrow:",
                disabled=not authorized,
            ):
                extra = None
                if gen_tests and st.session_state.get("include_generated_tests"):
                    extra = {gen_tests.test_filename: gen_tests.test_code}
                with st.spinner("Executing pytest in offline, read-only Docker container..."):
                    res = run_tests_in_sandbox(project.root_dir, extra_files=extra)
                    st.session_state["before_sandbox"] = res

        before_res: SandboxResult | None = st.session_state["before_sandbox"]
        if before_res:
            if before_res.error_message:
                st.error(before_res.error_message)
            m1, m2, m3, m4 = st.columns(4)
            m1.metric("Passed", before_res.passed, border=True)
            m2.metric("Failed", before_res.failed, border=True)
            m3.metric("Errors", before_res.errors, border=True)
            cov_text = (
                f"{before_res.coverage_percent}%"
                if before_res.coverage_percent is not None
                else "N/A"
            )
            m4.metric("Coverage", cov_text, border=True)

            if before_res.tracebacks:
                st.markdown("**Failure tracebacks**")
                st.code(before_res.tracebacks, language="text")
            with st.expander("Full sandbox pytest output"):
                st.code(before_res.raw_output or "(no output)", language="text")

with tab4:
    st.subheader("AI-suggested fix, verification & quality report")
    project = st.session_state["parsed_project"]
    if not project:
        st.warning("Load a project in Tab 1 first.")
    else:
        st.caption(
            "Safety guarantee: original project files are never modified. Fixes are applied "
            "only inside a temporary directory (`tempfile.TemporaryDirectory`) and verified in Docker."
        )

        target_options = _get_relevant_target_files(
            project,
            st.session_state.get("before_sandbox"),
            st.session_state.get("static_result"),
            st.session_state.get("llm_findings"),
        )

        col_sel, col_btn = st.columns([2, 1], vertical_alignment="bottom")
        with col_sel:
            target_file = st.selectbox("Target file to patch", target_options)
        with col_btn:
            generate_fix_clicked = st.button(
                "Generate AI fix",
                icon=":material/auto_fix_high:",
                width="stretch",
            )

        if generate_fix_clicked:
            before_res = st.session_state.get("before_sandbox")
            tracebacks = before_res.tracebacks if before_res else ""
            if not tracebacks and before_res:
                tracebacks = before_res.raw_output
            with st.spinner("Consulting Gemini and self-learning memory to generate fix..."):
                try:
                    fix = suggest_fix_for_failures(
                        project.root_dir,
                        target_file=target_file,
                        pytest_tracebacks=tracebacks
                        or "No pytest traceback yet; fix static/AI findings.",
                        findings=st.session_state.get("llm_findings"),
                    )
                    st.session_state["fix_suggestion"] = fix
                    st.session_state["after_sandbox"] = None
                    st.session_state["memory_saved_msg"] = None
                except Exception as exc:
                    st.error(f"Fix generation failed: {exc}")

        fix = st.session_state["fix_suggestion"]
        if fix:
            with st.container(border=True):
                st.markdown(f"**Bug pattern:** {fix.bug_pattern}")
                st.markdown(f"**Root cause:** {fix.root_cause}")
                st.markdown(f"**Fix explanation:** {fix.explanation}")

            orig_path = Path(project.root_dir) / fix.target_file
            orig_code = (
                orig_path.read_text(encoding="utf-8", errors="replace")
                if orig_path.is_file()
                else ""
            )

            col_orig, col_patch = st.columns(2, gap="medium")
            with col_orig:
                with st.container(border=True):
                    st.markdown(f"**Original (`{fix.target_file}` · untouched)**")
                    st.code(orig_code, language="python")
            with col_patch:
                with st.container(border=True):
                    st.markdown(f"**AI-suggested fix (`{fix.target_file}` · temp copy)**")
                    st.code(fix.patched_code, language="python")

            with st.container(border=True):
                verify_auth = st.checkbox(
                    "I authorize running tests in an isolated Docker sandbox (verification)",
                    value=bool(st.session_state.get("sandbox_auth_tab3", False)),
                    key="sandbox_auth_tab4",
                )
                if st.button(
                    "Verify fix in isolated sandbox",
                    type="primary",
                    icon=":material/verified:",
                    disabled=not verify_auth,
                ):
                    extra = None
                    gen_tests = st.session_state.get("generated_tests")
                    if gen_tests and st.session_state.get("include_generated_tests"):
                        extra = {gen_tests.test_filename: gen_tests.test_code}
                    with st.spinner("Running pytest on temporary patched copy in Docker sandbox..."):
                        after_res = run_tests_in_sandbox(
                            project.root_dir,
                            patched_files={fix.target_file: fix.patched_code},
                            extra_files=extra,
                        )
                        st.session_state["after_sandbox"] = after_res
                        if after_res.all_passed and after_res.passed > 0:
                            save_verified_fix(
                                target_file=fix.target_file,
                                bug_pattern=fix.bug_pattern,
                                root_cause=fix.root_cause,
                                explanation=fix.explanation,
                                patched_code=fix.patched_code,
                            )
                            st.session_state["memory_saved_msg"] = (
                                "All tests passed in sandbox! Verified fix saved to `memory/fix_history.json`."
                            )
                        st.rerun()

        after_res: SandboxResult | None = st.session_state["after_sandbox"]
        if after_res:
            if after_res.all_passed and after_res.passed > 0:
                st.success(
                    f"All {after_res.passed} tests passed in isolated sandbox. "
                    f"Coverage: {after_res.coverage_percent or 'N/A'}%"
                )
            else:
                st.error(
                    f"Sandbox verification: {after_res.passed} passed, "
                    f"{after_res.failed} failed, {after_res.errors} errors."
                )

            before_res = st.session_state.get("before_sandbox")
            if before_res:
                c_b, c_a = st.columns(2, gap="medium")
                with c_b:
                    st.metric(
                        "Before fix (passed / failed)",
                        f"{before_res.passed} / {before_res.failed}",
                        delta=f"{before_res.coverage_percent or 0}% cov",
                        border=True,
                    )
                with c_a:
                    st.metric(
                        "After fix (passed / failed)",
                        f"{after_res.passed} / {after_res.failed}",
                        delta=f"{after_res.coverage_percent or 0}% cov",
                        border=True,
                    )

            if st.session_state.get("memory_saved_msg"):
                st.caption(st.session_state["memory_saved_msg"])
            with st.expander("Verification sandbox output"):
                st.code(after_res.raw_output or "(no output)", language="text")

        with st.expander("Self-learning memory (`memory/fix_history.json`)"):
            mem_items = load_fix_history(DEFAULT_MEMORY_PATH)
            if mem_items:
                st.dataframe(
                    [
                        {
                            "File": item.get("target_file", ""),
                            "Bug pattern": item.get("bug_pattern", ""),
                            "Root cause": item.get("root_cause", ""),
                            "Timestamp": item.get("timestamp_utc", ""),
                        }
                        for item in mem_items
                    ],
                    width="stretch",
                    hide_index=True,
                    alt="Verified bug fix patterns stored in memory",
                )
            else:
                st.caption("No verified fixes stored yet. Verify a fix above to populate memory.")

        with st.container(border=True):
            st.markdown("**:material/description: Final quality report**")
            st.caption("Export static findings, Gemini analysis, before/after sandbox metrics, and coverage.")
            applied_fix_dict = fix.model_dump() if fix else None
            md_report = generate_markdown_report(
                project=project,
                static_result=st.session_state.get("static_result"),
                llm_findings=st.session_state.get("llm_findings"),
                before_sandbox=st.session_state.get("before_sandbox"),
                after_sandbox=st.session_state.get("after_sandbox"),
                applied_fix=applied_fix_dict,
            )
            json_report = generate_json_report(
                project=project,
                static_result=st.session_state.get("static_result"),
                llm_findings=st.session_state.get("llm_findings"),
                before_sandbox=st.session_state.get("before_sandbox"),
                after_sandbox=st.session_state.get("after_sandbox"),
                applied_fix=applied_fix_dict,
            )
            pdf_report = generate_pdf_report(
                project=project,
                static_result=st.session_state.get("static_result"),
                llm_findings=st.session_state.get("llm_findings"),
                before_sandbox=st.session_state.get("before_sandbox"),
                after_sandbox=st.session_state.get("after_sandbox"),
                applied_fix=applied_fix_dict,
            )
            dl1, dl2, dl3 = st.columns(3)
            with dl1:
                st.download_button(
                    "Download report (PDF)",
                    data=pdf_report,
                    file_name=f"{project.project_name}_qa_report.pdf",
                    mime="application/pdf",
                    icon=":material/picture_as_pdf:",
                    width="stretch",
                )
            with dl2:
                st.download_button(
                    "Download report (Markdown)",
                    data=md_report,
                    file_name=f"{project.project_name}_qa_report.md",
                    mime="text/markdown",
                    icon=":material/download:",
                    width="stretch",
                )
            with dl3:
                st.download_button(
                    "Download report (JSON)",
                    data=json_report,
                    file_name=f"{project.project_name}_qa_report.json",
                    mime="application/json",
                    icon=":material/data_object:",
                    width="stretch",
                )
