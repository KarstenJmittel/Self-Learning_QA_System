# AI QA Platform — Self-Learning Software Testing & Bug Detection

An automated Python quality assurance and bug-remediation workbench. It combines AST parsing, deterministic static analysis (`ruff`, `bandit`, `radon`, `pylint`), Gemini structured reasoning (`google-genai`), and an isolated offline Docker sandbox to detect defects, generate edge-case tests, verify AI-proposed patches safely, and retain verified fix patterns for future runs.

## Engineering Highlights

- **Non-destructive patch verification:** Target repositories are never modified in place. Every test run and AI-generated patch is written to an ephemeral `tempfile.TemporaryDirectory()` before verification.
- **Locked-down sandbox execution:** Untrusted test suites execute inside a `python:3.12-slim` container with `--network none`, `--read-only`, `--tmpfs /tmp:size=32m`, `--memory 256m`, `--cpus 0.5`, `--user 65534:65534`, `--cap-drop ALL`, `--security-opt no-new-privileges`, and a 30-second timeout.
- **Explicit execution gate:** Docker runs require an explicit authorization checkbox in the dashboard before any container is launched.
- **Self-learning fix memory:** When a proposed patch turns a failing test suite green inside the sandbox, the bug pattern, root cause, and fix summary are persisted to `memory/fix_history.json` and retrieved as few-shot context on subsequent analyses.

## Project Structure

```text
.
├── app.py                     # 4-tab Streamlit developer dashboard
├── Dockerfile.sandbox         # Minimal python:3.12-slim image with pytest + pytest-cov
├── requirements.txt           # Host application dependencies
├── .env.example               # Environment variable template (GEMINI_API_KEY)
├── core/
│   ├── parser.py              # AST parser for .zip/.py uploads, GitHub repos, or local dirs
│   ├── static_analyzer.py     # Subprocess runner for ruff, bandit, radon, and pylint
│   ├── llm_engine.py          # google-genai structured JSON analysis, test gen, and fix memory
│   ├── sandbox.py             # Ephemeral temp-copy + offline Docker pytest runner
│   └── report_generator.py    # Markdown and JSON QA report builder
├── memory/
│   └── fix_history.json       # Verified bug-fix pattern store
└── sample_buggy_project/      # Seeded e-commerce billing fixture with intentional defects
    ├── billing.py
    ├── reporting.py
    ├── test_billing.py
    └── requirements.txt
```

## Local Setup (Windows PowerShell)

1. **Create a virtual environment and install dependencies:**
   ```powershell
   python -m venv .venv
   .\.venv\Scripts\Activate.ps1
   pip install -r requirements.txt
   ```

2. **Configure your Gemini API key:**
   ```powershell
   Copy-Item .env.example .env
   # Set GEMINI_API_KEY in .env
   ```

3. **Build the offline Docker sandbox image:**
   ```powershell
   docker build -t ai-qa-sandbox -f Dockerfile.sandbox .
   ```

4. **Start the dashboard:**
   ```powershell
   streamlit run app.py
   ```

## Typical Workflow

1. **Load Project:** Load the included `sample_buggy_project/`, upload a `.zip` or `.py` files, or clone a public GitHub repository.
2. **Static & AI Analysis:** Run `ruff`, `bandit`, `radon`, and `pylint` alongside Gemini to surface logical bugs, security flaws, duplication, and incomplete stubs.
3. **Auto-Tests & Sandbox Run:** Generate additional `pytest` edge-case tests and run the suite inside the isolated Docker container to capture baseline failures and coverage.
4. **AI Fix, Verification & Report:** Inspect the side-by-side diff, verify the patch on a temporary copy in the sandbox, store the verified pattern in `memory/fix_history.json`, and export the final Markdown or JSON report.
