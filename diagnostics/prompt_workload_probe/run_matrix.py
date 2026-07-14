"""
Prompt-workload isolation matrix: 4 methods x 5 rounds = 20 calls, sequential, interleaved.

    r1: noop, tiny, compact, full
    r2: full, noop, tiny, compact
    r3: compact, full, noop, tiny
    r4: tiny, compact, full, noop
    r5: noop, full, compact, tiny

Hardened against the defect that killed the last matrix: genlayer_py maps transaction status codes
0-13 and raises KeyError on anything else (Bradbury returned 14 mid-run). `tolerant_decode` reports
unknown codes VERBATIM — it never invents a name — and treats them as NON-terminal so polling
continues instead of crashing and losing the in-flight transaction id.

Classification rule, per the corrected analysis: FINISHED_WITH_RETURN together with LEADER_TIMEOUT
and no votes is NOT a validator failure. It is "leader result produced but validator voting did not
begin", and is recorded as such.
"""

import hashlib
import json
import os
import sys
import tempfile
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "scripts"))

import genlayer_py.contracts.actions as A  # noqa: E402
import genlayer_py.types.transactions as T  # noqa: E402

HERE = Path(__file__).resolve().parent
RESULTS = HERE / "results.json"

TERMINAL = ("ACCEPTED", "FINALIZED", "UNDETERMINED", "CANCELED",
            "LEADER_TIMEOUT", "VALIDATORS_TIMEOUT")

ORDER = [
    ("noop", "tiny", "compact", "full"),
    ("full", "noop", "tiny", "compact"),
    ("compact", "full", "noop", "tiny"),
    ("tiny", "compact", "full", "noop"),
    ("noop", "full", "compact", "tiny"),
]

METHOD = {
    "noop": "probe_noop",
    "tiny": "probe_llm_tiny",
    "compact": "probe_llm_compact",
    "full": "probe_llm_full",
}

# --- unknown-status tolerance (the KeyError:'14' defect) -------------------------------------------

_ORIG_DECODE = T.GenLayerRawTransaction.decode


def tolerant_decode(self):
    """Report unknown status codes verbatim. Never invent a name; never crash."""
    try:
        return _ORIG_DECODE(self)
    except KeyError as e:
        code = str(e).strip("'\"")
        return {
            "status_name": f"UNKNOWN_STATUS_{code}",
            "raw_status": getattr(self, "status", None),
            "result_name": None, "tx_execution_result_name": None,
            "num_of_rounds": None, "last_round": None,
            "created_timestamp": None, "last_vote_timestamp": None,
        }


T.GenLayerRawTransaction.decode = tolerant_decode

# --- gas headroom (SDK sets the raw estimate; the tx then reverts) ------------------------------------

_orig_prepare = A._prepare_transaction


def _buffered(self, sender, recipient, data, value=0):
    tx = _orig_prepare(self=self, sender=sender, recipient=recipient, data=data, value=value)
    est = int(tx["gas"], 16) if isinstance(tx["gas"], str) else int(tx["gas"])
    tx["gas"] = hex(est * 3)
    return tx


A._prepare_transaction = _buffered

from gl import connect  # noqa: E402


def save(rows: list, fixtures: dict) -> None:
    fd, tmp = tempfile.mkstemp(dir=str(HERE), suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump({"experiment": "prompt workload isolation, 4 methods x 5 rounds",
                       "fixtures": fixtures, "runs": rows}, f, indent=2)
        os.replace(tmp, RESULTS)
    except BaseException:
        if os.path.exists(tmp):
            os.unlink(tmp)
        raise


def describe(client, tx_id, raw_codes):
    tx = client.get_transaction(transaction_hash=tx_id)
    if tx.get("raw_status") is not None and tx["raw_status"] not in raw_codes:
        raw_codes.append(tx["raw_status"])
    rnd = tx.get("last_round") or {}
    votes = rnd.get("validator_votes_name") or []
    created = int(tx.get("created_timestamp") or 0)
    voted = int(tx.get("last_vote_timestamp") or 0)
    execution = tx.get("tx_execution_result_name")
    status = tx.get("status_name")

    genvm_returned = execution == "FINISHED_WITH_RETURN"
    voting_began = any(v != "NOT_VOTED" for v in votes) if votes else False

    if genvm_returned and not voting_began and status == "LEADER_TIMEOUT":
        classification = "leader result produced but validator voting did not begin"
    elif not genvm_returned and status == "LEADER_TIMEOUT":
        classification = "leader never returned"
    elif status in ("ACCEPTED", "FINALIZED"):
        classification = "success"
    elif voting_began:
        classification = "validator-stage failure"
    else:
        classification = f"other ({status})"

    return {
        "status": status, "result": tx.get("result_name"), "execution": execution,
        "rounds_used": tx.get("num_of_rounds"), "rotations_left": rnd.get("rotations_left"),
        "votes": votes,
        "n_agree": votes.count("AGREE"), "n_timeout": votes.count("TIMEOUT"),
        "n_violation": votes.count("DETERMINISTIC_VIOLATION"),
        "genvm_returned": genvm_returned,
        "validator_voting_began": voting_began,
        "reached_agree": tx.get("result_name") == "AGREE",
        "classification": classification,
        "created_ts": created or None, "terminal_ts": voted or None,
        "elapsed_s": (voted - created) if (created and voted) else None,
    }


def poll(client, tx_id, states, raw_codes):
    local_timeout = False
    deadline = time.time() + 1800
    while True:
        info = describe(client, tx_id, raw_codes)
        if info["status"] and info["status"] not in states:
            states.append(info["status"])
        if info["status"] in TERMINAL:
            info["local_polling_timeout"] = local_timeout
            return info
        if time.time() > deadline:
            local_timeout = True   # never a verdict
            deadline = time.time() + 900
            print("      (local window elapsed — still querying the chain)", flush=True)
        time.sleep(10)


def main() -> int:
    client, acct = connect()
    dep = json.loads((HERE / "deployment.json").read_text(encoding="utf-8"))
    addr = dep["probe_address"]
    fixtures = dep.get("prompt_fixtures", {})
    print(f"probe: {addr}")
    for k, v in fixtures.items():
        print(f"  {k:<8} {v['chars']:>6} chars  sha256={v['sha256'][:16]}…")
    print()

    rows, order_no = [], 0
    for rnd_i, sequence in enumerate(ORDER, start=1):
        for name in sequence:
            order_no += 1
            fn = METHOD[name]
            fx = fixtures.get(name, {})
            row = {"method_key": name, "round": rnd_i, "execution_order": order_no,
                   "method": fn, "prompt_chars": fx.get("chars"), "prompt_sha256": fx.get("sha256")}
            print(f"[{order_no:2}/20] round {rnd_i}  {name}", flush=True)
            try:
                tx_id = client.write_contract(address=addr, function_name=fn, args=[])
                tx_id = tx_id if isinstance(tx_id, str) else tx_id.hex()
            except Exception as e:
                row["sdk_or_rpc_error"] = f"{type(e).__name__}: {str(e)[:160]}"
                rows.append(row)
                save(rows, fixtures)
                print(f"      SUBMIT FAILED: {row['sdk_or_rpc_error']}", flush=True)
                continue

            row["genlayer_tx"] = tx_id
            states, raw_codes = [], []
            try:
                row.update(poll(client, tx_id, states, raw_codes))
            except Exception as e:
                row["sdk_or_rpc_error"] = f"{type(e).__name__}: {str(e)[:160]}"
                row["note"] = "tx id preserved; recover its terminal state from chain"
            row["lifecycle_states"] = states
            row["raw_status_codes_seen"] = raw_codes

            print(f"      -> {row.get('status')} / {row.get('result')}  votes={row.get('votes')}  "
                  f"({row.get('elapsed_s')}s)  {row.get('classification')}", flush=True)
            rows.append(row)
            save(rows, fixtures)

    print(f"\nwrote {RESULTS.name}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
