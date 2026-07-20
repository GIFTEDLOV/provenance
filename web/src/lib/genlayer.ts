/**
 * Bradbury client.
 *
 * Reads speak gen_call JSON-RPC directly, because we need full control of the failure modes: the
 * node reports a contract UserError as a JSON-RPC *error* carrying raw ReturnData bytes, and
 * mistaking that for "nothing stored" is the one bug that could permanently corrupt the registry.
 * Every read therefore returns a THREE-STATE result and never throws into the UI.
 */

"use client";

import { abi, createAccount, createClient } from "genlayer-js";
import { testnetBradbury } from "genlayer-js/chains";
import type { CheckRecord, Project, ReadIssueDetails, StoredCheck, TxState } from "./types";
import { resolveFromError, resolveFromValue } from "./storedCheck";

export const CONTRACT_ADDRESS = (process.env.NEXT_PUBLIC_CONTRACT_ADDRESS ??
  "0x4888CF20Af38D2a7b56aB39b569e64dFB001974f") as `0x${string}`;
export const CHAIN_ID = Number(process.env.NEXT_PUBLIC_CHAIN_ID ?? 4221);
export const RPC_URL = process.env.NEXT_PUBLIC_RPC_URL ?? "https://rpc-bradbury.genlayer.com";

/**
 * Optional on-chain directory. When set, the app resolves the ACTIVE Provenance contract through it
 * (see resolveActiveContract), so a contract rotation — forced by the Bradbury state-read limit,
 * see diagnostics/BRADBURY_STATE_READ.md — is a one-line pointer update on-chain, not a redeploy of
 * the frontend. Unset in dev/local; CONTRACT_ADDRESS is the fallback everywhere.
 */
export const DIRECTORY_ADDRESS = process.env.NEXT_PUBLIC_DIRECTORY_ADDRESS as
  | `0x${string}`
  | undefined;

/** The SDK's own Bradbury preset, with our env RPC applied. */
export const BRADBURY = {
  ...testnetBradbury,
  id: CHAIN_ID,
  rpcUrls: { default: { http: [RPC_URL] } },
};

/** EIP-3085 payload so MetaMask / Rabby can add Bradbury. */
export const EIP3085_PARAMS = {
  chainId: `0x${CHAIN_ID.toString(16)}`,
  chainName: "GenLayer Bradbury Testnet",
  nativeCurrency: { name: "GEN Token", symbol: "GEN", decimals: 18 },
  rpcUrls: [RPC_URL],
  blockExplorerUrls: ["https://explorer-bradbury.genlayer.com/"],
};

/* ------------------------------------------------------------------ reads */

type Arg = string | number | boolean;

export function rpcHostname(): string {
  try {
    return new URL(RPC_URL).hostname;
  } catch {
    return "configured RPC";
  }
}

let _resolvedActive: `0x${string}` | null = null;

/**
 * Resolve the active Provenance contract THROUGH the directory when one is configured, else fall
 * back to CONTRACT_ADDRESS. Uses the same gen_call read path as everything else and never throws:
 * a directory that is unreachable, jammed, or returns junk degrades to the static address rather
 * than taking the app down. Cached for the session (rotations are rare and a reload re-resolves).
 */
export async function resolveActiveContract(signal?: AbortSignal): Promise<`0x${string}`> {
  if (_resolvedActive) return _resolvedActive;
  if (!DIRECTORY_ADDRESS) return CONTRACT_ADDRESS;
  try {
    const encoded = abi.calldata.encode({ method: "get_active", args: [] }) as Uint8Array;
    const data = abi.transactions.serialize([encoded, new Uint8Array([0])]);
    const res = await fetch(RPC_URL, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        jsonrpc: "2.0",
        id: nextRpcId(), // integer — Bradbury rejects string ids
        method: "gen_call",
        params: [
          {
            type: "read",
            to: DIRECTORY_ADDRESS,
            from: "0x0000000000000000000000000000000000000000",
            data,
            transaction_hash_variant: "latest-nonfinal",
          },
        ],
      }),
      signal,
    });
    const body = (await res.json()) as { result?: { data?: string } };
    const hex = body?.result?.data;
    if (typeof hex === "string" && hex.length > 2) {
      const bytes = new Uint8Array((hex.slice(2).match(/.{1,2}/g) ?? []).map((b) => parseInt(b, 16)));
      const active = toPlainValue(abi.calldata.decode(bytes));
      if (typeof active === "string" && /^0x[0-9a-fA-F]{40}$/.test(active)) {
        _resolvedActive = active as `0x${string}`;
        return _resolvedActive;
      }
    }
  } catch {
    // Any failure — network, jammed directory, malformed value — falls through to the static address.
  }
  return CONTRACT_ADDRESS;
}

// Monotonic INTEGER JSON-RPC id. The Bradbury node rejects string ids with a -32700 parse error
// ("cannot unmarshal string into Go struct field Request.id of type int") — non-compliant with the
// JSON-RPC 2.0 spec, which allows string ids, but we have to accommodate it or every read fails.
let _rpcId = 0;
const nextRpcId = (): number => (_rpcId = (_rpcId % 2_000_000_000) + 1);

export function buildGenCallRequest(method: string, args: Arg[] = [], requestId: number = nextRpcId()) {
  const encoded = abi.calldata.encode({ method, args }) as Uint8Array;
  const data = abi.transactions.serialize([encoded, new Uint8Array([0])]);

  return {
    jsonrpc: "2.0",
    id: requestId, // MUST be an integer — see nextRpcId above
    method: "gen_call",
    params: [
      {
        type: "read",
        to: CONTRACT_ADDRESS,
        from: "0x0000000000000000000000000000000000000000",
        data,
        transaction_hash_variant: "latest-nonfinal",
      },
    ],
  };
}

/**
 * genlayer-js decodes GenLayer dicts as JS `Map`s, so `record.title` (dot access) reads undefined
 * and the UI renders blanks ("Untitled", empty ids). Deep-convert Maps to plain objects — recursing
 * arrays and nested Maps — so every read returns dot-accessible data. Primitives (including bigint
 * counts) pass through unchanged.
 */
export function toPlainValue(v: unknown): unknown {
  if (v instanceof Map) {
    const o: Record<string, unknown> = {};
    for (const [k, val] of v as Map<unknown, unknown>) o[String(k)] = toPlainValue(val);
    return o;
  }
  if (Array.isArray(v)) return v.map(toPlainValue);
  return v;
}

async function genCall(method: string, args: Arg[] = [], signal?: AbortSignal): Promise<unknown> {
  const rpcId = nextRpcId();
  const requestId = rpcId.toString(36); // human-facing handle for logs/details only
  const requestBody = buildGenCallRequest(method, args, rpcId);
  const details = (category: string, message: string): ReadIssueDetails => ({
    category,
    rpcHostname: rpcHostname(),
    timestamp: new Date().toISOString(),
    requestId,
    message,
  });

  const res = await fetch(RPC_URL, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(requestBody),
    signal,
  });

  if (!res.ok) throw Object.assign(new Error(`RPC HTTP ${res.status}`), { details: details(`HTTP ${res.status}`, `RPC HTTP ${res.status}`) });

  const text = await res.text();
  let rpcBody: {
    result?: { data?: string; status?: { code: number; message: string } };
    error?: { code?: number; message?: string };
    id?: string | number;
  };
  try {
    rpcBody = JSON.parse(text);
  } catch {
    throw Object.assign(new Error(`Malformed response from the RPC endpoint: ${text.slice(0, 60)}`), {
      details: details("Malformed RPC response", `Malformed response from the RPC endpoint: ${text.slice(0, 60)}`),
    });
  }

  if (rpcBody.error) {
    const message = rpcBody.error.message ?? "gen_call failed";
    throw Object.assign(new Error(message), {
      details: details(rpcBody.error.code ? `JSON-RPC ${rpcBody.error.code}` : "JSON-RPC error", message),
    });
  }
  const result = rpcBody.result;
  if (!result || typeof result.data !== "string") {
    throw Object.assign(new Error("gen_call returned no data"), {
      details: details("Malformed RPC response", "gen_call returned no data"),
    });
  }
  if (result.status && result.status.code !== 0) {
    const message = result.status.message ?? "gen_call failed";
    throw Object.assign(new Error(message), {
      details: details(`GenLayer status ${result.status.code}`, message),
    });
  }

  const hex = result.data.startsWith("0x") ? result.data.slice(2) : result.data;
  const bytes = new Uint8Array((hex.match(/.{1,2}/g) ?? []).map((b) => parseInt(b, 16)));
  return toPlainValue(abi.calldata.decode(bytes));
}

/** THE safety-critical read. Never throws; always three-state. */
export async function readStoredCheck(repoUrl: string, signal?: AbortSignal): Promise<StoredCheck> {
  try {
    return resolveFromValue(await genCall("get_check_by_url", [repoUrl], signal));
  } catch (err) {
    return resolveFromError(err, (err as { details?: ReadIssueDetails })?.details);
  }
}

export type ReadResult<T> = { ok: true; value: T } | { ok: false; reason: string };

async function safeRead<T>(fn: () => Promise<unknown>): Promise<ReadResult<T>> {
  try {
    return { ok: true, value: (await fn()) as T };
  } catch (err) {
    const s = resolveFromError(err, (err as { details?: ReadIssueDetails })?.details);
    return { ok: false, reason: s.state === "unknown" ? s.reason : "Chain read failed" };
  }
}

export const readCheckCount = () => safeRead<number>(() => genCall("get_check_count"));
export const readRegistryCount = () => safeRead<number>(() => genCall("get_registry_count"));
export const readCheck = (id: string) => safeRead<CheckRecord>(() => genCall("get_check", [id]));
export const readRecentChecks = (limit: number) =>
  safeRead<CheckRecord[]>(() => genCall("get_recent_checks", [limit]));
export const readRegistry = (limit: number, offset: number) =>
  safeRead<Project[]>(() => genCall("get_registry", [limit, offset]));

/* --------------------------------------------------------- transaction state */

/**
 * Read a GenLayer transaction.
 *
 * An unknown status CODE is reported as UNRESOLVED, never as a failure. Bradbury returned status
 * 14 during a diagnostic run; the SDK could not name it and crashed the poller — yet the
 * transaction had in fact succeeded. Unknown is not failed.
 */
export async function readTransaction(txId: string): Promise<TxState> {
  try {
    const client = createClient({ chain: BRADBURY as never, account: createAccount() });
    const tx = (await client.getTransaction({ hash: txId as never })) as Record<string, unknown>;

    const round = (tx.last_round ?? {}) as Record<string, unknown>;
    return {
      status: (tx.status_name as string) ?? null,
      result: (tx.result_name as string) ?? null,
      execution: (tx.tx_execution_result_name as string) ?? null,
      votes: (round.validator_votes_name as string[]) ?? [],
      rawStatus: (tx.status as number) ?? null,
    };
  } catch (err) {
    const message = err instanceof Error ? err.message : String(err);
    return {
      status: /unknown status|KeyError|cannot read prop/i.test(message) ? "UNKNOWN_STATUS" : null,
      result: null,
      execution: null,
      votes: [],
      unresolved: true,
      unresolvedReason: message.slice(0, 140),
    };
  }
}
