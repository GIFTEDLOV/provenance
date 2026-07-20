<!-- Ready to file at github.com/genlayerlabs (or the appropriate node/consensus repo). Title below,
     everything under the rule is the issue body. -->

# Title
Bradbury: contract reads jam permanently once a contract's accepted transactions exceed ~100KB aggregate (`getLatestAcceptedTransactions` reverts)

---

## Summary
On Testnet Bradbury (chain 4221), a contract becomes **permanently unreadable** — every `gen_call`
view fails — once its accepted transactions grow large enough in aggregate, even though the chain,
the RPC, and every one of the contract's transactions are healthy and finalized. It does not
self-heal and worsens with each write.

## Impact
- Any contract with high write volume or large per-transaction payloads eventually loses all reads.
- Permanent (on-chain data is immutable) and monotonic (each new write makes it worse).
- Not recoverable by the contract owner: there is no prune/compact operation, and no transaction
  reduces the accepted set. Even minimal-payload contracts hit the wall (~28 txns at the observed
  per-tx floor).

## Observed error
Every view on the affected contract returns:
```
gen_call failed (code=-32000): execution failed: failed to get contract state:
getting latest accepted transaction: failed to get latest accepted transactions: caller error
execution reverted
```
Identical across `transaction_hash_variant` = `latest-nonfinal` / `latest-final` / `finalized` / default.

## Root cause
The node resolves contract state via the consensus data contract
(`0x85D7bf947A512Fc640C75327A780c90847267697`) function
`getLatestAcceptedTransactions(address, offset, count)`. That call **reverts when `count` spans the
full accepted set**, while the singular `getLatestAcceptedTransaction` and any single-row window
succeed. It is driven by **aggregate return size, not row count**.

Count sweep on an affected contract (`0x1d0034c27bA7491B96491d6Bc3896229F22209F4`, 7 accepted tx):

| rows requested | ABI return bytes | result |
|---|---|---|
| 1 | 33,728 | OK |
| 4 | 80,384 | OK |
| 6 | 96,064 | OK |
| 7 (all) | — | **execution reverted** |

Control (unrelated contract, **13** accepted transactions but small results): full batch returns
fine at **45,728 bytes**. More rows, fewer bytes → works. The revert window is ~(96KB, ~109KB].

So the internal state read depends on a call that returns the full accepted set in one shot, and
that call reverts past a size/gas cap that large-payload contracts cross.

## What we ruled out (with evidence)
- **Not the network:** `eth_blockNumber` advanced 7 blocks in seconds; latest block timestamp
  current; `eth_chainId` = `0x107d`. Raw `curl` JSON-RPC, HTTP 200 in <1s.
- **Not the SDK:** reproduced with raw `eth_call`, bypassing `genlayer_py` entirely; the error is in
  the node's JSON-RPC response.
- **Not a stuck transaction:** every transaction on the contract is terminal (`FINALIZED`) per
  `getTransactionAllData`. `getLatestAcceptedTransactions(addr, N, 1)` returns 0 rows past the last
  slot — nothing PENDING/PROPOSING/COMMITTING/REVEALING.

## Reproduction
Against `https://rpc-bradbury.genlayer.com`, call the consensus data contract
`0x85D7bf947A512Fc640C75327A780c90847267697`:
1. `getLatestAcceptedTxCount(addr)` → N.
2. `getLatestAcceptedTransactions(addr, 0, N)` → **reverts** for a contract whose accepted
   transactions aggregate past ~100KB, while `getLatestAcceptedTransactions(addr, i, 1)` for each
   `i` succeeds.

Affected: `0x1d0034c27bA7491B96491d6Bc3896229F22209F4`, `0x6436d618Df1D2bF4a5b222384341B9B1e3a95Df4`.
Healthy control (full batch OK): `0x92247aEB967B02686b880a5c268f506729145D2C`.

## Suggested fixes (any one restores affected contracts without a redeploy)
1. **Paginate the internal state read** so it never requests the full accepted set at once (fetch
   newest-first in bounded windows, stop when state is resolved).
2. **Raise or remove the `eth_call` return-size / gas cap** for the internal state-resolution call.
3. **State snapshotting/compaction** so a read need not batch-fetch historical transactions at all.

## Environment
- Network: Testnet Bradbury, chain 4221.
- RPC: `https://rpc-bradbury.genlayer.com`.
- Observed: July 2026. GenVM `v0.2.11-x86_64-linux-release` (from node logs).
