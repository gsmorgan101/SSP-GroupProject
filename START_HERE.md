# Milestone 1: PDF input and prompt construction

Copy this ZIP's contents into your cloned SSP-GroupProject folder. Keep your
existing README.md and ASSIGNMENT.md; neither is replaced by this starter.
Use Python 3.11 for a consistent team environment.

## Setup in VS Code

Open the repository folder, then open Terminal > New Terminal.

Windows PowerShell:

```powershell
py -3.11 -m venv .venv
.\.venv\Scripts\Activate.ps1
```

If PowerShell blocks activation, use `.venv\Scripts\python.exe` instead of
`python` in the commands below; changing execution policy is unnecessary.

macOS / Linux:

```bash
python3.11 -m venv .venv
source .venv/bin/activate
```

All platforms, after activating:

```bash
python -m pip install -r requirements.txt
python -m pip install -e . --no-deps
python -m unittest discover -s tests -v
```

Choose Python: Select Interpreter in VS Code's Command Palette and select .venv.
The editable install makes the src package importable without copying code or
manually changing PYTHONPATH.

## Run with your PDFs

Copy docker-cis-v0.pdf, docker-cis-v1.pdf, and docker-cis-v2.pdf into data/.
This folder's contents are ignored by Git.

```bash
python -m ssp_project.cli data/docker-cis-v0.pdf data/docker-cis-v1.pdf
```

The outputs/prepare directory contains text for both PDFs, a page/character
summary, and first-nonempty-page prompt previews for all three styles. These
previews are NOT KDE extraction results. Identical PDF inputs are allowed and
get distinct numbered output filenames. Repeating a command in the same output
folder replaces its matching outputs; use --output outputs/another-run to retain
separate runs.

## What to understand in the code

- validate_documents validates both inputs and returns Document objects.
- Document.pages preserves page boundaries for later chunking.
- Each build_*_prompt function returns a string; none calls an LLM yet.
- The few-shot examples are synthetic, not extracted benchmark findings.
- Chain-of-thought asks for internal verification and structured final output.
- Tests use tiny synthetic PDFs and need no model, credentials, or course ZIP.

Input checks cover file existence, extension, size, PDF header, parsing,
encryption, and missing text. These are application checks, not a sandbox for
hostile PDFs. Scanned PDFs need a separate OCR step. The current size limit is
50 MiB per document.

## Assignment coverage and next steps

This implements the input function and three prompt constructors: four of Task
1's six required functions. It is a foundation, not a completed submission.
PROMPT.md records templates; actual prompts and Gemma responses must be logged
when model inference is added.

Still needed:
1. Gemma-3-1B loading, token-aware chunking, structured-output validation, YAML
   export, and LLM logging (remaining two Task 1 functions).
2. Comparator, executor, their tests, and real dataset scan.
3. Final dependency pins, team BannerIDs/emails in README, and PyInstaller builds.
4. Instructor clarification on three prompt strategies versus two final YAML
   files, and the requested local git-pull trigger.

The workflow runs tests on pushes, pull requests, and manual dispatch across
Windows, macOS, and Linux. It does not run on local git pull. No Actions run has
been executed by this starter; results become available after your group pushes
it to GitHub. Only Linux was tested during preparation.

The course Dockerfile ZIP is needed for the final scan, not this milestone.
Ask the instructor/TA for access while we build the earlier stages.
