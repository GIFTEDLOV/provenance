"""
ONE live check_repo against Bradbury. Reports the three make-or-break signals:
  1. did the GitHub fetch land inside the validator sandbox (README + source files in evidence)?
  2. did validators reach AGREE, or UNDETERMINED / timeout?
  3. what verdict / score / reasoning came back, and did it register?
"""

import base64
import json
import sys

from genlayer_py.types import TransactionStatus

from gl import connect, deployment, read

DEFAULT_REPO = "https://github.com/GIFTEDLOV/verifyai"


def main() -> int:
    global REPO
    REPO = sys.argv[1] if len(sys.argv) > 1 else DEFAULT_REPO
    dep = deployment()
    addr = dep["contract_address"]
    client, account = connect()

    print(f"contract : {addr}")
    print(f"before   : get_registry_count() = {read(client, account, addr, 'get_registry_count')}")
    print(f"submitting check_repo({REPO!r})\n")

    tx_hash = client.write_contract(address=addr, function_name="check_repo", args=[REPO])
    tx_hash = tx_hash if isinstance(tx_hash, str) else tx_hash.hex()
    print(f"TX HASH: {tx_hash}")
    print("waiting for ACCEPTED (5s interval, up to 90 retries = 7.5 min)...\n")

    try:
        tx = client.wait_for_transaction_receipt(
            transaction_hash=tx_hash, status=TransactionStatus.ACCEPTED,
            interval=5000, retries=90, full_transaction=True,
        )
    except Exception as e:
        print(f"WAIT FAILED: {type(e).__name__}: {e}")
        print(f"inspect with: python scripts/inspect_tx.py {tx_hash}")
        return 1

    print("=" * 70)
    print("2) CONSENSUS")
    print("=" * 70)
    print("status      :", tx.get("status_name"))
    print("result      :", tx.get("result_name"))
    print("execution   :", tx.get("tx_execution_result_name"))
    print("rounds      :", tx.get("num_of_rounds"))

    cd = tx.get("consensus_data") or {}
    votes = cd.get("validator_votes_name") or []
    print("validators  :", len(votes), "->", votes)

    leader = (cd.get("leader_receipt") or [{}])
    leader = leader[0] if isinstance(leader, list) and leader else (leader if isinstance(leader, dict) else {})

    print("\n" + "=" * 70)
    print("1) GITHUB FETCH INSIDE THE SANDBOX")
    print("=" * 70)
    evidence = None
    raw = leader.get("result") or leader.get("calldata")
    payload = _decode_leader_payload(raw)
    if payload and isinstance(payload, dict) and "evidence" in payload:
        evidence = payload["evidence"]
    if evidence:
        readme = evidence.get("readme", "")
        files = evidence.get("files", [])
        print("repo        :", evidence.get("repo"))
        print("description :", (evidence.get("description") or "")[:100])
        print("language    :", evidence.get("language"))
        print(f"README      : {len(readme)} chars  {'FETCHED' if readme else 'EMPTY'}")
        for f in files:
            print(f"  file      : {f.get('path')}  ({len(f.get('content',''))} chars)")
        print(f"source files: {len(files)}")
        print("\n--- README head ---")
        print(readme[:400])
    else:
        print("could not decode evidence from leader receipt; raw leader keys:", list(leader.keys()))
        print(json.dumps(leader, indent=2, default=str)[:1500])

    print("\n" + "=" * 70)
    print("3) VERDICT + STORED STATE")
    print("=" * 70)
    n_checks = read(client, account, addr, "get_check_count")
    n_reg = read(client, account, addr, "get_registry_count")
    print(f"get_check_count()    = {n_checks}")
    print(f"get_registry_count() = {n_reg}")

    if int(n_checks) >= 1:
        latest = str(int(n_checks))
        rec = read(client, account, addr, "get_check", [latest])
        print("\ncheck record #1:")
        for k in ("check_id", "repo_url", "verdict", "similarity_score",
                  "most_resembles_id", "most_resembles_url", "registered", "submitter", "epoch"):
            print(f"  {k:19}: {rec.get(k)}")
        print(f"\n  reasoning:\n    {rec.get('reasoning')}")

    if int(n_reg) >= 1:
        proj = read(client, account, addr, "get_registry", [10, 0])
        print("\nregistry:")
        print(json.dumps(proj, indent=2, default=str)[:1200])

    return 0


def _decode_leader_payload(raw):
    """The leader's return travels as calldata/base64 depending on node version."""
    if raw is None:
        return None
    if isinstance(raw, dict):
        for key in ("raw", "data", "result"):
            if key in raw:
                return _decode_leader_payload(raw[key])
        return raw
    if isinstance(raw, str):
        for attempt in (lambda s: json.loads(s),
                        lambda s: json.loads(base64.b64decode(s).decode("utf-8", "ignore")),
                        lambda s: json.loads(bytes.fromhex(s.removeprefix("0x")).decode("utf-8", "ignore"))):
            try:
                out = attempt(raw)
                if isinstance(out, dict):
                    return out
            except Exception:
                continue
        # calldata-encoded bytes containing our JSON string
        try:
            import eth_utils
            from genlayer_py.abi import calldata
            dec = calldata.decode(eth_utils.hexadecimal.decode_hex("0x" + raw.removeprefix("0x")))
            return _decode_leader_payload(dec)
        except Exception:
            return None
    if isinstance(raw, (bytes, bytearray)):
        try:
            return json.loads(bytes(raw).decode("utf-8", "ignore"))
        except Exception:
            return None
    return None


if __name__ == "__main__":
    sys.exit(main())
