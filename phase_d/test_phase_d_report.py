"""Property 5 (report half): Deterministic selection and test sealing.

**Validates: Requirements 10.14, 10.15, 9.19**

Also covers 8.15, 8.18, 11.3 and 11.4 for the two report writers. Small
hand-made report data; every file goes to pytest ``tmp_path``; no network.
"""
from __future__ import annotations

import json
import re

import pytest

from phase_d.gate import GateCheck, GateResult, Outcome
from phase_d.report import (
    DevelopReportData,
    CandidateDevelopResult,
    IntervalRecord,
    LocationWinRecord,
    MethodRecord,
    OriginAccountingRecord,
    PeriodBounds,
    Provenance,
    TestReportData,
    write_develop_report,
    write_test_report,
)

PERIODS = PeriodBounds(
    "2024-01-01T00:00:00", "2024-06-30T23:00:00",
    "2024-07-02T00:00:00", "2024-09-30T23:00:00",
    "2024-10-02T00:00:00", "2024-12-31T23:00:00", 24,
)
_BOUND_VALUES = [v for v in vars(PERIODS).values() if isinstance(v, str)]
LOCS = ("alpha", "beta")


def _prov(names, freeze=None):
    return Provenance(
        commit_hash="c" * 40, python_version="3.11.0", numpy_version="1.26.0",
        pandas_version="2.1.0", dataset_identifier="ds-v1", dataset_sha256="d" * 64,
        preregistration_sha256="p" * 64, manifest_sha256="m" * 64,
        candidate_config_sha256={n: (n[0] * 64) for n in names}, freeze_commit_hash=freeze,
    )


def _rec(method, h, loc, *, invalid=0, clipped=3, pct=1.5, mae=10.0):
    diag = None
    if invalid:
        diag = {"n_origins": 90, "mae": 9.0, "rmse": 12.0, "category_accuracy": 0.7,
                "recall_above_100": 0.5, "events_above_100": 4, "diagnostic": True}
    return MethodRecord(
        method=method, horizon=h, location=loc, n_origins=100, forecast_count=100,
        invalid_count=invalid, clipped_count=clipped, clipped_percentage=pct,
        raw_below_min=1, raw_above_max=2, raw_min=-4.0, raw_max=520.0,
        mae=mae, rmse=mae + 2, category_accuracy=0.8, recall_above_100=0.6,
        events_above_100=5, diagnostic=diag,
    )


def _recs(method, invalid=0, pct=1.5):
    return tuple(_rec(method, h, loc, invalid=invalid, pct=pct)
                 for h in (1, 3, 6) for loc in (None, *LOCS))


def _ivals(method):
    return tuple(IntervalRecord(method, h, loc, 0.1, 0.02, 0.2, 7, 1000, 7, "1.26.0")
                 for h in (1, 3, 6) for loc in (None, *LOCS))


def _wins(cand):
    return tuple(LocationWinRecord(cand, loc, True, 12.0, 10.0, 0.1667, True) for loc in LOCS)


def _acct(period):
    return tuple(OriginAccountingRecord(loc, period, h, 50, 45, {"embargo": 3, "gap": 2})
                 for loc in LOCS for h in (1, 3, 6))


def _gate():
    ok = GateCheck("data_ok", ">= 1", "5", True)
    bad = GateCheck("rule_bad", ">= 5%", "1%", False)
    return GateResult(Outcome.FAIL, (ok,), (bad,))


def _develop(invalid=0, names=("cand_a", "cand_b"), selected="cand_a", pct=1.5):
    cands = tuple(CandidateDevelopResult(n, _recs(n, invalid if n == "cand_a" else 0, pct),
                                         _ivals(n), _wins(n), 2) for n in names)
    return DevelopReportData(
        provenance=_prov(names), periods=PERIODS, accounting=_acct("validation"),
        eligible_locations=LOCS, candidates=cands,
        baselines=_recs("persistence", pct=pct) + _recs("climatology", pct=pct),
        selected_candidate=selected, selection_note="rule applied",
    )


def _test_data(invalid=0, pct=1.5, **over):
    sel = "cand_a"
    kw = dict(
        provenance=_prov([sel], freeze="f" * 40), periods=PERIODS, accounting=_acct("test"),
        eligible_locations=LOCS, selected_candidate=sel,
        selected_records=_recs(sel, invalid, pct),
        baseline_records=_recs("persistence", pct=pct) + _recs("climatology", pct=pct),
        intervals=_ivals(sel), location_wins=_wins(sel), gate=_gate(), location_win_count=2,
    )
    kw.update(over)
    return TestReportData(**kw)


def _strict_loads(text):
    def boom(c):
        raise AssertionError(f"non-finite constant {c} in JSON")
    return json.loads(text, parse_constant=boom)


def _write_dev(tmp_path, **kw):
    out = tmp_path / "dev"
    j, m = write_develop_report(out, _develop(**kw))
    return out, _strict_loads(j.read_text("utf-8")), m.read_text("utf-8")


def _write_test(tmp_path, **kw):
    out = tmp_path / "tst"
    j, m = write_test_report(out, _test_data(**kw))
    return out, _strict_loads(j.read_text("utf-8")), m.read_text("utf-8")


def _walk(o):
    yield o
    if isinstance(o, dict):
        for k, v in o.items():
            yield k
            yield from _walk(v)
    elif isinstance(o, list):
        for v in o:
            yield from _walk(v)


# ---------------------------------------------------------- clipping first table
@pytest.mark.parametrize("stage", ["develop", "test"])
def test_clipping_summary_is_first_table(tmp_path, stage):
    md = (_write_dev if stage == "develop" else _write_test)(tmp_path, pct=12.34)[2]
    lines = md.splitlines()
    first = next(i for i, l in enumerate(lines) if l.startswith("|"))
    assert "clipping summary" in "\n".join(lines[:first]).lower()
    assert [l for l in lines[:first] if l.startswith("|")] == []
    header = lines[first]
    assert "Clipped %" in header and "Clipped" in header and "Invalid" in header
    table = []
    for l in lines[first:]:
        if not l.startswith("|"):
            break
        table.append(l)
    assert any("12.34" in l for l in table[2:])
    assert all(c in "".join(table) for c in ("persistence", "climatology", "cand_a"))


# ------------------------------------------------------------ required content
def _check_common(j):
    p = j["provenance"]
    for k in ("commit_hash", "python_version", "numpy_version", "pandas_version",
              "dataset_identifier", "dataset_sha256", "preregistration_sha256",
              "candidate_config_sha256"):
        assert k in p
    assert p["commit_hash"] == "c" * 40 and p["dataset_sha256"] == "d" * 64
    assert p["preregistration_sha256"] == "p" * 64
    for k in ("train_start", "train_end", "validation_start", "validation_end",
              "test_start", "test_end", "embargo_hours"):
        assert k in j["periods"]
    assert j["origin_accounting"] and "excluded_by_reason" in j["origin_accounting"][0]
    assert j["eligible_locations"] == sorted(LOCS)


def _check_record_fields(r):
    for k in ("forecast_count", "invalid_count", "clipped_count", "clipped_percentage",
              "mae", "rmse", "category_accuracy", "recall_above_100", "diagnostic"):
        assert k in r


def test_develop_json_has_required_fields(tmp_path):
    _, j, _ = _write_dev(tmp_path)
    _check_common(j)
    assert set(j["provenance"]["candidate_config_sha256"]) == {"cand_a", "cand_b"}
    assert j["evaluated_period"] == "validation"
    assert set(j["candidates"]) == {"cand_a", "cand_b"}
    for c in j["candidates"].values():
        assert c["intervals"] and c["location_wins"]
        assert {"seed", "resamples", "block_days", "ci_low", "ci_high"} <= set(c["intervals"][0])
        for r in c["records"]:
            _check_record_fields(r)
            assert r["location"] in (None, *LOCS)
    assert {r["method"] for r in j["baselines"]} == {"persistence", "climatology"}
    assert all(r["period"] == "validation" for r in j["origin_accounting"])
    assert "test" not in j and "gate" not in j


def test_test_json_has_required_fields_and_gate(tmp_path):
    _, j, md = _write_test(tmp_path)
    _check_common(j)
    assert j["provenance"]["freeze_commit_hash"] == "f" * 40
    assert set(j["provenance"]["candidate_config_sha256"]) == {"cand_a"}
    assert j["evaluated_period"] == "test" and j["selected_candidate"] == "cand_a"
    for r in j["records"]:
        _check_record_fields(r)
    assert j["intervals"] and j["location_wins"]
    g = j["gate"]
    assert g["outcome"] == "FAIL"
    assert [c["name"] for c in g["data_checks"]] == ["data_ok"]
    assert [c["name"] for c in g["rule_checks"]] == ["rule_bad"]
    assert "rule_bad" in md and "data_ok" in md and "Location_Win" in md


# ----------------------------------------------------------- test sealing
def test_test_report_has_only_selected_and_baselines(tmp_path):
    _, j, md = _write_test(tmp_path)
    assert {r["method"] for r in j["records"]} == {"cand_a", "persistence", "climatology"}
    assert {i["method"] for i in j["intervals"]} == {"cand_a"}
    assert {w["candidate"] for w in j["location_wins"]} == {"cand_a"}
    assert "cand_b" not in md and "cand_b" not in json.dumps(j)
    assert "test" not in j["candidates"] if "candidates" in j else True
    assert all(a["period"] == "test" for a in j["origin_accounting"])


def test_test_writer_rejects_non_selected_or_bad_input(tmp_path):
    out = tmp_path / "x"
    bad_rec = _recs("cand_b")
    with pytest.raises(ValueError):
        write_test_report(out, _test_data(selected_records=_recs("cand_a") + bad_rec[:1]))
    with pytest.raises(ValueError):
        write_test_report(out, _test_data(intervals=_ivals("cand_b")))
    with pytest.raises(ValueError):
        write_test_report(out, _test_data(location_wins=_wins("cand_b")))
    with pytest.raises(ValueError):
        write_test_report(out, _test_data(provenance=_prov(["cand_a", "cand_b"], freeze="f" * 40)))
    with pytest.raises(ValueError):
        write_test_report(out, _test_data(baseline_records=_recs("cand_b")))
    with pytest.raises(ValueError):
        write_test_report(out, _test_data(accounting=_acct("validation")))
    assert not out.exists() or list(out.iterdir()) == []


def test_develop_lists_every_candidate_validation_only(tmp_path):
    names = ("cand_a", "cand_b", "cand_c")
    out = tmp_path / "dev"
    j, m = write_develop_report(out, _develop(names=names))
    data = _strict_loads(j.read_text("utf-8"))
    assert set(data["candidates"]) == set(names)
    assert data["evaluated_period"] == "validation"
    assert "test" not in data
    for n in names:
        assert n in m.read_text("utf-8")
    bad = _develop()
    bad = DevelopReportData(**{**bad.__dict__, "accounting": _acct("test")})
    with pytest.raises(ValueError):
        write_develop_report(tmp_path / "dev2", bad)


def test_develop_rejects_unknown_baseline(tmp_path):
    d = _develop()
    d = DevelopReportData(**{**d.__dict__, "baselines": _recs("cand_b")})
    with pytest.raises(ValueError):
        write_develop_report(tmp_path / "d", d)


# ---------------------------------------------------- determinism / no clock
_DATETIME = re.compile(r"\d{4}-\d{2}-\d{2}[T ]\d{2}:\d{2}")


def _strip_bounds(text):
    for v in _BOUND_VALUES:
        text = text.replace(v, "<BOUND>")
    return text


@pytest.mark.parametrize("stage", ["develop", "test"])
def test_no_timestamp_and_byte_identical(tmp_path, stage):
    write = write_develop_report if stage == "develop" else write_test_report
    data = _develop() if stage == "develop" else _test_data()
    outs = []
    for i in range(2):
        out = tmp_path / f"run{i}"
        j, m = write(out, data)
        outs.append((j.read_bytes(), m.read_bytes()))
    assert outs[0] == outs[1]
    j = _strict_loads(outs[0][0].decode())
    keys = {str(x).lower() for x in _walk(j) if isinstance(x, str)}
    assert not any("generated" in k or "timestamp" in k for k in keys)
    for blob in (outs[0][0].decode(), outs[0][1].decode()):
        assert not _DATETIME.search(_strip_bounds(blob))
        assert "generated" not in blob.lower() and "timestamp" not in blob.lower()


def test_non_finite_values_never_written(tmp_path):
    rec = _rec("cand_a", 3, None)
    rec = MethodRecord(**{**rec.__dict__, "mae": float("nan"), "raw_max": float("inf"),
                          "raw_min": float("-inf")})
    data = _test_data(selected_records=(rec,))
    j, m = write_test_report(tmp_path / "o", data)
    text = j.read_text("utf-8")
    assert not re.search(r"\b(NaN|Infinity)\b", text)
    parsed = _strict_loads(text)
    r = next(r for r in parsed["records"] if r["method"] == "cand_a")
    assert r["mae"] is None and r["raw_max"] is None and r["raw_min"] is None
    assert not re.search(r"\b(nan|inf|infinity)\b", m.read_text("utf-8").lower())


# --------------------------------------------------------- diagnostic block
def test_invalid_forecasts_null_primary_and_diagnostic(tmp_path):
    _, j, md = _write_test(tmp_path, invalid=5)
    cand = [r for r in j["records"] if r["method"] == "cand_a"]
    assert any(r["location"] is None for r in cand) and any(r["location"] for r in cand)
    for r in cand:
        for k in ("mae", "rmse", "category_accuracy", "recall_above_100"):
            assert r[k] is None
        assert r["diagnostic"]["diagnostic"] is True
        assert r["diagnostic"]["mae"] == 9.0
    for r in j["records"]:
        if r["method"] != "cand_a":
            assert r["diagnostic"] is None and r["mae"] == 10.0
    assert "diagnostic" in md.lower()


def test_no_invalid_forecasts_diagnostic_null(tmp_path):
    for _, j, _ in (_write_test(tmp_path), _write_dev(tmp_path)):
        recs = j["records"] if "records" in j else [
            r for c in j["candidates"].values() for r in c["records"]] + j["baselines"]
        assert recs
        for r in recs:
            assert r["diagnostic"] is None and r["mae"] is not None


def test_diagnostic_present_for_develop_candidate(tmp_path):
    _, j, _ = _write_dev(tmp_path, invalid=2)
    for r in j["candidates"]["cand_a"]["records"]:
        assert r["mae"] is None and r["diagnostic"]["diagnostic"] is True
    assert all(r["mae"] is not None for r in j["candidates"]["cand_b"]["records"])


# ------------------------------------------------------------- output containment
def test_writers_stay_inside_out_dir(tmp_path):
    root = tmp_path / "root"
    root.mkdir()
    out_d, out_t = root / "d", root / "t"
    write_develop_report(out_d, _develop())
    write_test_report(out_t, _test_data())
    assert sorted(p.name for p in out_d.iterdir()) == ["develop.json", "develop.md"]
    assert sorted(p.name for p in out_t.iterdir()) == ["test.json", "test.md"]
    assert sorted(p.name for p in root.iterdir()) == ["d", "t"]
    assert sorted(p.name for p in tmp_path.iterdir()) == ["root"]
