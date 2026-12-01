# PDF preparation and Gemma extraction

Use Python 3.11 for a consistent team environment. For the complete pipeline,
including the PyInstaller executable and its inputs, see
[Task 4 in the README](README.md#task-4-repository-organization).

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

The three course PDFs are in data/.

```bash
python -m ssp_project.cli data/docker-cis-v0.pdf data/docker-cis-v1.pdf
```

The outputs/prepare directory contains text for both PDFs, a page and character
summary, and first-nonempty-page prompt previews for all three styles.

## Extract KDEs

Accept the Gemma terms on Hugging Face and sign in locally with
`hf auth login`. The first extraction downloads the model weights.

```bash
python -m ssp_project.cli data/docker-cis-v0.pdf data/docker-cis-v1.pdf --extract
```

For a short check, add `--recommendation 4.1 --output outputs/check`. A complete
run saves two numbered KDE YAML files and gemma-responses.txt under
outputs/extract. Each style asks Gemma to select one of the Docker topics in
PROMPT.md for each CIS recommendation title. The majority vote selects the
topic, with few-shot breaking a three-way tie. The YAML preserves the IDs and
titles read from the PDFs, with normalized whitespace. Use a separate output
directory to retain earlier results.

The Task 1 submission files for v0 and v2 are in task1-results/. Each log
record includes the prompt, its style, the topic word selected by Gemma,
and the source document and CIS ID.

## What to understand in the code

- validate_documents validates both inputs and returns Document objects.
- Document.pages preserves page boundaries for later chunking.
- Each build_*_prompt function returns a string for preview or Gemma inference.
- The few-shot examples are synthetic, not extracted benchmark findings.
- Chain-of-thought asks for internal verification and structured final output.
- Tests use tiny synthetic PDFs and need no model, credentials, or course ZIP.

Input checks cover file existence, extension, size, PDF header, parsing,
encryption, and missing text. These are application checks, not a sandbox for
hostile PDFs. Scanned PDFs need a separate OCR step. The current size limit is
50 MiB per document.

## Results and tests

- [Task 1](task1-results/) contains the extracted KDEs and the Gemma log.
- [Task 2](task2-results/) contains the element-name and requirement reports.
- [Task 3](task3-results/) contains the compressed CSV from the full course scan.

The README has instructions for the hosted CI workflow and the opt-in local
`git pull` test script. The tests in both workflows use fixtures.
