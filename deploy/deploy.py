"""
Deploy PROVENANCE to GenLayer Testnet Bradbury.

The tx hash is printed BEFORE any wait, so a slow COMMITTING never loses the deploy: the address
is recoverable from the hash alone (see `resolve.py`). Writes deploy/deployment.json on success.
"""

import json
import sys
from pathlib import Path

from eth_account import Account
from genlayer_py import create_client
from genlayer_py.chains import testnet_bradbury
from genlayer_py.types import TransactionStatus

ROOT = Path(__file__).resolve().parents[1]
CONTRACT = ROOT / "contracts" / "provenance.py"
OUT = ROOT / "deploy" / "deployment.json"


def load_env() -> dict:
    env = {}
    for line in (ROOT / ".env").read_text(encoding="utf-8").splitlines():
        s = line.strip()
        if s and not s.startswith("#") and "=" in s:
            k, v = s.split("=", 1)
            env[k.strip()] = v.strip()
    return env


def main() -> int:
    env = load_env()
    account = Account.from_key(env["ACCOUNT_PRIVATE_KEY"])
    client = create_client(chain=testnet_bradbury, account=account)

    code = CONTRACT.read_text(encoding="utf-8")
    print(f"deploying {CONTRACT.name} ({len(code)} bytes) as {account.address}")

    tx_hash = client.deploy_contract(code=code, args=[])
    tx_hash = tx_hash if isinstance(tx_hash, str) else getattr(tx_hash, "hex", lambda: str(tx_hash))()
    print(f"TX HASH: {tx_hash}")
    print("waiting for ACCEPTED (interval 5s, up to 60 retries = 5 min)...")

    try:
        receipt = client.wait_for_transaction_receipt(
            transaction_hash=tx_hash,
            status=TransactionStatus.ACCEPTED,
            interval=5000,
            retries=60,
        )
    except Exception as e:
        print(f"\nWAIT FAILED (the deploy may still land): {type(e).__name__}: {e}")
        print(f"Recover with: python deploy/resolve.py {tx_hash}")
        return 1

    status = receipt.get("status") if isinstance(receipt, dict) else getattr(receipt, "status", "?")
    address = None
    if isinstance(receipt, dict):
        address = receipt.get("data", {}).get("contract_address") or receipt.get("contract_address")
    print(f"status: {status}")
    print(f"CONTRACT ADDRESS: {address}")

    if not address:
        print("no address in receipt; raw receipt follows")
        print(json.dumps(receipt, indent=2, default=str)[:3000])
        return 1

    OUT.write_text(json.dumps({
        "network": "testnet_bradbury",
        "chain_id": testnet_bradbury.id,
        "rpc": testnet_bradbury.rpc_urls["default"]["http"][0],
        "contract_address": address,
        "deploy_tx": tx_hash,
        "deployer": account.address,
    }, indent=2), encoding="utf-8")
    print(f"wrote {OUT.relative_to(ROOT)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
