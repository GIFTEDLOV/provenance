# Frontend deployment record

| | |
|---|---|
| **Production URL** | https://provenance-virid-six.vercel.app |
| **Vercel project** | `provenance` (scope `kolofahkelvin16-6437s-projects`) — dedicated; not shared with any other app |
| **Framework** | Next.js 16 (App Router) |
| **Contract** | `0x1d0034c27bA7491B96491d6Bc3896229F22209F4` |
| **Chain** | GenLayer Testnet Bradbury (`4221`) |

## Environment variables (production)

All three are **public by design** (`NEXT_PUBLIC_*`). No private variable, key or credential is
configured or required — the user's wallet signs every transaction.

| Variable | Value |
|---|---|
| `NEXT_PUBLIC_CONTRACT_ADDRESS` | `0x1d0034c27bA7491B96491d6Bc3896229F22209F4` |
| `NEXT_PUBLIC_CHAIN_ID` | `4221` |
| `NEXT_PUBLIC_RPC_URL` | `https://rpc-bradbury.genlayer.com` |

## Verified on the deployed origin

- All four routes return 200, including a **hard refresh** on `/check/[id]`, `/registry` and
  `/about` (no 404 on client-routed paths).
- The V2 contract address is present in the served bundle; **no V1 address, no diagnostic probe
  address, and no `localhost` URL** appears anywhere in production code or metadata.
- The read-outage state renders correctly — Bradbury's `gen_call` endpoint is currently
  unavailable, so the live site shows the honest "Chain reads temporarily unavailable" banner with
  a working manual retry, rather than an infinite spinner or a false "empty registry".

## Redeploying

```bash
cd web
npm run build          # confirm locally first
vercel deploy --prod
```
