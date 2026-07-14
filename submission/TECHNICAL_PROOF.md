# PROVENANCE — Technical proof

Everything below is measured, not asserted. Where a claim is inferred rather than verified, it says so.

## 1. Deployed contract

| | |
|---|---|
| **V2 (production)** | `0x1d0034c27bA7491B96491d6Bc3896229F22209F4` |
| Deploy transaction | `0xc883f662996370b0716557909356a1cd9ca68abd8c85dfa8dd869da1ed1b54be` |
| Deploy consensus | **ACCEPTED, 5/5 AGREE** |
| Source commit | `47297d2` |
| Source sha256 | `20e3fcf340a876bfd4a7430ee101d2c99937c28db821b35c9abc965e1829cf80` |
| Chain | GenLayer Testnet Bradbury, ID **4221** |

## 2. The V1 → V2 defect correction

V1 (`0x6436d618Df1D2bF4a5b222384341B9B1e3a95Df4`) shipped **two defects that made the entire
leader-failure path dead code**. Each hid the other, so neither could surface.

**Defect 1 — the wrapper discarded the validator's vote.** `gl.vm.run_nondet` wraps `validator_fn`
in `spawn_sandbox`, so a returned `bool` comes back as `Return` while a failed leader's result is a
`UserError`. Its guard `type(answer) is not type(leaders_result)` (pinned SDK, `gl/vm.py:241`) then
forces `False` — **silently throwing away whatever `_handle_leader_error` decided.**

**Defect 2 — wrong attribute.** `_handle_leader_error` read `leaders_res.data`. The pinned SDK's
`UserError` exposes `.message` and has **no `.data`**; it would have raised `AttributeError` even if
the wrapper had let it run.

**Proven, not assumed.** `tests/sdk/test_run_nondet_matrix.py` captures the pinned SDK's *own*
validator closures at `cloudpickle.dumps` and invokes them exactly as GenVM would, across five cases
under both APIs:

| Case | `run_nondet` | `run_nondet_unsafe` |
|---|---|---|
| Leader OK, validator returns `True` | AGREE | AGREE |
| **Leader `UserError`, validator returns `True`** | **DISAGREE** | **AGREE** |
| Leader `UserError`, validator returns `False` | DISAGREE | DISAGREE |
| Leader `UserError`, validator *raises* the same `UserError` | AGREE | receives the `UserError` |
| Leader `UserError`, validator raises a *different* one | DISAGREE | propagates |

V2 uses `run_nondet_unsafe`, which hands the leader's result straight to `validator_fn` and uses its
boolean **as** the vote — which is what a boolean-returning error handler requires.

## 3. Test totals

| Suite | Count |
|---|---|
| Contract direct-mode (mocked web + LLM) | 22 |
| Validator-path consensus | 8 |
| Leader-error path | 8 |
| Pinned-SDK behaviour matrix | 10 |
| Retry-policy state machine | 30 |
| Diagnostic probes | 61 |
| Script logic | 12 |
| **Python total** | **151** |
| Frontend unit + flow | 56 |
| Playwright browser (1440×900, 768×1024, 390×844) | 84 |
| **Total** | **291** |

`genvm-lint check` ✓ · `genvm-lint typecheck` ✓ on the production contract.

## 4. Controlled five-run production result

Five fresh public repositories, never submitted to V1 or V2, governed by `scripts/retry_policy.py`:

| Repository | Attempt | Status | Votes | Elapsed |
|---|---|---|---|---|
| `vantadrop` | 1 | ACCEPTED / AGREE | 4 agree, 1 timeout | 39s |
| `cipherwrap` | 1 | ACCEPTED / AGREE | 5 agree | 39s |
| `genlayer-social-data` | 1 | ACCEPTED / AGREE | 4 agree, 1 timeout | 1047s |
| `genlayer-price-feed` | **1** | **LEADER_TIMEOUT** — nothing committed | — | 30s |
| `genlayer-price-feed` | **2** | ACCEPTED / AGREE | 5 agree | 36s |
| `SealRoll` | 1 | ACCEPTED / AGREE | 3 agree, 1 timeout, 1 violation | 32s |

- **First-attempt success: 4 / 5.**
- **Eventual success within two controlled attempts: 5 / 5.**
- **Total attempts: 6.**
- **Sample size five — this does not prove general Bradbury reliability.**
- **No duplicate registration. No validator-logic consensus failure. No state divergence.**

**The retry policy earned its keep twice.** (a) When `get_check_by_url` returned the canonical
"no check" answer as raw `ReturnData` bytes and the reader could not decode it, the guard treated it
as *unknown* and **refused to submit anything at all** — conservative and correct. (b) `SealRoll`
reached ACCEPTED but the immediate read failed, so the runner recorded `committed=false`; the policy
**still refused to retry**, because ACCEPTED means committed regardless of what a flaky read says.
That refusal is what prevented a duplicate registration.

## 5. Diagnostic probes — what was ruled out

Three separate storage-free probe contracts were deployed and run. **44 probe transactions.**

| Probe | Result | Conclusion |
|---|---|---|
| `probe_fetch_pipeline` (5–6 real GitHub calls in-sandbox) | **3/3 AGREE, 10–13s** | **The GitHub fetch is NOT the failure source.** It was the *most stable* probe of all. |
| `probe_large_return` (12,000-char leader return) | **3/3 AGREE** | **Payload transport is NOT the failure source.** |
| `probe_llm_rederive` (1 leader + 1 LLM call *per validator* — the production architecture) | **3/3 AGREE**, conditional **3/3** | **Validator architecture is NOT the failure source.** |
| `probe_llm_noncomparative` (source-grounded alternative) | 1/3 | The alternative was **worse**; we kept independent re-derivation. |
| `probe_llm_tiny` (1,000-char prompt) | **2/5** | The *smallest* prompt was the *worst* arm. |
| `probe_llm_full` (13,646-char production prompt) | 3/5 | The production prompt **beat** the tiny one. |
| `probe_noop` (**zero LLM, zero web**, returns a 2-key dict) | **4/5 — one LEADER_TIMEOUT at 392s** | **Decisive.** |

**Across all 44 probe transactions, not one validator-caused consensus failure was ever observed.**
Every failure was the leader failing to deliver.

## 6. Failures are time-correlated Bradbury leader-completion events

The `probe_noop` result is the proof: a transaction doing **no LLM work and no web work** still hit
`LEADER_TIMEOUT` at **392 seconds**. Work is not the variable.

Failures arrive in **bursts**. In the 20-call workload matrix, round 4 took down `tiny`, `compact`
**and** `full` within 4–6 seconds of each other — then `noop` succeeded 9 seconds later. Round 2
stalled `full` and `noop` at 391s and 392s, the same ~390–400s signature seen in an earlier matrix
where a zero-work `noop` stalled at 397s.

**Prompt shrinking was rejected by this evidence.** We built the workload probe specifically to
justify swapping the production prompt for compact fingerprints. It did not: `compact` was no more
reliable than `full` (4/5 vs 3/5) and was the *slowest* arm on successful runs. We would have shipped
a pointless optimisation on the earlier evidence.

## 7. Retry-state-machine guarantees

`scripts/retry_policy.py` (pure, no I/O — 30 tests) and its faithful TypeScript port
`web/src/lib/retryPolicy.ts`. A retry requires **all four**:

1. previous transaction in a genuine terminal failure state;
2. nothing committed;
3. stored-check lookup **definitely absent**;
4. no earlier attempt pending or unresolved.

**Never retryable:** ACCEPTED/FINALIZED · a stored verdict · a duplicate URL · deterministic
`[EXPECTED]`/`[EXTERNAL]` errors · **any unresolved state** · a local timeout · an SDK exception · an
RPC outage · an unknown status code.

## 8. Three-state read model

Every stored-check lookup resolves to `stored` / `absent` / `unknown`. **`unknown` is never collapsed
into `absent`.**

On Bradbury a contract `UserError` arrives as a JSON-RPC *error* whose message embeds the contract's
message as raw `ReturnData` bytes:

```
execution failed: &genvm.VMResult{Kind:0x1, ReturnData:[]uint8{0x2e, 0x4, 0x64, 0x61, 0x74, 0x61, ...}}
```

A reader that cannot decode those bytes sees "an error" and would call it **absent** — then submit a
duplicate check for a repository that already has a permanent verdict. A node read outage carries
**no** `ReturnData` and means only that we do not know. Telling those apart is the safety boundary of
the application, and it is tested on both the Python and the TypeScript side.

## 9. SDK defects and workarounds

Catalogued in [`diagnostics/SDK_ISSUES.md`](../diagnostics/SDK_ISSUES.md). **None patched in place** —
every workaround lives in our own code.

| # | Defect | Workaround |
|---|---|---|
| 1 | `decode()` raises `KeyError` on an unknown status code. Bradbury returned **14**; the SDK maps 0–13. It killed a poller mid-run — **and the transaction had succeeded.** | Unknown codes reported verbatim, treated as **non-terminal**. Unknown is not failed. |
| 2 | `read_contract` does `"0x" + enc_result` but the node returns a rich object → `TypeError`. Every view call fails. | Call the provider directly, decode `result["data"]`. |
| 3 | Gas limit set to the raw `eth_estimateGas` result with zero headroom → the transaction reverts at inclusion. | 3× headroom. |
| 4 | `write_contract` returns a **GenLayer** tx id, not an EVM hash — easy to misuse. | Poll with `get_transaction()`. |
| 5 | `gltest` direct mode cannot deploy on Windows (unlinks a temp file still open as fd 0). | Tolerate the cleanup failure; sweep at exit. |
| 6 | `gltest` has no `ExecPromptTemplate` handler. | Added one in the probe's conftest. |

## 10. Frontend deployment

| | |
|---|---|
| Vercel project | `provenance` (dedicated) |
| Production URL | https://provenance-virid-six.vercel.app |
| Framework | Next.js 16, App Router |
| Env | `NEXT_PUBLIC_CONTRACT_ADDRESS`, `NEXT_PUBLIC_CHAIN_ID`, `NEXT_PUBLIC_RPC_URL` — **all public; no private variable exists** |

All four routes return 200 including hard refreshes. The V2 address is in the bundle; **no V1
address, no diagnostic probe address and no `localhost` URL** appears in production code or metadata.

## 11. Remaining unverified: the SealRoll readback

`SealRoll`'s transaction reached **ACCEPTED / AGREE** with **`FINISHED_WITH_RETURN`**, which means it
committed. But Bradbury's `gen_call` read endpoint went down before it could be read back, and it has
not recovered.

**We do not represent SealRoll's stored state as directly verified.** It is inferred from the
transaction outcome. It was **not** resubmitted — doing so would have required bypassing the very
safety model this project exists to demonstrate.
