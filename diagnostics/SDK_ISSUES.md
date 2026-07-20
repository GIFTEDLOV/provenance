# genlayer_py / Bradbury incompatibilities found while diagnosing PROVENANCE

Issue-ready notes. **No installed dependency has been patched** — every workaround lives in our own
diagnostic scripts.

---

## 1. Unknown transaction status code crashes `decode()` (`KeyError: '14'`)

**Severity: high.** It aborts a long-running experiment mid-flight and loses the in-flight
transaction id.

`genlayer_py/types/transactions.py:32-47` maps status numbers **0–13**:

```python
TRANSACTION_STATUS_NUMBER_TO_NAME = { "0": UNINITIALIZED, ..., "13": LEADER_TIMEOUT }
```

and `GenLayerRawTransaction.decode()` (line 516) does an unguarded lookup:

```python
"status_name": TRANSACTION_STATUS_NUMBER_TO_NAME[str(self.status)].value,
```

**Observed:** during the validator-LLM matrix, Bradbury transiently returned raw status **14**.
`client.get_transaction()` raised `KeyError: '14'` and killed the poller.

**The transaction itself was fine.** Reading the consensus data contract directly showed it went on
to reach `status=5` (ACCEPTED) / `result=1` (AGREE). We recovered its original id
(`0xd23d2a3d471079774c68264715c8ae62908aa723907d584324b97f0ea0256081`) from the consensus contract's
`NewTransaction` logs and **did not resubmit it** — a resubmission would have corrupted a fixed
3-calls-per-probe experiment design.

**Recommended upstream fix:** never raise on an unknown status. Return the numeric code verbatim
(e.g. `status_name: "UNKNOWN_14"`, `status: 14`) so callers can decide. A client library should not
crash because a node introduced a status it has not shipped a name for yet.

**Defensive wrapper (ours, test-only):** `diagnostics/*/resume_matrix.py` wraps
`GenLayerRawTransaction.decode` to catch `KeyError`, report the raw code verbatim, and treat unknown
codes as **non-terminal** so polling continues. We deliberately do **not** invent a name or guess a
meaning for an unknown code.

---

## 2. `read_contract` cannot decode Bradbury's `gen_call` response

`genlayer_py/contracts/actions.py:86`:

```python
prefixed_result = "0x" + enc_result      # assumes a bare hex string
```

The node answers with a rich object — `{"data": "<hex>", "status": {...}, "logs": [...], ...}` — so
this raises `TypeError: can only concatenate str (not "dict") to str`. **Every view call fails.**

**Workaround:** `scripts/gl.py::read()` calls the provider directly and decodes `result["data"]`.

---

## 3. Gas limit set to the raw `eth_estimateGas` result, with zero headroom

`genlayer_py/contracts/actions.py:309`:

```python
transaction["gas"] = self.provider.make_request("eth_estimateGas", params=[transaction])["result"]
```

`eth_estimateGas` returns the *minimum* gas that just succeeds. By inclusion time the consensus
contract's state has moved and the transaction **reverts before executing**. Observed: a `check_repo`
reverted having burned 852,233 of an 891,679 limit, while `eth_call` replayed cleanly.

**Workaround:** all our senders multiply the estimate by 3.

---

## 4. `write_contract` returns a GenLayer tx id, not an EVM hash

Not a bug — but it is easy to misuse, and it cost us a crashed script. Passing the returned value to
`eth_getTransactionReceipt` makes the node correctly answer `null`, and naive code then dies with
`TypeError: 'NoneType' object is not subscriptable` **after a perfectly good submission**. Poll it
with `client.get_transaction()` instead. Worth a docstring.

---

## 5. Direct-mode test harness: `_inject_message_to_fd0` cannot run on Windows

`gltest/direct/loader.py:293` unlinks a temp file that is still open as fd 0. POSIX allows this;
Windows raises `WinError 32`. **No contract can be deployed in direct mode on Windows.** The unlink
is the last statement — the injection has already succeeded — so only the cleanup fails.

**Workaround:** `tests/conftest.py` tolerates the cleanup failure and sweeps the temp files at exit.

---

## 6. Direct-mode test harness: no `ExecPromptTemplate` handler

`gltest/direct/wasi_mock.py` handles `ExecPrompt` but not `ExecPromptTemplate`, which is the gl_call
the SDK's own `eq_principle` templates issue. Any contract using them cannot be tested in direct mode.

**Workaround:** `diagnostics/validator_llm_probe/tests/conftest.py` adds a handler routing template
calls through the normal LLM mocks.

---

## 7. `get_transaction` has a SECOND unmapped-status crash site (`_decode_triggered_txs`)

**Severity: high.** Same class as issue #1, but a different code path — so the `decode()` workaround
in #1 does **not** cover it, and it kills a deploy/check poller after a perfectly good submission.

On testnet, `get_transaction` (`genlayer_py/transactions/actions.py:139`) calls `_decode_triggered_txs`,
which does an unguarded lookup on line 148:

```python
status = TRANSACTION_STATUS_NUMBER_TO_NAME[tx["status"]]
```

`TRANSACTION_STATUS_NUMBER_TO_NAME` maps only 0–13, so any transaction observed at an unmapped status
code raises `KeyError` here — exactly the failure #1 documents, in a second location. **Observed:**
polling the PROVENANCE directory deploy (`0xbd329316…`), `client.get_transaction()` crashed with
`KeyError: 'status'` while the deploy itself reached ACCEPTED/AGREE (confirmed via the consensus data
contract). Patching `GenLayerRawTransaction.decode` (our #1 workaround) is *insufficient*: if that
patch returns a dict without a numeric `status`, the lookup here raises `KeyError: 'status'` instead;
if it returns the raw code, the lookup raises `KeyError: <code>`. Either way `_decode_triggered_txs`
is reached before the caller ever sees the status.

**Recommended upstream fix:** guard the lookup — treat an unmapped status as "not FINALIZED/ACCEPTED"
and return `[]` (no triggered txs) rather than raising.

**Workaround (ours):** poll the raw status via the consensus data contract's
`getTransactionAllData(tx_id)` (index 3 = status, index 6 = recipient) instead of
`client.get_transaction()`. Crash-free because it never touches the SDK's status-name decode. Used in
the V3 directory deploy and live-check scripts.
