"use client";

import { use, useCallback, useEffect, useState } from "react";
import Link from "next/link";
import { readCheck } from "@/lib/genlayer";
import type { CheckRecord } from "@/lib/types";
import { EmptyState, ReadOutageBanner, Score, Skeleton, VerdictBadge, verdictBlurb } from "@/components/ui";

export default function CheckPage({ params }: { params: Promise<{ id: string }> }) {
  const { id } = use(params);
  const [record, setRecord] = useState<CheckRecord | null>(null);
  const [outage, setOutage] = useState<string | null>(null);
  const [missing, setMissing] = useState(false);
  const [loading, setLoading] = useState(true);

  const load = useCallback(async () => {
    setLoading(true);
    const res = await readCheck(id);
    setLoading(false);
    if (res.ok) {
      setRecord(res.value);
      setOutage(null);
      setMissing(false);
      return;
    }
    if (/not found/i.test(res.reason)) {
      setMissing(true);
      setOutage(null);
      return;
    }
    setOutage(res.reason);
  }, [id]);

  useEffect(() => {
    void load();
  }, [load]);

  if (loading && !record) {
    return (
      <div className="mx-auto max-w-3xl space-y-4">
        <Skeleton className="h-10 w-48" />
        <Skeleton className="h-40" />
        <Skeleton className="h-32" />
      </div>
    );
  }

  if (outage && !record) {
    return (
      <div className="mx-auto max-w-3xl space-y-4">
        <ReadOutageBanner reason={outage} onRetry={() => void load()} retrying={loading} />
        <EmptyState
          title="Verdict could not be loaded"
          body="The verdict is stored permanently on-chain — this is a read problem, not a missing record. Try again in a moment."
        />
      </div>
    );
  }

  if (missing || !record) {
    return (
      <EmptyState title={`No check #${id}`} body="This check does not exist on the current deployment." />
    );
  }

  return (
    <div className="mx-auto max-w-3xl space-y-6">
      {outage && <ReadOutageBanner reason={outage} onRetry={() => void load()} retrying={loading} />}

      <header className="panel p-6">
        <div className="flex flex-wrap items-start justify-between gap-4">
          <div className="min-w-0">
            <p className="label">Permanent verdict · check #{record.check_id}</p>
            <a
              href={`https://${record.repo_url}`}
              target="_blank"
              rel="noreferrer noopener"
              className="mt-1 block truncate font-mono text-lg text-mist-100 hover:text-accent hover:underline"
            >
              {record.repo_url} ↗
            </a>
          </div>
          <VerdictBadge verdict={record.verdict} size="lg" />
        </div>

        <p className="mt-4 text-sm text-mist-300">{verdictBlurb(record.verdict)}</p>

        <div className="mt-5 flex flex-wrap items-center gap-3">
          {record.registered ? (
            <span className="rounded-lg border border-original/40 bg-original/10 px-3 py-1.5 text-xs font-semibold text-original">
              ✓ Registered as an original project
            </span>
          ) : (
            <span className="rounded-lg border border-derivative/40 bg-derivative/10 px-3 py-1.5 text-xs font-semibold text-derivative">
              Recorded permanently — not added to the registry
            </span>
          )}
        </div>
      </header>

      <section className="grid gap-4 sm:grid-cols-2">
        <div className="panel p-5">
          <p className="label">Similarity score</p>
          <div className="mt-1.5">
            <Score value={record.similarity_score} />
          </div>
          <p className="mt-2 text-xs leading-relaxed text-mist-400">
            <strong className="text-mist-300">Informational only.</strong> This is the leader&apos;s
            number. Validators did <em>not</em> agree on it — consensus gates on the verdict tier and
            on which project is named, never on this score.
          </p>
        </div>

        <div className="panel p-5">
          <p className="label">Most resembles</p>
          {record.most_resembles_id ? (
            <>
              <p className="mt-1.5 font-mono text-lg text-mist-100">
                Project #{record.most_resembles_id}
              </p>
              {record.most_resembles_url && (
                <a
                  href={`https://${record.most_resembles_url}`}
                  target="_blank"
                  rel="noreferrer noopener"
                  className="mt-1 block truncate font-mono text-xs text-accent hover:underline"
                >
                  {record.most_resembles_url} ↗
                </a>
              )}
              <p className="mt-2 text-xs text-mist-400">
                Validators agreed on this identification — it is part of the consensus signal.
              </p>
            </>
          ) : (
            <>
              <p className="mt-1.5 text-lg text-mist-300">None</p>
              <p className="mt-2 text-xs text-mist-400">
                No registered project was named. An ORIGINAL verdict names nobody.
              </p>
            </>
          )}
        </div>
      </section>

      <section className="panel p-6">
        <p className="label">Adjudicator reasoning</p>
        <p className="mt-3 whitespace-pre-wrap text-sm leading-relaxed text-mist-200">
          {record.reasoning || "—"}
        </p>
        <p className="mt-4 border-t border-ink-700 pt-3 text-xs leading-relaxed text-mist-400">
          This is the leader&apos;s written explanation, stored verbatim.{" "}
          <strong className="text-mist-300">Validators did not agree on this wording.</strong> Two
          honest validators will phrase their reasoning quite differently and still agree on the
          verdict — which is exactly what consensus requires of them.
        </p>
      </section>

      <section className="panel p-6">
        <p className="label mb-3">Consensus record</p>
        <dl className="space-y-2 text-sm">
          {[
            ["Check ID", record.check_id],
            ["Repository", record.repo_url],
            ["Verdict tier", record.verdict],
            ["Registered", record.registered ? "yes" : "no"],
            ["Submitter", record.submitter],
          ].map(([k, v]) => (
            <div key={k} className="flex justify-between gap-4 border-t border-ink-700/70 pt-2 first:border-t-0 first:pt-0">
              <dt className="label">{k}</dt>
              <dd className="min-w-0 truncate text-right font-mono text-xs text-mist-300">{v}</dd>
            </div>
          ))}
        </dl>
      </section>

      <Link href="/" className="btn-ghost">← Check another repository</Link>
    </div>
  );
}
