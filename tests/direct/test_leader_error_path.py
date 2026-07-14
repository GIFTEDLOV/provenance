"""
The leader-FAILURE path — previously dead code, never once executed.

Two defects made it unreachable, both now fixed:
  1. `run_nondet` sandboxed validator_fn, so our bool came back as `Return` while the leader's
     result was a `UserError`; the SDK's `type(answer) is not type(leaders_result)` guard then
     forced False and discarded our verdict entirely. Switched to `run_nondet_unsafe`, which uses
     the bool AS the vote. Proven in tests/sdk/test_run_nondet_matrix.py.
  2. `_handle_leader_error` read `leaders_res.data`; the pinned SDK's UserError exposes `.message`
     and has no `.data`, so it would have raised AttributeError anyway.

Direct mode calls validator_fn directly (it does not run the SDK wrapper), so these tests exercise
OUR policy. The wrapper's treatment of the returned bool is covered by the SDK matrix.
"""

import pytest

from conftest import ESCROW_CODE, ESCROW_README, mock_repo, mock_verdict

ESCROW_URL = "github.com/alice/escrow-bot"
API = "^https://api\\.github\\.com/repos/alice/escrow-bot$"

E_NOT_FOUND = "[EXTERNAL] Repository not found or private"
E_TRANSIENT = "[TRANSIENT] GitHub rate limit hit, retry"
E_LLM = "[LLM_ERROR] Unknown verdict: 'MAYBE'"
E_UNKNOWN = "something nobody classified"


def _submit_and_capture_validator(direct_vm, provenance):
    """Run a normal check so a validator closure is captured, then drive it with a leader error."""
    mock_repo(direct_vm, "alice", "escrow-bot", description="Milestone escrow",
              readme=ESCROW_README, files={"contracts/escrow.py": ESCROW_CODE})
    mock_verdict(direct_vm, ESCROW_URL, verdict="ORIGINAL", score=40, title="MilestoneEscrow",
                 core_idea="Milestone escrow.", infrastructure="GenLayer contract.",
                 key_mechanics="Per-milestone release.", reasoning="Empty registry.")
    provenance.check_repo("https://github.com/alice/escrow-bot")


def _mock_github_status(direct_vm, status):
    """Replace the repo-metadata endpoint so the VALIDATOR's own fetch fails a chosen way."""
    direct_vm._web_mocks.clear()
    direct_vm._web_mocks_hit.clear()
    direct_vm.mock_web(API, {"method": "GET", "status": status, "body": "{}"})


# 1 — deterministic 404, validator reproduces the same canonical message -> AGREE
def test_leader_404_and_validator_reproduces_same_error_agrees(direct_vm, provenance):
    _submit_and_capture_validator(direct_vm, provenance)
    _mock_github_status(direct_vm, 404)   # validator's own fetch also 404s

    vote = direct_vm.run_validator(leader_error=Exception(E_NOT_FOUND))
    assert vote is True, "both nodes independently see the same deterministic failure"


# 2 — leader says 404 but the validator fetches fine -> DISAGREE (rotate the leader)
def test_leader_404_but_validator_fetch_succeeds_disagrees(direct_vm, provenance):
    _submit_and_capture_validator(direct_vm, provenance)
    # web mocks left intact: the validator's fetch SUCCEEDS.

    vote = direct_vm.run_validator(leader_error=Exception(E_NOT_FOUND))
    assert vote is False, "the leader's deterministic failure is not reproducible -> rotate"


# 3 — transient on BOTH sides -> DISAGREE, by explicit policy
def test_leader_transient_and_validator_transient_disagrees_to_force_rotation(direct_vm, provenance):
    """
    POLICY (deliberate change). Agreeing on a leader error PROPAGATES it: run_nondet_unsafe returns
    unpack_result(leaders_result), which re-raises the UserError, so check_repo ends
    FINISHED_WITH_ERROR and nothing commits. Agreeing on "[TRANSIENT] ... retry" would therefore
    burn the transaction on a message that asks for a retry. Disagreeing instead rotates the leader
    (rotations_left was 3 on every live tx we observed), giving the work a fresh attempt WITHIN the
    same transaction. Rotation is GenLayer's retry mechanism; we use it.
    """
    _submit_and_capture_validator(direct_vm, provenance)
    _mock_github_status(direct_vm, 503)   # validator also sees a transient failure

    vote = direct_vm.run_validator(leader_error=Exception(E_TRANSIENT))
    assert vote is False


# 4 — leader transient, validator succeeds -> DISAGREE
def test_leader_transient_but_validator_succeeds_disagrees(direct_vm, provenance):
    _submit_and_capture_validator(direct_vm, provenance)

    vote = direct_vm.run_validator(leader_error=Exception(E_TRANSIENT))
    assert vote is False


# 5 — LLM error -> DISAGREE even if the validator's model also misbehaves
def test_leader_llm_error_always_disagrees(direct_vm, provenance):
    _submit_and_capture_validator(direct_vm, provenance)
    _mock_github_status(direct_vm, 404)   # even a matching deterministic fetch failure must not save it

    vote = direct_vm.run_validator(leader_error=Exception(E_LLM))
    assert vote is False, "a misbehaving model must force a different validator set"


# 6 — unrecognised error -> DISAGREE
def test_leader_unknown_error_disagrees(direct_vm, provenance):
    _submit_and_capture_validator(direct_vm, provenance)

    vote = direct_vm.run_validator(leader_error=Exception(E_UNKNOWN))
    assert vote is False


def test_empty_or_unclassifiable_leader_message_disagrees(direct_vm, provenance):
    _submit_and_capture_validator(direct_vm, provenance)

    vote = direct_vm.run_validator(leader_error=Exception(""))
    assert vote is False


# --- the success path is untouched by any of this ---------------------------------------------

def test_success_path_validator_still_independently_rejudges(direct_vm, provenance):
    """A successful leader result must still be re-judged by the validator's own LLM call, with no
    re-fetch — the guarantee from tests/direct/test_validator_consensus.py must survive the switch
    to run_nondet_unsafe."""
    _submit_and_capture_validator(direct_vm, provenance)
    direct_vm._web_mocks.clear()          # a re-fetching validator would now explode
    direct_vm._web_mocks_hit.clear()

    assert direct_vm.run_validator() is True
