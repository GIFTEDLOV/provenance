"""
Deploy the PROVENANCE Directory (contracts/directory.py) to Bradbury, pointed at the current V3
Provenance contract. Reads the active address from deploy/deployment.json unless one is passed on
the CLI. Same SDK hardening as deploy.py (tolerant status decode + 3x gas headroom).

Usage:
    python deploy/deploy_directory.py [initial_contract_address]
"""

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
CONTRACT = ROOT / "contracts" / "directory.py"
DEPLOYMENT = ROOT / "deploy" / "deployment.json"
OUT = ROOT / "deploy" / "directory.json"

TERMINAL = ("ACCEPTED", "FINALIZED", "UNDETERMINED", "CANCELED",
            "LEADER_TIMEOUT", "VALIDATORS_TIMEOUT")

_ORIG_DECODE = T.GenLayerRawTransaction.decode


def _tolerant_decode(self):
    try:
        return _ORIG_DECODE(self)
    except KeyError as e:
        code = str(e).strip("'\"")
        return {"status_name": f"UNKNOWN_STATUS_{code}", "raw_status": getattr(self, "status", None),
                "result_name": None, "tx_execution_result_name": None, "num_of_rounds": None,
                "last_round": None, "created_timestamp": None, "last_vote_timestamp": None}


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
    if len(sys.argv) > 1:
        initial = sys.argv[1]
    else:
        initial = json.loads(DEPLOYMENT.read_text(encoding="utf-8"))["contract_address"]
    print(f"directory will point at: {initial}")

    client, acct = connect()
    code = CONTRACT.read_text(encoding="utf-8")
    commit = subprocess.run(["git", "rev-parse", "HEAD"], cwd=ROOT,
                            capture_output=True, text=True).stdout.strip()

    print(f"deploying {CONTRACT.name} from {acct.address}")
    tx_id = client.deploy_contract(code=code, args=[initial])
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
                print("DIRECTORY DEPLOY DID NOT REACH CONSENSUS — directory.json NOT written")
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

    OUT.write_text(json.dumps({
        "network": "testnet_bradbury",
        "chain_id": 4221,
        "rpc": "https://rpc-bradbury.genlayer.com",
        "directory_address": address,
        "points_at": initial,
        "deploy_tx": tx_id,
        "deployer": acct.address,
        "deployed_at": datetime.now(timezone.utc).isoformat().replace("+00:00", "Z"),
        "source_commit": commit,
        "deploy_status": "ACCEPTED",
    }, indent=2), encoding="utf-8")

    print(f"\nDIRECTORY ADDRESS: {address}")
    print(f"POINTS AT: {initial}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
