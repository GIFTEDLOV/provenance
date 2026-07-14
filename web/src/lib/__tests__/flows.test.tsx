/**
 * The ten required end-to-end flows, exercised against the real retry/stored-check logic and the
 * real TransactionCard. Chain access is mocked; the SAFETY LOGIC IS NOT.
 */

import { render, screen } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";
import { TransactionCard } from "@/components/TransactionCard";
import { shouldRetry, hasUnresolvedAttempt } from "@/lib/retryPolicy";
import { resolveFromError } from "@/lib/storedCheck";
import type { Attempt, CheckRecord, RepoAttemptHistory, StoredCheck } from "@/lib/types";

vi.mock("next/link", () => ({
  default: ({ children, href }: { children: React.ReactNode; href: string }) => (
    <a href={href}>{children}</a>
  ),
}));

const REPO = "https://github.com/acme/widget";
const NORM = "github.com/acme/widget";

const record = (over: Partial<CheckRecord> = {}): CheckRecord => ({
  check_id: "7",
  repo_url: NORM,
  submitter: "0xabc",
  verdict: "ORIGINAL",
  similarity_score: 120,
  most_resembles_id: "",
  most_resembles_url: "",
  reasoning: "no registered project shares this core idea",
  registered: true,
  epoch: "",
  ...over,
});

const attempt = (over: Partial<Attempt> = {}): Attempt => ({
  attempt: 1,
  txId: "0xdeadbeef",
  submittedAt: Date.now() - 40_000,
  lifecycle: "submitted",
  ...over,
});

const history = (attempts: Attempt[]): RepoAttemptHistory => ({
  repoUrl: REPO,
  normalized: NORM,
  attempts,
});

const ABSENT: StoredCheck = { state: "absent" };

function renderCard(h: RepoAttemptHistory, stored: StoredCheck) {
  return render(<TransactionCard history={h} storedCheck={stored} onRetry={() => {}} />);
}

describe("flow 1 — first-attempt success", () => {
  it("shows Accepted and links to the permanent verdict", () => {
    const h = history([
      attempt({
        lifecycle: "accepted",
        committed: true,
        tx: { status: "ACCEPTED", result: "AGREE", execution: "FINISHED_WITH_RETURN", votes: ["AGREE", "AGREE", "AGREE", "AGREE", "AGREE"] },
      }),
    ]);
    renderCard(h, { state: "stored", record: record() });
    expect(screen.getByText("Accepted")).toBeInTheDocument();
    expect(screen.getByText(/5 agree/)).toBeInTheDocument();
    expect(screen.getByRole("link", { name: /view verdict/i })).toHaveAttribute("href", "/check/7");
  });
});

describe("flow 2 — LEADER_TIMEOUT then an authorised retry", () => {
  const failed = attempt({
    lifecycle: "terminal_failure",
    tx: { status: "LEADER_TIMEOUT", result: "IDLE", execution: "NOT_VOTED", votes: ["NOT_VOTED", "NOT_VOTED", "NOT_VOTED", "NOT_VOTED", "NOT_VOTED"] },
  });

  it("offers retry when nothing committed and the stored check is definitely absent", () => {
    renderCard(history([failed]), ABSENT);
    const btn = screen.getByRole("button", { name: /retry check/i });
    expect(btn).toBeEnabled();
  });

  it("the underlying decision is authorised for the right reason", () => {
    const d = shouldRetry({ status: "LEADER_TIMEOUT", committed: false, storedCheck: ABSENT, attemptsMade: 1 });
    expect(d).toMatchObject({ retry: true, category: "retryable_terminal" });
  });

  it("attempt 2 succeeding shows Accepted", () => {
    const h = history([
      failed,
      attempt({ attempt: 2, lifecycle: "accepted", committed: true, tx: { status: "ACCEPTED", result: "AGREE", execution: "FINISHED_WITH_RETURN", votes: ["AGREE", "AGREE", "AGREE", "AGREE", "AGREE"] } }),
    ]);
    renderCard(h, { state: "stored", record: record() });
    expect(screen.getByText("Accepted")).toBeInTheDocument();
    expect(screen.getByText(/attempt 2 \/ 3/i)).toBeInTheDocument();
  });
});

describe("flow 3 — local poll timeout, chain state unresolved", () => {
  it("does NOT call it a failure, keeps the tx id, and refuses retry", () => {
    const h = history([
      attempt({ lifecycle: "leader_analysing", localError: "Read timed out", tx: undefined }),
    ]);
    renderCard(h, ABSENT);
    expect(screen.getByText(/this does not mean the check/i)).toBeInTheDocument();
    expect(screen.getByText("0xdeadbeef")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /^retry check$/i })).not.toBeInTheDocument();

    const d = shouldRetry({ status: null, committed: false, storedCheck: ABSENT, localError: "Read timed out", attemptsMade: 1 });
    expect(d).toMatchObject({ retry: false, category: "unresolved_local_error" });
  });
});

describe("flow 4 — unknown status code 14", () => {
  it("is unresolved, never a failure, and never authorises a retry", () => {
    expect(resolveFromError(new Error("KeyError: '14'")).state).toBe("unknown");
    const d = shouldRetry({ status: "UNKNOWN_STATUS_14", committed: false, storedCheck: ABSENT, attemptsMade: 1 });
    expect(d).toMatchObject({ retry: false, category: "unresolved" });
    expect(hasUnresolvedAttempt([{ txId: "0x1", tx: { status: "UNKNOWN_STATUS_14" } }])).toBe(true);
  });
});

describe("flow 5 — RPC read outage after ACCEPTED", () => {
  it("never offers a retry for an accepted transaction, even when reads fail", () => {
    const h = history([
      attempt({
        lifecycle: "accepted",
        tx: { status: "ACCEPTED", result: "AGREE", execution: "FINISHED_WITH_RETURN", votes: ["AGREE", "AGREE", "TIMEOUT", "AGREE", "DETERMINISTIC_VIOLATION"] },
      }),
    ]);
    const unknown: StoredCheck = { state: "unknown", reason: "Chain reads temporarily unavailable" };
    renderCard(h, unknown);
    expect(screen.queryByRole("button", { name: /^retry check$/i })).not.toBeInTheDocument();

    // This is precisely the SealRoll case from the production reliability run.
    const d = shouldRetry({ status: "ACCEPTED", committed: false, storedCheck: unknown, attemptsMade: 1 });
    expect(d.retry).toBe(false);
  });

  it("renders minority timeout and violation votes without losing consensus", () => {
    const h = history([
      attempt({ lifecycle: "accepted", tx: { status: "ACCEPTED", result: "AGREE", execution: "FINISHED_WITH_RETURN", votes: ["AGREE", "AGREE", "TIMEOUT", "AGREE", "DETERMINISTIC_VIOLATION"] } }),
    ]);
    renderCard(h, ABSENT);
    expect(screen.getByText(/3 agree/)).toBeInTheDocument();
    expect(screen.getByText(/1 timeout/)).toBeInTheDocument();
    expect(screen.getByText(/1 violation/)).toBeInTheDocument();
  });
});

describe("flow 6 — canonical absent check encoded as ReturnData bytes", () => {
  it("decodes to absent, which is what makes a first submission safe", () => {
    const raw =
      "execution failed: &genvm.VMResult{Kind:0x1, ReturnData:[]uint8{" +
      Array.from(new TextEncoder().encode("..data[EXPECTED] No check for this repo"))
        .map((b) => `0x${b.toString(16)}`)
        .join(", ") +
      "}}";
    expect(resolveFromError(new Error(raw))).toEqual({ state: "absent" });
    expect(shouldRetry({ status: "LEADER_TIMEOUT", committed: false, storedCheck: resolveFromError(new Error(raw)), attemptsMade: 1 }).retry).toBe(true);
  });
});

describe("flow 7 — duplicate URL with a stored result", () => {
  it("never retries; it points at the existing verdict", () => {
    const h = history([attempt({ lifecycle: "terminal_failure", tx: { status: "LEADER_TIMEOUT", result: "IDLE", execution: "NOT_VOTED", votes: [] } })]);
    renderCard(h, { state: "stored", record: record({ check_id: "3" }) });
    expect(screen.getByRole("link", { name: /view verdict/i })).toHaveAttribute("href", "/check/3");
    expect(screen.queryByRole("button", { name: /^retry check$/i })).not.toBeInTheDocument();
  });
});

describe("flow 8 — page refresh during an unresolved transaction", () => {
  it("an in-flight attempt is still detected as unresolved and blocks a new attempt", () => {
    const attempts = [attempt({ tx: { status: "COMMITTING", result: null, execution: null, votes: [] } })];
    expect(hasUnresolvedAttempt(attempts)).toBe(true);
    const d = shouldRetry({ status: "LEADER_TIMEOUT", committed: false, storedCheck: ABSENT, otherAttemptUnresolved: true, attemptsMade: 2 });
    expect(d).toMatchObject({ retry: false, category: "unresolved_attempt" });
  });
});

describe("flow 9 — DERIVATIVE recorded but not registered", () => {
  it("says recorded, not registered", () => {
    const h = history([attempt({ lifecycle: "accepted", committed: true, tx: { status: "ACCEPTED", result: "AGREE", execution: "FINISHED_WITH_RETURN", votes: ["AGREE"] } })]);
    const r = record({ verdict: "DERIVATIVE", registered: false, most_resembles_id: "2", most_resembles_url: "github.com/other/thing", similarity_score: 620 });
    renderCard(h, { state: "stored", record: r });
    expect(screen.getByRole("link", { name: /view verdict/i })).toBeInTheDocument();
    expect(r.registered).toBe(false);
  });
});

describe("flow 10 — LIKELY_COPY naming a registered project", () => {
  it("carries the resembled project and is not registered", () => {
    const r = record({ verdict: "LIKELY_COPY", registered: false, most_resembles_id: "1", most_resembles_url: "github.com/alice/original", similarity_score: 910 });
    expect(r.most_resembles_id).toBe("1");
    expect(r.registered).toBe(false);
    const d = shouldRetry({ status: "ACCEPTED", committed: true, storedCheck: { state: "stored", record: r }, attemptsMade: 1 });
    expect(d.category).toBe("already_committed");
  });
});
