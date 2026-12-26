"""Checks that must pass before a commit: no secrets, lint, approved acceptance tests, tests.

One list of checks, used everywhere:
    python tools/checks.py --staged   the pre-commit hook: scans what is about to be committed
    python tools/checks.py            the Claude Code Stop hook (tools/review_gate.py): changed files
    python tools/checks.py --ci       GitHub Actions: scans every file in the repo

Run it by hand with the project's Python:
    .venv\\Scripts\\python.exe tools\\checks.py        (Windows)
    .venv/bin/python tools/checks.py                 (macOS, Linux)

Acceptance tests (tests/acceptance/) are the human's definition of done for a layer. They are
approved with tools/approve_tests.py, which saves their hash. Until then they are not run
(they fail by design before the code exists), and --ci fails. After approval, any change to
them fails the checks, so a change cannot reach main without the human seeing it.

The secret scan works for any language. The lint and test steps are for Python;
see PLACEHOLDER (Python) below to change them.
"""
import hashlib
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent

# PLACEHOLDER: the folder the tests are run from. Use ROOT when the code sits at the top
# of the repo, or ROOT / "<subfolder>" when it lives in a subfolder with its own pytest.ini.
CODE_DIR = ROOT
ACCEPTANCE_DIR = CODE_DIR / "tests" / "acceptance"
APPROVAL_FILE = ACCEPTANCE_DIR / ".approved"

# Files that must never be committed, whatever .gitignore says.
# Audio is blocked because a recording of the user's voice is private and this repo is public.
# To commit a computer-generated test clip, add its file name to ALLOWED_NAMES (and `git add -f` it).
# The example env file is named env.example (no leading dot), because Claude Code's deny
# rules block reading .env.* and a list of variable names is safe for Claude to read.
FORBIDDEN_NAMES = re.compile(
    r"(^|/)(\.env(\..+)?|credentials|.*\.pem|.*\.(wav|flac|mp3|m4a|ogg|opus|aac|wma))$", re.IGNORECASE
)
ALLOWED_NAMES: set[str] = set()
MAX_FILE_BYTES = 1_000_000

SECRET_PATTERNS = {
    "AWS access key ID": re.compile(r"\b(AKIA|ASIA)[0-9A-Z]{16}\b"),
    # [ \t]* and not \s*: an empty 'KEY=' followed by another line is not a secret.
    "AWS secret key line": re.compile(r"aws_secret_access_key[ \t]*[=:][ \t]*\S+", re.IGNORECASE),
    # Env or docker style (NAME=value, no spaces) or a quoted literal in code (NAME = "value").
    # A placeholder (<...>, $VAR, %VAR%, {var}) or a lookup such as os.environ.get(...) is not a match.
    "database password": re.compile(
        r"\b(?:PG_?PASSWORD|POSTGRES_PASSWORD)(?:=[\"']?[^\s\"'<>$%{]+|[ \t]*[=:][ \t]*[\"'][^\"'<>$%{]+[\"'])"
    ),
    "database URL with a password": re.compile(r"postgres(?:ql)?://[^\s:/@]+:[^\s@<>$%{]+@"),
    "Anthropic API key": re.compile(r"\bsk-ant-[A-Za-z0-9_-]{20,}"),
    "Google API key": re.compile(r"\bAIza[A-Za-z0-9_-]{35}"),
    "DeepSeek API key": re.compile(r"\bsk-[A-Za-z0-9]{32,}"),
    # Any filled-in value for these names, whatever the key looks like. The optional quote and
    # bracket cover JSON ("NAME": "value") and os.environ["NAME"] = "value".
    "model API key value": re.compile(
        r"\b(?:ANTHROPIC|GEMINI|DEEPSEEK)_API_KEY"
        r"(?:=[\"']?[^\s\"'<>$%{]+|[\"']?\]?[ \t]*[=:][ \t]*[\"'][^\"'<>$%{]+[\"'])"
    ),
    "private key": re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----"),
}


def git(*args: str) -> str:
    result = subprocess.run(["git", *args], cwd=ROOT, capture_output=True, text=True, encoding="utf-8", check=False)
    if result.returncode != 0:
        # Never treat "git failed" as "no files to check".
        raise RuntimeError(f"git {' '.join(args)} failed: {result.stderr.strip()}")
    return result.stdout


def has_commits() -> bool:
    result = subprocess.run(["git", "rev-parse", "--verify", "HEAD"], cwd=ROOT, capture_output=True, check=False)
    return result.returncode == 0


def files_to_check(staged_only: bool, every_file: bool = False) -> list[str]:
    """Paths relative to the repo root: what is staged, every file, or everything changed, deleted or new."""
    if every_file:
        out = git("ls-files", "--cached", "--others", "--exclude-standard")
    elif staged_only:
        out = git("diff", "--cached", "--name-only", "--diff-filter=ACMRD")
    elif not has_commits():
        # A brand-new repo has no commit to compare with, so every file counts.
        out = git("ls-files", "--cached", "--others", "--exclude-standard")
    else:
        out = git("diff", "HEAD", "--name-only", "--diff-filter=ACMRD") + git("ls-files", "--others", "--exclude-standard")
    return sorted({line.strip() for line in out.splitlines() if line.strip()})


def read_content(rel: str, staged_only: bool) -> bytes | None:
    """What would be committed: the staged copy for a commit, else the file on disk."""
    if staged_only:
        result = subprocess.run(["git", "show", f":{rel}"], cwd=ROOT, capture_output=True, check=False)
        return result.stdout if result.returncode == 0 else None
    path = ROOT / rel
    return path.read_bytes() if path.is_file() else None


def check_secrets(paths: list[str], staged_only: bool = False) -> list[str]:
    problems = []
    for rel in paths:
        content = read_content(rel, staged_only)
        if content is None:  # deleted
            continue
        if FORBIDDEN_NAMES.search(rel) and Path(rel).name not in ALLOWED_NAMES:
            problems.append(f"{rel}: this kind of file must not be committed")
            continue
        if len(content) > MAX_FILE_BYTES:
            problems.append(f"{rel}: larger than {MAX_FILE_BYTES // 1000} KB")
            continue
        text = content.decode("utf-8", errors="ignore")
        for label, pattern in SECRET_PATTERNS.items():
            if pattern.search(text):
                problems.append(f"{rel}: looks like it contains a secret ({label})")
    return problems


def acceptance_files() -> list[Path]:
    """The files under tests/acceptance that git would commit (tracked or new, not ignored), minus the approval file.

    Only these count: a file git ignores (a cache, .DS_Store) never reaches CI, so hashing it would
    make CI disagree with the human's laptop.
    """
    if not ACCEPTANCE_DIR.is_dir():
        return []
    rel_dir = ACCEPTANCE_DIR.relative_to(ROOT).as_posix()
    # -z and quotePath=false: names with spaces or non-ASCII letters come back as they are, not quoted.
    out = git("-c", "core.quotePath=false", "ls-files", "-z", "--cached", "--others", "--exclude-standard", "--", rel_dir)
    paths = {ROOT / name for name in out.split("\0") if name}
    return sorted(p for p in paths if p.is_file() and p != APPROVAL_FILE)


def acceptance_hash() -> str:
    """Hash of the acceptance test files. Empty when there are none.

    Line endings are normalised so a Windows checkout and a Linux one give the same hash.
    """
    files = acceptance_files()
    if not files:
        return ""
    digest = hashlib.sha256()
    for path in files:
        # Each name and content is length-prefixed, so bytes cannot slide from one file into the next name.
        name = path.relative_to(ACCEPTANCE_DIR).as_posix().encode()
        data = path.read_bytes().replace(b"\r\n", b"\n")
        digest.update(b"%d:%s:%d:" % (len(name), name, len(data)))
        digest.update(data)
    return digest.hexdigest()


CHANGED_AFTER_APPROVAL = (
    "acceptance tests: FAILED\n  tests/acceptance changed after the human approved it. Do not edit or delete "
    "approved tests to make the checks pass. If a test is wrong, stop and tell the human, who re-approves it."
)


def check_acceptance(ci: bool) -> tuple[bool, bool, str]:
    """Returns (passed, run the acceptance tests, report line)."""
    current = acceptance_hash()
    approved = APPROVAL_FILE.read_text(encoding="utf-8").strip() if APPROVAL_FILE.is_file() else ""
    if not current:
        if approved:
            return False, False, CHANGED_AFTER_APPROVAL  # approved tests were deleted
        return True, False, "acceptance tests: none"
    if not approved:
        if ci:
            return False, False, "acceptance tests: FAILED\n  not approved yet (the human runs tools/approve_tests.py)"
        return True, False, "acceptance tests: waiting for the human's approval, not run yet"
    if approved != current:
        return False, False, CHANGED_AFTER_APPROVAL
    return True, True, "acceptance tests: approved and unchanged"


def run_step(name: str, command: list[str], cwd: Path) -> tuple[bool, str]:
    result = subprocess.run(
        command, cwd=cwd, capture_output=True, text=True, encoding="utf-8", errors="replace", check=False
    )
    return result.returncode == 0, (result.stdout + result.stderr).strip()


def run_checks(staged_only: bool = False, ci: bool = False) -> tuple[bool, str]:
    """Run every check. Returns (all passed, report text)."""
    report = []
    ok = True

    try:
        problems = check_secrets(files_to_check(staged_only, every_file=ci), staged_only)
    except RuntimeError as error:
        problems = [f"could not list the files to scan ({error})"]
    report.append("secrets: " + ("ok" if not problems else "FAILED\n  " + "\n  ".join(problems)))
    ok &= not problems

    passed, run_acceptance, line = check_acceptance(ci)
    if staged_only and run_acceptance:
        # At commit time only check that the approved tests are unchanged. They fail by design until
        # the layer is finished, and work in progress must still be committable. The Stop hook and CI run them.
        run_acceptance = False
        line += " (run by the Stop hook and CI, not at commit)"
    report.append(line)
    ok &= passed
    skip_acceptance = [] if run_acceptance or not ACCEPTANCE_DIR.is_dir() else [f"--ignore={ACCEPTANCE_DIR}"]

    # PLACEHOLDER (Python): the lint and test commands. For another language replace the two
    # commands, for example ["npm", "run", "lint"] and ["npm", "test"].
    steps = [
        ("lint (ruff)", [sys.executable, "-m", "ruff", "check", "--quiet", "--output-format", "concise", "."], ROOT),
        ("tests (pytest)", [sys.executable, "-m", "pytest", "-q", *skip_acceptance], CODE_DIR),
    ]
    for name, command, cwd in steps:
        passed, output = run_step(name, command, cwd)
        if not passed and skip_acceptance and "no tests ran" in output:
            # The only tests are acceptance tests that are not run here. Nothing failed.
            passed = True
        last_line = output.splitlines()[-1] if output else ""
        report.append(f"{name}: " + (f"ok  {last_line}" if passed else f"FAILED\n{output}"))
        ok &= passed
    return ok, "\n".join(report)


def main() -> int:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    ok, report = run_checks(staged_only="--staged" in sys.argv, ci="--ci" in sys.argv)
    print(report)
    if not ok:
        print("\nChecks failed. Fix the problems above, then try again.")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
