# Validator-LLM Isolation Probe

**A diagnostic. Not production.**

## Why

The first matrix (`diagnostics/bradbury_probe`) settled three hypotheses and raised one:

| Probe | Result |
|---|---|
| `noop` | 3/3 AGREE |
| `large_return` (12k chars) | 3/3 AGREE |
| `fetch_pipeline` (5–6 real web calls) | **3/3 AGREE, 10–13s — the most stable probe** |
| `llm_leader` (1 leader `exec_prompt`) | **1/3 — two `LEADER_TIMEOUT`s** |

GitHub fetching and payload transport are dead as hypotheses. `gl.nondet.exec_prompt` is strongly
implicated. But those probes' validators made **no LLM call**, so the *validator-side* LLM path —
which is what PROVENANCE actually does — was never tested.

## The four probes

| Probe | Leader LLM | Validator LLM | Isolates |
|---|---|---|---|
| `probe_noop_control()` | 0 | 0 | Same-window Bradbury latency control |
| `probe_llm_leader_only()` | 1 | 0 | Repeat of matrix 1, in this time window |
| `probe_llm_rederive()` | 1 | **1 per validator** | **PROVENANCE's current architecture** |
| `probe_llm_noncomparative()` | 1 | **1 per validator** | Source-grounded alternative |

B, C and D send the **byte-identical** leader prompt (13,646 chars, sha256 `df097206…`, pinned in
`fixtures.py` and test-enforced). Nothing varies between them but validator architecture — no run
number, timestamp, sender, tx id, block value or randomness enters any prompt.

## Why D does not call `gl.eq_principle.prompt_non_comparative`

Inspected in the pinned SDK (`py-lib-genlayer-std:11rhn002…`, `gl/eq_principle.py:96-159`):

- It is a **complete nondet block** ending in `vm.run_nondet.lazy(...)` — `run_nondet`, the API we
  proved discards a validator's bool on leader error (`tests/sdk/test_run_nondet_matrix.py`).
- Its **leader** runs the `EqNonComparativeLeader` template, which would **replace our production
  prompt** and destroy the comparison.

So D uses that principle's **exact underlying pinned implementation** — one
`ExecPromptTemplate` / `EqNonComparativeValidator` gl_call per validator, decoded to a bool by
`_decode_nondet` — inside our own `run_nondet_unsafe`, keeping the production leader prompt intact.

D also enforces the **deterministic** criteria (a copy verdict must name a valid registered id;
ORIGINAL must have an empty id) in code *before* the template call. Those are rules, not judgments,
and a test caught the probe agreeing with a malformed leader result when they were left to the model.

## Reading the results

Two reliability figures are computed per probe, and the distinction is mandatory:

1. **Unconditional** success out of 3.
2. **Conditional** validator success *among runs where the leader returned* — because a
   `LEADER_TIMEOUT` says nothing whatsoever about validator architecture.

- `leader_only` fails as often as C and D → leader `exec_prompt` remains the blocker; validator
  architecture cannot fix a leader that never returns.
- `leader_only` passes but C times out → independent re-derivation materially worsens reliability.
- C fails more than D → source-grounded validation is the stronger production candidate.
- C and D fail alike after leaders return → validator LLM capacity is the dominant remaining problem.
- All pass → highly stochastic/time-window dependent; **do not declare it solved** — compare against
  matrix 1 and take a larger sample.

## Safety (test-enforced)

No storage. Cannot import, call, read or mutate PROVENANCE. Zero web calls in every method. All four
use `run_nondet_unsafe`. Probe address goes to `diagnostics/validator_llm_probe/deployment.json`,
never `deploy/deployment.json`.

```bash
python diagnostics/validator_llm_probe/deploy_probe.py
python diagnostics/validator_llm_probe/run_matrix.py
```
