/** Shared domain types. */

export type Verdict = "ORIGINAL" | "DERIVATIVE" | "LIKELY_COPY";

export interface CheckRecord {
  check_id: string;
  repo_url: string;
  submitter: string;
  verdict: Verdict;
  /** Informational ONLY. Consensus does not gate on this number. */
  similarity_score: number;
  most_resembles_id: string;
  most_resembles_url: string;
  /** Free text from the leader. Validators did NOT agree on this word-for-word. */
  reasoning: string;
  registered: boolean;
  epoch: string;
}

export interface Project {
  project_id: string;
  repo_url: string;
  title: string;
  core_idea: string;
  infrastructure: string;
  key_mechanics: string;
  check_id: string;
  registered_epoch: string;
}

/**
 * Three-state stored-check resolution. THIS IS THE SAFETY BOUNDARY.
 *
 * "absent" means the contract definitively told us no check exists.
 * "unknown" means we could not find out — an RPC outage, a read timeout, a malformed response,
 * an SDK decoding failure, or an unrecognised condition.
 *
 * `unknown` must NEVER be collapsed into `absent`. A submission made while the true state is
 * unknown can double-register a repository. This is not a theoretical risk: during the production
 * reliability run, a stored check came back as a JSON-RPC *error* carrying its message as raw
 * ReturnData bytes, and a naive reader would have called it "absent".
 */
export type StoredCheck =
  | { state: "stored"; record: CheckRecord }
  | { state: "absent" }
  | { state: "unknown"; reason: string; details?: ReadIssueDetails };

export interface ReadIssueDetails {
  category: string;
  rpcHostname: string;
  timestamp: string;
  requestId?: string;
  message: string;
}

/** GenLayer transaction lifecycle, as surfaced to the user. */
export type Lifecycle =
  | "preparing"
  | "awaiting_wallet"
  | "submitted"
  | "leader_analysing"
  | "validators_reviewing"
  | "accepted"
  | "terminal_failure"
  | "reads_unavailable";

export const LIFECYCLE_COPY: Record<Lifecycle, string> = {
  preparing: "Preparing",
  awaiting_wallet: "Awaiting wallet confirmation",
  submitted: "Submitted",
  leader_analysing: "Leader analysing repository",
  validators_reviewing: "Validators reviewing the verdict",
  accepted: "Accepted",
  terminal_failure: "This attempt did not complete",
  reads_unavailable: "GenLayer is temporarily unavailable",
};

export interface TxState {
  status: string | null;
  result: string | null;
  execution: string | null;
  votes: string[];
  /** Set when the SDK could not name the status code. NOT a failure. */
  rawStatus?: number | null;
  /** True only when we genuinely could not determine the chain state. */
  unresolved?: boolean;
  unresolvedReason?: string;
}

export interface Attempt {
  attempt: number;
  txId: string | null;
  submittedAt: number;
  lifecycle: Lifecycle;
  tx?: TxState;
  elapsedS?: number | null;
  committed?: boolean;
  /** A local/RPC/SDK failure. Never a transaction failure. */
  localError?: string;
}

export interface RepoAttemptHistory {
  repoUrl: string;
  normalized: string;
  attempts: Attempt[];
  checkId?: string;
}
