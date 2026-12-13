# Baseline test run (Phase D-A, task 1.2)

Measured on the unmodified branch `feat/phase-d-a-evaluation-harness` before any other file was added.

- Commit: `06c8db5b54f2618fd99a56dac74df8d2f6ad3df0`
- Python: `Python 3.11.9`
- `RUN_LIVE_TESTS`: unset
- Command: `python -B -m pytest -p no:cacheprovider -q -rs --strict-markers`

## Result

- Passed: 731
- Skipped: 8
- Failed: 0
- Warnings: none reported
- Summary line: `731 passed, 8 skipped in 19.53s`

## Skip reasons (from `-rs`)

- `SKIPPED [6] tests\test_live_api.py: set RUN_LIVE_TESTS=1 to run live tests`
- `SKIPPED [1] tests\test_live_smoke.py:27: set RUN_LIVE_TESTS=1 to run live tests`
- `SKIPPED [1] tests\test_network_guard.py:190: no AF_UNIX here`
