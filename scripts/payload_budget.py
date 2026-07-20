"""
Per-transaction on-chain size budget for PROVENANCE check_repo.

Why this exists: GenLayer reconstructs a contract's state by batch-fetching ALL of its accepted
transactions from the consensus data contract. On Bradbury that batch reverts once the aggregate
return crosses ~100KB (measured: V2 read fine at 6 txns / ~96KB, reverted at 7). Every check_repo
write permanently adds its leader eq-output (the fetched evidence + judgment) to that batch, so the
per-transaction footprint decides how many checks a contract survives before its reads jam.

This module reproduces EXACTLY what a check_repo transaction records on-chain — the leader's
returned `json.dumps({"evidence": evidence, "judgment": judgment}, sort_keys=True)` — at the caps
currently declared in contracts/provenance.py, and reports the resulting per-tx size and the number
of checks that fits under the node cap. Run it before changing any cap or redeploying.
"""

import json
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CONTRACT = ROOT / "contracts" / "provenance.py"

# Empirically measured on Bradbury (diagnostics): structural per-tx overhead in a
# getLatestAcceptedTransactions row that is NOT the eq-output — addresses, 5 validator votes,
# receipt hashes, status fields, input calldata, storage proof. The control probe returned
# 45,728 bytes for 13 tiny-result txns => ~3.5KB/tx of non-evidence structure.
BASE_TX_OVERHEAD = 3500
# Conservative reference for the node's batch-read cap. Observed revert window: (96KB, ~109KB].
NODE_BATCH_CAP = 100_000

_TRUNC = "…[truncated]"  # what _clip appends; "…" is 3 bytes UTF-8


def _encoded_len(text: str) -> int:
    return len(json.dumps(text)) - 2


def load_caps() -> dict:
    """Parse the _MAX_* caps out of the contract source so this never drifts from the real values."""
    src = CONTRACT.read_text(encoding="utf-8")
    caps = {}
    for name in (
        "_MAX_README_CHARS", "_MAX_FILE_CHARS", "_MAX_CODE_FILES", "_MAX_DESCRIPTION_CHARS",
        "_MAX_TITLE_CHARS", "_MAX_IDEA_CHARS", "_MAX_INFRA_CHARS", "_MAX_MECHANICS_CHARS",
        "_MAX_REASONING_CHARS",
    ):
        m = re.search(rf"^{name}\s*=\s*(\d+)", src, re.MULTILINE)
        if not m:
            raise SystemExit(f"could not find {name} in {CONTRACT}")
        caps[name] = int(m.group(1))
    return caps


def _clipped(fill: str, limit: int) -> str:
    """
    Mirror contracts/provenance.py::_clip EXACTLY: cap on JSON-encoded bytes, not characters, so the
    measurement reflects the real on-chain footprint. `fill` is repeated well past the byte budget
    (worst case a control char costs 6 encoded bytes) and then clipped, so every profile — ASCII or
    adversarial — lands at ~`limit` encoded bytes, which is the whole point of the fix.
    """
    text = fill * (limit + 2)  # always exceeds `limit` encoded bytes, for any fill
    if _encoded_len(text) <= limit:
        return text
    budget = limit - _encoded_len(_TRUNC)
    lo, hi = 0, len(text)
    while lo < hi:
        mid = (lo + hi + 1) // 2
        if _encoded_len(text[:mid]) <= budget:
            lo = mid
        else:
            hi = mid - 1
    return text[:lo] + _TRUNC


def leader_result_bytes(caps: dict, fill: str) -> int:
    """
    The exact bytes a check_repo transaction records on-chain, with every capped field at its
    maximum and filled with `fill` (a 1-char or short string that models the content's escaping
    cost). Mirrors leader_fn's `json.dumps({...}, sort_keys=True)` — default separators, spaces.
    """
    evidence = {
        "repo": "some-owner/some-repository-name",
        "description": _clipped(fill, caps["_MAX_DESCRIPTION_CHARS"]),
        "language": "TypeScript",
        "readme": _clipped(fill, caps["_MAX_README_CHARS"]),
        "files": [
            {
                "path": f"packages/foundry/src/SomeContractNumber{i}.sol",
                "content": _clipped(fill, caps["_MAX_FILE_CHARS"]),
            }
            for i in range(caps["_MAX_CODE_FILES"])
        ],
    }
    judgment = {
        "title": _clipped(fill, caps["_MAX_TITLE_CHARS"]),
        "core_idea": _clipped(fill, caps["_MAX_IDEA_CHARS"]),
        "infrastructure": _clipped(fill, caps["_MAX_INFRA_CHARS"]),
        "key_mechanics": _clipped(fill, caps["_MAX_MECHANICS_CHARS"]),
        "verdict": "LIKELY_COPY",
        "similarity_score": 1000,
        "most_resembles_id": "999",
        "reasoning": _clipped(fill, caps["_MAX_REASONING_CHARS"]),
    }
    blob = json.dumps({"evidence": evidence, "judgment": judgment}, sort_keys=True)
    return len(blob.encode("utf-8"))


# Content profiles: `fill` is the per-character model of how the content escapes into JSON.
PROFILES = {
    "plain ASCII text":            "a",          # 1 byte, no escaping (unrealistic floor)
    "typical source (10% \\n)":    "aaaaaaaaa\n", # ~10% newlines => small escape inflation
    "adversarial newlines":        "\n",          # every char -> \n (2 bytes)
    "adversarial control chars":   "\x01",        # every char ->  (6 bytes) — griefing ceiling
}


def report() -> None:
    caps = load_caps()
    print("Caps (from contracts/provenance.py):")
    for k, v in caps.items():
        print(f"  {k:24} = {v}")
    print(f"\nNode batch cap ~{NODE_BATCH_CAP:,} bytes | structural base ~{BASE_TX_OVERHEAD:,} bytes/tx\n")
    print(f"{'content profile':30} {'eq-output':>10} {'per-tx':>9} {'checks<cap':>11}")
    print("-" * 64)
    for label, fill in PROFILES.items():
        eq = leader_result_bytes(caps, fill)
        per_tx = eq + BASE_TX_OVERHEAD
        checks = NODE_BATCH_CAP // per_tx
        print(f"{label:30} {eq:>9,}B {per_tx:>8,}B {checks:>11}")


if __name__ == "__main__":
    report()
