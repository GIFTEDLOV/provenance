# Bradbury: contract reads jam once a contract's accepted transactions exceed ~100KB aggregate

**Severity: high.** A contract that accumulates enough (or large enough) accepted transactions
becomes permanently **unreadable** — every `gen_call` view fails — even though the chain, the RPC,
and the contract's transactions are all healthy. It does not self-heal and gets worse with each
write. Filed against GenLayer Testnet Bradbury (chain 4221), observed July 2026.

## Symptom

Every view call on our contract fails identically, across all hash variants:

```
gen_call failed (code=-32000): execution failed: failed to get contract state:
getting latest accepted transaction: failed to get latest accepted transactions: caller error
execution reverted
```

Two independent contracts (`0x1d0034c27bA7491B96491d6Bc3896229F22209F4`,
`0x6436d618Df1D2bF4a5b222384341B9B1e3a95Df4`) exhibit it. Writes still land and finalize; only
reads fail.

## What we ruled out (with evidence)

- **Not the network.** `eth_blockNumber` advanced 7 blocks in seconds; latest block timestamp was
  current; `eth_chainId` = `0x107d` (4221). Raw `curl` JSON-RPC, HTTP 200 in <1s.
- **Not the SDK.** The error comes straight from the node in the JSON-RPC body; reproduced with
  raw `eth_call`, bypassing `genlayer_py` entirely.
- **Not a stuck transaction.** Every transaction on both contracts is terminal (`FINALIZED`) per
  the consensus data contract (`getTransactionAllData`). Two writes recorded as `LEADER_TIMEOUT`
  self-resolved to `FINALIZED`/IDLE. `getLatestAcceptedTransactions(addr, N, 1)` returns 0 rows
  past the last slot — nothing PENDING/PROPOSING/COMMITTING/REVEALING anywhere.

## Root cause

The node's state read resolves current state via the consensus data contract's
`getLatestAcceptedTransactions(address, offset, count)` (0x85D7…7697). That call **reverts for our
contract when `count` spans the full accepted set**, while the singular
`getLatestAcceptedTransaction` and any single-row window succeed:

| call | result |
|---|---|
| `getLatestAcceptedTransactions(V2, 0, 1)` | OK, 1 row |
| `getLatestAcceptedTransactions(V2, 6, 1)` | OK, 1 row |
| `getLatestAcceptedTransactions(V2, 7, 1)` | OK, 0 rows (nothing stuck) |
| `getLatestAcceptedTransactions(V2, 0, 7)` | **execution reverted** |

It is driven by **aggregate return size, not row count**. Count sweep on V2 (7 accepted tx):

| rows | return bytes | result |
|---|---|---|
| 1 | 33,728 | OK |
| 4 | 80,384 | OK |
| 6 | 96,064 | OK |
| 7 | — | **revert** |

Control: an unrelated contract with **13** accepted transactions but small results returns its full
batch fine (**45,728 bytes**). More rows, fewer bytes → works. The revert window is ~(96KB, ~109KB].

Our transactions are large because each carries the leader's fetched repo evidence (README + source
files) in its eq-block output, recorded on-chain. Once the accepted set's aggregate ABI-encoded
return crosses the node cap, the batch the read depends on reverts.

## Impact

- Any contract with high write volume or large per-tx eq-outputs eventually becomes unreadable.
- Permanent (on-chain data is immutable) and monotonic (each write worsens it).
- Not recoverable by the contract owner: there is no prune/compact op, and no transaction reduces
  the accepted set. Even minimal-payload contracts hit the wall (~28 txns at the observed floor).

## Suggested fixes (node-side)

1. **Paginate the internal state read** so it never requests the full accepted set in one call
   (fetch newest-first in bounded windows, stop when state is resolved).
2. **Raise or remove the eth_call return-size / gas cap** for the internal state-resolution call.
3. **State snapshotting/compaction** so a read need not batch-fetch historical transactions at all.

Any one of these would restore reads for the affected contracts without requiring redeploys.

## Reproduction

Against `rpc-bradbury.genlayer.com`, call the consensus data contract
`0x85D7bf947A512Fc640C75327A780c90847267697`:
`getLatestAcceptedTxCount(addr)` then `getLatestAcceptedTransactions(addr, 0, count)` with `count`
= the full count — reverts for a contract whose accepted transactions aggregate past ~100KB, while
per-row windows succeed.
