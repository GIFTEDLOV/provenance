"""
Test harness for the validator-LLM probe.

Two shims, both test-only:

1. The win32 fd0 cleanup bug in genlayer-test 0.29.2 (see tests/conftest.py).

2. ExecPromptTemplate support. gltest's direct-mode wasi_mock handles `ExecPrompt` but NOT
   `ExecPromptTemplate`, which is the gl_call the pinned SDK's EqNonComparativeValidator uses
   (gl/eq_principle.py:136-152) and which probe D issues from its validator. Without this, that
   call would fall through to "unknown request type" and return None. We route it to the normal
   LLM mocks via a synthetic prompt string, so template calls are BOTH mockable and COUNTED in
   vm._llm_mocks_hit — which is what lets the tests assert exact LLM-call counts per validator.
"""

import atexit
import os
import sys
import tempfile

from gltest.direct import loader as _gl_loader
from gltest.direct import wasi_mock as _wm

# --- 1. win32 fd0 shim --------------------------------------------------------------------------

_LEAKED: list = []

if sys.platform == "win32" and not getattr(_gl_loader, "_win_fd0_cleanup_patched", False):
    _original_inject = _gl_loader._inject_message_to_fd0
    _original_mkstemp = tempfile.mkstemp

    def _inject_win(vm) -> None:
        created: list = []

        def _tracking_mkstemp(*args, **kwargs):
            fd, path = _original_mkstemp(*args, **kwargs)
            created.append(path)
            return fd, path

        tempfile.mkstemp = _tracking_mkstemp
        try:
            _original_inject(vm)
        except PermissionError:
            pass
        finally:
            tempfile.mkstemp = _original_mkstemp
            _LEAKED.extend(created)

    _gl_loader._inject_message_to_fd0 = _inject_win
    _gl_loader._win_fd0_cleanup_patched = True


@atexit.register
def _sweep() -> None:
    for p in _LEAKED:
        try:
            os.unlink(p)
        except OSError:
            pass


# --- 2. ExecPromptTemplate support ----------------------------------------------------------------

TEMPLATE_MARKER = "[EQ_TEMPLATE]"


def synth_template_prompt(d: dict) -> str:
    """The string a template gl_call is matched against by mock_llm."""
    return (
        f"{TEMPLATE_MARKER} template={d.get('template')}\n"
        f"TASK: {d.get('task')}\n"
        f"OUTPUT: {d.get('output')}\n"
        f"INPUT: {d.get('input')}\n"
        f"CRITERIA: {d.get('criteria')}\n"
    )


if not getattr(_wm, "_eq_template_patched", False):
    _orig_handle = _wm._handle_gl_call

    def _handle_with_template(vm, request):
        if isinstance(request, dict) and "ExecPromptTemplate" in request:
            prompt = synth_template_prompt(request["ExecPromptTemplate"])
            resp = vm._match_llm_mock(prompt)
            if resp is None:
                registered = [p.pattern for p, _ in vm._llm_mocks]
                raise _wm.MockNotFoundError(
                    f"No LLM mock for ExecPromptTemplate: {prompt[:90]}...\n"
                    f"  Registered: {registered or '(none)'}"
                )
            if isinstance(resp, str):
                resp = resp.strip().lower() in ("true", "1", "yes")
            return {"ok": bool(resp)}
        return _orig_handle(vm, request)

    _wm._handle_gl_call = _handle_with_template
    _wm._eq_template_patched = True
