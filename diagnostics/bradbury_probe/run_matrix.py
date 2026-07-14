"""
Interleaved 12-run isolation matrix: 4 probes x 3 rounds, strictly sequential.

The order is rotated per round so a slow time-window cannot systematically favour one probe:
    round 1: noop, large_return, fetch_pipeline, llm_leader
    round 2: llm_leader, noop, large_return, fetch_pipeline
    round 3: fetch_pipeline, llm_leader, noop, large_return

Fixed inputs everywhere: the SAME repository for every fetch_pipeline call, and the probe's own
fixed prompt for every llm_leader call. No run id enters any input.

results.json is checkpointed atomically after EVERY terminal transaction. A local polling timeout
is NEVER recorded as a consensus outcome — the tx id is preserved and re-queried until the chain
reports a genuine terminal state.
"""

import json
import os
import sys
import tempfile
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "scripts"))

import genlayer_py.contracts.actions as A  # noqa: E402
from gl import connect  # noqa: E402

HERE = Path(__file__).resolve().parent
RESULTS = HERE / "results.json"

FIXED_REPO = "https://github.com/GIFTEDLOV/genlayer-weather-oracle"

ORDER = [
    ("noop", "large_return", "fetch_pipeline", "llm_leader"),
    ("llm_leader", "noop", "large_return", "fetch_pipeline"),
    ("fetch_pipeline", "llm_leader", "noop", "large_return"),
]

METHOD = {
    "noop": ("probe_noop", []),
    "large_return": ("probe_large_return", []),
    "fetch_pipeline": ("probe_fetch_pipeline", [FIXED_REPO]),
    "llm_leader": ("probe_llm_leader", []),
}

TERMINAL = ("ACCEPTED", "FINALIZED", "UNDETERMINED", "CANCELED",
            "LEADER_TIMEOUT", "VALIDATORS_TIMEOUT")

_orig = A._prepare_transaction


def _buffered(self, sender, recipient, data, value=0):
    tx = _orig(self=self, sender=sender, recipient=recipient, data=data, value=value)
    est = int(tx["gas"], 16) if isinstance(tx["gas"], str) else int(tx["gas"])
    tx["gas"] = hex(est * 3)
    return tx


A._prepare_transaction = _buffered


def save(rows: list) -> None:
    fd, tmp = tempfile.mkstemp(dir=str(HERE), suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump({"experiment": "bradbury execution isolation, 4 probes x 3 rounds",
                       "fixed_repo": FIXED_REPO, "runs": rows}, f, indent=2)
        os.replace(tmp, RESULTS)
    except BaseException:
        if os.path.exists(tmp):
            os.unlink(tmp)
        raise


def describe(client, tx_id):
    tx = client.get_transaction(transaction_hash=tx_id)
    rnd = tx.get("last_round") or {}
    created = int(tx.get("created_timestamp") or 0)
    voted = int(tx.get("last_vote_timestamp") or 0)
    return {
        "status": tx.get("status_name"),
        "result": tx.get("result_name"),
        "execution": tx.get("tx_execution_result_name"),
        "rounds_used": tx.get("num_of_rounds"),
        "rotations_left": rnd.get("rotations_left"),
        "votes": rnd.get("validator_votes_name") or [],
        "created_ts": created or None,
        "terminal_ts": voted or None,
        "elapsed_s": (voted - created) if (created and voted) else None,
    }


def poll(client, tx_id, states):
    """Poll until the CHAIN reports terminal. A local timeout never becomes a verdict."""
    local_timeout = False
    deadline = time.time() + 1800
    while True:
        info = describe(client, tx_id)
        if info["status"] and info["status"] not in states:
            states.append(info["status"])
        if info["status"] in TERMINAL:
            info["local_polling_timeout"] = local_timeout
            return info
        if time.time() > deadline:
            local_timeout = True          # keep going: the tx id is what matters, not our clock
            deadline = time.time() + 900
            print("      (local polling window elapsed — continuing to query the chain)", flush=True)
        time.sleep(10)


def main() -> int:
    client, acct = connect()
    dep = json.loads((HERE / "deployment.json").read_text(encoding="utf-8"))
    addr = dep["probe_address"]
    print(f"probe: {addr}\nfixed repo: {FIXED_REPO}\n")

    rows = []
    order_no = 0
    for rnd_i, sequence in enumerate(ORDER, start=1):
        for probe in sequence:
            order_no += 1
            fn, args = METHOD[probe]
            row = {"probe": probe, "round": rnd_i, "execution_order": order_no,
                   "method": fn, "args": args}
            print(f"[{order_no:2}/12] round {rnd_i}  {probe}", flush=True)

            try:
                tx_id = client.write_contract(address=addr, function_name=fn, args=args)
                tx_id = tx_id if isinstance(tx_id, str) else tx_id.hex()
            except Exception as e:
                row["submit_error"] = f"{type(e).__name__}: {str(e)[:160]}"
                rows.append(row)
                save(rows)
                print(f"      SUBMIT FAILED: {row['submit_error']}", flush=True)
                continue

            row["genlayer_tx"] = tx_id
            states: list = []
            row.update(poll(client, tx_id, states))
            row["lifecycle_states"] = states
            row["leader_result_type"] = ("Return" if row["execution"] == "FINISHED_WITH_RETURN"
                                         else row["execution"])
            row["committed"] = row["status"] in ("ACCEPTED", "FINALIZED")

            print(f"      -> {row['status']} / {row['result']}  votes={row['votes']}  "
                  f"({row['elapsed_s']}s)", flush=True)
            rows.append(row)
            save(rows)          # atomic checkpoint after EVERY terminal transaction

    print(f"\nwrote {RESULTS.name}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
