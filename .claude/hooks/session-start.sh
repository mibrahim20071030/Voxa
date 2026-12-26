#!/bin/sh
# SessionStart hook. Runs at the start of every Claude Code session, local or cloud.
#  1. Turns on the pre-commit hook. It is a per-clone git setting, so a fresh clone
#     (every cloud session) would otherwise commit without the secret scan.
#  2. In a cloud session, fetches main if the clone lacks it, and builds .venv the first
#     time, so the checks have ruff, pytest and the project's packages. Cloud machines
#     start from a fresh clone with no .venv.

root="${CLAUDE_PROJECT_DIR:-$(git rev-parse --show-toplevel)}"
cd "$root" || exit 0

git config core.hooksPath .githooks

# A cloud clone may hold only this branch, or a shallow history. The Stop hook needs main to
# see what this layer changed, so fetch it (and the full history) when it is missing.
if [ "$CLAUDE_CODE_REMOTE" = "true" ]; then
    if [ "$(git rev-parse --is-shallow-repository)" = "true" ]; then
        git fetch --quiet --unshallow origin >&2 || echo "Cloud session: could not unshallow the clone." >&2
    fi
    git rev-parse --verify --quiet refs/remotes/origin/main >/dev/null \
        || git fetch --quiet origin main:refs/remotes/origin/main >&2 \
        || echo "Cloud session: could not fetch main; the Stop hook cannot see this layer's changes." >&2
fi

# .venv/.ready is written only after every install succeeded. Without it, a half-built .venv
# (the install was cut off) would look finished and never be repaired.
if [ "$CLAUDE_CODE_REMOTE" = "true" ] && [ ! -f .venv/.ready ]; then
    echo "Cloud session: creating .venv and installing requirements..." >&2
    rm -rf .venv
    if python3 -m venv .venv \
        && .venv/bin/python -m pip install --quiet -r requirements.txt -r requirements-dev.txt >&2; then
        touch .venv/.ready
        echo "Cloud session: .venv ready." >&2
    else
        rm -rf .venv
        echo "Cloud session: .venv setup failed (see above). The checks cannot run until it works." >&2
    fi
fi
exit 0
