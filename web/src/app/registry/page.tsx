"use client";

import { useCallback, useEffect, useState } from "react";
import { readRegistry, readRegistryCount } from "@/lib/genlayer";
import { cacheGet, cacheSet } from "@/lib/storage";
import type { Project } from "@/lib/types";
import { EmptyState, ReadOutageBanner, Skeleton, StaleBadge } from "@/components/ui";

const PAGE = 6;

function Field({ k, v }: { k: string; v: string }) {
  if (!v) return null;
  return (
    <div className="border-t border-ink-700/70 pt-3">
      <p className="label">{k}</p>
      <p className="mt-1 text-sm leading-relaxed text-mist-300">{v}</p>
    </div>
  );
}

export default function RegistryPage() {
  const [projects, setProjects] = useState<Project[] | null>(null);
  const [total, setTotal] = useState<number | null>(null);
  const [page, setPage] = useState(0);
  const [outage, setOutage] = useState<string | null>(null);
  const [loading, setLoading] = useState(false);
  const [staleAt, setStaleAt] = useState<number | null>(null);

  const load = useCallback(async (p: number) => {
    setLoading(true);
    const [list, count] = await Promise.all([readRegistry(PAGE, p * PAGE), readRegistryCount()]);
    setLoading(false);

    if (list.ok && count.ok) {
      setProjects(list.value);
      setTotal(Number(count.value));
      setOutage(null);
      setStaleAt(null);
      if (p === 0) cacheSet("registryPage0", list.value);
      return;
    }

    setOutage(list.ok ? (count as { reason: string }).reason : (list as { reason: string }).reason);
    const cached = cacheGet<Project[]>("registryPage0");
    if (p === 0 && cached) {
      setProjects(cached.value);
      setStaleAt(cached.at);
    } else if (projects === null) {
      setProjects([]);
    }
  }, [projects]);

  useEffect(() => {
    void load(page);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [page]);

  const pages = total ? Math.ceil(total / PAGE) : 0;

  return (
    <div className="space-y-6">
      <header className="flex flex-wrap items-end justify-between gap-4">
        <div>
          <h1 className="text-3xl font-bold tracking-tight text-mist-100">Registry</h1>
          <p className="mt-2 max-w-2xl text-mist-300">
            Every project judged ORIGINAL joins this corpus, and every future check is measured
            against it. Derivative and likely-copy repositories are recorded permanently but are{" "}
            <strong className="text-mist-200">not</strong> registered here.
          </p>
        </div>
        <div className="flex items-center gap-3">
          {staleAt && <StaleBadge at={staleAt} />}
          {total !== null && (
            <span className="rounded-lg border border-ink-600 px-3 py-1.5 font-mono text-sm text-mist-200">
              {total} registered
            </span>
          )}
        </div>
      </header>

      {outage && <ReadOutageBanner reason={outage} onRetry={() => void load(page)} retrying={loading} />}

      {projects === null ? (
        <div className="grid gap-4 md:grid-cols-2">
          {[0, 1, 2, 3].map((i) => (
            <Skeleton key={i} className="h-52" />
          ))}
        </div>
      ) : projects.length === 0 ? (
        <EmptyState
          title={outage ? "We couldn't load the registry yet" : "The registry is empty"}
          body={
            outage
              ? "GenLayer is not returning the registry right now. Try again in a moment."
              : "No project has been registered yet. The first ORIGINAL verdict starts the corpus."
          }
        />
      ) : (
        <>
          <ul className="grid gap-4 md:grid-cols-2">
            {projects.map((p) => (
              <li key={p.project_id} className="panel flex flex-col p-5">
                <div className="flex items-start justify-between gap-3">
                  <h2 className="text-lg font-semibold text-mist-100">{p.title || "Untitled"}</h2>
                  <span className="shrink-0 rounded-full border border-original/40 bg-original/10 px-2 py-0.5 font-mono text-[11px] text-original">
                    #{p.project_id}
                  </span>
                </div>
                <a
                  href={`https://${p.repo_url}`}
                  target="_blank"
                  rel="noreferrer noopener"
                  className="mt-1 truncate font-mono text-xs text-accent hover:underline"
                >
                  {p.repo_url} ↗
                </a>

                <div className="mt-4 space-y-3">
                  <Field k="Core idea" v={p.core_idea} />
                  <Field k="Infrastructure" v={p.infrastructure} />
                  <Field k="Key mechanics" v={p.key_mechanics} />
                </div>

                <p className="mt-auto pt-4 font-mono text-[11px] text-mist-400">
                  check #{p.check_id}
                  {p.registered_epoch ? ` · registered ${p.registered_epoch}` : ""}
                </p>
              </li>
            ))}
          </ul>

          {pages > 1 && (
            <nav className="flex items-center justify-center gap-3" aria-label="Registry pages">
              <button onClick={() => setPage((p) => Math.max(0, p - 1))} disabled={page === 0 || loading} className="btn-ghost">
                ← Previous
              </button>
              <span className="font-mono text-sm text-mist-400">
                {page + 1} / {pages}
              </span>
              <button
                onClick={() => setPage((p) => Math.min(pages - 1, p + 1))}
                disabled={page >= pages - 1 || loading}
                className="btn-ghost"
              >
                Next →
              </button>
            </nav>
          )}
        </>
      )}
    </div>
  );
}
