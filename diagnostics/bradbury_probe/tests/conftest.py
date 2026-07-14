"""Probe tests live outside tests/, so they need the same win32 harness shim.

See tests/conftest.py for the full explanation: genlayer-test 0.29.2's
loader._inject_message_to_fd0 unlinks a temp file still open as fd 0, which Windows refuses.
"""

import atexit
import os
import sys
import tempfile

from gltest.direct import loader as _gl_loader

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
            pass  # cleanup-only failure; fd 0 is already redirected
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
