"""
Payload-budget regression: keep a check_repo transaction's on-chain footprint small enough that a
V3 contract survives a useful number of checks before GenLayer's state-read batch re-jams (~100KB).

This is the CI guard on the caps in contracts/provenance.py. It reads those caps from source and
recomputes the leader eq-output size, so a future cap bump that would silently shrink the check
budget fails here instead of on Bradbury. See scripts/payload_budget.py for the measurement and
diagnostics/BRADBURY_STATE_READ.md for why the ceiling exists.
"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "scripts"))

from payload_budget import (  # noqa: E402
    BASE_TX_OVERHEAD,
    NODE_BATCH_CAP,
    PROFILES,
    leader_result_bytes,
    load_caps,
)

# A typical repo's transaction must leave room for a useful number of checks. At ~11KB/tx this is
# ~9; we assert >= 8 so a cap creep that pushed us back toward the old ~6-check wall trips CI.
_MIN_CHECKS_TYPICAL = 8


def _per_tx(fill: str) -> int:
    return leader_result_bytes(load_caps(), fill) + BASE_TX_OVERHEAD


def test_typical_repo_leaves_room_for_at_least_eight_checks():
    per_tx = _per_tx(PROFILES["typical source (10% \\n)"])
    checks = NODE_BATCH_CAP // per_tx
    assert checks >= _MIN_CHECKS_TYPICAL, (
        f"typical per-tx {per_tx} bytes => only {checks} checks under the {NODE_BATCH_CAP} cap; "
        f"the caps in contracts/provenance.py have grown too large"
    )


def test_typical_eq_output_stays_in_the_single_digit_kb_range():
    """The leader eq-output alone (evidence + judgment) is what accumulates on-chain; keep it well
    under the node cap so several can coexist. Guards the raw payload independent of the base est."""
    eq = leader_result_bytes(load_caps(), PROFILES["typical source (10% \\n)"])
    assert eq < 9_000, f"typical eq-output is {eq} bytes; trim the evidence/reasoning caps"


def test_adversarial_escaping_cannot_inflate_past_the_normal_budget():
    """
    THE griefing guard. _clip caps on JSON-ENCODED bytes, so control chars / escape sequences can no
    longer blow up a field's on-chain footprint. A repo stuffed with control chars (each ~6 encoded
    bytes) must now fit ~the SAME number of checks as ordinary content — not jam the contract in ~2,
    which is what a character-count cap allowed. We require the adversarial budget to be within one
    check of typical AND to clear the same floor.
    """
    typical = NODE_BATCH_CAP // _per_tx(PROFILES["typical source (10% \\n)"])
    adversarial = NODE_BATCH_CAP // _per_tx(PROFILES["adversarial control chars"])
    assert adversarial >= typical - 1, (
        f"adversarial content still inflates the payload: {adversarial} checks vs {typical} typical; "
        f"_clip must cap on encoded bytes, not characters"
    )
    assert adversarial >= _MIN_CHECKS_TYPICAL
