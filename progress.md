# Progress log

The layer plan, the human's checklist, and one entry per working session, newest first.

## Layer plan

Proposed by Claude in plan mode from `BRIEF.md` in the first planning session, and approved by the human before layer 1 is planned in detail. One line per layer: name, what it delivers, how done is checked, Parallel or Single (and why), status.

### How the layers fit together

A short paragraph: what each layer hands to the next, and how they add up to the finished project.

### Layer N plan

One subsection per layer, added when that layer is planned in plan mode and approved by the human. The outline line above is not this plan. It holds the approach, the alternatives rejected and why, the acceptance tests that define done, and the work split if the layer is built in parallel.

## Your checklist

- [x] Run `/setup-project`.
- [x] Confirm or change the failure sentence in `REVIEW.md`.
- [ ] Type `/ship` to open the `setup` PR, check that CI passes, and merge it.
- [ ] After that first CI run, add the `main` ruleset on GitHub.

## What is left

- Outline all the layers, then plan layer 1 in detail.
- Layer 1's plan fills the remaining placeholders: the `verify` skill, `CODE_DIR` and the lint and test commands in `tools/checks.py`, `ruff.toml`, `pytest.ini`, `requirements.txt` and `tests/test_placeholder.py`.

## Log

<!-- Newest entry first. Each entry starts with a heading in this form, which the progress hook looks for:
## YYYY-MM-DD — Session N: short title
-->

## 2026-12-26 — Session 1: project setup

**Done**
- Cloned the repo from the template and added the real brief.
- Created `.venv` and installed `requirements-dev.txt`.
- Filled the placeholders that the brief or this machine could answer, and added `env.example` with the three optional cloud key names.

**Decisions**
- Python 3.13, because it is the default `python` on this machine. CI was set to 3.14, so it now uses 3.13 too: the same version in both places means a check cannot pass in one and fail in the other because of Python.
- `.gitignore` covers voice recordings, downloaded models, benchmark runs, logs and app builds, because the repo is public and models are large.
- The project is named Voxa (the human confirmed it), and the brief now says so.
- Voice audio never leaves the laptop. Text may go to a cloud model when the human picks one; with a local model, nothing is sent. `REVIEW.md` says this, so code review checks for it.

**Problems**
- The code review found that the secret scan did not know Claude, Gemini or DeepSeek keys, so a real key could have been committed with every check passing. The scan only had patterns for AWS, Postgres and private keys. Fixed by adding patterns for the three providers and blocking any filled-in value for their key names.
- The review also found that voice recordings were ignored only in two folders at the repo root, so a clip saved elsewhere could have been committed. Fixed by ignoring audio files everywhere and making the scan block them. `tests/test_checks.py` covers both fixes.

**Open**
- The layer outline is not started.
