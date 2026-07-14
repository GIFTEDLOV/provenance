"""
Retry-policy state machine. Offline, pure — no chain, no network.

The failure mode this guards against is a double registration: a retry fired while an earlier
attempt was still alive, or after it had already committed. Every "must not retry" case below is a
bug we would otherwise ship.
"""

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "scripts"))

from retry_policy import should_retry  # noqa: E402


def D(**kw):
    base = dict(status="LEADER_TIMEOUT", committed=False, stored_check_exists=False)
    base.update(kw)
    return should_retry(**base)


# --- RETRYABLE: genuine terminal failure, nothing committed --------------------------------------

@pytest.mark.parametrize("status", ["LEADER_TIMEOUT", "VALIDATORS_TIMEOUT",
                                    "UNDETERMINED", "CANCELED"])
def test_terminal_failure_with_nothing_committed_is_retryable(status):
    d = D(status=status)
    assert d.retry is True
    assert d.category == "retryable_terminal"


def test_transient_leader_error_with_nothing_committed_is_retryable():
    d = D(status="UNDETERMINED",
          leader_error_message="[TRANSIENT] GitHub rate limit hit, retry")
    assert d.retry is True
    assert d.category == "transient_leader_error"


def test_llm_leader_error_with_nothing_committed_is_retryable():
    d = D(status="UNDETERMINED", leader_error_message="[LLM_ERROR] Unknown verdict: 'MAYBE'")
    assert d.retry is True


# --- NOT RETRYABLE: it committed ------------------------------------------------------------------

@pytest.mark.parametrize("status", ["ACCEPTED", "FINALIZED"])
def test_committed_transaction_is_never_retried(status):
    d = D(status=status, committed=True, stored_check_exists=True)
    assert d.retry is False
    assert d.category == "already_committed"


def test_a_stored_check_blocks_retry_even_if_status_looks_like_failure():
    """get_check_by_url found a verdict: the work is done. A retry would be a duplicate."""
    d = D(status="LEADER_TIMEOUT", stored_check_exists=True)
    assert d.retry is False
    assert d.category == "already_committed"


# --- NOT RETRYABLE: the transaction is still alive (the double-registration risk) --------------------

@pytest.mark.parametrize("status", ["PENDING", "PROPOSING", "COMMITTING", "REVEALING",
                                    "READY_TO_FINALIZE", "APPEAL_COMMITTING", "APPEAL_REVEALING"])
def test_a_live_transaction_is_never_retried(status):
    d = D(status=status)
    assert d.retry is False
    assert d.category == "not_terminal"


def test_an_unresolved_earlier_attempt_blocks_everything():
    d = D(status="LEADER_TIMEOUT", other_attempt_unresolved=True)
    assert d.retry is False
    assert d.category == "unresolved_attempt"


# --- NOT RETRYABLE: OUR failure, not the chain's ------------------------------------------------------

def test_local_http_timeout_with_unknown_tx_state_does_not_authorise_a_retry():
    """The tx may well be mid-flight. Recover its real state from chain first."""
    d = should_retry(status=None, committed=False, stored_check_exists=False,
                     local_error="ReadTimeout: rpc-bradbury.genlayer.com")
    assert d.retry is False
    assert d.category == "unresolved_local_error"


def test_sdk_polling_exception_does_not_authorise_a_retry():
    d = should_retry(status=None, committed=False, stored_check_exists=False,
                     local_error="KeyError: '14'")
    assert d.retry is False
    assert d.retry is not True


def test_unknown_status_code_is_not_terminal_and_does_not_authorise_a_retry():
    """Bradbury returned status 14; the pinned SDK cannot name it. Unknown != failed."""
    d = D(status="UNKNOWN_STATUS_14")
    assert d.retry is False
    assert d.category == "unresolved"


def test_completely_unknown_state_does_not_authorise_a_retry():
    d = should_retry(status=None, committed=False, stored_check_exists=False)
    assert d.retry is False


# --- NOT RETRYABLE: deterministic business errors ------------------------------------------------------

@pytest.mark.parametrize("msg", [
    "[EXPECTED] URL must be github.com/<owner>/<repo>",
    "[EXPECTED] Repo has no README or recognizable source files to judge",
    "[EXTERNAL] Repository not found or private",
    "[EXTERNAL] GitHub returned 451",
])
def test_deterministic_errors_are_not_retried(msg):
    d = D(status="UNDETERMINED", leader_error_message=msg)
    assert d.retry is False
    assert d.category == "deterministic_error"


# --- attempt budget ---------------------------------------------------------------------------------------

def test_attempt_budget_is_enforced():
    assert D(attempts_made=1, max_attempts=3).retry is True
    assert D(attempts_made=2, max_attempts=3).retry is True
    d = D(attempts_made=3, max_attempts=3)
    assert d.retry is False
    assert d.category == "budget_exhausted"


def test_budget_also_caps_transient_leader_errors():
    d = D(status="UNDETERMINED", attempts_made=3, max_attempts=3,
          leader_error_message="[TRANSIENT] GitHub temporarily unavailable (503)")
    assert d.retry is False
    assert d.category == "budget_exhausted"


# --- the composite guard ------------------------------------------------------------------------------------

def test_all_four_conditions_must_hold_for_a_retry():
    ok = dict(status="LEADER_TIMEOUT", committed=False, stored_check_exists=False,
              other_attempt_unresolved=False)
    assert should_retry(**ok).retry is True

    for broken in (
        {"status": "COMMITTING"},              # (1) not terminal
        {"committed": True},                   # (2) it committed
        {"stored_check_exists": True},         # (3) a check is stored
        {"other_attempt_unresolved": True},    # (4) an earlier attempt is unresolved
    ):
        assert should_retry(**{**ok, **broken}).retry is False, broken


# --- stored-check decoding: "absent" vs "unknown" ------------------------------------------------

def test_user_error_bytes_decode_to_no_check_meaning_absent():
    """gen_call returns a contract UserError as raw ReturnData bytes. Decoding it is what lets us
    distinguish 'definitely no check stored' (submit is safe) from 'read failed' (must not submit)."""
    sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "scripts"))
    from reliability_run import _decode_user_error

    raw = ("execution failed: &genvm.VMResult{Kind:0x1, ReturnData:[]uint8{"
           + ", ".join(hex(b) for b in b"..data\x8c\x02[EXPECTED] No check for this repo")
           + "}}")
    assert "No check for this repo" in _decode_user_error(raw)


def test_a_node_read_outage_does_not_decode_as_absent():
    """'failed to get contract state' carries no ReturnData: it means UNKNOWN, never 'absent'."""
    from reliability_run import _decode_user_error
    outage = ("GenLayerError: gen_call failed (code=-32000): execution failed: failed to get "
              "contract state: getting latest accepted transaction")
    assert _decode_user_error(outage) == ""
    assert "No check for this repo" not in _decode_user_error(outage)
