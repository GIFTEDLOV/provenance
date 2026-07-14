"""
Resume the validator-LLM matrix after an SDK-side poller crash.

WHAT HAPPENED. Run 10 (llm_leader_only) was SUBMITTED successfully, but the poller died with
`KeyError: '14'` inside genlayer_py: TRANSACTION_STATUS_NUMBER_TO_NAME maps status codes 0-13, and
the Bradbury node returned a transient status 14 the pinned SDK does not know
(genlayer_py/types/transactions.py:32-47, :516). That is an SDK GAP, not a consensus outcome — the
transaction went on to reach ACCEPTED/AGREE on chain. Its id was recovered from the consensus
contract's logs rather than resubmitted, because resubmitting would corrupt the 3-per-probe design.

Runs 11 and 12 were never submitted (the process died first), so they are still PLANNED work — not
retries of a failed transaction.

This script:
  * records run 10 from chain,
  * submits runs 11 and 12 in the prescribed order,
  * tolerates unknown status codes instead of crashing on them.
"""

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "scripts"))

import genlayer_py.types.transactions as T  # noqa: E402

# Tolerate status codes the pinned SDK does not know. We do NOT invent a meaning for them: an
# unknown code is reported verbatim and treated as NON-terminal, so polling simply continues.
_ORIG_DECODE = T.GenLayerRawTransaction.decode


def _tolerant_decode(self):
    try:
        return _ORIG_DECODE(self)
    except KeyError as e:
        return {"status_name": f"UNKNOWN_STATUS_{str(e).strip(chr(39))}",
                "result_name": None, "tx_execution_result_name": None,
                "num_of_rounds": None, "last_round": None,
                "created_timestamp": None, "last_vote_timestamp": None}


T.GenLayerRawTransaction.decode = _tolerant_decode

import run_matrix as M  # noqa: E402
from gl import connect  # noqa: E402

HERE = Path(__file__).resolve().parent
RUN10_TX = "0xd23d2a3d471079774c68264715c8ae62908aa723907d584324b97f0ea0256081"

# Remaining plan, in the prescribed round-3 order (9 and 10 already done).
REMAINING = [(11, "noop_control"), (12, "llm_noncomparative")]


def main() -> int:
    client, acct = connect()
    addr = json.loads((HERE / "deployment.json").read_text(encoding="utf-8"))["probe_address"]
    rows = json.loads((HERE / "results.json").read_text(encoding="utf-8"))["runs"]
    print(f"recorded: {len(rows)} runs")

    # 1. Recover run 10 from chain (submitted; never checkpointed).
    if not any(r["execution_order"] == 10 for r in rows):
        row = {"probe": "llm_leader_only", "round": 3, "execution_order": 10,
               "method": "probe_llm_leader_only", "genlayer_tx": RUN10_TX,
               "recovered_after_poller_crash": True,
               "poller_error": "genlayer_py KeyError: '14' — unknown status code (SDK maps 0-13); "
                               "an SDK gap, not a consensus outcome"}
        row.update(M.describe(client, RUN10_TX))
        row["lifecycle_states"] = [row["status"]]
        rows.append(row)
        rows.sort(key=lambda r: r["execution_order"])
        M.save(rows)
        print(f"[10/12] recovered llm_leader_only -> {row['status']} / {row['result']} "
              f"votes={row['votes']} ({row['elapsed_s']}s)")

    # 2. Submit the two runs that never left the machine.
    for order_no, probe in REMAINING:
        if any(r["execution_order"] == order_no for r in rows):
            continue
        fn = M.METHOD[probe]
        row = {"probe": probe, "round": 3, "execution_order": order_no, "method": fn}
        print(f"[{order_no}/12] round 3  {probe}", flush=True)
        tx_id = client.write_contract(address=addr, function_name=fn, args=[])
        tx_id = tx_id if isinstance(tx_id, str) else tx_id.hex()
        row["genlayer_tx"] = tx_id
        states: list = []
        row.update(M.poll(client, tx_id, states))
        row["lifecycle_states"] = states
        print(f"      -> {row['status']} / {row['result']}  votes={row['votes']}  "
              f"({row['elapsed_s']}s)  leader_returned={row['leader_returned']}", flush=True)
        rows.append(row)
        rows.sort(key=lambda r: r["execution_order"])
        M.save(rows)

    print(f"\n{len(rows)}/12 recorded")
    return 0


if __name__ == "__main__":
    sys.exit(main())
