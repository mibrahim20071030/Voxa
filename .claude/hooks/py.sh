#!/bin/sh
# Runs a Python script with the project's Python, wherever Claude Code is running:
# Windows (.venv/Scripts), macOS or Linux (.venv/bin), or a fresh cloud session.
# Usage: sh .claude/hooks/py.sh tools/review_gate.py [args]
#
# Without this, a hook that names .venv/Scripts/python.exe fails on any other machine,
# and Claude Code treats a failed hook as "broken" and lets Claude finish unchecked.

root="${CLAUDE_PROJECT_DIR:-$(git rev-parse --show-toplevel)}"
cd "$root" || exit 1

for py in "$root/.venv/Scripts/python.exe" "$root/.venv/bin/python"; do
    [ -x "$py" ] && exec "$py" "$@"
done

# No venv yet. Try the system Python; on Windows "python3" can be a Store stub that
# does not run, so check that it actually starts.
for py in python3 python; do
    if "$py" -c "import sys" >/dev/null 2>&1; then
        exec "$py" "$@"
    fi
done

echo "No Python found: create the project's .venv (see the setup-project skill)." >&2
exit 1
