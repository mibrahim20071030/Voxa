---
name: setup-project
description: Set up a new project made from this template - venv, placeholders, checks, first commit - then hand the human a short to-do list and offer to plan layer 1.
disable-model-invocation: true
---

`reference.md` in this folder says what each template file does. Set up this repo, which was just made from the template, so the human can start planning layer 1. Work through everything you can do yourself, then give the human a short list of what only they can do. Explain each problem you hit in plain language (what, why, fix).

## Done means

- `BRIEF.md` is the real brief, and `CLAUDE.md` has the project's name.
- `.venv` exists with `requirements-dev.txt` installed, and `tools/checks.py` passes. Show the output.
- Every `PLACEHOLDER` you can fill from the brief or this machine is filled. The rest are listed for the human with a reason.
- The work is committed on a branch named `setup` and pushed.
- `progress.md` has today's entry.
- The human has the to-do list below, and you have asked whether to start planning layer 1.

## What to do

1. **The brief.** If `BRIEF.md` still contains `PLACEHOLDER`, stop. Show the human the prompt in its comment, and ask them to paste the learning chat's answer into `BRIEF.md`. Otherwise, read it closely; everything after this step depends on it.
2. **Git.** Check that `git status` is clean and there is an `origin` remote. Create the `setup` branch.
3. **Python.** Create `.venv` with the system Python and install `requirements-dev.txt`. Set `python-version` in `.github/workflows/tests.yml` to the same major.minor version. If the brief names packages the project certainly needs, don't install them yet: layer 1's plan decides that.
4. **Placeholders.** Run `git grep -n PLACEHOLDER` and fill what you can:
   - The title in `CLAUDE.md`.
   - The "Environment" line in both `.claude/agents/*.md` files: operating system, shell, the venv's Python path, the folder to run commands from.
   - Generated outputs and local data folders in `.gitignore`.
   - The failure sentence in `REVIEW.md`: propose one from the brief and ask the human to confirm it.
   - If the brief mentions API keys, create `env.example` with the variable names only. Tell the human to create `.env` with the real values themselves; you cannot read it.
   - Leave `.claude/skills/verify/SKILL.md`, `CODE_DIR`, `ruff.toml` and `pytest.ini` alone. Layer 1's plan fills them once there is code to run.
   - If the project is not Python, say which placeholders change and propose the edits instead of guessing.
5. **Checks.** Run `tools/checks.py` and show the output. Fix anything that fails.
6. **The progress log.** Write today's entry in `progress.md` and tick the setup item.
7. **Commit and push** the `setup` branch. Tell the human to type `/ship` to open the PR, check that CI passes, and merge it.

## The human's to-do list

Before writing this, check what is already done without reading any secret values. In `~/.claude/settings.json`, list only whether an `autoMode` key exists and whether `permissions.deny` holds `Read(~/.ssh/**)` and `Read(~/.aws/**)`. Use a short Python one-liner that prints those booleans; do not print the file. Count the `permissions.allow` rules in `.claude/settings.local.json` if it exists. Leave out anything that is already done.

**Once per machine**
- Run `/auto-mode-setup` and read the draft before accepting it. It writes the auto-mode trust rules to `~/.claude/settings.json`, which every project on this machine uses.
- Add `"Read(~/.ssh/**)"` and `"Read(~/.aws/**)"` to `permissions.deny` in `~/.claude/settings.json`, so no project's session can read those keys.
- If old allow rules came up in the count, review them in `/permissions`. A rule like `Bash(git push *)` lets a force push run without the auto-mode safety check.

**Once per repo, on GitHub**
- Settings → Rules → Rulesets → New branch ruleset, named `main`. Set Enforcement to Active, leave the bypass list empty, and set the target to the default branch. Tick:
  - Restrict deletions
  - Block force pushes
  - Require a pull request before merging, with 0 approvals, because the human works alone and cannot approve their own PR
  - Require conversation resolution
  - Require status checks to pass, with "Require branches to be up to date", and add the `checks` job from GitHub Actions
- Only after the first CI run has happened (the `setup` PR), because GitHub lists only jobs it has seen.

**Only to run layers in the cloud (overnight)**
- At claude.ai/code, connect GitHub and install the Claude GitHub App on this repo.
- Create an environment for this project:
  - Network: Limited, with "Allow package managers" ticked, plus any API domains the brief needs.
  - Setup script: none is needed for Python, because `.claude/hooks/session-start.sh` builds `.venv` itself. Add one only for system packages, for example `apt-get install -y ffmpeg`.
  - Environment variables: test values only.
  - Network secrets: each real API key, limited to its domain, so Claude can use the key without seeing it.
- In the terminal, run `/remote-env` once to pick that environment.
- From then on, `/cloud-run` prepares a layer for an overnight run.

Then ask: "Setup is done. Want to start planning? I will outline all the layers first, then plan layer 1 in detail."
