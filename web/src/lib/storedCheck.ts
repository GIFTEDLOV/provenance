/**
 * Three-state stored-check resolution. THE SAFETY BOUNDARY OF THIS APPLICATION.
 *
 * stored  — the contract returned a valid check record.
 * absent  — the contract definitively said "[EXPECTED] No check for this repo".
 * unknown — we could not find out: RPC outage, read timeout, malformed response, SDK decode
 *           failure, unknown status code, or anything unrecognised.
 *
 * `unknown` MUST NEVER become `absent`.
 *
 * This is not hypothetical. On Bradbury, a contract UserError comes back as a JSON-RPC *error*
 * whose message embeds the contract's message as raw ReturnData bytes:
 *
 *   execution failed: &genvm.VMResult{Kind:0x1, ReturnData:[]uint8{0x2e, 0x4, 0x64, ...}}
 *
 * A reader that cannot decode those bytes sees "an error" and might call it "absent" — and then
 * submit a duplicate check for a repository that already has one. Conversely a node read outage
 * ("failed to get contract state") carries NO ReturnData and means only that we do not know.
 * Telling those two apart is the entire job of this module.
 */

import type { CheckRecord, ReadIssueDetails, StoredCheck } from "./types";

export const NO_CHECK_MESSAGE = "No check for this repo";

/**
 * Decode the raw ReturnData bytes a GenVM UserError is transported in.
 * Returns "" when the message carries no ReturnData — which means it is NOT a contract answer.
 */
export function decodeUserErrorBytes(message: string): string {
  const marker = "ReturnData:[]uint8{";
  const at = message.indexOf(marker);
  if (at === -1) return "";
  const body = message.slice(at + marker.length);
  const end = body.indexOf("}");
  const tokens = (end === -1 ? body : body.slice(0, end)).split(",");

  const bytes: number[] = [];
  for (const t of tokens) {
    const tok = t.trim();
    if (!/^0x[0-9a-fA-F]+$/.test(tok)) continue;
    const n = parseInt(tok, 16);
    if (Number.isFinite(n) && n >= 0 && n <= 255) bytes.push(n);
  }
  if (bytes.length === 0) return "";
  try {
    return new TextDecoder("utf-8", { fatal: false }).decode(new Uint8Array(bytes));
  } catch {
    return "";
  }
}

function looksLikeCheck(value: unknown): value is CheckRecord {
  if (!value || typeof value !== "object") return false;
  const v = value as Record<string, unknown>;
  return (
    typeof v.check_id === "string" &&
    typeof v.repo_url === "string" &&
    typeof v.verdict === "string" &&
    ["ORIGINAL", "DERIVATIVE", "LIKELY_COPY"].includes(v.verdict as string)
  );
}

/** Resolve a successful contract return value into `stored`, or `unknown` if it is malformed. */
export function resolveFromValue(value: unknown): StoredCheck {
  if (looksLikeCheck(value)) return { state: "stored", record: value };
  return { state: "unknown", reason: "Malformed check record returned by the contract" };
}

/**
 * Resolve a thrown/returned error into `absent` ONLY when the contract definitively said so.
 * Everything else is `unknown`.
 */
export function resolveFromError(err: unknown, details?: Partial<ReadIssueDetails>): StoredCheck {
  const message =
    err instanceof Error ? err.message : typeof err === "string" ? err : JSON.stringify(err ?? "");

  // A definite contract answer, either as plain text or as raw ReturnData bytes.
  const decoded = decodeUserErrorBytes(message);
  if (message.includes(NO_CHECK_MESSAGE) || decoded.includes(NO_CHECK_MESSAGE)) {
    return { state: "absent" };
  }

  // Everything else — outages, timeouts, malformed payloads, unknown status codes — is UNKNOWN.
  const reason = summariseUnknown(message);
  return {
    state: "unknown",
    reason,
    details: {
      category: details?.category ?? reason,
      rpcHostname: details?.rpcHostname ?? rpcHostname(),
      timestamp: details?.timestamp ?? new Date().toISOString(),
      requestId: details?.requestId,
      message: sanitiseTechnicalMessage(details?.message ?? message),
    },
  };
}

function summariseUnknown(message: string): string {
  const m = message.toLowerCase();
  if (m.includes("failed to get contract state") || m.includes("latest accepted transaction")) {
    return "Chain reads temporarily unavailable";
  }
  if (m.includes("timeout") || m.includes("timed out") || m.includes("abort")) {
    return "Read timed out";
  }
  if (m.includes("unknown_status") || m.includes("keyerror")) {
    return "Node returned a status this client cannot decode";
  }
  if (m.includes("json") || m.includes("unexpected token") || m.includes("<!doctype")) {
    return "Malformed response from the RPC endpoint";
  }
  if (m.includes("fetch") || m.includes("network") || m.includes("econn")) {
    return "Cannot reach the Bradbury RPC endpoint";
  }
  return "Chain state could not be determined";
}

function rpcHostname(): string {
  try {
    return new URL(process.env.NEXT_PUBLIC_RPC_URL ?? "https://rpc-bradbury.genlayer.com").hostname;
  } catch {
    return "configured RPC";
  }
}

export function sanitiseTechnicalMessage(message: string): string {
  return message
    .replace(/0x[a-fA-F0-9]{64}/g, "0x...redacted")
    .replace(/ACCOUNT_PRIVATE_KEY=[^\s]+/g, "ACCOUNT_PRIVATE_KEY=<redacted>")
    .replace(/PRIVATE_KEY=[^\s]+/g, "PRIVATE_KEY=<redacted>")
    .replace(/MNEMONIC=[^\s]+/g, "MNEMONIC=<redacted>")
    .slice(0, 220);
}

/** True when a submission is safe: we KNOW nothing is stored. */
export function isDefinitelyAbsent(s: StoredCheck): boolean {
  return s.state === "absent";
}
