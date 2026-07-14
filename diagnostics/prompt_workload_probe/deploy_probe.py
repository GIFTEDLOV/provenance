"""
Deploy the PROMPT-WORKLOAD isolation probe to Bradbury.

Writes diagnostics/prompt_workload_probe/deployment.json. NEVER touches deploy/deployment.json, which
belongs exclusively to the production PROVENANCE contract.
"""

import json
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "scripts"))

import genlayer_py.contracts.actions as A  # noqa: E402
from gl import connect  # noqa: E402  (reads .env; never prints the key)

HERE = Path(__file__).resolve().parent
CONTRACT = HERE / "contract.py"
OUT = HERE / "deployment.json"

TERMINAL = ("ACCEPTED", "FINALIZED", "UNDETERMINED", "CANCELED",
            "LEADER_TIMEOUT", "VALIDATORS_TIMEOUT")

# genlayer_py sets gas to the raw eth_estimateGas result with zero headroom
# (contracts/actions.py:309) and the tx reverts at inclusion. Give it 3x.
_orig = A._prepare_transaction


def _buffered(self, sender, recipient, data, value=0):
    tx = _orig(self=self, sender=sender, recipient=recipient, data=data, value=value)
    est = int(tx["gas"], 16) if isinstance(tx["gas"], str) else int(tx["gas"])
    tx["gas"] = hex(est * 3)
    print(f"[gas] estimate={est} -> limit={est * 3} (3x headroom)")
    return tx


A._prepare_transaction = _buffered


def _fixtures() -> dict:
    """Prompt char counts + sha256, computed from the contract source itself."""
    import hashlib, importlib.util
    spec = importlib.util.spec_from_file_location("_pw_contract_fixtures", CONTRACT)
    # The contract imports genlayer, which is unavailable off-chain; recompute via the test suite
    # instead. These values are asserted in tests/test_workload_probe.py.
    return json.loads((HERE / "fixtures.json").read_text(encoding="utf-8"))


def main() -> int:
    client, acct = connect()
    code = CONTRACT.read_text(encoding="utf-8")
    print(f"deploying probe ({len(code)} bytes) from {acct.address}")

    tx_id = client.deploy_contract(code=code, args=[])
    tx_id = tx_id if isinstance(tx_id, str) else tx_id.hex()   # already the GenLayer tx id
    print(f"GenLayer tx: {tx_id}")

    address = None
    for _ in range(80):
        tx = client.get_transaction(transaction_hash=tx_id)
        status = tx.get("status_name")
        if status in TERMINAL:
            rnd = tx.get("last_round") or {}
            print(f"status : {status} / {tx.get('result_name')}")
            print(f"votes  : {rnd.get('validator_votes_name')}")
            address = tx.get("recipient")
            if status not in ("ACCEPTED", "FINALIZED"):
                print("DEPLOY DID NOT REACH CONSENSUS — not writing deployment.json")
                return 1
            break
        time.sleep(10)
    else:
        print(f"no terminal state; tx id preserved: {tx_id}")
        return 1

    if not address or int(address, 16) == 0:
        print(f"no probe address in tx; raw recipient={address!r}")
        return 1

    OUT.write_text(json.dumps({
        "note": "PROMPT-WORKLOAD DIAGNOSTIC PROBE ONLY. Not the production contract. "
                "Production lives in deploy/deployment.json and is untouched.",
        "network": "testnet_bradbury",
        "chain_id": 4221,
        "rpc": "https://rpc-bradbury.genlayer.com",
        "probe_address": address,
        "deploy_tx": tx_id,
        "deployer": acct.address,
        "prompt_fixtures": _fixtures(),
    }, indent=2), encoding="utf-8")
    print(f"PROBE ADDRESS: {address}")
    print(f"wrote {OUT.name}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
