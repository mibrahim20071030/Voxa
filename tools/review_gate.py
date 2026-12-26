"""Claude Code Stop hook: run the checks when code changes, and remind Claude how a layer ends.

A "layer" here is all the work since the branch left main (committed or not). Rules:
  1. Code changed and the checks fail (tools/checks.py)  -> Claude is sent back to fix them,
     up to MAX_CHECK_TRIES times in one turn, so a check that can never pass does not keep a
     cloud session busy all night. If Claude stops again without changing any code, it is
     pausing or reporting a blocker, and it may stop.
  2. Checks pass for the first time on this layer         -> Claude is reminded, once, how a layer
     ends: the walkthrough, then the human types /ship.
  3. After that                                            -> only the checks.

There is no code review here: /ship reviews every PR (with REVIEW.md) before it watches it, so a
review here as well would review the same code twice.
Markdown files do not count as code. State is kept in .claude/review_state.json (not in git).
"""
import hashlib
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import checks

STATE_FILE = checks.ROOT / ".claude" / "review_state.json"
NOT_CODE = (".md",)
MAX_CHECK_TRIES = 3

LAYER_DONE = (
    "The checks pass. If the layer is finished, write its walkthrough with the walkthrough skill, update "
    "progress.md, and tell the human it is ready for /ship (which reviews it and watches CI). "
    "Do not run a code review yourself: /ship does that. "
    "If the layer is not finished yet, or this is a small change and not a layer, say so and carry on."
)
CHECKS_FAILED = (
    "The checks failed (try {tries} of {max}). Fix the cause before finishing. If they fail only because "
    "the layer is not finished yet and you are pausing for the human, or a check is wrong, or you cannot "
    "reach something you need: do not work around it. Change no code, say what is blocking you, and stop; "
    "this hook lets you stop when the code has not changed since this message.\n"
)


def layer_base() -> str:
    """The commit this layer started from: where the branch left main, else the current commit."""
    for ref in ("origin/main", "main"):
        try:
            return checks.git("merge-base", "HEAD", ref).strip()
        except RuntimeError:
            continue
    return checks.git("rev-parse", "HEAD").strip()


def fingerprint(base: str) -> str:
    """Hash of every code file changed since the layer base. Empty string when no code has changed."""
    changed = checks.git("diff", base, "--name-only", "--diff-filter=ACMRD")
    untracked = checks.git("ls-files", "--others", "--exclude-standard")
    paths = sorted({p.strip() for p in (changed + untracked).splitlines() if p.strip()})
    paths = [p for p in paths if not p.lower().endswith(NOT_CODE)]
    digest = hashlib.sha256()
    for rel in paths:
        path = checks.ROOT / rel
        digest.update(rel.encode())
        digest.update(path.read_bytes() if path.is_file() else b"")
    return digest.hexdigest() if paths else ""


def load_state(base: str) -> dict:
    """State for the current layer. A new base (main moved on after a merge) starts a new layer."""
    try:
        state = json.loads(STATE_FILE.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        state = {}
    return state if state.get("base") == base else {"base": base}


def save_state(state: dict) -> None:
    STATE_FILE.parent.mkdir(exist_ok=True)
    STATE_FILE.write_text(json.dumps(state), encoding="utf-8")


def emit(payload: dict) -> None:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    print(json.dumps(payload))


def stop_hook(retrying: bool) -> None:
    base = layer_base()
    state = load_state(base)
    current = fingerprint(base)
    if not current or current == state.get("fingerprint"):
        return
    if current == state.get("failed_fingerprint"):
        # No code changed since the checks last failed: Claude is pausing for the human, answering
        # a question mid-layer, or reporting what blocks it. Let it stop; the checks run again
        # as soon as the code changes.
        return

    ok, report = checks.run_checks()
    if not ok:
        # Tries count within one turn; a new message from the human starts again at 1.
        tries = state.get("check_tries", 0) + 1 if retrying else 1
        if tries > MAX_CHECK_TRIES:
            save_state({**state, "check_tries": 0, "failed_fingerprint": current, "last_block": "checks"})
            emit({"systemMessage": f"The checks are still failing after {MAX_CHECK_TRIES} tries:\n" + report})
            return
        save_state({**state, "check_tries": tries, "failed_fingerprint": current, "last_block": "checks"})
        emit({"decision": "block", "reason": CHECKS_FAILED.format(tries=tries, max=MAX_CHECK_TRIES) + report})
        return

    save_state({**state, "fingerprint": current, "check_tries": 0, "failed_fingerprint": "", "reminded": True})
    if not state.get("reminded"):
        emit({"decision": "block", "reason": LAYER_DONE})


def main() -> int:
    if not checks.has_commits():
        # A brand-new repo has no commit to measure changes from. The gate starts after the first commit.
        return 0
    try:
        hook_input = json.load(sys.stdin)
    except ValueError:
        hook_input = {}
    # True when Claude is continuing because a Stop hook sent it back earlier in this turn.
    stop_hook(retrying=bool(hook_input.get("stop_hook_active")))
    return 0


if __name__ == "__main__":
    sys.exit(main())
