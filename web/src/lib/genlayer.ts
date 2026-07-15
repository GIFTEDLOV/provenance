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
  "0x1d0034c27bA7491B96491d6Bc3896229F22209F4") as `0x${string}`;
export const CHAIN_ID = Number(process.env.NEXT_PUBLIC_CHAIN_ID ?? 4221);
export const RPC_URL = process.env.NEXT_PUBLIC_RPC_URL ?? "https://rpc-bradbury.genlayer.com";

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

export function buildGenCallRequest(method: string, args: Arg[] = [], requestId: string | number = 1) {
  const encoded = abi.calldata.encode({ method, args }) as Uint8Array;
  const data = abi.transactions.serialize([encoded, new Uint8Array([0])]);

  return {
    jsonrpc: "2.0",
    id: requestId,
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

async function genCall(method: string, args: Arg[] = [], signal?: AbortSignal): Promise<unknown> {
  const requestId = Date.now().toString(36);
  const requestBody = buildGenCallRequest(method, args, requestId);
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
  return abi.calldata.decode(bytes);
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
