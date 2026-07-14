"""
Production-shaped reliability run against the corrected PROVENANCE deployment.

Five fresh public repositories, never submitted to EITHER production deployment. Up to three
attempts each, governed strictly by scripts/retry_policy.py.

The point is NOT to show Bradbury is reliable — it is not; transaction completion there is
intermittent and time-correlated. The point is to prove SAFE EVENTUAL COMPLETION: that a controlled
retry commits every repo exactly once, with correct stored state and no duplicate registration.

Before every retry we re-verify, against the chain:
  * the previous transaction is in a genuine TERMINAL failure state,
  * nothing committed,
  * get_check_by_url() finds no stored check,
  * no earlier attempt is unresolved.
A local timeout or SDK exception NEVER authorises a retry — we recover the real state first.
"""

import json
import os
import sys
import tempfile
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import genlayer_py.contracts.actions as A  # noqa: E402
import genlayer_py.types.transactions as T  # noqa: E402

HERE = Path(__file__).resolve().parent
RESULTS = HERE.parent / "deploy" / "reliability.json"

REPOS = [
    "https://github.com/GIFTEDLOV/vantadrop",
    "https://github.com/GIFTEDLOV/cipherwrap",
    "https://github.com/GIFTEDLOV/genlayer-social-data",
    "https://github.com/GIFTEDLOV/genlayer-price-feed",
    "https://github.com/GIFTEDLOV/SealRoll",
]

MAX_ATTEMPTS = 3
TERMINAL = ("ACCEPTED", "FINALIZED", "UNDETERMINED", "CANCELED",
            "LEADER_TIMEOUT", "VALIDATORS_TIMEOUT")

# --- SDK hardening (see diagnostics/SDK_ISSUES.md) ------------------------------------------------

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
    return tx


A._prepare_transaction = _buffered

from gl import connect, deployment, read as gl_read  # noqa: E402
from retry_policy import should_retry  # noqa: E402


def save(rows: list) -> None:
    fd, tmp = tempfile.mkstemp(dir=str(RESULTS.parent), suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump({"contract": deployment()["contract_address"],
                       "max_attempts": MAX_ATTEMPTS, "repos": rows}, f, indent=2)
        os.replace(tmp, RESULTS)
    except BaseException:
        if os.path.exists(tmp):
            os.unlink(tmp)
        raise


def describe(client, tx_id):
    tx = client.get_transaction(transaction_hash=tx_id)
    rnd = tx.get("last_round") or {}
    votes = rnd.get("validator_votes_name") or []
    c = int(tx.get("created_timestamp") or 0)
    v = int(tx.get("last_vote_timestamp") or 0)
    return {
        "status": tx.get("status_name"), "result": tx.get("result_name"),
        "execution": tx.get("tx_execution_result_name"), "votes": votes,
        "n_agree": votes.count("AGREE"), "n_timeout": votes.count("TIMEOUT"),
        "n_violation": votes.count("DETERMINISTIC_VIOLATION"),
        "elapsed_s": (v - c) if (c and v) else None,
        "raw_status": tx.get("raw_status"),
    }


def poll(client, tx_id, states):
    """Poll to a GENUINE terminal chain state. Local timeouts and SDK errors never end this."""
    while True:
        try:
            info = describe(client, tx_id)
        except Exception as e:
            print(f"      (RPC/SDK error: {type(e).__name__} — tx state unresolved, retrying read)",
                  flush=True)
            time.sleep(15)
            continue
        st = info["status"]
        if st and st not in states:
            states.append(st)
        if st in TERMINAL:
            return info
        time.sleep(10)


def _decode_user_error(msg: str) -> str:
    """
    A contract UserError comes back from gen_call as a JSON-RPC error whose message embeds the raw
    ReturnData bytes, e.g.

        execution failed: &genvm.VMResult{Kind:0x1, ReturnData:[]uint8{0x2e, 0x4, 0x64, ...}}

    Decode those bytes so we can tell a genuine "[EXPECTED] No check for this repo" (which means
    NO CHECK IS STORED — a definite answer) apart from a node read outage (which means we do not
    know, and must NOT submit).
    """
    if "ReturnData:[]uint8{" not in msg:
        return ""
    body = msg.split("ReturnData:[]uint8{", 1)[1]
    out = bytearray()
    for tok in body.split("}", 1)[0].split(","):
        tok = tok.strip()
        if tok.startswith("0x"):
            try:
                out.append(int(tok, 16))
            except ValueError:
                pass
    return out.decode("utf-8", errors="ignore")


def stored_check(client, acct, addr, url):
    """
    (exists, record_or_None, unresolved_error_or_None)

    Three-way, deliberately. "No check stored" and "I could not find out" are NOT the same thing:
    the first permits a submission, the second must block one.
    """
    try:
        return True, gl_read(client, acct, addr, "get_check_by_url", [url]), None
    except Exception as e:
        msg = str(e)
        decoded = _decode_user_error(msg)
        if "No check for this repo" in msg or "No check for this repo" in decoded:
            return False, None, None                    # definite: nothing stored
        return False, None, f"{type(e).__name__}: {msg[:100]}"   # UNRESOLVED — do not submit


def main() -> int:
    client, acct = connect()
    addr = deployment()["contract_address"]
    print(f"contract: {addr}\n")

    rows = []
    for url in REPOS:
        row = {"repo": url, "attempts": [], "committed": False}
        print(f"=== {url}", flush=True)

        for n in range(1, MAX_ATTEMPTS + 1):
            # Pre-flight: never submit while anything is unresolved or already stored.
            exists, rec, err = stored_check(client, acct, addr, url)
            if err:
                row["aborted"] = f"cannot verify stored state ({err}); refusing to submit"
                print(f"  ABORT: {row['aborted']}", flush=True)
                break
            if exists:
                row["committed"] = True
                row["stored"] = rec
                print(f"  already stored -> check {rec.get('check_id')}", flush=True)
                break

            att = {"attempt": n}
            print(f"  attempt {n}...", flush=True)
            try:
                tx_id = client.write_contract(address=addr, function_name="check_repo", args=[url])
                tx_id = tx_id if isinstance(tx_id, str) else tx_id.hex()
            except Exception as e:
                att["submit_error"] = f"{type(e).__name__}: {str(e)[:120]}"
                att["note"] = "submission failed; chain state unknown — NOT treated as a failure"
                row["attempts"].append(att)
                save(rows + [row])
                print(f"    SUBMIT ERROR: {att['submit_error']}", flush=True)
                break

            att["genlayer_tx"] = tx_id
            states = []
            att.update(poll(client, tx_id, states))
            att["lifecycle_states"] = states

            exists, rec, err = stored_check(client, acct, addr, url)
            att["committed"] = bool(exists)
            print(f"    -> {att['status']} / {att['result']}  votes={att['votes']}  "
                  f"({att['elapsed_s']}s)  committed={att['committed']}", flush=True)

            row["attempts"].append(att)
            save(rows + [row])

            if exists:
                row["committed"] = True
                row["stored"] = rec
                break

            decision = should_retry(
                status=att["status"], committed=False, stored_check_exists=False,
                other_attempt_unresolved=False, attempts_made=n, max_attempts=MAX_ATTEMPTS,
            )
            att["retry_decision"] = {"retry": decision.retry, "category": decision.category,
                                     "reason": decision.reason}
            save(rows + [row])
            print(f"    retry? {decision.retry}  ({decision.category}: {decision.reason})",
                  flush=True)
            if not decision.retry:
                break

        rows.append(row)
        save(rows)

    # --- summary ---
    print("\n" + "=" * 78)
    first = sum(1 for r in rows if r["attempts"] and r["attempts"][0].get("committed"))
    within2 = sum(1 for r in rows if r["committed"] and len(r["attempts"]) <= 2)
    within3 = sum(1 for r in rows if r["committed"])
    total = sum(len(r["attempts"]) for r in rows)
    print(f"first-attempt success : {first}/5")
    print(f"success within 2      : {within2}/5")
    print(f"success within 3      : {within3}/5")
    print(f"total attempts        : {total}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
