# Voxa

The project brief (what we are building, why, what done looks like, decisions already made, and what the human wants to learn) is in `BRIEF.md`:

@BRIEF.md

The layer plan and its status live in `progress.md`.

## Commands

- All checks (secret scan, acceptance-test approval, lint, tests): `.venv/Scripts/python.exe tools/checks.py` on Windows, `.venv/bin/python tools/checks.py` elsewhere. CI runs the same script with `--ci`.
- Tests only: the same Python with `-m pytest`.
- Walkthrough PDF: the same Python with `tools/make_pdf.py docs/walkthroughs/<file>.md`.

## How we work

- The human is learning from this project, so explain problems in plain language: what went wrong, why, and how to fix it. Explain the reasons behind decisions too.
- The first planning session outlines the whole project before any layer is planned in detail: every layer with its objective and how done is checked, and how the layers fit together (what each one hands to the next). No code and no file-level detail. The human approves this outline first, because it is how they see the shape of the project. A later layer may change the outline, with a reason the human approves. Approving the outline is not approval of layer 1's plan; plan layer 1 in plan mode next.
- For the first build of Voxa, the human chose to decide everything first and then build all the layers with subagents (see "How this project is built" in `progress.md`). Where that differs from the one-layer-at-a-time rules below, it wins. The human still approves the acceptance tests before any code is written.
- Each layer starts in plan mode. Propose the approach, the alternatives you rejected and why, and the acceptance tests that define done. Build only after the human approves, because the plan is where they steer and learn. Finishing one layer is not approval to start the next.
- Each approved layer plan goes in its `### Layer N plan` section of `progress.md`. Use the parallel-build skill when a layer has independent pieces that meet through a contract you can write down first; otherwise build it with one agent.
- Acceptance tests go in `tests/acceptance/` and are written before the code. The human approves them by running `tools/approve_tests.py` themselves. If an approved test looks wrong, stop and say so instead of changing it, because those tests are the human's definition of done.
- When a layer is finished: write the walkthrough (walkthrough skill) and update `progress.md`. The human then types `/ship`, which reviews the PR (with `REVIEW.md`) and fixes what CI or the review finds. Don't run a separate code review, because `/ship` already does one.
- This repo is public. Keep secrets in `.env` (which you cannot read) or environment variables. Put names only, never values, in `env.example`.
- Ask before running anything that calls a paid service more than a few times, with the number of calls and the estimated cost, because a runaway loop is the one mistake here that costs real money. Never put a paid call under `tests/`, because the checks run every test automatically.
- Tests that need secrets, a database or local data must skip themselves when those are missing, because CI and cloud sessions have none of them.

## Git

- Work on a branch, never on `main`; `main` is protected and only changes through a PR. Commit as you go with clear messages.
- The human opens the PR (with `/ship`) and merges it. Small changes outside a layer go through a branch and PR too, without a code review.
- Keep `progress.md` current: a dated entry per session (`## YYYY-MM-DD — Session N: title`) with what was done, decisions, problems (what, why, fix) and what is open. A Stop hook checks this, but it cannot see sessions where no file changed, so log decisions made in discussion yourself.
