"""
Golden fixture record for the validator-LLM probe.

The entire experiment depends on B, C and D sending the LEADER the byte-identical prompt. If the
prompt drifted between methods — or between runs — a difference in outcome could not be attributed
to validator architecture. This file pins the expected prompt identity so drift fails a test rather
than silently corrupting the comparison.

The canonical strings live in contract.py (it must be a single deployable file). This module holds
the golden hash of the prompt that contract.py builds, plus the fixture shape, so a change to the
contract's fixtures cannot pass unnoticed.

Regenerate with:
    pytest diagnostics/validator_llm_probe/tests -k byte_identical -s
"""

# sha256 of _build_leader_prompt() as of the deployed probe.
LEADER_PROMPT_SHA256 = "df097206698ab195f5858ec6e38a33b021d0790d1f7073daabd792591fcf28d6"
LEADER_PROMPT_CHARS = 13646

# Shape of the fixed inputs (no run number, timestamp, sender, tx id, block value or randomness).
EVIDENCE_BAND = (10000, 12000)      # target for the candidate evidence block
VALID_PROJECT_IDS = ["1"]           # the only ids a verdict may name
REGISTRY_PROJECTS = 1               # fixed one-project registry snapshot

# The four probe methods and their expected LLM work.
EXPECTED_LLM_CALLS = {
    "probe_noop_control":      {"leader": 0, "per_validator": 0},
    "probe_llm_leader_only":   {"leader": 1, "per_validator": 0},
    "probe_llm_rederive":      {"leader": 1, "per_validator": 1},   # independent re-derivation
    "probe_llm_noncomparative": {"leader": 1, "per_validator": 1},  # EqNonComparativeValidator
}
