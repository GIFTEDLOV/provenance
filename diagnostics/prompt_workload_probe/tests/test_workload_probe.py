"""
Pre-deployment audit of the prompt-workload probe.

The experiment only means anything if B, C and D differ in NOTHING but prompt workload. These tests
pin the prompt lengths and hashes, prove each method makes exactly one leader LLM call and zero
validator LLM calls, and prove D's prompt is byte-identical to the 13,646-char production prompt
already measured in the validator-LLM experiment (sha256 df097206…).
"""

import hashlib
import io
import json
import tokenize
from pathlib import Path

import pytest

PROBE_DIR = Path(__file__).resolve().parents[1]
PROBE = PROBE_DIR / "contract.py"
ROOT = PROBE_DIR.parents[1]
SRC = PROBE.read_text(encoding="utf-8")

# The exact production prompt hash, measured in diagnostics/validator_llm_probe/fixtures.py
FULL_PROMPT_SHA256 = "df097206698ab195f5858ec6e38a33b021d0790d1f7073daabd792591fcf28d6"
FULL_PROMPT_CHARS = 13646


def _code_only(src: str) -> str:
    return " ".join(t.string for t in tokenize.generate_tokens(io.StringIO(src).readline)
                    if t.type not in (tokenize.COMMENT, tokenize.STRING))


CODE = _code_only(SRC)

LEADER_JSON = json.dumps({
    "verdict": "ORIGINAL", "similarity_score": 200,
    "most_resembles_id": "", "reasoning": "different core idea",
})


@pytest.fixture
def probe(direct_vm, direct_deploy):
    return direct_deploy(str(PROBE))


@pytest.fixture
def seen(direct_vm, monkeypatch):
    """Every prompt the contract sends to an LLM."""
    prompts: list = []
    original = direct_vm._match_llm_mock

    def spy(prompt):
        prompts.append(prompt)
        return original(prompt)

    monkeypatch.setattr(direct_vm, "_match_llm_mock", spy)
    return prompts


def _mock_any_llm(vm):
    vm.mock_llm(r"(?s)originality adjudicator", LEADER_JSON)


# --- 1. inert ---------------------------------------------------------------------------------

def test_probe_has_no_storage_and_cannot_call_provenance():
    body = SRC.split("class PromptWorkloadProbe", 1)[1].split("def __init__", 1)[0]
    for decl in ("TreeMap[", "DynArray[", "Array["):
        assert decl not in body
    for forbidden in ("Provenance", "check_repo", "get_registry", "get_check",
                      "CallContract", "DeployContract", "contract_at", "PostMessage"):
        assert forbidden not in CODE
    for line in SRC.splitlines():
        if line.startswith(("import ", "from ")):
            assert "provenance" not in line.lower()


def test_all_methods_use_run_nondet_unsafe():
    assert CODE.count("run_nondet_unsafe") == 2   # probe_noop + the shared _run_llm helper
    assert "gl.vm.run_nondet(" not in SRC


# --- 9. no secrets / no tx-dependent data --------------------------------------------------------

def test_no_secrets_or_environment_values_in_fixtures():
    for f in ("PRIVATE_KEY", "mnemonic", "load_env", "0x", "environ"):
        assert f not in SRC


def test_no_timestamp_tx_sender_random_or_block_data():
    for f in ("gl.message", "message_raw", "datetime", "random", "sender_address",
              "urandom", "getrandbits", "_tx_epoch"):
        assert f not in CODE


# --- 2-3. exact LLM call counts -------------------------------------------------------------------

def test_noop_performs_zero_web_and_zero_llm(direct_vm, probe, seen):
    out = json.loads(probe.probe_noop())
    assert out == {"probe": "noop", "ok": True}
    assert len(seen) == 0
    assert len(direct_vm._web_mocks_hit) == 0


@pytest.mark.parametrize("method", ["probe_llm_tiny", "probe_llm_compact", "probe_llm_full"])
def test_each_llm_method_makes_exactly_one_leader_call_and_zero_validator_calls(
        direct_vm, probe, seen, method):
    _mock_any_llm(direct_vm)
    getattr(probe, method)()
    assert len(seen) == 1, "exactly one leader exec_prompt"

    seen.clear()
    assert direct_vm.run_validator() is True
    assert len(seen) == 0, "the validator must make NO LLM call"


def test_no_method_makes_a_web_call(direct_vm, probe):
    _mock_any_llm(direct_vm)
    for m in ("probe_noop", "probe_llm_tiny", "probe_llm_compact", "probe_llm_full"):
        getattr(probe, m)()
    assert len(direct_vm._web_mocks_hit) == 0


# --- 4. identical normalized schema ----------------------------------------------------------------

@pytest.mark.parametrize("method", ["probe_llm_tiny", "probe_llm_compact", "probe_llm_full"])
def test_every_llm_method_returns_the_same_normalized_schema(direct_vm, probe, method):
    _mock_any_llm(direct_vm)
    out = json.loads(getattr(probe, method)())
    assert set(out) == {"verdict", "most_resembles_id"}


# --- 5-6. prompt fixtures: lengths and hashes ------------------------------------------------------

def test_prompt_fixture_lengths_and_hashes(direct_vm, probe, seen):
    _mock_any_llm(direct_vm)
    lengths, hashes = {}, {}
    for name, method in (("tiny", "probe_llm_tiny"), ("compact", "probe_llm_compact"),
                         ("full", "probe_llm_full")):
        seen.clear()
        getattr(probe, method)()
        p = seen[0]
        lengths[name] = len(p)
        hashes[name] = hashlib.sha256(p.encode()).hexdigest()

    print("\nPROMPT FIXTURES")
    for n in ("tiny", "compact", "full"):
        print(f"  {n:<8} {lengths[n]:>6} chars  sha256={hashes[n]}")

    assert 500 <= lengths["tiny"] <= 1000, lengths["tiny"]
    assert 3000 <= lengths["compact"] <= 4000, lengths["compact"]
    assert lengths["full"] == FULL_PROMPT_CHARS, lengths["full"]

    # THE key assertion: D is byte-identical to the prompt already measured on Bradbury.
    assert hashes["full"] == FULL_PROMPT_SHA256, "full prompt must match the prior experiment"
    assert len({hashes["tiny"], hashes["compact"], hashes["full"]}) == 3, "all three must differ"


def test_prompts_are_stable_across_repeated_calls(direct_vm, probe, seen):
    """No run number, timestamp or randomness may leak into a prompt."""
    _mock_any_llm(direct_vm)
    for method in ("probe_llm_tiny", "probe_llm_compact", "probe_llm_full"):
        seen.clear()
        getattr(probe, method)()
        getattr(probe, method)()
        assert seen[0] == seen[1], method


# --- 7. same verdict set and allowed ids across all methods -------------------------------------------

def test_all_methods_share_the_verdict_set_and_allowed_ids(direct_vm, probe, seen):
    _mock_any_llm(direct_vm)
    for method in ("probe_llm_tiny", "probe_llm_compact", "probe_llm_full"):
        seen.clear()
        getattr(probe, method)()
        p = seen[0]
        for token in ("ORIGINAL", "DERIVATIVE", "LIKELY_COPY", "most_resembles_id", '"1"'):
            assert token in p, f"{method} missing {token}"


@pytest.mark.parametrize("method", ["probe_llm_tiny", "probe_llm_compact", "probe_llm_full"])
def test_invented_project_id_is_coerced_identically_in_every_method(direct_vm, probe, method):
    direct_vm.mock_llm(r"(?s)originality adjudicator", json.dumps({
        "verdict": "LIKELY_COPY", "similarity_score": 999,
        "most_resembles_id": "77", "reasoning": "hallucinated",
    }))
    out = json.loads(getattr(probe, method)())
    assert out == {"verdict": "ORIGINAL", "most_resembles_id": ""}


def test_validators_return_booleans_on_a_bad_leader_result(direct_vm, probe):
    _mock_any_llm(direct_vm)
    for method in ("probe_noop", "probe_llm_tiny", "probe_llm_compact", "probe_llm_full"):
        getattr(probe, method)()
        vote = direct_vm.run_validator(leader_result="not json")
        assert vote is False and isinstance(vote, bool), method


# --- 8. production untouched -------------------------------------------------------------------------

def test_production_files_unchanged():
    prod = (ROOT / "contracts" / "provenance.py").read_text(encoding="utf-8")
    assert "class Provenance" in prod and "run_nondet_unsafe" in prod
    dep = json.loads((ROOT / "deploy" / "deployment.json").read_text(encoding="utf-8"))
    # The invariant is that deploy/deployment.json describes PRODUCTION only -- never a probe.
    # (The address itself legitimately changes when the corrected contract is redeployed; v1 is
    # preserved under previous_deployments.)
    assert dep["contract_address"].startswith("0x") and len(dep["contract_address"]) == 42
    assert "probe" not in json.dumps(dep).lower()
    assert dep["chain_id"] == 4221


# --- 10. unknown status codes cannot crash the poller --------------------------------------------------

def test_unknown_status_code_does_not_crash_the_matrix_poller(monkeypatch):
    """genlayer_py maps status 0-13 and KeyErrors on anything else — status 14 crashed our last
    matrix mid-flight and lost the in-flight tx id. The new poller must survive that, report the
    code VERBATIM (never invent a name), and treat it as NON-terminal so polling continues."""
    import sys
    sys.path.insert(0, str(PROBE_DIR))
    import run_matrix as M

    class FakeRaw:
        status = 99

    def exploding(_self):
        raise KeyError("99")     # exactly how genlayer_py fails on an unknown status

    monkeypatch.setattr(M, "_ORIG_DECODE", exploding)

    decoded = M.tolerant_decode(FakeRaw())
    assert decoded["status_name"] == "UNKNOWN_STATUS_99"
    assert decoded["raw_status"] == 99
    assert decoded["status_name"] not in M.TERMINAL, "unknown codes must be NON-terminal"
