"use client";

import Link from "next/link";
import { LIFECYCLE_COPY, type Attempt, type RepoAttemptHistory, type StoredCheck } from "@/lib/types";
import { shouldRetry, hasUnresolvedAttempt } from "@/lib/retryPolicy";

function elapsed(a: Attempt): string {
  if (typeof a.elapsedS === "number") return `${a.elapsedS}s`;
  const s = Math.round((Date.now() - a.submittedAt) / 1000);
  return `${s}s`;
}

function VoteSummary({ votes }: { votes: string[] }) {
  if (!votes.length) return <span className="text-mist-400">-</span>;
  const agree = votes.filter((v) => v === "AGREE").length;
  const timeout = votes.filter((v) => v === "TIMEOUT").length;
  const dv = votes.filter((v) => v === "DETERMINISTIC_VIOLATION").length;
  const notVoted = votes.filter((v) => v === "NOT_VOTED").length;
  return (
    <span className="font-mono text-xs">
      <span className="text-original">{agree} agree</span>
      {timeout > 0 && <span className="text-derivative"> - {timeout} timeout</span>}
      {dv > 0 && <span className="text-copy"> - {dv} violation</span>}
      {notVoted > 0 && <span className="text-mist-400"> - {notVoted} did not vote</span>}
    </span>
  );
}

function Row({ k, children }: { k: string; children: React.ReactNode }) {
  return (
    <div className="flex items-baseline justify-between gap-4 border-t border-ink-700/70 py-2 first:border-t-0">
      <span className="label">{k}</span>
      <span className="min-w-0 text-right text-sm text-mist-200">{children}</span>
    </div>
  );
}

export function TransactionCard({
  history,
  storedCheck,
  onRetry,
  busy,
}: {
  history: RepoAttemptHistory;
  storedCheck: StoredCheck;
  onRetry: () => void;
  busy?: boolean;
}) {
  const last = history.attempts.at(-1);
  if (!last) return null;

  const unresolvedOther = hasUnresolvedAttempt(
    history.attempts.filter((a) => a.attempt !== last.attempt),
  );

  const decision = shouldRetry({
    status: last.tx?.status ?? null,
    committed: Boolean(last.committed),
    storedCheck,
    otherAttemptUnresolved: unresolvedOther,
    localError: last.localError ?? null,
    attemptsMade: history.attempts.length,
    maxAttempts: 3,
  });

  const isAccepted = last.lifecycle === "accepted" || storedCheck.state === "stored";
  const isFailure = last.lifecycle === "terminal_failure";

  const tone = isAccepted
    ? "border-original/40"
    : isFailure
      ? "border-derivative/40"
      : "border-accent/40";

  return (
    <article className={`panel min-w-0 border ${tone} p-5`} aria-live="polite">
      <header className="flex flex-wrap items-start justify-between gap-3">
        <div className="min-w-0 flex-1">
          <p className="label">Repository</p>
          <p className="truncate font-mono text-sm text-mist-100">{history.repoUrl}</p>
        </div>
        <span className="rounded-full border border-ink-600 px-2.5 py-1 font-mono text-[11px] text-mist-300">
          attempt {last.attempt} / 3
        </span>
      </header>

      <div className="mt-4 flex items-center gap-2.5">
        {!isAccepted && !isFailure && (
          <span className="h-2 w-2 animate-pulse rounded-full bg-accent" aria-hidden="true" />
        )}
        <p
          className={`text-sm font-semibold ${
            isAccepted ? "text-original" : isFailure ? "text-derivative" : "text-accent"
          }`}
        >
          {LIFECYCLE_COPY[last.lifecycle]}
        </p>
      </div>

      {last.lifecycle === "leader_analysing" && (
        <p className="mt-1 text-xs text-mist-400">
          A validator is reviewing the repository. Checks often complete within a few minutes, but
          GenLayer can take longer. Your transaction is saved, and it is safe to leave this page.
        </p>
      )}

      {last.localError && (
        <p className="mt-3 rounded border border-derivative/40 bg-derivative/10 px-3 py-2 text-xs text-derivative">
          GenLayer is temporarily unavailable. This does not mean the check failed. Your transaction
          ID is saved below, and we'll keep tracking it.
        </p>
      )}

      {isAccepted && storedCheck.state === "unknown" && (
        <p className="mt-3 rounded border border-derivative/40 bg-derivative/10 px-3 py-2 text-xs text-derivative">
          Your transaction was accepted, but the verdict cannot be loaded right now. Do not submit
          again. We'll retry automatically.
        </p>
      )}

      <div className="mt-4">
        <Row k="Transaction">
          {last.txId ? (
            <span className="break-all font-mono text-xs text-mist-300">{last.txId}</span>
          ) : (
            <span className="text-mist-400">not yet submitted</span>
          )}
        </Row>
        <Row k="Lifecycle">
          <span className="font-mono text-xs text-mist-300">
            {last.tx?.status ?? "-"}
            {last.tx?.rawStatus != null && !last.tx?.status && ` (raw ${last.tx.rawStatus})`}
          </span>
        </Row>
        <Row k="Consensus">
          <span className="font-mono text-xs text-mist-300">{last.tx?.result ?? "-"}</span>
        </Row>
        <Row k="Validator votes">
          <VoteSummary votes={last.tx?.votes ?? []} />
        </Row>
        <Row k="Elapsed">{elapsed(last)}</Row>
      </div>

      {storedCheck.state === "stored" && (
        <Link href={`/check/${storedCheck.record.check_id}`} className="btn-primary mt-4 w-full">
          View verdict
        </Link>
      )}

      {isFailure && storedCheck.state !== "stored" && (
        <div className="mt-4">
          <button
            onClick={onRetry}
            disabled={!decision.retry || busy}
            className="btn-primary w-full"
            title={decision.reason}
          >
            {busy ? "Checking..." : decision.retry ? "Try again" : "Retry unavailable"}
          </button>
          <p className="mt-2 text-xs text-mist-400">{decision.reason}</p>
        </div>
      )}
    </article>
  );
}
