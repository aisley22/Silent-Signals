# phase_d: Phase D-A evaluation harness

## Purpose

`phase_d/` is an offline harness. It tests whether a simple, interpretable model (ridge regression candidates) forecasts US AQI at 1, 3 and 6 hours better than baselines (persistence and climatology). The rules are pre-registered before any real-data training, and the result is a PASS, FAIL or INCONCLUSIVE gate outcome.

This is Phase D-A only. There is no production integration: the production application in `app/` is untouched, and no model, provider or endpoint from this package is loaded by it. Phase D-B is not part of this work and needs separate approval. Nothing here states a result or says anything about production readiness.

## Install (evaluation-only requirements)

The project owner runs:

```powershell
pip install -r phase_d/requirements-phase-d.txt
```

The first line of that file is `-r ../requirements-dev.txt`, so it pulls in the existing development requirements and adds the evaluation-only packages (NumPy with a lower bound). No root-level requirements file is added.

## Running the tests

The definitive test command, run from the repository root, is:

```powershell
python -B -m pytest -p no:cacheprovider -q -rs --strict-markers tests phase_d
```

- `tests/` holds the existing project tests. `phase_d/` holds the Phase D tests.
- Passing both explicit paths makes pytest collect both locations.
- Running only `phase_d` is NOT equivalent, because it omits the existing `tests/`. Use it only to localize a failure.
- The existing CI (`.github/workflows/ci.yml`) collects only `tests/` and does not run the Phase D tests. Changing CI is deferred and outside Phase D-A.
- No test makes a live API request. `phase_d/conftest.py` applies the project network guard to every Phase D test, and writes go to pytest's `tmp_path`.
- Requirement 2.5 skip rule: if NumPy cannot be imported, every Phase D test is skipped with the reason "numpy (listed in phase_d/requirements-phase-d.txt) is not installed".

## Reproduction

The evaluation runs in two separate invocations. Each invocation accepts exactly one stage, and there is no option to choose a candidate.

```powershell
python -m phase_d.run --stage develop --dataset <approved file>
python -m phase_d.run --stage test --dataset <approved file>
```

`develop` fits every registered candidate on Train_Period data, selects one on Validation_Period results only, and writes a develop report and `phase_d/freeze.json`. `test` is the sealed stage described below. Both read the paths for the pre-registration, candidates, manifest, freeze file and output directory from defaults inside the repository, with optional command-line overrides (`--prereg`, `--out-dir`, `--freeze`, `--manifest`, `--candidates-dir`, `--repo-root`). The default output directory is `phase_d/results`. The exit code is 0 on success (PASS, FAIL and INCONCLUSIVE alike) and 2 for refusals and errors.

## Mandatory dataset approval sequence

These steps run strictly in order. No step starts before the previous one is complete.

1. Documentary dataset suitability and licensing review, with no download and no real data read.
2. The project owner's explicit written approval to download.
3. Dataset download and manifest.
4. Data-quality inspection.
5. Finalize the ground-truth source.
6. Finalize the versioned AQI breakpoint table (the cross-check of the finalized pair follows).
7. Finalize and track the pre-registration.
8. The project owner's explicit written approval of the finalized experimental setup. It also confirms dataset suitability after the quality inspection.
9. Real-data training and validation.
10. Freeze the selected candidate.
11. Run the sealed test-stage evaluation as a separate invocation.

Rules that hold throughout:

- No download occurs before explicit approval (step 2). `phase_d/download.py` is currently a stub: it refuses without `--confirm-download` and, because no dataset source has been approved, downloads nothing even with it.
- No real-data training occurs before the pre-registration is finalized, tracked in Git and approved (steps 7 and 8).
- Between steps 3 and 8 the real file may be read only for data-quality checks and the published-versus-recomputed AQI cross-check. No model is fitted and no forecast error or forecast metric is computed.
- No Test_Period value is accessed during development or candidate selection.

## Sealed test stage

The test stage is a separate invocation (`--stage test`). It starts only when all of these hold:

- The protected files exist, are tracked by Git and are unmodified relative to `HEAD`: `phase_d/preregistration.json`, every candidate configuration listed in the pre-registration, `data/manifest.json` and `phase_d/freeze.json`.
- The sha256 of every protected file except `phase_d/freeze.json` equals the value recorded in `phase_d/freeze.json`.
- `phase_d/freeze.json` records no hash of itself. Its integrity comes from the Git check, and its commit hash is recorded in the test report.
- Dataset identity: the sha256 of the dataset file equals the value in the pre-registration, in the manifest and in `phase_d/freeze.json`.
- Selected-candidate identity: the frozen name is in the pre-registration's candidate list, equals the `name` inside that candidate's configuration file, and re-applying the pre-registered selection rule to the frozen validation results returns the same name.

A missing, untracked, modified or hash-mismatched file, or any identity mismatch, stops the run. All of these guards run before any Test_Period value is read and before the test-stage token is created. The `develop` stage receives Train_Period and Validation_Period data only, through a sealed accessor whose `test` method raises unless it is given that token. `develop` never touches test data and refuses to overwrite an existing `freeze.json`. The test stage refits and scores only the selected candidate, together with persistence and climatology.

## Rules from the requirements

Requirement 1 (production isolation)
- The production application is untouched. `phase_d` imports only `app.classifier`, `app.recommendations` and `app.validation` from `app/`. `app/` never imports `phase_d`, and the `Dockerfile` does not copy it.

Requirement 4 (dataset review and approval)
- Datasets are reviewed and approved before use. The dataset file lives outside the Git work tree. The only dataset-related file in Git is `data/manifest.json`, which holds metadata and no data rows. The sha256 of the dataset file is checked before it is parsed.

Requirement 9 (pre-registered gate)
- Thresholds are pre-registered and approved, and have no default values or override arguments. The gate returns PASS, FAIL or INCONCLUSIVE from the registered rules and data checks. Thresholds are never weakened after results are seen. INCONCLUSIVE means finding more suitable data, not relaxing a threshold.

Requirement 13 (synthetic data)
- The synthetic scenario CSV files in `data/raw/` and `data/processed/` are NOT evidence of model quality. The harness does not read them for evaluation. Seeded synthetic fixtures in the tests exist only to exercise code paths.

## Where files live

- Everything the harness needs lives in `phase_d/`: code, tests, test helpers, candidate configurations (`phase_d/candidates/`), `preregistration.json`, `freeze.json` (written by `develop`), generated reports and this README.
- `data/manifest.json` is the one file outside `phase_d/` that the harness adds to the data directory.
- `phase-d-evaluation.md` at the repository root is the Decision_Record, written later after approval. It does not exist yet.
- The repository's top-level `README.md` is not changed by Phase D-A.
