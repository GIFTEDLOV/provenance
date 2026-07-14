/**
 * Retry policy — a faithful port of scripts/retry_policy.py (30 Python tests).
 *
 * DO NOT LOOSEN THIS FOR THE BROWSER. The hazard is a duplicate registration: a retry fired while
 * an earlier attempt is still alive and about to commit, or after it already committed.
 *
 * Bradbury transaction completion is intermittent and time-correlated — three diagnostic matrices
 * showed transactions failing with LEADER_TIMEOUT regardless of workload, including a probe that
 * made zero LLM calls and zero web calls. Retrying is therefore necessary. Retrying *carelessly*
 * corrupts the registry permanently, because a check is an on-chain, immutable record.
 *
 * A retry is permitted ONLY when all four hold:
 *   1. the previous transaction is in a genuine TERMINAL failure state;
 *   2. it did not commit;
 *   3. the stored-check lookup is DEFINITELY ABSENT (not merely unreadable);
 *   4. no earlier attempt is pending or unresolved.
 */

import type { StoredCheck } from "./types";

export const RETRYABLE_TERMINAL = [
  "LEADER_TIMEOUT",
  "VALIDATORS_TIMEOUT",
  "UNDETERMINED",
  "CANCELED",
] as const;

export const COMMITTED_TERMINAL = ["ACCEPTED", "FINALIZED"] as const;

export const NON_TERMINAL = [
  "UNINITIALIZED",
  "PENDING",
  "PROPOSING",
  "COMMITTING",
  "REVEALING",
  "APPEAL_COMMITTING",
  "APPEAL_REVEALING",
  "READY_TO_FINALIZE",
] as const;

const DETERMINISTIC_PREFIXES = ["[EXPECTED]", "[EXTERNAL]"];
const TRANSIENT_PREFIX = "[TRANSIENT]";
const LLM_PREFIX = "[LLM_ERROR]";

export type RetryCategory =
  | "retryable_terminal"
  | "transient_leader_error"
  | "already_committed"
  | "not_terminal"
  | "unresolved"
  | "unresolved_local_error"
  | "unresolved_attempt"
  | "deterministic_error"
  | "budget_exhausted"
  | "unrecognised";

export interface RetryDecision {
  retry: boolean;
  category: RetryCategory;
  reason: string;
}

export interface RetryInput {
  status: string | null;
  committed: boolean;
  storedCheck: StoredCheck;
  otherAttemptUnresolved?: boolean;
  localError?: string | null;
  leaderErrorMessage?: string | null;
  attemptsMade: number;
  maxAttempts?: number;
}

export function shouldRetry({
  status,
  committed,
  storedCheck,
  otherAttemptUnresolved = false,
  localError = null,
  leaderErrorMessage = null,
  attemptsMade,
  maxAttempts = 3,
}: RetryInput): RetryDecision {
  // (4) An earlier attempt is still alive. A retry now could double-register.
  if (otherAttemptUnresolved) {
    return {
      retry: false,
      category: "unresolved_attempt",
      reason: "An earlier attempt for this repository is unresolved. Recover its chain state first.",
    };
  }

  // (3) We must KNOW nothing is stored. "Unreadable" is not "absent".
  if (storedCheck.state === "stored") {
    return {
      retry: false,
      category: "already_committed",
      reason: "A verdict is already stored for this repository.",
    };
  }
  if (storedCheck.state === "unknown") {
    return {
      retry: false,
      category: "unresolved",
      reason: `Cannot confirm whether a verdict is stored (${storedCheck.reason}). Retry is disabled until the chain can be read.`,
    };
  }

  // OUR failure, not the chain's. The transaction may be mid-flight and about to commit.
  if (localError && !status) {
    return {
      retry: false,
      category: "unresolved_local_error",
      reason: `A local or network failure (${localError}) left the transaction state unknown. Recover it from chain before retrying.`,
    };
  }

  if (!status) {
    return {
      retry: false,
      category: "unresolved",
      reason: "Transaction state unknown. Recover it from chain first.",
    };
  }

  // An unknown status code (Bradbury returned 14, which the pinned SDK cannot even name) is NOT
  // terminal. Unknown is not failed.
  if (status.startsWith("UNKNOWN_STATUS")) {
    return {
      retry: false,
      category: "unresolved",
      reason: `${status} is not a known terminal state. Still waiting.`,
    };
  }

  if ((NON_TERMINAL as readonly string[]).includes(status)) {
    return {
      retry: false,
      category: "not_terminal",
      reason: `The transaction is still live (${status}). Retrying now risks a duplicate registration.`,
    };
  }

  // (2) It committed.
  if (committed || (COMMITTED_TERMINAL as readonly string[]).includes(status)) {
    return {
      retry: false,
      category: "already_committed",
      reason: "The transaction was accepted; a verdict is stored.",
    };
  }

  // Deterministic business errors reproduce exactly. Retrying is pointless.
  if (leaderErrorMessage) {
    if (DETERMINISTIC_PREFIXES.some((p) => leaderErrorMessage.startsWith(p))) {
      return {
        retry: false,
        category: "deterministic_error",
        reason: `This error will reproduce every time: ${leaderErrorMessage}`,
      };
    }
    if (leaderErrorMessage.startsWith(TRANSIENT_PREFIX) || leaderErrorMessage.startsWith(LLM_PREFIX)) {
      if (attemptsMade >= maxAttempts) {
        return {
          retry: false,
          category: "budget_exhausted",
          reason: `Attempt budget exhausted (${attemptsMade}/${maxAttempts}).`,
        };
      }
      return {
        retry: true,
        category: "transient_leader_error",
        reason: `Transient failure, nothing committed: ${leaderErrorMessage}`,
      };
    }
  }

  // (1) A genuine terminal failure with nothing committed.
  if ((RETRYABLE_TERMINAL as readonly string[]).includes(status)) {
    if (attemptsMade >= maxAttempts) {
      return {
        retry: false,
        category: "budget_exhausted",
        reason: `Attempt budget exhausted (${attemptsMade}/${maxAttempts}).`,
      };
    }
    return {
      retry: true,
      category: "retryable_terminal",
      reason: `Bradbury did not complete the transaction (${status}) and nothing was committed.`,
    };
  }

  return {
    retry: false,
    category: "unrecognised",
    reason: `Unrecognised state "${status}". Not guessing.`,
  };
}

/** An attempt whose outcome we do not know. Blocks every further submission for that repo. */
export function hasUnresolvedAttempt(
  attempts: { tx?: { status: string | null } | undefined; localError?: string; txId: string | null }[],
): boolean {
  return attempts.some((a) => {
    if (!a.txId) return false; // never submitted — nothing to be unresolved about
    const status = a.tx?.status ?? null;
    if (!status) return true; // submitted, outcome unknown
    if (status.startsWith("UNKNOWN_STATUS")) return true;
    if ((NON_TERMINAL as readonly string[]).includes(status)) return true;
    return false;
  });
}
