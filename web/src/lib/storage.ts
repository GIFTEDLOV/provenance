/**
 * Local attempt history.
 *
 * A page refresh must NOT lose an unresolved transaction. If it did, the app would forget that a
 * submission is still in flight and could offer a "submit" that double-registers the repository.
 * So every attempt is persisted the moment it is created, keyed by the NORMALIZED url.
 */

"use client";

import type { Attempt, RepoAttemptHistory } from "./types";

const KEY = "provenance.attempts.v1";

type Store = Record<string, RepoAttemptHistory>;

function read(): Store {
  if (typeof window === "undefined") return {};
  try {
    const raw = window.localStorage.getItem(KEY);
    return raw ? (JSON.parse(raw) as Store) : {};
  } catch {
    return {};
  }
}

function write(store: Store): void {
  if (typeof window === "undefined") return;
  try {
    window.localStorage.setItem(KEY, JSON.stringify(store));
  } catch {
    /* quota / private mode — the app still works, it just cannot remember across refreshes */
  }
}

export function getHistory(normalized: string): RepoAttemptHistory | undefined {
  return read()[normalized];
}

export function allHistories(): RepoAttemptHistory[] {
  return Object.values(read()).sort((a, b) => {
    const at = a.attempts.at(-1)?.submittedAt ?? 0;
    const bt = b.attempts.at(-1)?.submittedAt ?? 0;
    return bt - at;
  });
}

export function recordAttempt(repoUrl: string, normalized: string, attempt: Attempt): RepoAttemptHistory {
  const store = read();
  const existing = store[normalized] ?? { repoUrl, normalized, attempts: [] };
  const attempts = [...existing.attempts.filter((a) => a.attempt !== attempt.attempt), attempt].sort(
    (a, b) => a.attempt - b.attempt,
  );
  const next = { ...existing, repoUrl, normalized, attempts };
  store[normalized] = next;
  write(store);
  return next;
}

export function updateAttempt(
  normalized: string,
  attemptNo: number,
  patch: Partial<Attempt>,
): RepoAttemptHistory | undefined {
  const store = read();
  const existing = store[normalized];
  if (!existing) return undefined;
  const attempts = existing.attempts.map((a) =>
    a.attempt === attemptNo ? { ...a, ...patch } : a,
  );
  const next = { ...existing, attempts };
  store[normalized] = next;
  write(store);
  return next;
}

export function setCheckId(normalized: string, checkId: string): void {
  const store = read();
  const existing = store[normalized];
  if (!existing) return;
  store[normalized] = { ...existing, checkId };
  write(store);
}

/** Cached reads, shown only with an explicit stale-data label during an outage. */
const CACHE_KEY = "provenance.cache.v1";

export function cacheSet<T>(name: string, value: T): void {
  if (typeof window === "undefined") return;
  try {
    const raw = window.localStorage.getItem(CACHE_KEY);
    const store = raw ? JSON.parse(raw) : {};
    store[name] = { at: Date.now(), value };
    window.localStorage.setItem(CACHE_KEY, JSON.stringify(store));
  } catch {
    /* ignore */
  }
}

export function cacheGet<T>(name: string): { value: T; at: number } | undefined {
  if (typeof window === "undefined") return undefined;
  try {
    const raw = window.localStorage.getItem(CACHE_KEY);
    if (!raw) return undefined;
    const entry = JSON.parse(raw)[name];
    return entry ? { value: entry.value as T, at: entry.at as number } : undefined;
  } catch {
    return undefined;
  }
}
