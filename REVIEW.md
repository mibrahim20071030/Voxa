# Review instructions

PLACEHOLDER: failure in this project means [the worst thing a bug can cause here, for example "a paid API is called in a loop" or "wrong answers are shown with confidence"]. That is always Important.

- A claim about behavior needs a file and a line as evidence.
- If a bug is part of a pattern, say so, so every case gets fixed.
- A secret, a paid call without a cost check, or a change to an approved test in `tests/acceptance/` (including its `.approved` file) that the human did not ask for is always Important.
- A change to `pytest.ini`, a `conftest.py` or the checks that could stop the acceptance tests from running is always Important.
- Skip lockfiles, generated files, and anything `tools/checks.py` already checks (secrets, lint, test results).
- Style and naming are a Nit. Report five of those at most.
