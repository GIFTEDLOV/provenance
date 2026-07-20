"""
V3 evidence hash — provenance without persisting the raw evidence.

The verdict record stores `sha256:<hex>` over the leader's fetched evidence, never the evidence
itself (that lives in the transaction's eq-output, already audited by the validators). These tests
assert the two properties that make the hash useful: it is STABLE for identical evidence (so it can
be recomputed and checked against the on-chain eq-output later) and it DISTINGUISHES different
evidence (so it actually pins what was judged).
"""

import hashlib
import json

from conftest import (
    ESCROW_CODE,
    ESCROW_README,
    ORACLE_CODE,
    ORACLE_README,
    mock_repo,
    mock_verdict,
)

ESCROW_URL = "github.com/alice/escrow-bot"
ORACLE_URL = "github.com/dave/weather-oracle"


def _leader_result(vm) -> dict:
    """The leader's returned {evidence, judgment}, captured by the direct VM for the validators."""
    stored = vm._captured_validators[0][0]
    raw = getattr(stored, "calldata", stored)  # gl.vm.Return(calldata=...) or the bare string
    return json.loads(raw)


def _mock_escrow(vm):
    mock_repo(vm, "alice", "escrow-bot", description="Milestone escrow for freelance work",
              readme=ESCROW_README, files={"contracts/escrow.py": ESCROW_CODE})
    mock_verdict(vm, ESCROW_URL, verdict="ORIGINAL", score=40, title="MilestoneEscrow",
                 core_idea="Escrow that releases a freelance budget milestone by milestone.",
                 infrastructure="GenLayer intelligent contract with an LLM acceptance check.",
                 key_mechanics="Per-milestone release gated on an LLM reviewing the deliverable.",
                 reasoning="Registry is empty.")


def test_stored_hash_is_exactly_the_sha256_of_the_judged_evidence(direct_vm, provenance):
    """The record's hash must be a reproducible digest of the SAME evidence the validators saw — the
    property that lets an auditor recompute it from the transaction's eq-output later. We take the
    leader's captured evidence, hash it the way the contract does, and require an exact match."""
    _mock_escrow(direct_vm)
    provenance.check_repo("https://github.com/alice/escrow-bot")

    evidence = _leader_result(direct_vm)["evidence"]
    canonical = json.dumps(evidence, sort_keys=True, separators=(",", ":"))
    expected = "sha256:" + hashlib.sha256(canonical.encode("utf-8")).hexdigest()

    assert provenance.get_check("1")["evidence_hash"] == expected


def _enc(s: str) -> int:
    return len(json.dumps(s)) - 2  # JSON-encoded byte length, as the contract measures it


def test_hostile_control_chars_are_byte_capped_in_the_leader_evidence(direct_vm, provenance):
    """
    End-to-end griefing guard on the CONTRACT (not just the leader_stages mirror). A repo stuffed
    with control chars — each six encoded bytes — must not inflate the transaction's on-chain
    eq-output: _clip caps every evidence field on ENCODED bytes, so the leader's evidence stays
    within budget even when the raw content would be ~6x larger under a character cap.
    """
    hostile = "\x01" * 20_000  # would be ~120KB of escapes if it ever reached the eq-output uncapped
    mock_repo(direct_vm, "mallory", "griefer", description="\x02" * 5_000,
              readme=hostile, files={"contracts/x.py": "\x03" * 20_000})
    mock_verdict(direct_vm, "github.com/mallory/griefer", verdict="ORIGINAL", score=0,
                 title="G", core_idea="c", infrastructure="i", key_mechanics="k", reasoning="r")

    provenance.check_repo("https://github.com/mallory/griefer")

    ev = _leader_result(direct_vm)["evidence"]
    assert _enc(ev["readme"]) <= 1500
    assert _enc(ev["description"]) <= 150
    for f in ev["files"]:
        assert _enc(f["content"]) <= 1200


def test_different_evidence_hashes_differently(direct_vm, provenance):
    """Two different repos must not collide — the hash has to actually identify the evidence."""
    _mock_escrow(direct_vm)
    mock_repo(direct_vm, "dave", "weather-oracle", description="Parametric crop insurance",
              readme=ORACLE_README, files={"contracts/oracle.py": ORACLE_CODE})
    mock_verdict(direct_vm, ORACLE_URL, verdict="ORIGINAL", score=90, title="WeatherSettle",
                 core_idea="Parametric crop insurance settled from weather-station data.",
                 infrastructure="GenLayer contract reading public weather APIs.",
                 key_mechanics="Automatic payout below a rainfall threshold.",
                 reasoning="Nothing like the escrow project.")

    provenance.check_repo("https://github.com/alice/escrow-bot")
    provenance.check_repo("https://github.com/dave/weather-oracle")

    h1 = provenance.get_check("1")["evidence_hash"]
    h2 = provenance.get_check("2")["evidence_hash"]
    assert h1 != h2
