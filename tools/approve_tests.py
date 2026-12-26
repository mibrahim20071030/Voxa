"""Approve the acceptance tests in tests/acceptance/. Run by the human, not by Claude.

The acceptance tests are the human's definition of done for a layer. Approving them saves
their hash in tests/acceptance/.approved; from then on tools/checks.py runs them, and fails
if any of them changes, so a test cannot be quietly edited to make it pass.

Claude Code's deny rules make it hard for Claude to run this script or rewrite .approved, but a
rule only matches the text of a command, so it is a speed bump, not a lock. The real control is
that a change to .approved shows in the PR, where REVIEW.md calls it out.

Run it yourself from the Claude Code prompt with a leading "!", after reading the tests:

    ! .venv\\Scripts\\python.exe tools\\approve_tests.py      (Windows)
    ! .venv/bin/python tools/approve_tests.py               (macOS, Linux)

Then commit tests/acceptance/ together with .approved.
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import checks


def main() -> int:
    current = checks.acceptance_hash()
    if not current:
        print(f"No acceptance tests found in {checks.ACCEPTANCE_DIR.relative_to(checks.ROOT)}.")
        return 1
    checks.APPROVAL_FILE.write_text(current + "\n", encoding="utf-8")
    files = checks.acceptance_files()
    print(f"Approved {len(files)} file(s):")
    for path in files:
        print(f"  {path.relative_to(checks.ROOT).as_posix()}")
    print("Commit tests/acceptance/ (including .approved) so the approval travels with the branch.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
