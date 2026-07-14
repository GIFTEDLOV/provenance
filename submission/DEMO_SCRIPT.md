# PROVENANCE — 2–3 minute demo script

**Live:** https://provenance-virid-six.vercel.app · **Contract:** `0x1d0034c27bA7491B96491d6Bc3896229F22209F4` (Bradbury, 4221)

---

### 0:00 — The problem (20s)

> "Hackathons drown in copies. Someone forks a winning project, renames the contract, changes the
> colours, and resubmits. A diff won't catch it — the copier changed the names, not the idea.
> Judging that needs *understanding*. But whoever does the judging has to be trusted by the person
> they're accusing. That's the hard part."

### 0:20 — Submit a repository (20s)

*Open the home page. Paste a GitHub URL.*

> "I paste a repository. Notice it immediately shows the normalized identity — `github.com/owner/repo`.
> Scheme, `.git`, trailing slashes, casing all get stripped, so the same project can't sneak in twice
> under two spellings."

*Click Check originality, confirm in the wallet.*

### 0:40 — Leader fetches the evidence once (25s)

> "One validator — the leader — fetches the repository: the README, the file tree, the main source
> files. And here's the key move: it fetches **once**, and *returns* those exact bytes.
>
> If every validator fetched independently, GitHub would hand each one slightly different bytes, they'd
> judge different evidence, and they could never agree. So the evidence is pinned."

### 1:05 — The analysing state (20s)

*Show the transaction card.*

> "The transaction card shows the real lifecycle, the validator votes and the elapsed time. It's saved
> locally — I can refresh, close the tab, come back, and it's still here. On Bradbury a check often
> takes a few minutes."

### 1:25 — Validator consensus (25s)

> "Now every validator re-judges that *same* pinned evidence with its own LLM call. They don't
> rubber-stamp the leader.
>
> But they only have to agree on two things: the **verdict tier**, and **which registered project it
> resembles**. The similarity score and the written reasoning are stored for you to read — but they're
> explicitly *not* what the validators agreed on. Two honest validators never write the same sentence,
> and identical prompts drift tens of points on the score. Gating consensus on either would hang the
> transaction forever."

### 1:50 — The verdict (20s)

*Open an ORIGINAL verdict page.*

> "ORIGINAL. It's permanent and public. The score is labelled informational. The reasoning is labelled
> the leader's own words. We're careful not to let a number masquerade as an agreed measurement."

### 2:10 — The registry flywheel (15s)

*Open /registry.*

> "Because it's ORIGINAL, it joins the registry — so the next check is judged against a bigger corpus.
> The system gets stronger every time it's used. Derivative and likely-copy verdicts are recorded
> permanently, but they don't join the registry."

### 2:25 — Retry safety and outages (20s)

*Show the read-outage banner / a retry card.*

> "Bradbury is intermittent — transactions can time out before any validator votes. So we retry. But
> carefully: only when the chain confirms the transaction is terminal **and** that no verdict was
> stored.
>
> If we *can't read the chain* — like right now — the retry button stays disabled. An unreadable state
> is not an empty one. Guessing would register the same repository twice, permanently."

### 2:45 — Why GenLayer (15s)

> "This needs a live web fetch and a natural-language judgment — a normal smart contract can't do
> either. And a server running an LLM can't be trusted to judge a dispute it has a stake in.
>
> GenLayer removes the operator. Multiple independent validators judge it themselves, and it only
> commits if they agree. That's the whole product."
