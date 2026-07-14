"""
Root test conftest — applies to every suite under tests/.

Holds the Windows compatibility shim for genlayer-test 0.29.2, which is needed by any suite that
deploys a contract in direct mode (tests/direct and tests/sdk both do).

`loader._inject_message_to_fd0` writes the GenLayer message to a temp file, points fd 0 at it with
dup2, then unlinks the file — POSIX lets you unlink a file that is still open, Windows does not
(WinError 32). The unlink is the LAST statement: by the time it raises, fd 0 has already been
redirected and the message is fully injected, so the only thing that actually failed is upstream's
cleanup. We let the injection stand and sweep the temp files at exit, once
`_cleanup_after_deactivate` has restored stdin and released the handle.

Remove once genlayer-test ships a win32 fix. It patches only the harness; the contract runs
exactly as it does on Linux.
"""

import atexit
import os
import sys
import tempfile

from gltest.direct import loader as _gl_loader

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
