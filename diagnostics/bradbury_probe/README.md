# Bradbury Execution Isolation Probe

**A diagnostic. Not production. Never deploy this as PROVENANCE, and never copy its validators
back into PROVENANCE.**

## Why

PROVENANCE's dominant live failure is `LEADER_TIMEOUT` — in the controlled five-run experiment
(`deploy/failure_rate.json`), **3 of 5 runs ended before the leader returned anything at all**.

Off-chain timing (`scripts/leader_stages.py`) showed the leader's GitHub work costs **~4s** and its
pure computation **~0.2ms**. That leaves **~388 seconds of a 392-second timeout unexplained**, and
it cannot be measured locally: there is no local GenVM, no validator LLM provider, and no node
scheduler.

This probe splits the leader's work into four independent transactions so the missing time can be
attributed to exactly one source.

## The four probes

| Probe | Web | LLM | Leader return | Isolates |
|---|---|---|---|---|
| `probe_noop()` | 0 | 0 | tiny | Consensus/node scheduling with ~zero work |
| `probe_large_return()` | 0 | 0 | **~12,000 chars** | Result payload transport/decoding |
| `probe_fetch_pipeline(url)` | **5–6** | 0 | small metrics only | GitHub execution inside the GenVM sandbox |
| `probe_llm_leader()` | 0 | **1** | small (verdict + id) | Leader `exec_prompt` / LLM provider |

`probe_fetch_pipeline` runs the *exact* production fetch (metadata → recursive tree → README →
≤3 code files, identical caps and normalization, snapshot of `contracts/provenance.py` @ `18a79c3`)
but returns only counts — never the evidence, so payload size stays out of the measurement.

`probe_llm_leader` issues exactly one `exec_prompt` with the production prompt shape: same
instructions, same untrusted-data fences, same JSON schema, same `response_format="json"`, same
coercion, over fixed ~10k-char evidence and a fixed one-project registry.

## Decision framework

- **`noop` fails** → baseline Bradbury scheduling/consensus problem, unrelated to PROVENANCE.
- **`noop` passes, `large_return` fails** → result transport/decoding contributes.
- **those pass, `fetch_pipeline` fails** → sandbox web execution contributes.
- **those pass, `llm_leader` fails** → **strong evidence the leader's LLM path is the dominant
  source.**
- **all four pass** → the failure emerges from validator-side independent LLM execution, from
  fetch+LLM composition, or from stochastic conditions. Next step would be an independent-LLM
  validator probe plus a combined probe.

## Safety properties (all test-enforced)

- **No storage.** Not one `TreeMap`, counter, or field. Nothing persists; nothing can be corrupted.
- **Never touches PROVENANCE** — no import, no call, no read of its registry, checks, counters, or
  `deploy/deployment.json`.
- Probe address lives in `diagnostics/bradbury_probe/deployment.json`, **never** in
  `deploy/deployment.json`.
- No transaction timestamp, sender, block data, or randomness enters any result — results must be
  reproducible or validators could not compare them exactly.
- All four methods use `run_nondet_unsafe` (matching the corrected production consensus API).

## ⚠️ The validator caveat

The validators in `probe_fetch_pipeline` and `probe_llm_leader` are **diagnostic-only**. They check
structure and bounded ranges instead of independently redoing the leader's work — *deliberately*,
so the experiment measures **leader** latency in isolation rather than leader+validator latency.

That is **not** acceptable production validation. PROVENANCE's validator independently re-judges the
leader's evidence with its own LLM call, and must continue to. The probe is safe only because it
stores nothing; in production a validator like this would be a rubber stamp.

## Running it

```bash
python diagnostics/bradbury_probe/deploy_probe.py    # writes deployment.json here, not deploy/
python diagnostics/bradbury_probe/run_matrix.py      # 12 runs, interleaved, checkpointed
```

`run_matrix.py` runs 4 probes × 3 rounds, strictly sequential, rotating the order each round so a
slow time window cannot systematically favour one probe. `results.json` is checkpointed atomically
after every terminal transaction. A local polling timeout is never recorded as a consensus
outcome — the tx id is preserved and re-queried until the chain reports a genuine terminal state.
