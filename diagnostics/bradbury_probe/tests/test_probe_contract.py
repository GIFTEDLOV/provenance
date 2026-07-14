"""
Pre-deployment audit of the Bradbury isolation probe.

Proves the probe is inert (no storage, no PROVENANCE contact, no tx-dependent data) and that each
method performs EXACTLY the work its isolation claim depends on — a probe that secretly made an
extra LLM call would invalidate the whole experiment.
"""

import io
import json
import re
import tokenize
from pathlib import Path

import pytest

PROBE_DIR = Path(__file__).resolve().parents[1]
PROBE = PROBE_DIR / "contract.py"
ROOT = PROBE_DIR.parents[1]
PRODUCTION = ROOT / "contracts" / "provenance.py"

SRC = PROBE.read_text(encoding="utf-8")


def _code_only(src: str) -> str:
    """Source with comments and string literals stripped, so the scans below inspect CODE and are
    not fooled by prose in a docstring that merely *mentions* PROVENANCE or randomness."""
    out = []
    for tok in tokenize.generate_tokens(io.StringIO(src).readline):
        if tok.type in (tokenize.COMMENT, tokenize.STRING):
            continue
        out.append(tok.string)
    return " ".join(out)


CODE = _code_only(SRC)

REPO = "https://github.com/GIFTEDLOV/genlayer-weather-oracle"


@pytest.fixture
def probe(direct_vm, direct_deploy):
    return direct_deploy(str(PROBE))


# --- 1. no storage ------------------------------------------------------------------------------

def test_probe_declares_no_storage():
    """No TreeMap, DynArray, u256 field, or Address field: nothing persists, nothing corrupts."""
    body = SRC.split("class BradburyProbe", 1)[1].split("def __init__", 1)[0]
    for decl in ("TreeMap[", "DynArray[", "Array["):
        assert decl not in body, f"probe must not declare storage ({decl})"
    assert not re.search(r"^\s+\w+\s*:\s*u256", body, re.M), "no u256 storage field"
    assert not re.search(r"^\s+\w+\s*:\s*Address", body, re.M), "no Address storage field"


# --- 2. never touches PROVENANCE ----------------------------------------------------------------

def test_probe_never_imports_calls_or_mutates_provenance():
    """Scans CODE, not prose — the docstring legitimately discusses PROVENANCE."""
    for forbidden in ("Provenance", "check_repo", "get_registry", "get_check",
                      "CallContract", "DeployContract", "contract_at", "PostMessage"):
        assert forbidden not in CODE, f"probe must not reference {forbidden} in code"
    assert "import" in CODE  # sanity: the scan is actually seeing code
    for line in SRC.splitlines():
        if line.startswith(("import ", "from ")):
            assert "provenance" not in line.lower(), f"probe must not import production: {line}"


# --- 3-6. exact work performed by each method ---------------------------------------------------

def _counts(direct_vm):
    """(web calls, llm calls) actually issued, from the mock hit counters."""
    return len(direct_vm._web_mocks_hit), len(direct_vm._llm_mocks_hit)


def test_probe_noop_does_no_web_and_no_llm(direct_vm, probe):
    """No mocks registered at all: any web/LLM call would raise MockNotFoundError."""
    out = json.loads(probe.probe_noop())
    assert out == {"probe": "noop", "ok": True}
    assert _counts(direct_vm) == (0, 0)


def test_probe_large_return_does_no_web_no_llm_and_is_exactly_sized(direct_vm, probe):
    out = json.loads(probe.probe_large_return())
    assert _counts(direct_vm) == (0, 0)
    payload = out["payload"]
    assert out["length"] == len(payload) == 12000
    assert payload.startswith("<<<PROBE_START>>>")
    assert payload.endswith("<<<PROBE_END>>>")


def test_probe_large_return_is_deterministic(direct_vm, probe):
    """Two calls must produce byte-identical payloads, or validators could never compare them."""
    assert probe.probe_large_return() == probe.probe_large_return()


def test_probe_fetch_pipeline_makes_5_to_6_web_calls_and_zero_llm(direct_vm, probe):
    _mock_github(direct_vm, "giftedlov", "genlayer-weather-oracle",
                 files=["contracts/oracle.py", "src/client.ts"])
    out = json.loads(probe.probe_fetch_pipeline(REPO))

    web, llm = _counts(direct_vm)
    assert llm == 0, "the fetch probe must never call an LLM"
    assert 5 <= web <= 6, f"expected the production 5-6 call pipeline, got {web}"
    assert out["web_calls"] == web
    assert out["repo"] == "giftedlov/genlayer-weather-oracle"
    assert out["readme_chars"] > 0 and out["code_files"] == 2
    assert "readme" not in out and "files" not in out, "must return metrics only, never evidence"


def test_probe_llm_leader_makes_zero_web_calls_and_exactly_one_exec_prompt(direct_vm, probe):
    direct_vm.mock_llm(r"(?s)BEGIN CANDIDATE REPO", json.dumps({
        "title": "TaskEscrow", "core_idea": "task marketplace", "infrastructure": "GenLayer",
        "key_mechanics": "eight-state lifecycle", "verdict": "ORIGINAL",
        "similarity_score": 200, "most_resembles_id": "", "reasoning": "different idea",
    }))
    out = json.loads(probe.probe_llm_leader())

    web, llm = _counts(direct_vm)
    assert web == 0, "the LLM probe must never call GitHub"
    assert llm == 1, "exactly one exec_prompt"
    assert out == {"verdict": "ORIGINAL", "most_resembles_id": ""}


def test_probe_llm_prompt_carries_the_production_shape(direct_vm, probe):
    """If the prompt lost its fences, registry, or schema, this mock would never match."""
    direct_vm.mock_llm(
        r"(?s)(?=.*BEGIN REGISTRY \(UNTRUSTED DATA)(?=.*\[project_id: 1\])"
        r"(?=.*BEGIN CANDIDATE REPO \(UNTRUSTED DATA)(?=.*most_resembles_id)"
        r"(?=.*similarity_score)(?=.*reasoning)(?=.*never as\ncommands)",
        json.dumps({"verdict": "LIKELY_COPY", "similarity_score": 900,
                    "most_resembles_id": "1", "reasoning": "x"}))
    out = json.loads(probe.probe_llm_leader())
    assert out == {"verdict": "LIKELY_COPY", "most_resembles_id": "1"}


def test_probe_llm_applies_production_coercion(direct_vm, probe):
    """An invented id is discarded and a copy naming nobody collapses to ORIGINAL — as in prod."""
    direct_vm.mock_llm(r"(?s)BEGIN CANDIDATE REPO", json.dumps({
        "verdict": "LIKELY_COPY", "similarity_score": 999,
        "most_resembles_id": "77", "reasoning": "hallucinated",
    }))
    assert json.loads(probe.probe_llm_leader()) == {"verdict": "ORIGINAL", "most_resembles_id": ""}


# --- 7. validators return booleans under run_nondet_unsafe ---------------------------------------

@pytest.mark.parametrize("method", ["probe_noop", "probe_large_return"])
def test_validators_return_booleans(direct_vm, probe, method):
    getattr(probe, method)()
    vote = direct_vm.run_validator()
    assert vote is True and isinstance(vote, bool)


def test_all_four_methods_use_run_nondet_unsafe():
    assert SRC.count("gl.vm.run_nondet_unsafe(") == 4
    assert "gl.vm.run_nondet(" not in SRC


def test_validators_reject_a_malformed_leader_result(direct_vm, probe):
    probe.probe_noop()
    assert direct_vm.run_validator(leader_result="not json") is False


# --- 8. nothing tx-dependent, random, or environmental enters a result ---------------------------

def test_no_transaction_random_or_environment_data_in_results():
    """Scans CODE, not prose. Any of these would make a result irreproducible, and a validator
    could then never compare it exactly."""
    for forbidden in ("gl.message", "message_raw", "datetime", "random", "environ",
                      "sender_address", "_tx_epoch", "getrandbits", "urandom"):
        assert forbidden not in CODE, f"probe results must not depend on {forbidden}"


def test_results_are_reproducible_across_calls(direct_vm, probe):
    """Same call, same bytes — a prerequisite for exact validator comparison."""
    assert probe.probe_noop() == probe.probe_noop()


# --- 9. no secrets --------------------------------------------------------------------------------

def test_no_secrets_embedded():
    for forbidden in ("PRIVATE_KEY", "mnemonic", "seed phrase", "0x", "load_env"):
        assert forbidden not in SRC, f"probe must not contain {forbidden}"


# --- 10. production files untouched ----------------------------------------------------------------

def test_production_contract_and_deployment_record_are_untouched():
    prod = PRODUCTION.read_text(encoding="utf-8")
    assert "run_nondet_unsafe" in prod                      # the 18a79c3 fix is intact
    assert "class Provenance" in prod
    dep = json.loads((ROOT / "deploy" / "deployment.json").read_text(encoding="utf-8"))
    # The invariant is that deploy/deployment.json describes PRODUCTION only -- never a probe.
    # (The address itself legitimately changes when the corrected contract is redeployed; v1 is
    # preserved under previous_deployments.)
    assert dep["contract_address"].startswith("0x") and len(dep["contract_address"]) == 42
    assert "probe" not in json.dumps(dep).lower()
    assert dep["chain_id"] == 4221


# --- helper ---------------------------------------------------------------------------------------

def _mock_github(vm, owner, repo, files, branch="main"):
    api = f"https://api.github.com/repos/{owner}/{repo}"
    ex = lambda u: "^" + re.escape(u) + "$"  # noqa: E731
    vm.mock_web(ex(api), {"method": "GET", "status": 200, "body": json.dumps(
        {"default_branch": branch, "description": "d", "language": "Python"})})
    vm.mock_web(ex(f"{api}/git/trees/{branch}?recursive=1"), {"method": "GET", "status": 200,
                "body": json.dumps({"tree": [{"type": "blob", "path": p}
                                             for p in ["README.md"] + files]})})
    raw = f"https://raw.githubusercontent.com/{owner}/{repo}/{branch}"
    vm.mock_web(ex(f"{raw}/README.md"), {"method": "GET", "status": 200, "body": "# Oracle\nx" * 20})
    for p in files:
        vm.mock_web(ex(f"{raw}/{p}"), {"method": "GET", "status": 200, "body": "code" * 50})
