# AI QA Platform

A Python testing and bug-detection tool built with Streamlit, static analysis (`ruff`, `bandit`, `radon`, `pylint`), Gemini (`google-genai`), and an offline Docker sandbox.

## How it works

- **Non-destructive runs:** Projects are never modified in place. Uploads, clones, and suggested patches are copied into a temporary directory before running tests.
- **Isolated Docker sandbox:** Tests run in a `python:3.12-slim` container with `--network none`, `--read-only`, `--tmpfs /tmp:size=32m`, `--memory 256m`, `--cpus 0.5`, `--user 65534:65534`, `--cap-drop ALL`, `--security-opt no-new-privileges`, and a 30s timeout.
- **Permission gate:** Docker execution is disabled until the authorization checkbox is ticked in the UI.
- **Fix history:** When a suggested patch passes all tests in the sandbox, the bug pattern and fix summary are saved to `memory/fix_history.json` and reused as context on future runs.

## Files

```text
app.py                     4-tab Streamlit UI
Dockerfile.sandbox         python:3.12-slim + pytest + pytest-cov
requirements.txt           Python dependencies
.env.example               API key template (GEMINI_API_KEY)
core/
  parser.py                AST parser for .zip/.py uploads, GitHub URLs, or local folders
  static_analyzer.py       Runs ruff, bandit, radon, and pylint duplicate-code
  llm_engine.py            Gemini structured analysis, test generation, and fix memory
  sandbox.py               Temp-copy + offline Docker pytest runner
  report_generator.py      PDF, Markdown, and JSON report export
memory/fix_history.json    Saved verified fixes
sample_buggy_project/      Sample billing project with seeded bugs and failing tests
```

## Setup (Windows PowerShell)

1. Create a virtual environment and install packages:
   ```powershell
   python -m venv .venv
   .\.venv\Scripts\Activate.ps1
   pip install -r requirements.txt
   ```

2. Add your `GEMINI_API_KEY` either by pasting it directly into the Streamlit sidebar when the app opens, or by creating `.env`:
   ```powershell
   Copy-Item .env.example .env
   ```
   Then set `GEMINI_API_KEY` inside `.env`.

3. Build the sandbox image:
   ```powershell
   docker build -t ai-qa-sandbox -f Dockerfile.sandbox .
   ```

4. Run the app:
   ```powershell
   streamlit run app.py
   ```
