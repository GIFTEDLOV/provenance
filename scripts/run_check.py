"""
Submit ONE check_repo and poll it to a terminal consensus state.

Two workarounds live here, both genlayer_py-vs-Bradbury incompatibilities:
  * gas: the SDK sets the limit to the raw eth_estimateGas result with zero headroom
    (contracts/actions.py:309), and the tx reverts at inclusion. We multiply by 3.
  * reads: gen_call answers with a rich object while the SDK expects a hex string, so state
    reads go through scripts/gl.py::read().

FIXED: write_contract already RETURNS the GenLayer transaction id — not an EVM hash. Passing it
to eth_getTransactionReceipt makes the node answer `null` (correctly: no such EVM tx), and the
old genlayer_tx_id() helper then crashed with TypeError AFTER a perfectly good submission. We now
poll the returned id with client.get_transaction(), the same mechanism measure_runs.py uses.
"""

import json
import sys
import time

import requests

import genlayer_py.contracts.actions as A
from gl import connect, deployment, read

RPC = "https://rpc-bradbury.genlayer.com"
H = {"Content-Type": "application/json", "User-Agent": "Mozilla/5.0"}

_orig_prepare = A._prepare_transaction


def _buffered_prepare(self, sender, recipient, data, value=0):
    tx = _orig_prepare(self=self, sender=sender, recipient=recipient, data=data, value=value)
    est = int(tx["gas"], 16) if isinstance(tx["gas"], str) else int(tx["gas"])
    tx["gas"] = hex(est * 3)
    print(f"[gas] estimate={est} -> limit={est * 3} (3x)")
    return tx


A._prepare_transaction = _buffered_prepare

TERMINAL = ("ACCEPTED", "FINALIZED", "UNDETERMINED", "CANCELED",
            "LEADER_TIMEOUT", "VALIDATORS_TIMEOUT")


def main() -> int:
    repo = sys.argv[1]
    client, acct = connect()
    addr = deployment()["contract_address"]

    print(f"contract        : {addr}")
    print(f"registry before : {read(client, acct, addr, 'get_registry_count')}")
    print(f"checks before   : {read(client, acct, addr, 'get_check_count')}")
    print(f"submitting      : check_repo({repo!r})\n")

    # write_contract returns the GenLayer transaction id already. Do NOT hand it to
    # eth_getTransactionReceipt — that is an EVM-only method and returns null for a GenLayer id.
    tx_id = client.write_contract(address=addr, function_name="check_repo", args=[repo])
    tx_id = tx_id if isinstance(tx_id, str) else tx_id.hex()
    print(f"GenLayer tx : {tx_id}\n")

    last = None
    for i in range(90):
        tx = client.get_transaction(transaction_hash=tx_id)
        st = tx.get("status_name")
        rnd = tx.get("last_round") or {}
        line = f"{st:14} result={tx.get('result_name'):10} votes={rnd.get('validator_votes_name')}"
        if line != last:
            print(f"[{i * 15:4}s] {line}", flush=True)
            last = line
        if st in TERMINAL:
            print("\n" + "=" * 66)
            print("TERMINAL:", st, "/", tx.get("result_name"))
            print("=" * 66)
            print("execution     :", tx.get("tx_execution_result_name"))
            print("rounds        :", tx.get("num_of_rounds"))
            print("votes         :", rnd.get("validator_votes_name"))
            print("committed/rev :", rnd.get("votes_committed"), "/", rnd.get("votes_revealed"))
            n_checks = int(read(client, acct, addr, "get_check_count"))
            n_reg = int(read(client, acct, addr, "get_registry_count"))
            print(f"\nchecks after  : {n_checks}")
            print(f"registry after: {n_reg}")
            if n_checks >= 2:
                rec = read(client, acct, addr, "get_check", [str(n_checks)])
                print(f"\n--- check #{n_checks} ---")
                for k in ("repo_url", "verdict", "similarity_score", "most_resembles_id",
                          "most_resembles_url", "registered"):
                    print(f"  {k:19}: {rec.get(k)}")
                print(f"\n  reasoning:\n    {rec.get('reasoning')}")
            return 0
        time.sleep(15)

    print("did not reach a terminal state in 22 min")
    return 1


if __name__ == "__main__":
    sys.exit(main())
