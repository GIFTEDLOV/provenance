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

## License

MIT — see [LICENSE](./LICENSE).
