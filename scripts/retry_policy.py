"""
PROVENANCE retry policy.

Bradbury transaction completion is intermittent and time-correlated: across three diagnostic
matrices, transactions failed with LEADER_TIMEOUT regardless of workload — including a probe that
made zero LLM calls, zero web calls and returned a two-key dict. The failures arrive in bursts that
hit whatever is running. Nothing in the contract causes them, and no contract change fixes them.

So the only safe response is a *controlled retry*. The danger is obvious: a careless retry
double-registers a repo, or fires while an earlier attempt is still alive and about to commit.
This module is the guard. It is PURE — no chain access, no I/O — so the decision is testable.

THE RULE. A retry is permitted ONLY when all four hold:
  1. the previous GenLayer transaction is in a genuine TERMINAL failure state;
  2. it did not commit;
  3. get_check_by_url(normalized_url) confirms no stored check exists;
  4. no earlier attempt for that URL is still pending or unresolved.

NEVER retry because of a local HTTP timeout, an SDK polling exception, an unknown status code, or a
failed RPC read while the transaction's state is still unresolved. Those are OUR failures, not the
chain's. Recover the real transaction state from chain first — see recover_first().
"""

from __future__ import annotations

# Terminal states in which nothing committed: the work is genuinely lost and may be retried.
RETRYABLE_TERMINAL = frozenset({
    "LEADER_TIMEOUT",        # leader never returned (the dominant Bradbury failure)
    "VALIDATORS_TIMEOUT",    # validators failed to finish
    "UNDETERMINED",          # consensus not reached
    "CANCELED",
})

# Terminal states in which the transaction succeeded. Never retry these.
COMMITTED_TERMINAL = frozenset({"ACCEPTED", "FINALIZED"})

# Non-terminal: the transaction is still alive. Retrying here risks a DOUBLE REGISTRATION.
NON_TERMINAL = frozenset({
    "UNINITIALIZED", "PENDING", "PROPOSING", "COMMITTING", "REVEALING",
    "APPEAL_COMMITTING", "APPEAL_REVEALING", "READY_TO_FINALIZE",
})

# Deterministic business errors. The repo genuinely cannot be checked; retrying just repeats it.
DETERMINISTIC_ERROR_PREFIXES = ("[EXPECTED]", "[EXTERNAL]")
TRANSIENT_ERROR_PREFIX = "[TRANSIENT]"
LLM_ERROR_PREFIX = "[LLM_ERROR]"


class RetryDecision:
    __slots__ = ("retry", "reason", "category")

    def __init__(self, retry: bool, reason: str, category: str):
        self.retry = retry
        self.reason = reason
        self.category = category

    def __repr__(self) -> str:
        return f"RetryDecision(retry={self.retry}, category={self.category!r}, reason={self.reason!r})"

    def __eq__(self, other) -> bool:
        return (isinstance(other, RetryDecision) and self.retry == other.retry
                and self.category == other.category)


def should_retry(
    *,
    status: str | None,
    committed: bool,
    stored_check_exists: bool,
    other_attempt_unresolved: bool = False,
    local_error: str | None = None,
    leader_error_message: str | None = None,
    attempts_made: int = 1,
    max_attempts: int = 3,
) -> RetryDecision:
    """Decide whether a fresh check_repo submission is permitted. Pure."""

    # (4) An earlier attempt is still alive. A retry now could double-register.
    if other_attempt_unresolved:
        return RetryDecision(False, "an earlier attempt for this URL is unresolved; recover its "
                                    "chain state before doing anything else", "unresolved_attempt")

    # OUR failure, not the chain's. We do not know what the transaction did.
    if local_error is not None and status is None:
        return RetryDecision(False, f"local/RPC failure ({local_error}) left the transaction state "
                                    "unknown; recover it from chain before deciding",
                             "unresolved_local_error")

    if status is None:
        return RetryDecision(False, "transaction state unknown; recover from chain first",
                             "unresolved")

    # Unknown status codes (e.g. Bradbury's 14, which the pinned SDK cannot decode) are NOT
    # terminal and must never trigger a retry.
    if status.startswith("UNKNOWN_STATUS"):
        return RetryDecision(False, f"{status} is not a known terminal state; keep polling",
                             "unresolved")

    if status in NON_TERMINAL:
        return RetryDecision(False, f"transaction is still live ({status}); retrying now risks a "
                                    "duplicate registration", "not_terminal")

    # (2)+(3) It committed. Nothing to retry, and a retry would be a duplicate submission.
    if committed or stored_check_exists or status in COMMITTED_TERMINAL:
        return RetryDecision(False, "a check is already stored for this URL", "already_committed")

    # Deterministic business errors reproduce exactly. Retrying is pointless noise.
    if leader_error_message:
        if leader_error_message.startswith(DETERMINISTIC_ERROR_PREFIXES):
            return RetryDecision(False, f"deterministic error will reproduce: "
                                        f"{leader_error_message}", "deterministic_error")
        if leader_error_message.startswith((TRANSIENT_ERROR_PREFIX, LLM_ERROR_PREFIX)):
            if attempts_made >= max_attempts:
                return RetryDecision(False, f"attempt budget exhausted ({attempts_made}/"
                                            f"{max_attempts})", "budget_exhausted")
            return RetryDecision(True, f"transient/LLM leader error, nothing committed: "
                                       f"{leader_error_message}", "transient_leader_error")

    if status in RETRYABLE_TERMINAL:
        if attempts_made >= max_attempts:
            return RetryDecision(False, f"attempt budget exhausted ({attempts_made}/{max_attempts})",
                                 "budget_exhausted")
        return RetryDecision(True, f"terminal Bradbury failure ({status}) with nothing committed",
                             "retryable_terminal")

    return RetryDecision(False, f"unrecognised state {status!r}; do not guess", "unrecognised")


def recover_first(status: str | None, local_error: str | None) -> bool:
    """True when the caller must go and read the real chain state before deciding anything."""
    return status is None or local_error is not None and status is None
