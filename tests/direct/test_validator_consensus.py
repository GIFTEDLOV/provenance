"""
Validator-path tests — the consensus logic Stage 1 never touched.

Direct mode's `run_nondet` executes the LEADER closure and only CAPTURES the validator closure, so
the 16 Stage 1 tests never ran a single line of `validator_fn`. Everything about consensus was
therefore untested in CI and only observable on-chain. These tests close that hole using
`vm.run_validator()`, which feeds the leader's real result back into `validator_fn`.

The load-bearing test here is `test_validator_judges_pinned_evidence_without_refetching`: it wipes
every web mock BEFORE running the validator, so if the validator path ever re-derived the evidence
by fetching GitHub itself, it would raise MockNotFoundError (or be swallowed into a False vote) and
the test would fail. That is the regression guard for the divergence class of bug — a validator
that re-fetches sees different bytes than the leader and consensus never converges.
"""

from conftest import (
    CLONE_CODE,
    CLONE_README,
    ESCROW_CODE,
    ESCROW_README,
    ORACLE_CODE,
    ORACLE_README,
    clear_llm_mocks,
    clear_web_mocks,
    mock_repo,
    mock_verdict,
)

ESCROW_URL = "github.com/alice/escrow-bot"
ORACLE_URL = "github.com/dave/weather-oracle"
CLONE_URL = "github.com/bob/freelance-vault"


def _register_escrow(vm, contract):
    mock_repo(vm, "alice", "escrow-bot", description="Milestone escrow for freelance work",
              readme=ESCROW_README, files={"contracts/escrow.py": ESCROW_CODE})
    mock_verdict(vm, ESCROW_URL, verdict="ORIGINAL", score=40, title="MilestoneEscrow",
                 core_idea="Escrow that releases a freelance budget milestone by milestone.",
                 infrastructure="GenLayer intelligent contract with an LLM acceptance check.",
                 key_mechanics="Per-milestone release gated on an LLM reviewing the deliverable.",
                 reasoning="Registry is empty.")
    return contract.check_repo("https://github.com/alice/escrow-bot")


def _register_oracle(vm, contract):
    mock_repo(vm, "dave", "weather-oracle", description="Parametric crop insurance",
              readme=ORACLE_README, files={"contracts/oracle.py": ORACLE_CODE})
    mock_verdict(vm, ORACLE_URL, verdict="ORIGINAL", score=90, title="WeatherSettle",
                 core_idea="Parametric crop insurance settled from weather-station data.",
                 infrastructure="GenLayer contract reading public weather APIs.",
                 key_mechanics="Automatic payout below a rainfall threshold.",
                 reasoning="Nothing like the escrow project.")
    return contract.check_repo("https://github.com/dave/weather-oracle")


def _mock_clone_repo(vm):
    mock_repo(vm, "bob", "freelance-vault", description="Escrow for freelance contracts",
              readme=CLONE_README, files={"contracts/vault.py": CLONE_CODE})


# ---------------------------------------------------------------------------
# The regression guard: validators judge the leader's PINNED evidence, never their own fetch.
# ---------------------------------------------------------------------------

def test_validator_judges_pinned_evidence_without_refetching(direct_vm, provenance):
    """
    THE re-fetch guard. After the leader has run, every web mock is removed. The validator then
    re-judges. It can only succeed by reading the evidence out of the leader's RETURN VALUE:

      * if the validator fetched GitHub itself, the (now unmocked) request raises
        MockNotFoundError -> this test fails.
      * if the evidence had been left in a local variable inside the non-det block instead of
        being returned, the validator would have no evidence at all and would have to re-derive
        it -> same failure.

    Only "leader fetches once, RETURNS the bytes, validator judges the returned bytes" passes.
    """
    _register_escrow(direct_vm, provenance)
    _mock_clone_repo(direct_vm)
    mock_verdict(direct_vm, CLONE_URL, verdict="LIKELY_COPY", resembles_id="1", score=900,
                 title="FreelanceVault", core_idea="Milestone escrow, renamed.",
                 infrastructure="GenLayer contract with an LLM acceptance check.",
                 key_mechanics="release_stage is release_milestone.",
                 reasoning="Replicates project 1.")

    provenance.check_repo("https://github.com/bob/freelance-vault")

    # The leader has fetched. Take GitHub away entirely — the validator must not need it.
    clear_web_mocks(direct_vm)

    assert direct_vm.run_validator() is True


# ---------------------------------------------------------------------------
# What the validator agrees ON: the coarse signal, and only that.
# ---------------------------------------------------------------------------

def test_validator_ignores_score_and_reasoning_drift(direct_vm, provenance):
    """
    Same verdict tier and same most_resembles_id, but the validator's model returns a wildly
    different similarity_score and completely different prose. It must still AGREE — identical
    prompts drift 30-50 points between calls, and gating consensus on a number (or on free text)
    would hang the transaction.
    """
    _register_escrow(direct_vm, provenance)
    _mock_clone_repo(direct_vm)
    mock_verdict(direct_vm, CLONE_URL, verdict="LIKELY_COPY", resembles_id="1", score=900,
                 title="FreelanceVault", core_idea="Milestone escrow, renamed.",
                 infrastructure="GenLayer contract.", key_mechanics="Renamed methods.",
                 reasoning="Leader's prose: this replicates project 1 almost exactly.")

    provenance.check_repo("https://github.com/bob/freelance-vault")

    # The validator's model: same tier, same id — but a different score and different words.
    clear_llm_mocks(direct_vm)
    clear_web_mocks(direct_vm)
    mock_verdict(direct_vm, CLONE_URL, verdict="LIKELY_COPY", resembles_id="1", score=415,
                 title="Freelance Vault (bob)", core_idea="An escrow with staged payouts.",
                 infrastructure="A GenLayer smart contract, LLM-judged.",
                 key_mechanics="Stage-gated release of funds.",
                 reasoning="Validator's prose: substantially the same construction as entry 1, "
                           "though I would score the overlap lower.")

    assert direct_vm.run_validator() is True


def test_validator_disagrees_when_its_verdict_tier_differs(direct_vm, provenance):
    """A genuine divergence on the coarse signal must produce a DISAGREE, forcing rotation."""
    _register_escrow(direct_vm, provenance)
    _mock_clone_repo(direct_vm)
    mock_verdict(direct_vm, CLONE_URL, verdict="LIKELY_COPY", resembles_id="1", score=900,
                 title="FreelanceVault", core_idea="Milestone escrow, renamed.",
                 infrastructure="GenLayer contract.", key_mechanics="Renamed methods.",
                 reasoning="Leader says copy.")

    provenance.check_repo("https://github.com/bob/freelance-vault")

    clear_llm_mocks(direct_vm)
    clear_web_mocks(direct_vm)
    mock_verdict(direct_vm, CLONE_URL, verdict="DERIVATIVE", resembles_id="1", score=600,
                 title="FreelanceVault", core_idea="Milestone escrow with changes.",
                 infrastructure="GenLayer contract.", key_mechanics="Renamed methods.",
                 reasoning="Validator says derivative, not copy.")

    assert direct_vm.run_validator() is False


def test_validator_disagrees_when_it_names_a_different_project(direct_vm, provenance):
    """Same tier, different accused project. most_resembles_id is half the coarse signal, so this
    is a real disagreement, not a nuance to be smoothed over."""
    _register_escrow(direct_vm, provenance)
    _register_oracle(direct_vm, provenance)
    _mock_clone_repo(direct_vm)
    mock_verdict(direct_vm, CLONE_URL, verdict="LIKELY_COPY", resembles_id="1", score=900,
                 title="FreelanceVault", core_idea="Milestone escrow, renamed.",
                 infrastructure="GenLayer contract.", key_mechanics="Renamed methods.",
                 reasoning="Copies project 1.")

    provenance.check_repo("https://github.com/bob/freelance-vault")

    clear_llm_mocks(direct_vm)
    clear_web_mocks(direct_vm)
    mock_verdict(direct_vm, CLONE_URL, verdict="LIKELY_COPY", resembles_id="2", score=880,
                 title="FreelanceVault", core_idea="Milestone escrow, renamed.",
                 infrastructure="GenLayer contract.", key_mechanics="Renamed methods.",
                 reasoning="Copies project 2 instead.")

    assert direct_vm.run_validator() is False


def test_validator_rejects_an_unusable_leader_payload(direct_vm, provenance):
    """If the leader's return value will not parse, the validator disagrees and forces rotation
    rather than guessing."""
    _register_escrow(direct_vm, provenance)
    _mock_clone_repo(direct_vm)
    mock_verdict(direct_vm, CLONE_URL, verdict="LIKELY_COPY", resembles_id="1", score=900,
                 title="FreelanceVault", core_idea="Milestone escrow, renamed.",
                 infrastructure="GenLayer contract.", key_mechanics="Renamed methods.",
                 reasoning="Copies project 1.")

    provenance.check_repo("https://github.com/bob/freelance-vault")

    assert direct_vm.run_validator(leader_result="this is not the json you are looking for") is False


def test_validator_agrees_on_the_empty_registry_original_case(direct_vm, provenance):
    """The case that actually ran on Bradbury: empty registry, verdict forced to ORIGINAL by
    _coerce_judgment regardless of what the model said. Both sides coerce identically, so they
    agree — which is exactly why this case proves the plumbing, not the judgment."""
    mock_repo(direct_vm, "alice", "escrow-bot", description="Milestone escrow",
              readme=ESCROW_README, files={"contracts/escrow.py": ESCROW_CODE})
    mock_verdict(direct_vm, ESCROW_URL, verdict="ORIGINAL", score=40, title="MilestoneEscrow",
                 core_idea="Milestone escrow.", infrastructure="GenLayer contract.",
                 key_mechanics="Per-milestone release.", reasoning="Empty registry.")

    provenance.check_repo("https://github.com/alice/escrow-bot")

    # Even a validator whose model hallucinates a copy verdict coerces to ORIGINAL, because with
    # an empty registry there is no valid id for it to name.
    clear_llm_mocks(direct_vm)
    clear_web_mocks(direct_vm)
    mock_verdict(direct_vm, ESCROW_URL, verdict="LIKELY_COPY", resembles_id="7", score=999,
                 title="MilestoneEscrow", core_idea="Milestone escrow.",
                 infrastructure="GenLayer contract.", key_mechanics="Per-milestone release.",
                 reasoning="Hallucinated an accusation against a project that does not exist.")

    assert direct_vm.run_validator() is True
