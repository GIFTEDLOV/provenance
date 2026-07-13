"""
Shared Bradbury helpers.

`read()` exists because genlayer_py 0.16.3's `read_contract` is incompatible with the current
Bradbury node: the node answers `gen_call` with a rich object

    {"data": "<hex>", "status": {...}, "logs": [...], ...}

while the SDK does `"0x" + enc_result` assuming `result` is a bare hex string, and dies with
`TypeError: can only concatenate str (not "dict") to str`
(genlayer_py/contracts/actions.py:86). We call the provider directly and decode `result["data"]`.
"""

import json
from pathlib import Path

import eth_utils
from eth_account import Account
from genlayer_py import create_client
from genlayer_py.abi import calldata
from genlayer_py.abi.transactions import serialize
from genlayer_py.chains import testnet_bradbury
from genlayer_py.contracts.utils import make_calldata_object

ROOT = Path(__file__).resolve().parents[1]


def load_env() -> dict:
    env = {}
    for line in (ROOT / ".env").read_text(encoding="utf-8").splitlines():
        s = line.strip()
        if s and not s.startswith("#") and "=" in s:
            k, v = s.split("=", 1)
            env[k.strip()] = v.strip()
    return env


def deployment() -> dict:
    return json.loads((ROOT / "deploy" / "deployment.json").read_text(encoding="utf-8"))


def connect():
    account = Account.from_key(load_env()["ACCOUNT_PRIVATE_KEY"])
    return create_client(chain=testnet_bradbury, account=account), account


def read(client, account, address: str, function_name: str, args=None):
    """Read a view method, working around the SDK/node mismatch described above."""
    data = [
        calldata.encode(make_calldata_object(method=function_name, args=args or [], kwargs=None)),
        b"\x00",
    ]
    resp = client.provider.make_request(method="gen_call", params=[{
        "type": "read",
        "to": address,
        "from": account.address,
        "data": serialize(data),
        "transaction_hash_variant": "latest-nonfinal",
    }])
    result = resp["result"]
    status = result.get("status", {})
    if status.get("code") != 0:
        raise RuntimeError(f"gen_call failed: {status}")
    return calldata.decode(eth_utils.hexadecimal.decode_hex("0x" + result["data"]))
