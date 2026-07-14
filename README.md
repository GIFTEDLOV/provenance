<div align="center">

# PROVENANCE

### Trustless originality checks for GenLayer submissions — submit a repo URL, get a permanent on-chain verdict.

**AI-validator originality consensus on GenLayer · Bradbury testnet (chain 4221)**

</div>

---

> **Status: in development.** Stage 1 (contract logic + direct-mode tests) in progress.
> The full README — architecture, consensus design, and engineering notes — lands with the
> `docs:` commit once the contract is deployed and verified live on Bradbury.

## What is PROVENANCE?

Builders copy already-rewarded projects, rename the examples, and lightly modify the boilerplate.
Checking for that today is a manual, centralized judgment call. PROVENANCE makes it trustless:
submit a public GitHub repo URL, and AI validators fetch the actual repo, compare its core idea and
infrastructure against a growing on-chain registry of known projects, and reach consensus on a
permanent verdict — `ORIGINAL`, `DERIVATIVE`, or `LIKELY_COPY` — with a similarity score, the
project it most resembles, and the reasoning behind it.

Every repo that comes back `ORIGINAL` is registered, so the corpus grows and every future check
gets stronger.

## Layout

| Path | Contents |
|------|----------|
| `contracts/` | The Intelligent Contract (`provenance.py`) |
| `tests/direct/` | Fast direct-mode tests (mocked web + LLM) |
| `deploy/` | `.env`-driven Bradbury deploy + committed `deployment.json` |
| `scripts/` | On-chain smoke test / finalize helpers |
| `web/` | Frontend (submit, verdict card, public registry, recent-checks feed) |
| `readme-assets/` | Screenshots referenced by this README |

## Engineering notes

Things that were not obvious, learned building this on GenLayer.

**Only the leader's RETURN VALUE reaches the validators.** This is the single most important
constraint in the non-deterministic block. Anything the leader computes and keeps in a local
variable is invisible to the validators — they run the same closure on their own node, so a local
is not shared state, it is something each validator would have to *re-derive*. If that derivation
is a web fetch, every validator hits GitHub separately, each gets different bytes (GitHub responses
vary between calls, rate limits, ordering), and they judge different evidence and never converge.
The fix is structural: **fetch once, RETURN the fetched evidence, and have validators judge the
returned content.** `_run_check` does this — `leader_fn` returns
`{"evidence": …, "judgment": …}`, and `validator_fn` reads the evidence out of
`leaders_res.calldata` and never calls `_fetch_repo_evidence` on its success path. The one place
validators *do* fetch independently is `_handle_leader_error`, and only when the leader already
failed, to tell a deterministic 404 apart from a transient 5xx.

`tests/direct/test_validator_consensus.py::test_validator_judges_pinned_evidence_without_refetching`
is the permanent guard: it deletes every web mock before running the validator, so a validator that
re-fetched would blow up instead of silently diverging on-chain.

**Validators agree on the VERDICT, not on the leader's fingerprint prose.** Consensus is gated on
the coarse signal only — the verdict tier plus `most_resembles_id`, an id the *contract* supplies
from the registry snapshot rather than one the model invents. `similarity_score` and `reasoning`
are stored but never compared: identical prompts drift tens of points between calls and produce
entirely different sentences, so gating consensus on either would hang the transaction. Two honest
validators are free to phrase their reasoning differently and score the overlap differently, and
still agree that a repo is a `LIKELY_COPY` of project 4. That is a real design property, not an
accident of tolerance.

**Incoherent model output is coerced deterministically, on every node.** An invented
`most_resembles_id` is discarded (ids come from the contract, never the model), and a copy verdict
that names nobody collapses to `ORIGINAL` — an accusation must have a defendant. Both rules live in
`_coerce_judgment`, which leader and validator both call, so two nodes normalize the same garbage
into the same answer instead of disagreeing about it.

**Direct mode never runs the validator.** `gl.vm.run_nondet` in the test harness executes the
leader closure and merely *captures* the validator closure. A green direct-mode suite therefore
says nothing about consensus unless you explicitly drive `vm.run_validator()` — which is why
`test_validator_consensus.py` exists alongside the leader-path tests.

**An empty registry makes `ORIGINAL` nearly tautological.** With no registered projects,
`valid_ids` is empty, so every `most_resembles_id` coerces to `""` and every verdict collapses to
`ORIGINAL` regardless of what the model returned. The first live check therefore proves the
plumbing (fetch, evidence transport, coercion) but not that independent judgments converge on a
contested verdict. The first meaningful consensus test is the first check against a *non-empty*
registry.

**Observed on Bradbury.** First live `check_repo` reached `ACCEPTED` / `AGREE` in one round, with
validator votes `[AGREE, AGREE, AGREE, AGREE, TIMEOUT]`. `TIMEOUT` is not `DISAGREE` — that
validator's execution ran past its deadline rather than diverging. It is a latency warning worth
watching: `_build_prompt` appends every registered fingerprint, so the prompt grows with the
corpus, and timeout pressure grows with it. A top-N pre-filter is the lever if it worsens.

**`genlayer_py` 0.16.3 cannot read from the current Bradbury node.** The node answers `gen_call`
with a rich object (`{data, status, logs, …}`) while the SDK does `"0x" + enc_result` assuming a
bare hex string, and dies with `TypeError` at `contracts/actions.py:86`. Reads go through the
provider directly and decode `result["data"]` — see `scripts/gl.py::read()`.

## Retry policy

**Bradbury transaction completion is intermittent and time-correlated.** Three diagnostic matrices
(`diagnostics/`) established this: transactions fail with `LEADER_TIMEOUT` regardless of workload —
including a probe making **zero LLM calls, zero web calls**, returning a two-key dict, which still
timed out at 392s. Failures arrive in bursts that hit whatever happens to be running. A 1,000-char
prompt failed more often than the 13,646-char production one. **Nothing in this contract causes it,
and no contract change fixes it.** Ruled out by experiment: GitHub fetch, payload transport, prompt
workload, validator LLM execution, validator architecture, and `exec_prompt` as a necessary cause.

The safe response is a *controlled* retry. The hazard is a duplicate registration — a retry fired
while an earlier attempt is still alive and about to commit. `scripts/retry_policy.py` is the guard
(pure, no I/O, 28 tests). **A retry is permitted only when all four hold:**

1. the previous GenLayer transaction is in a genuine **terminal failure** state;
2. it **did not commit**;
3. `get_check_by_url(normalized_url)` confirms **no stored check** exists;
4. **no earlier attempt** for that URL is still pending or unresolved.

**Retryable:** `LEADER_TIMEOUT`, `VALIDATORS_TIMEOUT`, `UNDETERMINED`, `CANCELED`, and an explicitly
`[TRANSIENT]` or `[LLM_ERROR]` leader error — in every case only when nothing committed.

**Never retryable:** `ACCEPTED`/`FINALIZED` with a stored verdict; a duplicate URL that already has a
check; a deterministic `[EXPECTED]`/`[EXTERNAL]` error (an invalid URL or a missing/private repo will
reproduce exactly); or **any state that is still unresolved**.

**Never retry on OUR failure rather than the chain's.** A local HTTP timeout, an SDK polling
exception, an unknown status code (Bradbury returned status `14`, which the pinned SDK cannot even
decode — see `diagnostics/SDK_ISSUES.md`), or a failed RPC read all leave the transaction's real
state *unknown*. It may be mid-flight and about to commit. **Recover the actual chain state first**,
then decide. Unknown is not the same as failed.

## License

MIT — see [LICENSE](./LICENSE).
