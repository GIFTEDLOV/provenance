# PROVENANCE — submission package

**Live:** https://provenance-virid-six.vercel.app
**Source:** https://github.com/GIFTEDLOV/provenance
**Contract (V2):** `0x1d0034c27bA7491B96491d6Bc3896229F22209F4` · GenLayer Bradbury, chain **4221**
**Release:** `v1.0.0`

PROVENANCE is a trustless originality adjudicator for GenLayer submissions. It fetches the actual
GitHub repository, pins the evidence for every validator, and uses independent AI re-judgment to
determine whether a project is original, derivative, or likely copied. Consensus is reached only on
stable decision fields, while every verdict remains permanently auditable on-chain.

## The documents

| File | What it is |
|---|---|
| [SUBMISSION.md](./SUBMISSION.md) | The submission itself — problem, why GenLayer is required, architecture, consensus design, measured results, honest limitations. **Start here.** |
| [DEMO_SCRIPT.md](./DEMO_SCRIPT.md) | A 2–3 minute demo walkthrough with timings and spoken lines. |
| [TECHNICAL_PROOF.md](./TECHNICAL_PROOF.md) | The evidence: deployed hashes, the V1→V2 defect and how it was proven, 291 tests, the controlled five-run production result, and the 44 diagnostic probe transactions that ruled out every contract-side cause of failure. |
| [../README.md](../README.md) | Full project README with architecture diagram and engineering notes. |

## The one-paragraph version

Hackathons drown in copies, and a diff cannot catch a copier who renames everything but the idea.
Judging originality needs *understanding* — but whoever judges must be trusted by the person they
accuse, and a server running an LLM cannot be. GenLayer removes the operator: the leader fetches the
repository **once** and returns those exact bytes, every validator independently re-judges that
**same pinned evidence** with its own LLM call, and the transaction commits only if they agree on the
**verdict tier** and on **which registered project it resembles**. The score and the reasoning are
stored and shown, but they are explicitly *not* what the validators agreed on.

## What we would want a judge to look at

1. **`tests/sdk/test_run_nondet_matrix.py`** — we did not trust the docs about
   `run_nondet` vs `run_nondet_unsafe`. We captured the pinned SDK's own validator closures and ran
   them. That test found a real defect that had made our entire leader-error path dead code.
2. **`diagnostics/`** — three deployed probe contracts, 44 transactions, which ruled out the GitHub
   fetch, the payload size, the prompt size and the validator architecture as causes of failure. One
   probe made **zero LLM calls and zero web calls** and still timed out at 392 seconds. That is what
   told us the problem was never ours.
3. **The retry policy** — `scripts/retry_policy.py` and its TypeScript port. `unknown` is never
   treated as `absent`, because an unreadable chain is not an empty one, and guessing would register
   a repository twice, permanently.

## Honest limitation, stated up front

Bradbury's transaction completion is intermittent, and its read endpoint is currently unavailable.
The live site handles this openly — an outage banner, stale-labelled cache, and a retry control that
**stays disabled while the chain cannot be read**. We measured 4/5 first-attempt success and 5/5
within two controlled attempts across five repositories. That is a sample of five, and it does not
prove Bradbury is reliable in general.
