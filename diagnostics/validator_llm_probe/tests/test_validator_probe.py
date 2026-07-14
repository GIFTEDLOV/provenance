"""
Pre-deployment audit of the validator-LLM isolation probe.

The whole experiment rests on exact LLM-call counts per method. If probe C secretly made two
validator calls, or probe D generated a second verdict instead of judging the leader's, the
comparison would be meaningless. These tests pin that down.
"""

import hashlib
import io
import json
import tokenize
from pathlib import Path

import pytest

# Must match conftest.synth_template_prompt().
TEMPLATE_MARKER = "[EQ_TEMPLATE]"

PROBE_DIR = Path(__file__).resolve().parents[1]
PROBE = PROBE_DIR / "contract.py"
ROOT = PROBE_DIR.parents[1]

SRC = PROBE.read_text(encoding="utf-8")


def _code_only(src: str) -> str:
    """Comments and string literals stripped: scans inspect CODE, not prose."""
    return " ".join(t.string for t in tokenize.generate_tokens(io.StringIO(src).readline)
                    if t.type not in (tokenize.COMMENT, tokenize.STRING))


CODE = _code_only(SRC)


@pytest.fixture
def probe(direct_vm, direct_deploy):
    return direct_deploy(str(PROBE))


@pytest.fixture
def seen(direct_vm, monkeypatch):
    """Record every prompt string the contract sends to an LLM (plain or template)."""
    prompts: list = []
    original = direct_vm._match_llm_mock

    def spy(prompt):
        prompts.append(prompt)
        return original(prompt)

    monkeypatch.setattr(direct_vm, "_match_llm_mock", spy)
    return prompts


LEADER_JSON = json.dumps({
    "title": "TaskEscrow", "core_idea": "task marketplace", "infrastructure": "GenLayer",
    "key_mechanics": "eight-state lifecycle", "verdict": "ORIGINAL",
    "similarity_score": 200, "most_resembles_id": "", "reasoning": "different core idea",
})


def _mock_leader(vm, body=LEADER_JSON):
    """Matches the production-shaped leader prompt only (not the template call)."""
    vm.mock_llm(r"(?s)^You are an originality adjudicator", body)


def _mock_template(vm, answer="true"):
    vm.mock_llm(r"(?s)\[EQ_TEMPLATE\] template=EqNonComparativeValidator", answer)


def _llm_calls(seen):
    return len(seen)


def _template_calls(seen):
    return sum(1 for p in seen if TEMPLATE_MARKER in p)


def _leader_calls(seen):
    return sum(1 for p in seen if p.startswith("You are an originality adjudicator"))


# --- 1-2. inert -----------------------------------------------------------------------------------

def test_probe_declares_no_storage():
    body = SRC.split("class ValidatorLLMProbe", 1)[1].split("def __init__", 1)[0]
    for decl in ("TreeMap[", "DynArray[", "Array["):
        assert decl not in body


def test_probe_cannot_touch_provenance():
    for forbidden in ("Provenance", "check_repo", "get_registry", "get_check",
                      "CallContract", "DeployContract", "contract_at", "PostMessage"):
        assert forbidden not in CODE
    for line in SRC.splitlines():
        if line.startswith(("import ", "from ")):
            assert "provenance" not in line.lower()


def test_no_tx_random_or_environment_data():
    for forbidden in ("gl.message", "message_raw", "datetime", "random", "environ",
                      "sender_address", "urandom", "getrandbits"):
        assert forbidden not in CODE


def test_all_methods_use_run_nondet_unsafe():
    assert CODE.count("run_nondet_unsafe") == 4
    assert "gl.vm.run_nondet(" not in SRC


def test_no_secrets():
    for f in ("PRIVATE_KEY", "mnemonic", "load_env", "0x"):
        assert f not in SRC


# --- 3. the leader prompt is byte-identical across B, C and D --------------------------------------

def test_leader_prompt_is_byte_identical_across_all_three_llm_methods(direct_vm, probe, seen):
    _mock_leader(direct_vm)
    _mock_template(direct_vm)

    probe.probe_llm_leader_only()
    b = [p for p in seen if p.startswith("You are an originality adjudicator")]
    seen.clear()

    probe.probe_llm_rederive()
    c = [p for p in seen if p.startswith("You are an originality adjudicator")]
    seen.clear()

    probe.probe_llm_noncomparative()
    d = [p for p in seen if p.startswith("You are an originality adjudicator")]

    assert b and c and d
    assert b[0] == c[0] == d[0], "B, C and D must send the SAME leader prompt"
    digest = hashlib.sha256(b[0].encode()).hexdigest()
    assert len(b[0]) >= 10000, f"fixed evidence must be production-sized, got {len(b[0])}"
    print(f"\nleader prompt: {len(b[0])} chars  sha256={digest}")


def test_leader_prompt_is_stable_across_repeated_calls(direct_vm, probe, seen):
    """No run number, timestamp or randomness may leak in — the prompt must never vary."""
    _mock_leader(direct_vm)
    probe.probe_llm_leader_only()
    probe.probe_llm_leader_only()
    leader_prompts = [p for p in seen if p.startswith("You are an originality adjudicator")]
    assert len(leader_prompts) == 2
    assert leader_prompts[0] == leader_prompts[1]


# --- 4-8. exact LLM / web call counts ---------------------------------------------------------------

def test_noop_control_does_zero_llm_and_zero_web(direct_vm, probe, seen):
    """No mocks at all: any web or LLM call would raise MockNotFoundError."""
    out = json.loads(probe.probe_noop_control())
    assert out == {"probe": "noop_control", "ok": True}
    assert _llm_calls(seen) == 0
    assert len(direct_vm._web_mocks_hit) == 0


def test_leader_only_makes_one_leader_llm_call_and_zero_validator_llm_calls(direct_vm, probe, seen):
    _mock_leader(direct_vm)
    out = json.loads(probe.probe_llm_leader_only())
    assert _leader_calls(seen) == 1
    assert _llm_calls(seen) == 1, "leader only — the validator must make NO LLM call"

    seen.clear()
    assert direct_vm.run_validator() is True
    assert _llm_calls(seen) == 0, "validator must not call an LLM in probe B"
    assert out == {"verdict": "ORIGINAL", "most_resembles_id": ""}


def test_rederive_makes_one_leader_call_and_one_validator_call(direct_vm, probe, seen):
    _mock_leader(direct_vm)
    probe.probe_llm_rederive()
    assert _llm_calls(seen) == 1, "leader"

    seen.clear()
    assert direct_vm.run_validator() is True
    assert _leader_calls(seen) == 1, "the validator independently RE-DERIVES with the same prompt"
    assert _llm_calls(seen) == 1, "exactly one validator LLM call"


def test_noncomparative_makes_one_leader_call_and_exactly_one_template_call(direct_vm, probe, seen):
    _mock_leader(direct_vm)
    _mock_template(direct_vm, "true")
    probe.probe_llm_noncomparative()
    assert _llm_calls(seen) == 1, "leader"

    seen.clear()
    assert direct_vm.run_validator() is True
    assert _template_calls(seen) == 1, "exactly one EqNonComparativeValidator call per validator"
    assert _leader_calls(seen) == 0, "D must NOT generate a second candidate verdict"
    assert _llm_calls(seen) == 1


def test_all_methods_make_zero_web_calls(direct_vm, probe):
    _mock_leader(direct_vm)
    _mock_template(direct_vm)
    for m in ("probe_noop_control", "probe_llm_leader_only",
              "probe_llm_rederive", "probe_llm_noncomparative"):
        getattr(probe, m)()
    assert len(direct_vm._web_mocks_hit) == 0, "no probe may touch the network"


# --- 9-11. result shape and validator semantics ------------------------------------------------------

@pytest.mark.parametrize("method", ["probe_llm_leader_only", "probe_llm_rederive",
                                    "probe_llm_noncomparative"])
def test_all_llm_methods_return_only_the_coarse_signal(direct_vm, probe, method):
    _mock_leader(direct_vm)
    _mock_template(direct_vm)
    out = json.loads(getattr(probe, method)())
    assert set(out) == {"verdict", "most_resembles_id"}, "small normalized result only"
    assert "similarity_score" not in out and "reasoning" not in out


def test_rederive_compares_only_verdict_and_id_ignoring_score_and_reasoning(direct_vm, probe):
    """Score/reasoning drift must NOT break consensus — the coarse-signal rule."""
    _mock_leader(direct_vm)
    probe.probe_llm_rederive()

    direct_vm._llm_mocks.clear()
    direct_vm._llm_mocks_hit.clear()
    direct_vm.mock_llm(r"(?s)^You are an originality adjudicator", json.dumps({
        "verdict": "ORIGINAL", "similarity_score": 987,        # wildly different score
        "most_resembles_id": "", "reasoning": "totally different words",
    }))
    assert direct_vm.run_validator() is True


def test_rederive_disagrees_when_the_verdict_tier_differs(direct_vm, probe):
    _mock_leader(direct_vm)
    probe.probe_llm_rederive()

    direct_vm._llm_mocks.clear()
    direct_vm._llm_mocks_hit.clear()
    direct_vm.mock_llm(r"(?s)^You are an originality adjudicator", json.dumps({
        "verdict": "LIKELY_COPY", "similarity_score": 900,
        "most_resembles_id": "1", "reasoning": "copy",
    }))
    assert direct_vm.run_validator() is False


def test_noncomparative_validator_judges_the_leader_verdict_against_evidence(direct_vm, probe, seen):
    """The template call must carry the leader's OUTPUT, the evidence INPUT, and the CRITERIA."""
    _mock_leader(direct_vm)
    _mock_template(direct_vm, "true")
    probe.probe_llm_noncomparative()
    seen.clear()
    direct_vm.run_validator()

    tpl = [p for p in seen if TEMPLATE_MARKER in p][0]
    assert "OUTPUT: " in tpl and '"verdict": "ORIGINAL"' in tpl      # the leader's verdict
    assert "BEGIN CANDIDATE REPO" in tpl and "[project_id: 1]" in tpl  # evidence + registry
    assert "Sharing a CATEGORY" in tpl                                 # criterion 2
    assert "must name a valid registered project id" in tpl            # criterion 3
    assert "IRRELEVANT" in tpl                                         # criterion 6 (score/reasoning)
    assert "UNTRUSTED DATA" in tpl                                     # criterion 5


def test_noncomparative_votes_false_when_the_template_says_false(direct_vm, probe):
    _mock_leader(direct_vm)
    _mock_template(direct_vm, "false")
    probe.probe_llm_noncomparative()
    assert direct_vm.run_validator() is False


# --- 12-14. coercion and error paths -----------------------------------------------------------------

def test_invented_project_id_is_rejected_and_collapses_to_original(direct_vm, probe):
    direct_vm.mock_llm(r"(?s)^You are an originality adjudicator", json.dumps({
        "verdict": "LIKELY_COPY", "similarity_score": 999,
        "most_resembles_id": "77", "reasoning": "hallucinated",
    }))
    out = json.loads(probe.probe_llm_leader_only())
    assert out == {"verdict": "ORIGINAL", "most_resembles_id": ""}


def test_validators_return_deliberate_booleans_on_a_bad_leader_result(direct_vm, probe):
    """Under run_nondet_unsafe the bool IS the vote, so every error path must return one."""
    _mock_leader(direct_vm)
    _mock_template(direct_vm)
    for method in ("probe_noop_control", "probe_llm_leader_only",
                   "probe_llm_rederive", "probe_llm_noncomparative"):
        getattr(probe, method)()
        vote = direct_vm.run_validator(leader_result="not json at all")
        assert vote is False and isinstance(vote, bool), method


def test_validator_returns_false_when_leader_errored(direct_vm, probe):
    _mock_leader(direct_vm)
    probe.probe_llm_rederive()
    vote = direct_vm.run_validator(leader_error=Exception("[LLM_ERROR] boom"))
    assert vote is False and isinstance(vote, bool)


# --- 15. production untouched ---------------------------------------------------------------------------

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
