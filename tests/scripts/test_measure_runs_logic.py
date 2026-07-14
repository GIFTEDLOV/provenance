"""
Offline tests for the measurement harness logic. No network, no chain, no submissions.

These guard the things that actually cost us data last time: restarting runs that already ran,
losing earlier results to a mid-experiment crash, and a transient gen_call outage killing the
whole experiment.
"""

import json
import sys
from pathlib import Path

import pytest

SCRIPTS = Path(__file__).resolve().parents[2] / "scripts"
sys.path.insert(0, str(SCRIPTS))

import measure_runs as M  # noqa: E402


def _fresh_runs():
    return [dict(r) for r in M.RUNS]


# --- resume selection --------------------------------------------------------------------------

def test_resume_selects_only_the_two_missing_runs():
    """Runs 1-3 are already recorded; --resume must pick exactly 4 and 5."""
    existing = {"1": {"run": 1}, "2": {"run": 2}, "3": {"run": 3}}
    todo = M.select_runs(_fresh_runs(), existing, resume=True)
    assert [t["run"] for t in todo] == [4, 5]


def test_only_flag_restricts_to_named_runs():
    todo = M.select_runs(_fresh_runs(), existing={}, only={4, 5})
    assert [t["run"] for t in todo] == [4, 5]


def test_start_run_restricts_to_the_tail():
    todo = M.select_runs(_fresh_runs(), existing={}, start_run=4)
    assert [t["run"] for t in todo] == [4, 5]


def test_run_numbers_are_preserved_not_renumbered():
    todo = M.select_runs(_fresh_runs(), existing={}, only={4, 5})
    assert todo[0]["run"] == 4 and "weather-oracle" in todo[0]["repo"]
    assert todo[1]["run"] == 5 and "weather-insurance" in todo[1]["repo"]


def test_a_recorded_run_is_never_reselected():
    """No duplicate controlled run can be accidentally submitted."""
    existing = {"4": {"run": 4, "status": "FINALIZED"}}
    todo = M.select_runs(_fresh_runs(), existing, only={4, 5})
    assert [t["run"] for t in todo] == [5]


def test_force_allows_overwrite_but_only_when_asked():
    existing = {"4": {"run": 4}}
    assert [t["run"] for t in M.select_runs(_fresh_runs(), existing, only={4}, force=True)] == [4]
    assert M.select_runs(_fresh_runs(), existing, only={4}) == []


def test_runs_1_to_3_carry_their_onchain_tx_ids_so_they_are_never_resubmitted():
    by_run = {r["run"]: r for r in M.RUNS}
    for n in (1, 2, 3):
        assert by_run[n]["tx"], f"run {n} must carry its tx id"
    for n in (4, 5):
        assert by_run[n]["tx"] is None


# --- durability --------------------------------------------------------------------------------

def test_checkpoint_writes_after_each_result(tmp_path):
    path = tmp_path / "failure_rate.json"
    runs = {}
    runs = M.checkpoint(runs, {"run": 4, "status": "FINALIZED"}, path)
    assert path.exists(), "must flush immediately, not at the end"
    assert json.loads(path.read_text())["runs"]["4"]["status"] == "FINALIZED"

    M.checkpoint(runs, {"run": 5, "status": "UNDETERMINED"}, path)
    saved = json.loads(path.read_text())["runs"]
    assert set(saved) == {"4", "5"}, "the earlier run must survive the second write"


def test_previously_recorded_runs_are_retained(tmp_path):
    path = tmp_path / "failure_rate.json"
    M.save_results({"1": {"run": 1}, "2": {"run": 2}, "3": {"run": 3}}, path)
    runs = M.load_results(path)
    M.checkpoint(runs, {"run": 4, "status": "FINALIZED"}, path)
    saved = json.loads(path.read_text())["runs"]
    assert sorted(saved) == ["1", "2", "3", "4"]


def test_save_is_atomic_and_leaves_no_temp_files(tmp_path):
    path = tmp_path / "failure_rate.json"
    M.save_results({"1": {"run": 1}}, path)
    assert [p.name for p in tmp_path.iterdir()] == ["failure_rate.json"]


def test_load_of_a_corrupt_file_does_not_explode(tmp_path):
    path = tmp_path / "failure_rate.json"
    path.write_text("{ not json", encoding="utf-8")
    assert M.load_results(path) == {}


# --- state-read tolerance ----------------------------------------------------------------------

def test_failed_gen_call_read_records_null_and_error_instead_of_crashing():
    """A Bradbury gen_call outage must not terminate the experiment."""
    class Boom:
        pass

    def exploding_read(*_a, **_k):
        raise RuntimeError("gen_call failed (code=-32000): failed to get latest accepted transactions")

    original = M.gl_read
    M.gl_read = exploding_read
    try:
        value, err = M.safe_read(Boom(), Boom(), "0xaddr", "get_registry_count")
    finally:
        M.gl_read = original

    assert value is None
    assert "gen_call failed" in err


def test_successful_read_returns_value_and_no_error():
    original = M.gl_read
    M.gl_read = lambda *_a, **_k: 3
    try:
        value, err = M.safe_read(None, None, "0xaddr", "get_registry_count")
    finally:
        M.gl_read = original
    assert value == 3 and err is None
