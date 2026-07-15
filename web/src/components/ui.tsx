"use client";

import Link from "next/link";
import type { ReadIssueDetails, Verdict } from "@/lib/types";

/* ------------------------------------------------------------------ wordmark */

export function Wordmark({ compact = false }: { compact?: boolean }) {
  return (
    <Link href="/" className="group inline-flex min-w-0 shrink items-center gap-2 sm:gap-2.5" aria-label="PROVENANCE home">
      <svg width="22" height="22" viewBox="0 0 24 24" fill="none" aria-hidden="true">
        <path d="M12 2 3 6.5v6c0 5 3.8 8.4 9 9.5 5.2-1.1 9-4.5 9-9.5v-6L12 2Z" stroke="#6ea8fe" strokeWidth="1.6" />
        <path d="m8 12 2.8 2.8L16 9.5" stroke="#3ddc97" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round" />
      </svg>
      <span className="font-mono text-[13px] font-bold tracking-[0.14em] text-mist-100 sm:text-[15px] sm:tracking-[0.22em]">
        PROVENANCE
      </span>
      {!compact && (
        <span className="hidden text-[11px] tracking-wide text-mist-400 sm:inline">
          originality, adjudicated on-chain
        </span>
      )}
    </Link>
  );
}

/* ------------------------------------------------------------------- verdicts */

const VERDICT_STYLE: Record<Verdict, { ring: string; text: string; dot: string; label: string; blurb: string }> = {
  ORIGINAL: {
    ring: "border-original/40 bg-original/10",
    text: "text-original",
    dot: "bg-original",
    label: "ORIGINAL",
    blurb: "No registered project shares this core idea and infrastructure.",
  },
  DERIVATIVE: {
    ring: "border-derivative/40 bg-derivative/10",
    text: "text-derivative",
    dot: "bg-derivative",
    label: "DERIVATIVE",
    blurb: "Built on a registered project, but with substantive new work of its own.",
  },
  LIKELY_COPY: {
    ring: "border-copy/40 bg-copy/10",
    text: "text-copy",
    dot: "bg-copy",
    label: "LIKELY COPY",
    blurb: "A rebuild or reskin of a registered project, with no substantive new work.",
  },
};

export function VerdictBadge({ verdict, size = "md" }: { verdict: Verdict; size?: "sm" | "md" | "lg" }) {
  const s = VERDICT_STYLE[verdict];
  const dims =
    size === "lg" ? "px-4 py-2 text-base" : size === "sm" ? "px-2 py-0.5 text-[11px]" : "px-3 py-1 text-xs";
  return (
    <span
      className={`inline-flex items-center gap-2 rounded-full border font-mono font-bold tracking-wider ${s.ring} ${s.text} ${dims}`}
    >
      <span className={`h-1.5 w-1.5 rounded-full ${s.dot}`} aria-hidden="true" />
      {s.label}
    </span>
  );
}

export function verdictBlurb(verdict: Verdict): string {
  return VERDICT_STYLE[verdict].blurb;
}

/* -------------------------------------------------------------------- states */

export function Skeleton({ className = "" }: { className?: string }) {
  return <div className={`skeleton ${className}`} aria-hidden="true" />;
}

export function EmptyState({ title, body }: { title: string; body: string }) {
  return (
    <div className="panel px-6 py-12 text-center">
      <p className="font-medium text-mist-200">{title}</p>
      <p className="mx-auto mt-1 max-w-md text-sm text-mist-400">{body}</p>
    </div>
  );
}

export function TechnicalDetails({ details }: { details?: ReadIssueDetails }) {
  if (!details) return null;
  return (
    <details className="mt-3 rounded border border-ink-700 bg-ink-950/70 px-3 py-2 text-xs text-mist-400">
      <summary className="cursor-pointer text-mist-300">View technical details</summary>
      <dl className="mt-2 grid gap-1.5 sm:grid-cols-[120px_1fr]">
        <dt className="label">Category</dt>
        <dd>{details.category}</dd>
        <dt className="label">RPC host</dt>
        <dd>{details.rpcHostname}</dd>
        <dt className="label">Timestamp</dt>
        <dd>{details.timestamp}</dd>
        {details.requestId && (
          <>
            <dt className="label">Request ID</dt>
            <dd>{details.requestId}</dd>
          </>
        )}
        <dt className="label">Message</dt>
        <dd className="break-words">{details.message}</dd>
      </dl>
    </details>
  );
}

/**
 * Warning banner for temporary read problems. It must never imply that no verdict exists.
 */
export function ReadOutageBanner({
  reason,
  onRetry,
  retrying,
  nextRetryAt,
  details,
}: {
  reason: string;
  onRetry: () => void;
  retrying?: boolean;
  nextRetryAt?: number | null;
  details?: ReadIssueDetails;
}) {
  return (
    <div
      role="status"
      className="flex flex-wrap items-center justify-between gap-3 rounded-lg border border-derivative/40 bg-derivative/10 px-4 py-3"
    >
      <div className="flex min-w-0 items-start gap-2.5">
        <svg width="16" height="16" viewBox="0 0 20 20" className="mt-0.5 shrink-0" aria-hidden="true">
          <circle cx="10" cy="10" r="8" stroke="#f6c453" strokeWidth="1.5" fill="none" />
          <path d="M10 6v5M10 13.5v.5" stroke="#f6c453" strokeWidth="1.6" strokeLinecap="round" />
        </svg>
        <div className="min-w-0">
          <p className="text-sm font-semibold text-derivative">GenLayer is temporarily unavailable</p>
          <p className="text-xs text-mist-400">
            Your information is safe, and nothing was submitted. We will not offer actions that
            depend on chain state until GenLayer responds again.
          </p>
          {nextRetryAt && (
            <p className="mt-1 text-xs text-mist-500">Next read attempt in {secondsUntil(nextRetryAt)}s.</p>
          )}
          <TechnicalDetails
            details={
              details ?? {
                category: reason,
                rpcHostname: "configured RPC",
                timestamp: new Date().toISOString(),
                message: reason,
              }
            }
          />
        </div>
      </div>
      <button onClick={onRetry} disabled={retrying} className="btn-ghost !py-1.5 !text-xs">
        {retrying ? "Checking..." : "Try again"}
      </button>
    </div>
  );
}

function secondsUntil(at: number): number {
  return Math.max(0, Math.ceil((at - Date.now()) / 1000));
}

export function StaleBadge({ at }: { at: number }) {
  const mins = Math.max(1, Math.round((Date.now() - at) / 60000));
  return (
    <span className="rounded border border-derivative/40 bg-derivative/10 px-2 py-0.5 font-mono text-[10px] uppercase tracking-wider text-derivative">
      Stale - cached {mins}m ago
    </span>
  );
}

export function Score({ value }: { value: number }) {
  return (
    <span className="inline-flex items-baseline gap-1.5">
      <span className="font-mono text-lg text-mist-100">{value}</span>
      <span className="text-xs text-mist-400">/ 1000</span>
    </span>
  );
}
