"use client";

import { useCallback, useEffect, useMemo, useState } from "react";
import Link from "next/link";
import { normalizeRepoUrl } from "@/lib/normalize";
import {
  CONTRACT_ADDRESS,
  readRecentChecks,
  readRegistryCount,
  readStoredCheck,
  readTransaction,
} from "@/lib/genlayer";
import { allHistories, cacheGet, cacheSet, recordAttempt, updateAttempt } from "@/lib/storage";
import { connectWallet, currentAccount, hasWallet, shortAddress } from "@/lib/wallet";
import type { Attempt, CheckRecord, Lifecycle, ReadIssueDetails, RepoAttemptHistory, StoredCheck } from "@/lib/types";
import { TransactionCard } from "@/components/TransactionCard";
import { EmptyState, ReadOutageBanner, Skeleton, StaleBadge, TechnicalDetails, VerdictBadge } from "@/components/ui";

const POLL_MS = 6000;
const STORED_RETRY_DELAYS_MS = [5000, 15000, 30000];

interface SubmitNotice {
  normalized: string;
  repoUrl: string;
  details?: ReadIssueDetails;
  nextRetryAt: number | null;
  attempt: number;
}

export default function HomePage() {
  const [input, setInput] = useState("");
  const [account, setAccount] = useState<string | null>(null);
  // Resolved AFTER mount. Calling hasWallet() during render would make the server (no window)
  // and the client disagree, and React would throw away the hydrated tree — taking any in-flight
  // submission state with it.
  const [walletInstalled, setWalletInstalled] = useState(false);
  const [busy, setBusy] = useState(false);
  const [submitError, setSubmitError] = useState<string | null>(null);
  const [submitNotice, setSubmitNotice] = useState<SubmitNotice | null>(null);

  const [histories, setHistories] = useState<RepoAttemptHistory[]>([]);
  const [storedByRepo, setStoredByRepo] = useState<Record<string, StoredCheck>>({});

  const [recent, setRecent] = useState<CheckRecord[] | null>(null);
  const [registryCount, setRegistryCount] = useState<number | null>(null);
  const [readOutage, setReadOutage] = useState<string | null>(null);
  const [retryingRead, setRetryingRead] = useState(false);
  const [staleAt, setStaleAt] = useState<number | null>(null);

  const normalized = useMemo(() => normalizeRepoUrl(input), [input]);
  const currentStored = normalized.ok ? storedByRepo[normalized.key] : null;
  const submissionBlockedByUnknown =
    normalized.ok && submitNotice?.normalized === normalized.key && currentStored?.state === "unknown";

  /* ---------------------------------------------------------------- restore */
  // A refresh must never lose an unresolved transaction: it is what stops us offering a
  // submission that could double-register a repository.
  useEffect(() => {
    const restored = allHistories();
    setHistories(restored);
    setWalletInstalled(hasWallet());
    void currentAccount().then(setAccount);

    // Resolve the stored check for EVERY restored repo immediately — including ones whose last
    // attempt already failed. Without this the retry control could never authorise itself, because
    // its fourth condition (stored check DEFINITELY absent) would sit forever at "unknown".
    void Promise.all(
      restored.map(async (h) => [h.normalized, await readStoredCheck(h.repoUrl)] as const),
    ).then((pairs) => setStoredByRepo(Object.fromEntries(pairs)));
  }, []);

  /* ------------------------------------------------------------ public reads */

  const loadPublic = useCallback(async () => {
    setRetryingRead(true);
    const [checks, count] = await Promise.all([readRecentChecks(6), readRegistryCount()]);
    setRetryingRead(false);

    if (checks.ok && count.ok) {
      setRecent(checks.value);
      setRegistryCount(Number(count.value));
      setReadOutage(null);
      setStaleAt(null);
      cacheSet("recent", checks.value);
      cacheSet("registryCount", Number(count.value));
      return;
    }

    setReadOutage(checks.ok ? (count as { reason: string }).reason : (checks as { reason: string }).reason);
    // Cached data may be shown ONLY with an explicit stale label.
    const cachedChecks = cacheGet<CheckRecord[]>("recent");
    const cachedCount = cacheGet<number>("registryCount");
    if (cachedChecks) {
      setRecent(cachedChecks.value);
      setStaleAt(cachedChecks.at);
    } else {
      setRecent([]);
    }
    if (cachedCount) setRegistryCount(cachedCount.value);
  }, []);

  useEffect(() => {
    void loadPublic();
  }, [loadPublic]);

  const retryStoredCheck = useCallback(
    async (notice = submitNotice, manual = false) => {
      if (!notice) return;
      setBusy(true);
      const stored = await readStoredCheck(notice.repoUrl);
      setStoredByRepo((s) => ({ ...s, [notice.normalized]: stored }));
      setBusy(false);

      if (stored.state === "unknown") {
        const nextAttempt = manual ? 0 : notice.attempt + 1;
        const delay = STORED_RETRY_DELAYS_MS[nextAttempt] ?? null;
        setSubmitNotice({
          ...notice,
          attempt: nextAttempt,
          details: stored.details,
          nextRetryAt: delay == null ? null : Date.now() + delay,
        });
        return;
      }

      setSubmitNotice(null);
      setSubmitError(
        stored.state === "stored"
          ? "This repository already has a PROVENANCE verdict."
          : null,
      );
      setHistories(allHistories());
    },
    [submitNotice],
  );

  useEffect(() => {
    if (!submitNotice?.nextRetryAt) return;
    const wait = Math.max(0, submitNotice.nextRetryAt - Date.now());
    const timer = setTimeout(() => void retryStoredCheck(submitNotice), wait);
    return () => clearTimeout(timer);
  }, [retryStoredCheck, submitNotice]);

  /* ------------------------------------------------------------------- poll */

  useEffect(() => {
    if (!histories.length) return;
    const timer = setInterval(async () => {
      let changed = false;
      for (const h of histories) {
        const last = h.attempts.at(-1);
        if (!last?.txId) continue;

        if (last.lifecycle === "accepted") continue;

        // A terminal FAILURE still needs its stored check re-read: that is the condition the retry
        // control waits on, and it is exactly what stays "unknown" through a read outage.
        if (last.lifecycle === "terminal_failure") {
          const stored = await readStoredCheck(h.repoUrl);
          setStoredByRepo((s) => ({ ...s, [h.normalized]: stored }));
          continue;
        }

        const tx = await readTransaction(last.txId);
        const patch: Partial<Attempt> = { tx, lifecycle: lifecycleFor(tx.status, last.lifecycle) };
        if (tx.unresolved) {
          // NOT a failure. Surface it as such and keep the transaction id.
          patch.localError = tx.unresolvedReason ?? "chain read failed";
          patch.lifecycle = last.lifecycle;
        } else {
          patch.localError = undefined;
        }
        updateAttempt(h.normalized, last.attempt, patch);

        const stored = await readStoredCheck(h.repoUrl);
        setStoredByRepo((s) => ({ ...s, [h.normalized]: stored }));
        if (stored.state === "stored") {
          updateAttempt(h.normalized, last.attempt, { committed: true, lifecycle: "accepted" });
        }
        changed = true;
      }
      if (changed) setHistories(allHistories());
    }, POLL_MS);
    return () => clearInterval(timer);
  }, [histories]);

  /* ----------------------------------------------------------------- submit */

  const submit = useCallback(
    async (repoUrl: string, attemptNo: number) => {
      const n = normalizeRepoUrl(repoUrl);
      if (!n.ok) {
        setSubmitError(n.error);
        setSubmitNotice(null);
        return;
      }
      setSubmitError(null);
      setSubmitNotice(null);
      setBusy(true);

      // GUARD: never submit while the stored state is unknown.
      const stored = await readStoredCheck(repoUrl);
      setStoredByRepo((s) => ({ ...s, [n.key]: stored }));
      if (stored.state === "stored") {
        setBusy(false);
        setSubmitError("This repository already has a PROVENANCE verdict.");
        setHistories(allHistories());
        return;
      }
      if (stored.state === "unknown") {
        setBusy(false);
        setSubmitNotice({
          normalized: n.key,
          repoUrl,
          details: stored.details,
          attempt: 0,
          nextRetryAt: Date.now() + STORED_RETRY_DELAYS_MS[0],
        });
        return;
      }

      const attempt: Attempt = {
        attempt: attemptNo,
        txId: null,
        submittedAt: Date.now(),
        lifecycle: "awaiting_wallet",
      };
      recordAttempt(repoUrl, n.key, attempt);
      setHistories(allHistories());

      try {
        const addr = account ?? (await connectWallet());
        setAccount(addr);

        const { createClient } = await import("genlayer-js");
        const { BRADBURY } = await import("@/lib/genlayer");
        const client = createClient({
          chain: BRADBURY as never,
          account: addr as `0x${string}`,
        });

        const txId = (await client.writeContract({
          address: CONTRACT_ADDRESS,
          functionName: "check_repo",
          args: [repoUrl],
          value: BigInt(0),
        })) as string;

        // Persist the id IMMEDIATELY — before any await that could fail.
        updateAttempt(n.key, attemptNo, { txId, lifecycle: "submitted" });
        setHistories(allHistories());
      } catch (err) {
        const message = err instanceof Error ? err.message : String(err);
        // If the wallet rejected, no tx exists. Anything else leaves state unknown.
        const rejected = /reject|denied|user cancel|cancelled/i.test(message);
        const wrongNetwork = /switch to genlayer bradbury/i.test(message);
        updateAttempt(n.key, attemptNo, {
          localError: rejected ? undefined : message.slice(0, 120),
          lifecycle: rejected ? "preparing" : "submitted",
        });
        setSubmitError(
          wrongNetwork
            ? "Switch to GenLayer Bradbury to continue."
            : rejected
            ? "The wallet request was cancelled. Nothing was submitted."
            : "GenLayer is temporarily unavailable. Your information is safe, and nothing was submitted.",
        );
        setHistories(allHistories());
      } finally {
        setBusy(false);
      }
    },
    [account],
  );

  const onSubmit = (e: React.FormEvent) => {
    e.preventDefault();
    void submit(input, 1);
  };

  /* ------------------------------------------------------------------- view */

  return (
    <div className="space-y-10">
      {readOutage && <ReadOutageBanner reason={readOutage} onRetry={() => void loadPublic()} retrying={retryingRead} />}

      <section className="grid gap-8 lg:grid-cols-[1.15fr_0.85fr]">
        <div>
          <h1 className="text-4xl font-bold leading-tight tracking-tight text-mist-100">
            Is this project <span className="text-accent">original</span>?
          </h1>
          <p className="mt-3 max-w-xl text-mist-300">
            Submit a public GitHub repository. Independent AI validators judge it against every
            project already registered, and reach consensus on the verdict. The result is permanent.
          </p>

          <form onSubmit={onSubmit} className="panel mt-6 p-5">
            <label htmlFor="repo" className="label">
              GitHub repository URL
            </label>
            <input
              id="repo"
              value={input}
              onChange={(e) => {
                setInput(e.target.value);
                setSubmitError(null);
              }}
              placeholder="https://github.com/owner/repository"
              className="mt-2 w-full rounded-lg border border-ink-600 bg-ink-950 px-3.5 py-3 font-mono text-sm text-mist-100 placeholder:text-mist-400 focus:border-accent"
              spellCheck={false}
              autoComplete="off"
            />

            <div className="mt-2 min-h-[20px] text-xs">
              {input && normalized.ok && (
                <p className="text-mist-400">
                  Normalizes to{" "}
                  <span className="font-mono text-original">{normalized.key}</span>
                </p>
              )}
              {input && !normalized.ok && <p className="text-derivative">{normalized.error}</p>}
            </div>

            <div className="mt-4 flex flex-wrap items-center gap-3">
              <button type="submit" disabled={!normalized.ok || busy || submissionBlockedByUnknown} className="btn-primary">
                {busy ? "Submitting…" : "Check originality"}
              </button>

              {account ? (
                <span className="inline-flex items-center gap-2 rounded-lg border border-ink-600 px-3 py-2 text-xs">
                  <span className="h-1.5 w-1.5 rounded-full bg-original" aria-hidden="true" />
                  <span className="font-mono text-mist-300">{shortAddress(account)}</span>
                </span>
              ) : (
                <button
                  type="button"
                  onClick={() =>
                    void connectWallet()
                      .then(setAccount)
                      .catch((e) => setSubmitError(e instanceof Error ? e.message : "The wallet request was cancelled. Nothing was submitted."))
                  }
                  className="btn-ghost"
                >
                  {walletInstalled ? "Connect wallet" : "Install MetaMask or Rabby"}
                </button>
              )}
            </div>

            {submitNotice && normalized.ok && submitNotice.normalized === normalized.key && (
              <div
                role="status"
                className="mt-3 rounded-lg border border-derivative/40 bg-derivative/10 px-4 py-3"
              >
                <p className="text-sm font-semibold text-derivative">We couldn't check this repository yet</p>
                <p className="mt-1 text-sm text-mist-300">
                  The GenLayer network is not returning the repository's current status right now.
                  No transaction has been submitted. Try checking again in a moment.
                </p>
                <p className="mt-2 text-xs text-mist-400">
                  To prevent duplicate checks, submission stays unavailable until the network
                  confirms whether this repository already has a verdict.
                </p>
                {submitNotice.nextRetryAt && (
                  <p className="mt-2 text-xs text-mist-500">
                    Next read attempt in {Math.max(0, Math.ceil((submitNotice.nextRetryAt - Date.now()) / 1000))}s.
                  </p>
                )}
                <button
                  type="button"
                  onClick={() => void retryStoredCheck(submitNotice, true)}
                  disabled={busy}
                  className="btn-ghost mt-3 !py-1.5 !text-xs"
                >
                  {busy ? "Checking..." : "Try again"}
                </button>
                <TechnicalDetails details={submitNotice.details} />
              </div>
            )}

            {submitError && <p className="mt-3 text-sm text-derivative">{submitError}</p>}

            <p className="mt-4 border-t border-ink-700 pt-3 text-xs leading-relaxed text-mist-400">
              A check runs a real fetch and several AI judgments across independent validators.{" "}
              <strong className="text-mist-300">Checks often complete within a few minutes, but
              Bradbury congestion can make them take considerably longer or time out.</strong>{" "}
              Your transaction is saved, and it is safe to leave this page.
            </p>
          </form>
        </div>

        <aside className="space-y-4">
          <div className="panel p-5">
            <p className="label">Registered original projects</p>
            {registryCount === null ? (
              <Skeleton className="mt-2 h-9 w-20" />
            ) : (
              <p className="mt-1 font-mono text-4xl font-bold text-mist-100">{registryCount}</p>
            )}
            <Link href="/registry" className="mt-3 inline-block text-sm text-accent hover:underline">
              Browse the registry →
            </Link>
          </div>
          <div className="panel p-5 text-xs leading-relaxed text-mist-400">
            <p className="label mb-2">What consensus means here</p>
            Validators must agree on the <span className="text-mist-200">verdict tier</span> and on{" "}
            <span className="text-mist-200">which project it resembles</span>. The score and the
            written reasoning are recorded for you to read, but they are not what the validators
            agreed on.
          </div>
        </aside>
      </section>

      {histories.length > 0 && (
        <section>
          <h2 className="mb-3 text-lg font-semibold text-mist-100">Your checks</h2>
          <div className="grid min-w-0 gap-4 md:grid-cols-2">
            {histories.map((h) => (
              <TransactionCard
                key={h.normalized}
                history={h}
                storedCheck={storedByRepo[h.normalized] ?? { state: "unknown", reason: "not read yet" }}
                busy={busy}
                onRetry={() => void submit(h.repoUrl, h.attempts.length + 1)}
              />
            ))}
          </div>
        </section>
      )}

      <section>
        <div className="mb-3 flex items-center justify-between">
          <h2 className="text-lg font-semibold text-mist-100">Recent public checks</h2>
          {staleAt && <StaleBadge at={staleAt} />}
        </div>

        {recent === null ? (
          <div className="grid gap-3 md:grid-cols-2">
            {[0, 1, 2, 3].map((i) => (
              <Skeleton key={i} className="h-20" />
            ))}
          </div>
        ) : recent.length === 0 ? (
          <EmptyState
            title="No checks yet"
            body="Be the first to submit a repository. Every verdict is permanent and public."
          />
        ) : (
          <ul className="grid gap-3 md:grid-cols-2">
            {recent.map((c) => (
              <li key={c.check_id}>
                <Link href={`/check/${c.check_id}`} className="panel block p-4 transition-colors hover:border-ink-600">
                  <div className="flex items-center justify-between gap-3">
                    <span className="truncate font-mono text-sm text-mist-200">{c.repo_url}</span>
                    <VerdictBadge verdict={c.verdict} size="sm" />
                  </div>
                  <p className="mt-2 text-xs text-mist-400">
                    {c.registered ? (
                      <span className="text-original">Registered as an original project</span>
                    ) : (
                      <span className="text-derivative">Recorded — not registered</span>
                    )}
                    <span className="mx-1.5">·</span>
                    check #{c.check_id}
                  </p>
                </Link>
              </li>
            ))}
          </ul>
        )}
      </section>
    </div>
  );
}

function lifecycleFor(status: string | null, current: Lifecycle): Lifecycle {
  if (!status) return current;
  if (status === "ACCEPTED" || status === "FINALIZED") return "accepted";
  if (["LEADER_TIMEOUT", "VALIDATORS_TIMEOUT", "UNDETERMINED", "CANCELED"].includes(status)) {
    return "terminal_failure";
  }
  if (["COMMITTING", "REVEALING", "APPEAL_COMMITTING", "APPEAL_REVEALING", "READY_TO_FINALIZE"].includes(status)) {
    return "validators_reviewing";
  }
  if (["PENDING", "PROPOSING", "UNINITIALIZED"].includes(status)) return "leader_analysing";
  return current; // includes UNKNOWN_STATUS_* — never a failure
}
