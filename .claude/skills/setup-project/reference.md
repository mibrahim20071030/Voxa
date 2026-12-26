# What is in the template

| File | What it does |
|---|---|
| `BRIEF.md` | The project brief from the learning chat. `CLAUDE.md` imports it. |
| `CLAUDE.md` | What Claude can't see from the code: the commands, how we work, and git rules. |
| `progress.md` | The layer plan, the human's checklist and the session log. |
| `REVIEW.md` | What the code review in `/ship` should care about. |
| `.claude/settings.json` | Deny rules (secrets, commands that throw away work, merging, approving tests), plus the hooks. |
| `.claude/hooks/py.sh` | Runs a tool with the project's Python on Windows, macOS, Linux or in the cloud. |
| `.claude/hooks/session-start.sh` | Turns on the pre-commit hook, and builds `.venv` in a cloud session. |
| `.claude/skills/` | `setup-project`, `walkthrough`, `cloud-run`, `parallel-build`, `verify`. |
| `.claude/agents/` | `layer-builder` and `test-writer`, for parallel builds. |
| `tools/checks.py` | The one list of checks: secret scan, acceptance-test approval, lint, tests. |
| `tools/review_gate.py` | Stop hook: reruns the checks when code changes (3 tries at most), and reminds Claude once how a layer ends. No review: `/ship` does it. |
| `tools/progress_gate.py` | Stop hook: sends Claude back to update `progress.md`. Quiet while `BRIEF.md` is the template's placeholder. |
| `tools/approve_tests.py` | The human approves the acceptance tests with it. Claude is denied from running it. |
| `tools/make_pdf.py` | Turns a walkthrough into a PDF in `docs/walkthroughs/pdf/` (ignored by git). |
| `.githooks/pre-commit` | Runs `checks.py --staged` before every commit. |
| `.github/workflows/tests.yml` | Runs `checks.py --ci` on every PR. |
| `requirements.txt`, `requirements-dev.txt` | The project's packages, and the tools for the checks and PDFs. |

## Things worth knowing

- **The secret scan** blocks:
  - `.env` files, `.pem` files, files named `credentials`, and files over 1 MB
  - AWS keys, private keys, Postgres passwords, and Postgres URLs that contain a password

  An example URL with a made-up password is blocked too, so write `<password>` instead.
- **Deny rules only match the text of a command.** `git checkout .` is not caught by `git checkout -- *`. Auto mode and branch protection are the backstop.
- **Cloud sessions** use the repo's `.claude/settings.json` (deny rules and hooks), but not your `~/.claude/settings.json`.
- **The pre-commit hook's lint and tests** run on the files as they are on disk, not on the staged copies. Only the secret scan reads the staged copy.
- **The workflow uses `actions/checkout@v7` and `actions/setup-python@v7`.** If the first run fails on one of them, drop it to `@v6`.
