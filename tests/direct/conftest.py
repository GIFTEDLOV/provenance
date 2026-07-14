"""
Shared fixtures and mock builders for the direct-mode tests.

Direct mode runs the contract in-process with no simulator: `gl.nondet.web.get` and
`gl.nondet.exec_prompt` are served from regex-matched mocks, and `gl.vm.run_nondet` executes only
the LEADER closure (validator closures are captured, not run — validator agreement is Stage 2).
So every test here exercises the leader path plus the deterministic commit that follows it.
"""

import atexit
import json
import os
import re
import sys
import tempfile
from pathlib import Path

import pytest

from gltest.direct import loader as _gl_loader

CONTRACT_PATH = Path(__file__).resolve().parents[2] / "contracts" / "provenance.py"


# ---------------------------------------------------------------------------
# Windows compatibility shim for genlayer-test 0.29.2.
#
# `loader._inject_message_to_fd0` writes the GenLayer message to a temp file, points fd 0 at it
# with dup2, then unlinks the file — POSIX lets you unlink a file that is still open, Windows
# does not (WinError 32). The unlink is the LAST statement: by the time it raises, fd 0 has
# already been redirected and the message is fully injected, so the only thing that actually
# failed is upstream's cleanup. We let the injection stand and sweep the temp files at exit,
# once `_cleanup_after_deactivate` has restored stdin and released the handle.
#
# Remove this once genlayer-test ships a win32 fix. It patches only the harness; the contract
# runs exactly as it does on Linux.
# ---------------------------------------------------------------------------

_LEAKED_TEMP_FILES: list = []

if sys.platform == "win32" and not getattr(_gl_loader, "_win_fd0_cleanup_patched", False):
    _original_inject = _gl_loader._inject_message_to_fd0
    _original_mkstemp = tempfile.mkstemp

    def _inject_message_to_fd0_win(vm) -> None:
        created: list = []

        def _tracking_mkstemp(*args, **kwargs):
            fd, path = _original_mkstemp(*args, **kwargs)
            created.append(path)
            return fd, path

        tempfile.mkstemp = _tracking_mkstemp
        try:
            _original_inject(vm)
        except PermissionError:
            pass  # cleanup-only failure; fd 0 is already redirected
        finally:
            tempfile.mkstemp = _original_mkstemp
            _LEAKED_TEMP_FILES.extend(created)

    _gl_loader._inject_message_to_fd0 = _inject_message_to_fd0_win
    _gl_loader._win_fd0_cleanup_patched = True


@atexit.register
def _sweep_leaked_temp_files() -> None:
    for path in _LEAKED_TEMP_FILES:
        try:
            os.unlink(path)
        except OSError:
            pass


@pytest.fixture
def provenance(direct_vm, direct_deploy):
    """A freshly deployed Provenance contract with an empty registry."""
    return direct_deploy(str(CONTRACT_PATH))


# ---------------------------------------------------------------------------
# Web mocks — a fake GitHub
# ---------------------------------------------------------------------------

def _exact(url: str) -> str:
    """Anchor the mock to one URL. Unanchored patterns would let the repo-metadata mock also
    swallow the tree request, since mocks are matched by re.search in registration order."""
    return "^" + re.escape(url) + "$"


def mock_repo(vm, owner, repo, *, readme, files, description="", language="Python", branch="main"):
    """Mock the three GitHub endpoints `_fetch_repo_evidence` hits: metadata, tree, raw files."""
    api = f"https://api.github.com/repos/{owner}/{repo}"

    vm.mock_web(_exact(api), {
        "method": "GET",
        "status": 200,
        "body": json.dumps({
            "default_branch": branch,
            "description": description,
            "language": language,
        }),
    })

    paths = ["README.md"] + list(files)
    vm.mock_web(_exact(f"{api}/git/trees/{branch}?recursive=1"), {
        "method": "GET",
        "status": 200,
        "body": json.dumps({"tree": [{"type": "blob", "path": p} for p in paths]}),
    })

    raw = f"https://raw.githubusercontent.com/{owner}/{repo}/{branch}"
    vm.mock_web(_exact(f"{raw}/README.md"), {"method": "GET", "status": 200, "body": readme})
    for path, content in files.items():
        vm.mock_web(_exact(f"{raw}/{path}"), {"method": "GET", "status": 200, "body": content})


# ---------------------------------------------------------------------------
# LLM mocks — a scripted adjudicator
# ---------------------------------------------------------------------------

def mock_verdict(vm, normalized_url, *, verdict, resembles_id="", score=0,
                 title="Untitled", core_idea="", infrastructure="", key_mechanics="",
                 reasoning="", requires_in_prompt=None):
    """
    Script the adjudicator's answer for ONE candidate repo.

    The mock is keyed on the `repo: <normalized>` line the contract writes into the prompt, so
    each candidate gets its own scripted judgment. `requires_in_prompt` adds further regex that
    the prompt must ALSO contain for this mock to fire — a mock that never matches raises
    MockNotFoundError, which turns "the contract failed to put X in the prompt" into a failure.
    """
    parts = [r"repo: " + re.escape(normalized_url) + r"\n"]
    parts.extend(requires_in_prompt or [])
    pattern = "(?s)" + "".join(f"(?=.*{p})" for p in parts)

    vm.mock_llm(pattern, json.dumps({
        "title": title,
        "core_idea": core_idea,
        "infrastructure": infrastructure,
        "key_mechanics": key_mechanics,
        "verdict": verdict,
        "similarity_score": score,
        "most_resembles_id": resembles_id,
        "reasoning": reasoning,
    }))


def clear_web_mocks(vm) -> None:
    """Drop every web mock, keeping LLM mocks. After this, ANY GitHub fetch raises
    MockNotFoundError — which is how the validator-path tests prove no re-fetch happens."""
    vm._web_mocks.clear()
    vm._web_mocks_hit.clear()


def clear_llm_mocks(vm) -> None:
    """Drop every LLM mock, keeping web mocks. Used to give a validator a DIFFERENT model answer
    than the leader got, since mocks are matched first-registered-wins."""
    vm._llm_mocks.clear()
    vm._llm_mocks_hit.clear()


# ---------------------------------------------------------------------------
# Repo fixtures — the corpus the tests submit
# ---------------------------------------------------------------------------

ESCROW_README = """# MilestoneEscrow
Escrow for freelance contracts, released milestone by milestone. A client locks the full budget
up front; each milestone is released only when an LLM validator agrees the delivered work
matches the milestone's acceptance criteria.
"""

ESCROW_CODE = """class MilestoneEscrow(gl.Contract):
    milestones: TreeMap[str, str]

    @gl.public.write
    def release_milestone(self, job_id: str, deliverable_url: str) -> None:
        ...
"""

ORACLE_README = """# WeatherSettle
A parametric crop-insurance oracle. Farmers buy a policy against drought; at settlement the
contract reads public weather-station data and pays out automatically if rainfall in the insured
region fell below the policy threshold. No claims, no adjusters.
"""

ORACLE_CODE = """class WeatherSettle(gl.Contract):
    policies: TreeMap[str, str]

    @gl.public.write
    def settle(self, policy_id: str) -> None:
        ...
"""

CLONE_README = """# FreelanceVault
Escrow for freelance contracts, released milestone by milestone. A client locks the full budget
up front; each milestone is released only when an LLM validator agrees the delivered work
matches the milestone's acceptance criteria.
"""

CLONE_CODE = """class FreelanceVault(gl.Contract):
    stages: TreeMap[str, str]

    @gl.public.write
    def release_stage(self, job_id: str, deliverable_url: str) -> None:
        ...
"""

RIVAL_README = """# BondedEscrow
Escrow for physical goods shipped internationally. Buyer and seller each post a bond; if the
shipment's tracking data shows delivery, funds and both bonds release. If either party disputes,
a staked juror pool votes and the losing side forfeits its bond.
"""

RIVAL_CODE = """class BondedEscrow(gl.Contract):
    shipments: TreeMap[str, str]

    @gl.public.write
    def post_bond(self, shipment_id: str) -> None:
        ...
"""

DERIVATIVE_README = """# MilestoneEscrow+Arbitration
Built on MilestoneEscrow's milestone-release flow, with a new arbitration layer: a rejected
milestone escalates to a panel of staked arbitrators who re-review the deliverable, and their
majority verdict overrides the original validator.
"""

DERIVATIVE_CODE = """class ArbitratedEscrow(gl.Contract):
    milestones: TreeMap[str, str]
    arbitrations: TreeMap[str, str]

    @gl.public.write
    def escalate(self, job_id: str) -> None:
        ...
"""
