# Review instructions

Failure in this project means the user's words are lost, changed in meaning or pasted into the wrong window, or their voice audio leaves the laptop. That is always Important. Sending text to a cloud model is expected when the user has chosen one; sending text to the cloud when they chose a local model is a failure.

- A claim about behavior needs a file and a line as evidence.
- If a bug is part of a pattern, say so, so every case gets fixed.
- A secret, a paid call without a cost check, or a change to an approved test in `tests/acceptance/` (including its `.approved` file) that the human did not ask for is always Important.
- A change to `pytest.ini`, a `conftest.py` or the checks that could stop the acceptance tests from running is always Important.
- Skip lockfiles, generated files, and anything `tools/checks.py` already checks (secrets, lint, test results).
- Style and naming are a Nit. Report five of those at most.
