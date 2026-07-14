"""
Resume the prompt-workload matrix after a Bradbury RPC outage.

WHAT HAPPENED (both are RPC/SDK failures, NOT consensus outcomes):
  * Run 19 (compact) was SUBMITTED; the RPC read timed out mid-poll. Its tx id was preserved
    (0xb413161d…) and its terminal state is recovered from chain here — never resubmitted.
  * Run 20 (tiny) was NEVER SUBMITTED — write_contract itself failed with "Max retries exceeded"
    while the RPC was down, and a chain scan confirms no such transaction exists. It is therefore
    outstanding PLANNED work, not a retry of a failed transaction.
"""

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "scripts"))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import run_matrix as M  # noqa: E402  (installs gas headroom + tolerant_decode)
from gl import connect  # noqa: E402

HERE = Path(__file__).resolve().parent
RUN19_TX = "0xb413161de49ea098c42815af898cb47df0771fcd76a675dab8a292fa63150fef"


def main() -> int:
    client, acct = connect()
    dep = json.loads((HERE / "deployment.json").read_text(encoding="utf-8"))
    addr = dep["probe_address"]
    fixtures = dep.get("prompt_fixtures", {})
    data = json.loads((HERE / "results.json").read_text(encoding="utf-8"))
    rows = data["runs"]

    # Run 19 — submitted; poll its preserved tx id to a genuine terminal chain state.
    r19 = next(r for r in rows if r["execution_order"] == 19)
    if r19.get("status") not in M.TERMINAL:
        print(f"[19/20] recovering compact tx {RUN19_TX}", flush=True)
        states = list(r19.get("lifecycle_states") or [])
        raw_codes = list(r19.get("raw_status_codes_seen") or [])
        r19.pop("sdk_or_rpc_error", None)
        r19["rpc_error_during_original_poll"] = (
            "GenLayerError: RPC read timed out mid-poll. Not a consensus outcome; tx id preserved "
            "and terminal state recovered from chain without resubmission."
        )
        r19.update(M.poll(client, RUN19_TX, states, raw_codes))
        r19["lifecycle_states"] = states
        r19["raw_status_codes_seen"] = raw_codes
        M.save(rows, fixtures)
        print(f"      -> {r19['status']} / {r19['result']} votes={r19['votes']} "
              f"({r19['elapsed_s']}s) {r19['classification']}", flush=True)

    # Run 20 — never submitted (verified by chain scan). Complete the plan.
    r20 = next(r for r in rows if r["execution_order"] == 20)
    if not r20.get("genlayer_tx"):
        print("[20/20] round 5  tiny (never submitted — RPC was down)", flush=True)
        r20.pop("sdk_or_rpc_error", None)
        r20["submit_failed_first_attempt"] = (
            "GenLayerError: RPC unreachable at submission time. Chain scan confirms no transaction "
            "was created, so this is outstanding planned work, not a retry."
        )
        tx_id = client.write_contract(address=addr, function_name=M.METHOD["tiny"], args=[])
        tx_id = tx_id if isinstance(tx_id, str) else tx_id.hex()
        r20["genlayer_tx"] = tx_id
        states, raw_codes = [], []
        r20.update(M.poll(client, tx_id, states, raw_codes))
        r20["lifecycle_states"] = states
        r20["raw_status_codes_seen"] = raw_codes
        M.save(rows, fixtures)
        print(f"      -> {r20['status']} / {r20['result']} votes={r20['votes']} "
              f"({r20['elapsed_s']}s) {r20['classification']}", flush=True)

    print(f"\n{sum(1 for r in rows if r.get('status') in M.TERMINAL)}/20 terminal")
    return 0


if __name__ == "__main__":
    sys.exit(main())
