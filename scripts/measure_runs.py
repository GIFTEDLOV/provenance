"""
Controlled five-run consensus measurement against a NON-EMPTY registry.

The experiment is a fixed, numbered list of five repos (RUNS below). Runs 1-3 were already
submitted on-chain; their GenLayer tx ids are recorded here so they can be RECONSTRUCTED from the
chain rather than re-submitted. Runs 4-5 were never submitted.

Resume, don't restart:
    python measure_runs.py --resume          # reconstruct known runs, submit only the missing ones
    python measure_runs.py --only 4,5        # act on runs 4 and 5 only
    python measure_runs.py --start-run 4     # act on runs 4..5
    python measure_runs.py --dry-run         # print the plan, submit nothing

Durability: deploy/failure_rate.json is rewritten (atomically) after EVERY completed run, so a
crash mid-experiment cannot destroy earlier results. A run already present in that file is never
re-submitted and never silently overwritten.

Never prints keys or .env contents.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import tempfile
import time
from pathlib import Path

import requests

import genlayer_py.contracts.actions as A
from gl import connect, deployment, read as gl_read

ROOT = Path(__file__).resolve().parents[1]
RESULTS = ROOT / "deploy" / "failure_rate.json"

RPC = "https://rpc-bradbury.genlayer.com"
H = {"Content-Type": "application/json", "User-Agent": "Mozilla/5.0"}
GH = {"Accept": "application/vnd.github+json",
      "User-Agent": "provenance-genlayer-originality-checker"}

# --- the controlled experiment: fixed run numbers, fixed repos -------------------------------
# tx: GenLayer transaction id if the run was already submitted; None if it still must be.
# registry_before: recorded at submission time for runs 1-3.
RUNS = [
    {"run": 1, "repo": "https://github.com/GIFTEDLOV/genlayer-milestone-escrow",
     "tx": "0xafc7be9a81e607e0c41dd7ce8729c92dac345eec009d1201e1974dd5e8449edc",
     "registry_before": 2},
    {"run": 2, "repo": "https://github.com/GIFTEDLOV/genlayer-bounty-adjudicator",
     "tx": "0x41c02e9bd53167d69fa4b8c90158d7e2f4bc2cdf45b927d08941c5c6bb3258cf",
     "registry_before": 3},
    {"run": 3, "repo": "https://github.com/GIFTEDLOV/gengame-arena",
     "tx": "0x9676932e39d3911117ab6745bf288dfda948585e641b20e488ebdedb5a5472a7",
     "registry_before": 3},
    {"run": 4, "repo": "https://github.com/GIFTEDLOV/genlayer-weather-oracle",
     "tx": None, "registry_before": None},
    {"run": 5, "repo": "https://github.com/GIFTEDLOV/genlayer-weather-insurance",
     "tx": None, "registry_before": None},
]

# Same evidence caps as contracts/provenance.py — the payload proxy must match runs 1-3.
MAX_README, MAX_FILE, MAX_FILES = 6000, 5000, 3
EXCLUDED = ("node_modules/", "/test", "tests/", "test_", "_test.", ".venv/", "venv/",
            "__pycache__/", "dist/", "build/", "vendor/", "migrations/", ".github/",
            "example/", "examples/", "docs/")
CORE = (".py", ".sol", ".rs", ".move", ".cairo")
SUPPORTING = (".ts", ".tsx", ".js", ".jsx", ".go")

TERMINAL = ("ACCEPTED", "FINALIZED", "UNDETERMINED", "CANCELED",
            "LEADER_TIMEOUT", "VALIDATORS_TIMEOUT")

# genlayer_py sets the gas limit to the raw eth_estimateGas result with no headroom
# (contracts/actions.py:309); the tx then reverts at inclusion. Give it 3x.
_orig_prepare = A._prepare_transaction


def _buffered_prepare(self, sender, recipient, data, value=0):
    tx = _orig_prepare(self=self, sender=sender, recipient=recipient, data=data, value=value)
    est = int(tx["gas"], 16) if isinstance(tx["gas"], str) else int(tx["gas"])
    tx["gas"] = hex(est * 3)
    return tx


A._prepare_transaction = _buffered_prepare


# --- pure logic (unit-testable offline) -------------------------------------------------------

def select_runs(runs: list, existing: dict, only=None, start_run=None, resume=False,
                force=False) -> list:
    """Choose which runs to ACT on. A run already recorded in `existing` is never re-selected
    unless --force. Run numbers are preserved."""
    chosen = runs
    if only:
        chosen = [r for r in chosen if r["run"] in only]
    if start_run is not None:
        chosen = [r for r in chosen if r["run"] >= start_run]
    if (resume or not force):
        chosen = [r for r in chosen if str(r["run"]) not in existing]
    return chosen


def load_results(path: Path = RESULTS) -> dict:
    if not path.exists():
        return {}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        return data.get("runs", {})
    except Exception:
        return {}


def save_results(runs: dict, path: Path = RESULTS) -> None:
    """Atomic write: temp file in the same dir, then os.replace. A crash mid-write cannot
    truncate previously recorded runs."""
    path.parent.mkdir(parents=True, exist_ok=True)
    payload = {
        "experiment": "non-empty-registry consensus reliability, 5 controlled runs",
        "contract": deployment()["contract_address"],
        "runs": dict(sorted(runs.items(), key=lambda kv: int(kv[0]))),
    }
    fd, tmp = tempfile.mkstemp(dir=str(path.parent), suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(payload, f, indent=2)
        os.replace(tmp, path)
    except BaseException:
        if os.path.exists(tmp):
            os.unlink(tmp)
        raise


def checkpoint(runs: dict, result: dict, path: Path = RESULTS) -> dict:
    """Record ONE result and flush immediately."""
    runs[str(result["run"])] = result
    save_results(runs, path)
    return runs


def safe_read(client, acct, addr, fn, args=None):
    """Optional state read. A gen_call outage records null + the error and never crashes."""
    try:
        return gl_read(client, acct, addr, fn, args), None
    except Exception as e:
        return None, f"{type(e).__name__}: {str(e)[:120]}"


# --- chain / github ---------------------------------------------------------------------------

def evidence_size(owner: str, repo: str) -> dict:
    """Replicate the contract's evidence picker to size the payload the leader will pin."""
    try:
        meta = requests.get(f"https://api.github.com/repos/{owner}/{repo}",
                            headers=GH, timeout=30).json()
        branch = meta.get("default_branch") or "main"
        tree = requests.get(
            f"https://api.github.com/repos/{owner}/{repo}/git/trees/{branch}?recursive=1",
            headers=GH, timeout=30).json()
        paths = [n["path"] for n in tree.get("tree", []) if n.get("type") == "blob"]

        readmes = sorted([p for p in paths if p.split("/")[-1].lower().startswith("readme")],
                         key=lambda p: (p.count("/"), p))
        readme_len = 0
        if readmes:
            r = requests.get(
                f"https://raw.githubusercontent.com/{owner}/{repo}/{branch}/{readmes[0]}",
                headers=GH, timeout=30)
            readme_len = min(len(r.text), MAX_README)

        scored = []
        for p in paths:
            low = p.lower()
            if any(x in low for x in EXCLUDED) or low.split("/")[-1].startswith("readme"):
                continue
            s = 100 if low.startswith("contracts/") else 0
            if any(low.endswith(e) for e in CORE):
                s += 60
            elif any(low.endswith(e) for e in SUPPORTING):
                s += 30
            else:
                continue
            s -= p.count("/") * 5
            scored.append((-s, p))
        scored.sort()

        files_len = 0
        for _s, p in scored[:MAX_FILES]:
            r = requests.get(
                f"https://raw.githubusercontent.com/{owner}/{repo}/{branch}/{p}",
                headers=GH, timeout=30)
            files_len += min(len(r.text), MAX_FILE)

        return {"readme_chars": readme_len, "files_chars": files_len,
                "evidence_chars": readme_len + files_len}
    except Exception as e:
        return {"readme_chars": None, "files_chars": None, "evidence_chars": None,
                "evidence_error": f"{type(e).__name__}: {str(e)[:80]}"}


def describe_tx(client, tx_id: str) -> dict:
    """Read a GenLayer transaction's terminal consensus state. Polls the GenLayer tx id — never
    eth_getTransactionReceipt, which does not accept a GenLayer id."""
    tx = client.get_transaction(transaction_hash=tx_id)
    rnd = tx.get("last_round") or {}
    votes = rnd.get("validator_votes_name") or []
    created = int(tx.get("created_timestamp") or 0)
    voted = int(tx.get("last_vote_timestamp") or 0)
    return {
        "genlayer_tx": tx_id,
        "status": tx.get("status_name"),
        "result": tx.get("result_name"),
        "execution": tx.get("tx_execution_result_name"),
        "rounds": tx.get("num_of_rounds"),
        "votes": votes,
        "n_agree": votes.count("AGREE"),
        "n_timeout": votes.count("TIMEOUT"),
        "n_violation": votes.count("DETERMINISTIC_VIOLATION"),
        "elapsed_s": (voted - created) if (created and voted) else None,
    }


def poll_to_terminal(client, tx_id: str, max_wait_s: int = 1800) -> dict:
    t0 = time.time()
    while time.time() - t0 < max_wait_s:
        info = describe_tx(client, tx_id)
        if info["status"] in TERMINAL:
            return info
        time.sleep(15)
    info = describe_tx(client, tx_id)
    info["note"] = f"no terminal state within {max_wait_s}s"
    return info


# --- one run ----------------------------------------------------------------------------------

def do_run(client, acct, addr, spec: dict, submit: bool) -> dict:
    owner, repo = spec["repo"].rstrip("/").split("/")[-2:]
    out = {"run": spec["run"], "repo": spec["repo"]}
    out.update(evidence_size(owner, repo))

    if spec.get("tx") and not submit:
        # Reconstruct an already-submitted run from the chain.
        out["registry_before"] = spec.get("registry_before")
        out.update(describe_tx(client, spec["tx"]))
        out["source"] = "reconstructed-from-chain"
        return out

    reg, reg_err = safe_read(client, acct, addr, "get_registry_count")
    checks_before, _ = safe_read(client, acct, addr, "get_check_count")
    out["registry_before"] = int(reg) if reg is not None else None
    if reg_err:
        out["registry_before_error"] = reg_err

    print(f"\n--- run {spec['run']}: {spec['repo']}", flush=True)
    print(f"    evidence={out.get('evidence_chars')} chars | registry_before={out['registry_before']}",
          flush=True)

    tx_id = client.write_contract(address=addr, function_name="check_repo", args=[spec["repo"]])
    tx_id = tx_id if isinstance(tx_id, str) else tx_id.hex()   # already the GenLayer tx id
    print(f"    genlayer tx: {tx_id}", flush=True)
    out["genlayer_tx"] = tx_id
    out["source"] = "submitted"

    out.update(poll_to_terminal(client, tx_id))
    print(f"    -> {out['status']} / {out['result']}  votes={out['votes']}  ({out['elapsed_s']}s)",
          flush=True)

    # Post-tx state reads are OPTIONAL: an outage records null, never crashes.
    n_checks, err1 = safe_read(client, acct, addr, "get_check_count")
    n_reg, err2 = safe_read(client, acct, addr, "get_registry_count")
    out["checks_after"] = int(n_checks) if n_checks is not None else None
    out["registry_after"] = int(n_reg) if n_reg is not None else None
    if err1 or err2:
        out["state_read_error"] = err1 or err2

    if checks_before is not None and n_checks is not None:
        out["committed"] = int(n_checks) > int(checks_before)
    else:
        out["committed"] = None

    if n_checks is not None and out.get("committed"):
        rec, err = safe_read(client, acct, addr, "get_check", [str(int(n_checks))])
        if rec:
            out["verdict"] = rec.get("verdict")
            out["score"] = rec.get("similarity_score")
            out["most_resembles_id"] = rec.get("most_resembles_id")
            out["registered"] = rec.get("registered")
        elif err:
            out["verdict_read_error"] = err
    return out


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--only", help="comma-separated run numbers, e.g. 4,5")
    ap.add_argument("--start-run", type=int)
    ap.add_argument("--resume", action="store_true",
                    help="reconstruct known runs, submit only the ones with no tx")
    ap.add_argument("--force", action="store_true", help="allow overwriting a recorded run")
    ap.add_argument("--dry-run", action="store_true")
    args = ap.parse_args()

    only = {int(x) for x in args.only.split(",")} if args.only else None
    existing = load_results()

    client, acct = connect()
    addr = deployment()["contract_address"]

    # Reconstruct any known-but-unrecorded run so runs 1-3 are always preserved in the output.
    for spec in RUNS:
        if spec.get("tx") and str(spec["run"]) not in existing:
            existing = checkpoint(existing, do_run(client, acct, addr, spec, submit=False))

    todo = select_runs(RUNS, existing, only=only, start_run=args.start_run,
                       resume=args.resume, force=args.force)
    todo = [t for t in todo if not t.get("tx")]  # never re-submit an already-submitted repo

    print(f"contract : {addr}")
    print(f"recorded : runs {sorted(int(k) for k in existing)}")
    print(f"to submit: runs {[t['run'] for t in todo]}")
    if args.dry_run:
        print("(dry run — nothing submitted)")
        return 0

    for spec in todo:
        existing = checkpoint(existing, do_run(client, acct, addr, spec, submit=True))

    print(f"\nwrote {RESULTS.relative_to(ROOT)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
