# Validator-LLM Isolation — Results and Analysis

Probe `0x92247aEB967B02686b880a5c268f506729145D2C` (deploy tx `0xeac25acf…27ab`, ACCEPTED/AGREE 5/5).
12 calls, 4 methods × 3 rounds, interleaved, strictly sequential, 12 unique transaction ids.
Raw data: `results.json` (preserved exactly as captured; never rewritten).

Leader prompt: **13,646 chars, sha256 `df097206698ab195f5858ec6e38a33b021d0790d1f7073daabd792591fcf28d6`** —
byte-identical across `llm_leader_only`, `llm_rederive` and `llm_noncomparative`, so any difference
between them is attributable to **validator architecture alone**.

## The 12 runs

| # | Rnd | Method | Status | Result | Execution | Votes | Elapsed |
|---|---|---|---|---|---|---|---|
| 1 | 1 | noop_control | ACCEPTED | AGREE | FINISHED_WITH_RETURN | `[A,A,A,A,A]` | 8s |
| 2 | 1 | llm_leader_only | **LEADER_TIMEOUT** | IDLE | NOT_VOTED | `[NV×5]` | 6s |
| 3 | 1 | llm_rederive | ACCEPTED | AGREE | FINISHED_WITH_RETURN | `[TO,A,A,TO,A]` | 86s |
| 4 | 1 | llm_noncomparative | **LEADER_TIMEOUT** | IDLE | NOT_VOTED | `[NV×5]` | 7s |
| 5 | 2 | llm_noncomparative | ACCEPTED | AGREE | FINISHED_WITH_RETURN | `[TO,A,TO,A,A]` | 28s |
| 6 | 2 | noop_control | ACCEPTED | AGREE | FINISHED_WITH_RETURN | `[A,A,A,A,A]` | 9s |
| 7 | 2 | llm_rederive | ACCEPTED | AGREE | FINISHED_WITH_RETURN | `[A,TO,A,A,A]` | 39s |
| 8 | 2 | llm_leader_only | ACCEPTED | AGREE | FINISHED_WITH_RETURN | `[A,A,A,A,A]` | 34s |
| 9 | 3 | llm_rederive | ACCEPTED | AGREE | FINISHED_WITH_RETURN | `[A,A,A,A,TO]` | 76s |
| 10 | 3 | llm_leader_only | ACCEPTED | AGREE | FINISHED_WITH_RETURN | `[A,A,A,A,A]` | 20s |
| 11 | 3 | noop_control | ACCEPTED | AGREE | FINISHED_WITH_RETURN | `[A,A,A,A,A]` | 8s |
| 12 | 3 | llm_noncomparative | **LEADER_TIMEOUT** | IDLE | **FINISHED_WITH_RETURN** | `[NV×5]` | 29s |

## Three distinct metrics (run 12 is why)

Run 12 produced a `Return` — `execution = FINISHED_WITH_RETURN` — yet ended `LEADER_TIMEOUT` with
**no validator ever voting**. That is a **result-delivery / deadline failure occurring BEFORE
validator voting began**. It is *not* evidence against validator logic, and collapsing it into a
"validator reliability" figure would be wrong. Hence three separate metrics:

| Method | 1. Leader produced a Return | 2. Validator voting began | 3. Consensus success given voting began |
|---|---|---|---|
| `noop_control` | 3/3 | 3/3 | **3/3** |
| `llm_leader_only` | 2/3 | 2/3 | **2/2** |
| `llm_rederive` (**current PROVENANCE**) | 3/3 | 3/3 | **3/3** |
| `llm_noncomparative` | 2/3 | **1/3** | **1/1** |

Unconditional transaction success: `noop` 3/3, `leader_only` 2/3, `rederive` 3/3, `noncomparative` 1/3.

Failure classification:
- **Leader never returned:** runs 2, 4 (`NOT_VOTED` execution).
- **Leader returned but result never reached validators:** run 12.
- **Validator-caused consensus failure: ZERO.**

## What the data supports

**Every failed transaction failed before validators produced votes. No validator-side consensus
failure was demonstrated.** That is the supported cross-probe conclusion — and it is narrower than
"all three LLM methods fail at the same rate", which the data does **not** support (2/3, 3/3, 1/3).

**Quorum resilience, not improved reliability.** `llm_rederive` absorbed **four** minority validator
`TIMEOUT` votes across its three runs and still reached consensus every time. That proves the
5-validator quorum tolerates stray validator timeouts *after successful leader delivery*. It does
**not** prove that validator re-derivation improves leader-return reliability — validator execution
strictly follows leader execution, so it cannot.

**Zero `DETERMINISTIC_VIOLATION` votes** across all 12 (and across all 24 probe transactions to date).

## Elapsed (successful runs)

| Method | Median | Range |
|---|---|---|
| `noop_control` | 8s | 8–9s |
| `llm_leader_only` | 27s | 20–34s |
| `llm_rederive` | 76s | 39–86s |
| `llm_noncomparative` | 28s | 28s |

Re-derivation costs roughly 2–3× wall-clock over leader-only.

## Recommendation: keep independent re-derivation

Retain PROVENANCE's current validator architecture (`llm_rederive`). The case rests on:

- it performs **genuine independent substantive verification** — each validator forms its own verdict;
- **3/3 conditional success** in this sample;
- **no validator-caused failure observed** in any probe;
- the alternative would swap real re-judgement for a weaker structural / rubber-stamp check.

It does **not** rest on any claim that re-derivation improves reliability. It cannot, and this
experiment does not show it does.

**The remaining blocker is leader-side delivery of the `exec_prompt` result — 3 of 12 runs, all in
LLM methods, none in `noop`. No validator architecture can fix that.** Sample is n=3 per cell;
these figures cannot separate a stochastic ~1-in-4 failure from a systematic one.
