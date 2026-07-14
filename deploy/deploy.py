"""
Deploy PROVENANCE to GenLayer Testnet Bradbury.

Records the new deployment in deploy/deployment.json and PRESERVES the previous one under
`previous_deployments` — deployment history is never overwritten or lost.

Hardened against the SDK defects documented in diagnostics/SDK_ISSUES.md:
  * gas: genlayer_py sets the limit to the raw eth_estimateGas result, so the tx reverts at
    inclusion (contracts/actions.py:309). We give it 3x headroom.
  * status codes: genlayer_py maps 0-13 and raises KeyError on anything else; Bradbury returned 14
    mid-run and killed a poller. Unknown codes are reported VERBATIM and treated as NON-terminal,
    so we keep polling instead of losing the transaction.
  * write_contract/deploy_contract return the GenLayer tx id, not an EVM hash.
"""

import hashlib
import json
import subprocess
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))

import genlayer_py.contracts.actions as A  # noqa: E402
import genlayer_py.types.transactions as T  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
CONTRACT = ROOT / "contracts" / "provenance.py"
OUT = ROOT / "deploy" / "deployment.json"

TERMINAL = ("ACCEPTED", "FINALIZED", "UNDETERMINED", "CANCELED",
            "LEADER_TIMEOUT", "VALIDATORS_TIMEOUT")

_ORIG_DECODE = T.GenLayerRawTransaction.decode


def _tolerant_decode(self):
    try:
        return _ORIG_DECODE(self)
    except KeyError as e:
        code = str(e).strip("'\"")
        return {"status_name": f"UNKNOWN_STATUS_{code}",
                "raw_status": getattr(self, "status", None),
                "result_name": None, "tx_execution_result_name": None,
                "num_of_rounds": None, "last_round": None,
                "created_timestamp": None, "last_vote_timestamp": None}


T.GenLayerRawTransaction.decode = _tolerant_decode

_orig_prepare = A._prepare_transaction


def _buffered(self, sender, recipient, data, value=0):
    tx = _orig_prepare(self=self, sender=sender, recipient=recipient, data=data, value=value)
    est = int(tx["gas"], 16) if isinstance(tx["gas"], str) else int(tx["gas"])
    tx["gas"] = hex(est * 3)
    print(f"[gas] estimate={est} -> limit={est * 3} (3x headroom)")
    return tx


A._prepare_transaction = _buffered

from gl import connect  # noqa: E402


def main() -> int:
    client, acct = connect()
    code = CONTRACT.read_text(encoding="utf-8")
    sha = hashlib.sha256(CONTRACT.read_bytes()).hexdigest()
    commit = subprocess.run(["git", "rev-parse", "HEAD"], cwd=ROOT,
                            capture_output=True, text=True).stdout.strip()

    previous = {}
    if OUT.exists():
        previous = json.loads(OUT.read_text(encoding="utf-8"))

    print(f"deploying {CONTRACT.name} ({len(code)} bytes)")
    print(f"  sha256 : {sha}")
    print(f"  commit : {commit[:12]}")
    print(f"  from   : {acct.address}")

    tx_id = client.deploy_contract(code=code, args=[])
    tx_id = tx_id if isinstance(tx_id, str) else tx_id.hex()
    print(f"GenLayer tx: {tx_id}")

    address = None
    for _ in range(120):
        tx = client.get_transaction(transaction_hash=tx_id)
        status = tx.get("status_name")
        if status and status.startswith("UNKNOWN_STATUS"):
            print(f"  (unknown status {status} — not terminal, still polling)")
        if status in TERMINAL:
            rnd = tx.get("last_round") or {}
            print(f"status : {status} / {tx.get('result_name')}")
            print(f"votes  : {rnd.get('validator_votes_name')}")
            if status not in ("ACCEPTED", "FINALIZED"):
                print("DEPLOY DID NOT REACH CONSENSUS — deployment.json NOT updated")
                print(f"tx id preserved: {tx_id}")
                return 1
            address = tx.get("recipient")
            break
        time.sleep(10)
    else:
        print(f"no terminal state; tx id preserved: {tx_id}")
        return 1

    if not address or int(address, 16) == 0:
        print(f"no contract address in tx (recipient={address!r})")
        return 1

    history = list(previous.get("previous_deployments", []))
    if previous.get("contract_address"):
        history.append({k: previous.get(k) for k in
                        ("contract_address", "deploy_tx", "deploy_tx_evm", "source_commit",
                         "source_sha256", "deployed_at", "deploy_status", "note")
                        if previous.get(k) is not None})

    OUT.write_text(json.dumps({
        "network": "testnet_bradbury",
        "chain_id": 4221,
        "rpc": "https://rpc-bradbury.genlayer.com",
        "contract_address": address,
        "deploy_tx": tx_id,
        "deployer": acct.address,
        "deployed_at": datetime.now(timezone.utc).isoformat().replace("+00:00", "Z"),
        "source_commit": commit,
        "source_sha256": sha,
        "deploy_status": "ACCEPTED",
        "previous_deployments": history,
    }, indent=2), encoding="utf-8")

    print(f"\nCONTRACT ADDRESS: {address}")
    print(f"previous deployments preserved: {len(history)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
