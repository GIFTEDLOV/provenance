/**
 * The safety-critical tests. Every failure here is a bug that could permanently corrupt the
 * on-chain registry with a duplicate registration.
 */

import { describe, expect, it } from "vitest";
import { decodeUserErrorBytes, resolveFromError, resolveFromValue } from "@/lib/storedCheck";
import { hasUnresolvedAttempt, shouldRetry } from "@/lib/retryPolicy";
import { normalizeRepoUrl } from "@/lib/normalize";
import { buildGenCallRequest, CHAIN_ID, CONTRACT_ADDRESS, RPC_URL, toPlainValue } from "@/lib/genlayer";
import type { CheckRecord, StoredCheck } from "@/lib/types";

const ABSENT: StoredCheck = { state: "absent" };
const UNKNOWN: StoredCheck = { state: "unknown", reason: "Chain reads temporarily unavailable" };

const RECORD: CheckRecord = {
  check_id: "4",
  repo_url: "github.com/giftedlov/genlayer-price-feed",
  submitter: "0xabc",
  verdict: "ORIGINAL",
  similarity_score: 0,
  most_resembles_id: "",
  most_resembles_url: "",
  reasoning: "no registered project shares this idea",
  registered: true,
  epoch: "",
};

describe("production read configuration", () => {
  it("uses the Bradbury V3 contract configuration", () => {
    expect(CONTRACT_ADDRESS).toBe("0x4888CF20Af38D2a7b56aB39b569e64dFB001974f");
    expect(CHAIN_ID).toBe(4221);
    expect(new URL(RPC_URL).hostname).toBe("rpc-bradbury.genlayer.com");
  });

  it("serializes gen_call data as a GenLayer transaction payload", () => {
    const req = buildGenCallRequest("get_check_by_url", ["https://github.com/GIFTEDLOV/verifyai"], 7);
    const call = req.params[0];
    expect(req.method).toBe("gen_call");
    expect(call.to).toBe(CONTRACT_ADDRESS);
    expect(call.data).toMatch(/^0xf8/i);
    expect(call.data).not.toMatch(/^0x1604/i);
    expect(call.transaction_hash_variant).toBe("latest-nonfinal");
  });

  it("uses an INTEGER json-rpc id — Bradbury rejects string ids with a -32700 parse error", () => {
    // Regression guard: a string id (e.g. Date.now().toString(36)) makes every browser read fail
    // with 'cannot unmarshal string into Go struct field Request.id of type int'.
    expect(typeof buildGenCallRequest("get_check_count").id).toBe("number");
    expect(Number.isInteger(buildGenCallRequest("get_check_count").id)).toBe(true);
  });

  it("normalizes genlayer-js Map decodes into dot-accessible objects", () => {
    // genlayer-js decodes GenLayer dicts as Maps; dot access on a Map is undefined, so the UI would
    // render "Untitled"/blanks. toPlainValue must deep-convert Maps (and arrays of Maps) to objects.
    const project = new Map<string, unknown>([["project_id", "1"], ["title", "VantaDrop"]]);
    const list = toPlainValue([project]) as Array<{ project_id: string; title: string }>;
    expect(Array.isArray(list)).toBe(true);
    expect(list[0].title).toBe("VantaDrop");
    expect(list[0].project_id).toBe("1");

    const nested = toPlainValue(
      new Map<string, unknown>([["files", [new Map([["path", "a.py"]])]]]),
    ) as { files: Array<{ path: string }> };
    expect(nested.files[0].path).toBe("a.py");
  });
});

/* ---------------------------------------------- three-state stored check (Phase 4) */

describe("stored-check resolution is three-state", () => {
  it("1. the canonical no-check response decodes to ABSENT", () => {
    const raw =
      "execution failed: &genvm.VMResult{Kind:0x1, ReturnData:[]uint8{" +
      Array.from(new TextEncoder().encode("..data[EXPECTED] No check for this repo"))
        .map((b) => `0x${b.toString(16)}`)
        .join(", ") +
      "}}";
    expect(decodeUserErrorBytes(raw)).toContain("No check for this repo");
    expect(resolveFromError(new Error(raw))).toEqual({ state: "absent" });
  });

  it("1b. a plain-text no-check message also decodes to ABSENT", () => {
    expect(resolveFromError(new Error("[EXPECTED] No check for this repo"))).toEqual({
      state: "absent",
    });
  });

  it("2. a valid stored check decodes to STORED", () => {
    const s = resolveFromValue(RECORD);
    expect(s.state).toBe("stored");
    if (s.state === "stored") expect(s.record.verdict).toBe("ORIGINAL");
  });

  it("3. an RPC outage resolves to UNKNOWN — never absent", () => {
    const s = resolveFromError(
      new Error(
        "gen_call failed (code=-32000): execution failed: failed to get contract state: getting latest accepted transaction",
      ),
    );
    expect(s.state).toBe("unknown");
    expect(s.state === "unknown" && s.reason).toBe("Chain reads temporarily unavailable");
  });

  it("4. a read timeout resolves to UNKNOWN", () => {
    const s = resolveFromError(new Error("The operation timed out"));
    expect(s.state).toBe("unknown");
  });

  it("5. malformed bytes resolve to UNKNOWN", () => {
    expect(resolveFromError(new Error("Malformed response: <!DOCTYPE html>")).state).toBe("unknown");
    expect(resolveFromValue({ nonsense: true }).state).toBe("unknown");
    expect(resolveFromValue(null).state).toBe("unknown");
  });

  it("6. an unknown status code resolves to UNKNOWN", () => {
    expect(resolveFromError(new Error("KeyError: '14'")).state).toBe("unknown");
    expect(resolveFromError(new Error("UNKNOWN_STATUS_14")).state).toBe("unknown");
  });

  it("7. NO retry is ever offered from UNKNOWN", () => {
    const d = shouldRetry({
      status: "LEADER_TIMEOUT", // even a textbook-retryable status...
      committed: false,
      storedCheck: UNKNOWN, // ...must not retry while stored state is unknown
      attemptsMade: 1,
    });
    expect(d.retry).toBe(false);
    expect(d.category).toBe("unresolved");
  });

  it("a ReturnData-free error never decodes as absent", () => {
    expect(decodeUserErrorBytes("failed to get contract state")).toBe("");
  });
});

/* -------------------------------------------------- retry authorisation (Phase 5) */

describe("retry is authorised only when all four conditions hold", () => {
  const base = { committed: false, storedCheck: ABSENT, attemptsMade: 1 };

  it.each(["LEADER_TIMEOUT", "VALIDATORS_TIMEOUT", "UNDETERMINED", "CANCELED"])(
    "AUTHORISES retry after terminal failure %s with nothing committed",
    (status) => {
      const d = shouldRetry({ ...base, status });
      expect(d.retry).toBe(true);
      expect(d.category).toBe("retryable_terminal");
    },
  );

  it("AUTHORISES retry on a transient leader error", () => {
    const d = shouldRetry({
      ...base,
      status: "UNDETERMINED",
      leaderErrorMessage: "[TRANSIENT] GitHub rate limit hit, retry",
    });
    expect(d.retry).toBe(true);
  });

  it.each(["ACCEPTED", "FINALIZED"])("REFUSES retry when the tx was accepted (%s)", (status) => {
    const d = shouldRetry({ ...base, status, committed: true });
    expect(d.retry).toBe(false);
    expect(d.category).toBe("already_committed");
  });

  it("REFUSES retry when a verdict is stored, even if the status looks like failure", () => {
    const d = shouldRetry({
      ...base,
      status: "LEADER_TIMEOUT",
      storedCheck: { state: "stored", record: RECORD },
    });
    expect(d.retry).toBe(false);
    expect(d.category).toBe("already_committed");
  });

  it.each(["PENDING", "PROPOSING", "COMMITTING", "REVEALING", "READY_TO_FINALIZE"])(
    "REFUSES retry while the transaction is still live (%s)",
    (status) => {
      const d = shouldRetry({ ...base, status });
      expect(d.retry).toBe(false);
      expect(d.category).toBe("not_terminal");
    },
  );

  it("REFUSES retry when an earlier attempt is unresolved", () => {
    const d = shouldRetry({ ...base, status: "LEADER_TIMEOUT", otherAttemptUnresolved: true });
    expect(d.retry).toBe(false);
    expect(d.category).toBe("unresolved_attempt");
  });

  it("REFUSES retry on a local timeout with unknown tx state", () => {
    const d = shouldRetry({ ...base, status: null, localError: "ReadTimeout" });
    expect(d.retry).toBe(false);
    expect(d.category).toBe("unresolved_local_error");
  });

  it("REFUSES retry on an SDK exception", () => {
    const d = shouldRetry({ ...base, status: null, localError: "KeyError: '14'" });
    expect(d.retry).toBe(false);
  });

  it("REFUSES retry on an unknown status code (unknown is not failed)", () => {
    const d = shouldRetry({ ...base, status: "UNKNOWN_STATUS_14" });
    expect(d.retry).toBe(false);
    expect(d.category).toBe("unresolved");
  });

  it.each([
    "[EXPECTED] URL must be github.com/<owner>/<repo>",
    "[EXTERNAL] Repository not found or private",
  ])("REFUSES retry on the deterministic error %s", (msg) => {
    const d = shouldRetry({ ...base, status: "UNDETERMINED", leaderErrorMessage: msg });
    expect(d.retry).toBe(false);
    expect(d.category).toBe("deterministic_error");
  });

  it("enforces the attempt budget", () => {
    expect(shouldRetry({ ...base, status: "LEADER_TIMEOUT", attemptsMade: 2 }).retry).toBe(true);
    const d = shouldRetry({ ...base, status: "LEADER_TIMEOUT", attemptsMade: 3 });
    expect(d.retry).toBe(false);
    expect(d.category).toBe("budget_exhausted");
  });

  it("every one of the four conditions is independently necessary", () => {
    const ok = { status: "LEADER_TIMEOUT", committed: false, storedCheck: ABSENT, attemptsMade: 1 };
    expect(shouldRetry(ok).retry).toBe(true);
    expect(shouldRetry({ ...ok, status: "COMMITTING" }).retry).toBe(false);
    expect(shouldRetry({ ...ok, committed: true }).retry).toBe(false);
    expect(shouldRetry({ ...ok, storedCheck: UNKNOWN }).retry).toBe(false);
    expect(shouldRetry({ ...ok, otherAttemptUnresolved: true }).retry).toBe(false);
  });
});

describe("unresolved-attempt detection (survives a page refresh)", () => {
  it("a submitted attempt with no known status is unresolved", () => {
    expect(hasUnresolvedAttempt([{ txId: "0xabc", tx: undefined }])).toBe(true);
  });
  it("a live status is unresolved", () => {
    expect(hasUnresolvedAttempt([{ txId: "0xabc", tx: { status: "COMMITTING" } }])).toBe(true);
  });
  it("an unknown status code is unresolved", () => {
    expect(hasUnresolvedAttempt([{ txId: "0xabc", tx: { status: "UNKNOWN_STATUS_14" } }])).toBe(true);
  });
  it("a terminal failure is resolved", () => {
    expect(hasUnresolvedAttempt([{ txId: "0xabc", tx: { status: "LEADER_TIMEOUT" } }])).toBe(false);
  });
  it("an unsubmitted attempt is not unresolved", () => {
    expect(hasUnresolvedAttempt([{ txId: null, tx: undefined }])).toBe(false);
  });
});

/* ------------------------------------------------------------ url normalization */

describe("URL normalization mirrors the contract", () => {
  it.each([
    "https://github.com/Alice/Repo",
    "http://www.github.com/alice/repo.git",
    "github.com/ALICE/Repo/tree/main/src",
    "https://github.com/alice/repo?tab=readme#top",
    "https://github.com/alice/repo/",
  ])("%s -> github.com/alice/repo", (input) => {
    const n = normalizeRepoUrl(input);
    expect(n.ok).toBe(true);
    if (n.ok) expect(n.key).toBe("github.com/alice/repo");
  });

  it.each(["", "https://gitlab.com/a/b", "github.com/onlyowner"])("rejects %s", (bad) => {
    expect(normalizeRepoUrl(bad).ok).toBe(false);
  });
});
