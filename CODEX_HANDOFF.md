# Codex handoff for SSP-GroupProject

## Start here

This project compares Docker CIS benchmark versions and uses the changes to
guide a Hadolint scan of a course Dockerfile dataset. The assignment is the
source of truth for deliverables.

- The last verified Task 1 commit is `5fbc3f5` on `task1/extractor`, with a local
  tracking ref at `origin/task1/extractor`. Check GitHub for any newer commits or
  a merged PR before starting work.
- At handoff, `ASSIGNMENT.md` is untracked on the Windows machine. Transfer
  your local copy to the Linux checkout so Codex can read it.
- This file is new. Bring it over by committing and pushing it to a branch
  you can fetch, or copy it to the Linux checkout with `ASSIGNMENT.md`.
- Check the working tree and teammates' PRs before deciding which task is
  available. Work on one task branch at a time and merge reviewed PRs into
  `main` as they pass tests.

## Linux checkout and tests

For a fresh clone, use the Task 1 branch until those changes are on `main`.
If you already cloned the repo, start at `git fetch origin`.

```bash
git clone https://github.com/gsmorgan101/SSP-GroupProject.git
cd SSP-GroupProject
git fetch origin
git switch task1/extractor
git status --short --branch
python3 --version
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -e .
python -m unittest discover -s tests -v
```

Use Python 3.11 or newer. CI is configured for 3.11. The test suite uses
fixtures and mocked inference, so the base install is enough to start
comparator work.

To rerun Gemma on a Linux CPU, install CPU PyTorch and the pinned dependencies.
Accept the model terms with your Hugging Face account, then sign in on the
laptop. The first run there downloads the weights if the laptop has no cached
copy. [Gemma model page](https://huggingface.co/google/gemma-3-1b-it)

```bash
python -m pip install torch==2.14.1 --index-url https://download.pytorch.org/whl/cpu
python -m pip install -r requirements.txt
hf auth login
python -m ssp_project.cli data/docker-cis-v0.pdf data/docker-cis-v2.pdf \
  --extract --recommendation 4.1 --output outputs/linux-smoke
```

The smoke test writes two matching YAML files for recommendation `4.1` and a
log with six prompt/response records. Remove `--recommendation 4.1` and use a
new output directory for a full run. Generated local runs belong under
`outputs/`, which Git ignores.

## Task 1 baseline

- The extractor validates the PDFs, reads the numbered recommendation titles,
  and asks `google/gemma-3-1b-it` to classify each title with zero-shot,
  few-shot, and chain-of-thought prompts. It selects the majority topic and
  gives few-shot the tie break. The YAML keeps the source IDs and titles.
- Each top-level YAML entry has a generated key such as `element1`, a
  `name`, and a list of `requirements` strings beginning with their CIS IDs.
  Task 2 should match elements by `name`.
- The full local run verified 117 requirements in v0, 118 in v2, and 705 log
  records. All 19 tests passed on Windows. All five assignment pairs were
  checked by replaying the logged model responses, including matching
  results for identical inputs. A real v1/v1 `4.1` CLI smoke test also passed.
- Topic labels are approximate. One example is the open-ports recommendation,
  which Gemma placed under resources and lifecycle. The verified requirement
  coverage includes each numbered recommendation ID and title.
- The two YAML deliverables and the run log are in
  [task1-results](task1-results/). The exact prompt templates are in
  [PROMPT.md](PROMPT.md), and usage is in [START_HERE.md](START_HERE.md).

## Remaining work

| Stage | What to deliver |
|---|---|
| Task 2, comparator | Validate and load the two KDE YAML inputs. Generate separate text reports for element-name changes and requirement changes. Write requirement changes as `NAME,REQU` and use the assignment's exact no-difference messages. Agree with the executor owner on how additions and removals are encoded. Test with small fixtures, then use the tracked Task 1 YAML pair. |
| Task 3, executor | Read those two reports and map Dockerfile-specific CIS changes to Hadolint rule IDs. Emit mapped IDs, `NO DIFFERENCES FOUND`, or `NO MAPPING FOUND`. Run all rules for either sentinel and only the mapped rules for a mapped change. Return a pandas DataFrame and export `FilePath,DefaultSeverity,RULEID,COUNT`. Test all three outcomes, then scan the course ZIP locally. Keep the ZIP out of GitHub. |
| Task 4, integration | Wire the stages into one command, update dependency pins and the README team details, and build and test the PyInstaller executable on the intended demo platform. Run all five PDF pairs, record a passing GitHub Actions run, and prepare the release artifacts. Ask the instructor how to satisfy the local `git pull` wording. The current workflow is configured for pushes, pull requests, and manual runs. |

The five demo pairs are v0/v1, v0/v2, v1/v2, v1/v1, and v2/v2.
The v0/v2 Task 1 output is available for development even if the group is
still arranging access to the Dockerfile ZIP.

## Paste this into Codex on Linux

> Read `CODEX_HANDOFF.md` and `ASSIGNMENT.md`, then inspect the current branch,
> working tree, and tests. Check whether my teammate has already started the
> comparator. If Task 2 is mine, implement it on a dedicated branch and keep
> the changes scoped to the comparator. Use the KDE YAML in `task1-results/`
> to confirm the input format. Coordinate the text report format with Task 3,
> test both exact no-difference messages and additions, removals, and changed
> requirements, then generate both reports from the real v0/v2 YAML files.
> Tell me which files changed, what you verified, and what remains. Ask before
> publishing anything to GitHub.
