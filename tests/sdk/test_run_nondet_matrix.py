"""
Behavioral matrix of the PINNED SDK's leader/validator wrappers.

Resolved from the contract header:
    py-genlayer:1jb45aa8ynh2a9c9xn3b7qqh8sm5q93hwfp7jqmwsfhh8jpz09h6
      -> py-lib-genlayer-std:11rhn002yfajawsz7fai6mykznbxkxs6l91iskj5cm82c92qhy3v

WHY THIS EXISTS. gltest's direct mode REPLACES gl.vm.run_nondet with its own shim
(gltest/direct/loader.py::_patch_run_nondet_for_direct_mode), which calls leader_fn() and merely
captures validator_fn. So `vm.run_validator()` invokes OUR validator_fn *directly* and never runs
the SDK's wrapper. Every existing validator-path test therefore proves nothing about how the real
SDK treats a validator's return value. This file closes that gap.

METHOD. We reload the real SDK module (undoing the direct-mode patch), intercept
gl_call.gl_call_generic to capture the cloudpickled `data_validator` closure the SDK would ship to
a validator node, unpickle it, and invoke it with a synthetic `leaders_result` — exactly as GenVM
does. spawn_sandbox is emulated faithfully (run fn; UserError -> UserError, else Return).

Matrix (A-E) x {run_nondet, run_nondet_unsafe}. Result is the validator's VOTE: True = AGREE.
"""

import importlib
from pathlib import Path

import pytest

CONTRACT = Path(__file__).resolve().parents[2] / "contracts" / "provenance.py"


# The pinned runner.json depends on this cloudpickle build; gltest's sdk_loader extracts the std
# lib but not this one, so we add the EXACT pinned version rather than a pip-installed variant.
CLOUDPICKLE_HASH = "1dlk6mnfabi0z7r39635amyfzw8xb6rm8bv4pmgv6ji1bfx9hghd"


def _ensure_pinned_cloudpickle() -> None:
    import sys

    from gltest.direct.sdk_loader import (download_artifacts, extract_runner,
                                          list_cached_versions)

    version = list_cached_versions()[0]
    tarball = download_artifacts(version)
    d = extract_runner(tarball, "py-lib-cloudpickle", CLOUDPICKLE_HASH, version)
    src = d / "src" if (d / "src").exists() else d
    if str(src) not in sys.path:
        sys.path.insert(0, str(src))


@pytest.fixture
def sdk(direct_vm, direct_deploy):
    """Real, unpatched SDK vm module (direct mode patches it at deploy; reload restores it)."""
    direct_deploy(str(CONTRACT))          # sets up sys.path for the pinned SDK + imports genlayer
    _ensure_pinned_cloudpickle()
    import genlayer.gl.vm as gl_vm
    importlib.reload(gl_vm)               # re-executes the module, restoring the real functions
    # The reload restores the functions but leaves gltest's stale marker attributes behind.
    for stale in ("_direct_mode_patched", "_direct_mode_unsafe_patched"):
        gl_vm.__dict__.pop(stale, None)
    # Prove we are holding the SDK's own implementation, not gltest's direct-mode shim.
    assert gl_vm.run_nondet.__name__ != "_direct_run_nondet"
    assert gl_vm.run_nondet_unsafe.__name__ != "_direct_run_nondet_unsafe"
    assert gl_vm.__file__.endswith("vm.py") and "11rhn002" in gl_vm.__file__, gl_vm.__file__
    return gl_vm


def _encode_leader(gl_vm, *, value=None, user_error=None):
    """Encode a leader result the way GenVM hands it to a validator."""
    from genlayer.py import calldata
    from genlayer.py.public_abi import ResultCode

    if user_error is not None:
        return bytes([ResultCode.USER_ERROR]) + user_error.encode("utf-8")
    return bytes([ResultCode.RETURN]) + calldata.encode(value)


def run_matrix_case(gl_vm, api_name, leader_encoded, validator_fn):
    """
    Drive the SDK's REAL validator wrapper and return the vote it produces.

    The SDK cloudpickles its wrapper closures to ship them to a validator node. We intercept
    `cloudpickle.dumps` to grab those closure OBJECTS (the round-trip through bytes is not what is
    under test, and pickling a test-module lambda recurses), then invoke the validator wrapper
    exactly as GenVM does: with {'leaders_result': <encoded leader result>}.
    """
    import sys

    import cloudpickle  # importable once the pinned SDK paths are on sys.path

    shipped = []

    def fake_dumps(obj, *a, **k):
        shipped.append(obj)          # [0] = leader wrapper, [1] = validator wrapper
        return b""

    def fake_gl_call_generic(data, after):
        from genlayer.py.types import Lazy
        return Lazy(lambda: None)

    def fake_spawn_sandbox(fn, *, allow_write_ops=False):
        """Faithful emulation of the real sandbox: UserError -> UserError, else Return."""
        try:
            return gl_vm.Return(fn())
        except gl_vm.UserError as e:
            return gl_vm.UserError(e.message)

    orig_dumps = cloudpickle.dumps
    orig_call = gl_vm.gl_call.gl_call_generic
    orig_sandbox = gl_vm.spawn_sandbox
    cloudpickle.dumps = fake_dumps
    sys.modules["cloudpickle"].dumps = fake_dumps
    gl_vm.gl_call.gl_call_generic = fake_gl_call_generic
    gl_vm.spawn_sandbox = fake_spawn_sandbox
    try:
        getattr(gl_vm, api_name)(lambda: "leader-value", validator_fn)
        assert len(shipped) == 2, f"expected leader+validator closures, got {len(shipped)}"
        real_validator = shipped[1]
        return real_validator({"leaders_result": leader_encoded})
    finally:
        cloudpickle.dumps = orig_dumps
        sys.modules["cloudpickle"].dumps = orig_dumps
        gl_vm.gl_call.gl_call_generic = orig_call
        gl_vm.spawn_sandbox = orig_sandbox


ERR = "[EXTERNAL] Repository not found or private"
OTHER = "[TRANSIENT] GitHub temporarily unavailable (503)"


# --------------------------------------------------------------------------------------------
# run_nondet — the API PROVENANCE currently uses
# --------------------------------------------------------------------------------------------

def test_A_run_nondet_leader_ok_validator_true_AGREES(sdk):
    vote = run_matrix_case(sdk, "run_nondet",
                           _encode_leader(sdk, value="leader-value"), lambda res: True)
    assert vote is True


def test_B_run_nondet_leader_usererror_validator_returns_True_DISAGREES(sdk):
    """THE DEFECT. The validator votes True, but the SDK discards it: the bool is wrapped as
    Return, and `type(answer) is not type(leaders_result)` (Return vs UserError) forces False."""
    vote = run_matrix_case(sdk, "run_nondet",
                           _encode_leader(sdk, user_error=ERR), lambda res: True)
    assert vote is False, "expected the type guard to override the validator's True"


def test_C_run_nondet_leader_usererror_validator_returns_False_DISAGREES(sdk):
    vote = run_matrix_case(sdk, "run_nondet",
                           _encode_leader(sdk, user_error=ERR), lambda res: False)
    assert vote is False


def test_D_run_nondet_leader_usererror_validator_raises_SAME_usererror_AGREES(sdk):
    """The ONLY way to agree with a leader error under run_nondet: raise the same UserError."""
    def validator(res):
        raise sdk.UserError(ERR)

    vote = run_matrix_case(sdk, "run_nondet", _encode_leader(sdk, user_error=ERR), validator)
    assert vote is True


def test_E_run_nondet_leader_usererror_validator_raises_DIFFERENT_usererror_DISAGREES(sdk):
    def validator(res):
        raise sdk.UserError(OTHER)

    vote = run_matrix_case(sdk, "run_nondet", _encode_leader(sdk, user_error=ERR), validator)
    assert vote is False


# --------------------------------------------------------------------------------------------
# run_nondet_unsafe — the API the GenLayer docs recommend for custom leader/validator logic
# --------------------------------------------------------------------------------------------

def test_A_run_nondet_unsafe_leader_ok_validator_true_AGREES(sdk):
    vote = run_matrix_case(sdk, "run_nondet_unsafe",
                           _encode_leader(sdk, value="leader-value"), lambda res: True)
    assert vote is True


def test_B_run_nondet_unsafe_leader_usererror_validator_returns_True_AGREES(sdk):
    """THE FIX. No sandbox, no type guard: validator_fn's bool IS the vote, even when the leader
    failed. This is exactly the contract _handle_leader_error was written against."""
    vote = run_matrix_case(sdk, "run_nondet_unsafe",
                           _encode_leader(sdk, user_error=ERR), lambda res: True)
    assert vote is True, "the validator's True must be honoured on a leader UserError"


def test_C_run_nondet_unsafe_leader_usererror_validator_returns_False_DISAGREES(sdk):
    vote = run_matrix_case(sdk, "run_nondet_unsafe",
                           _encode_leader(sdk, user_error=ERR), lambda res: False)
    assert vote is False


def test_D_run_nondet_unsafe_validator_receives_the_leaders_UserError_object(sdk):
    """The validator can inspect the leader's error message — which is what _handle_leader_error
    needs in order to compare error classes."""
    seen = {}

    def validator(res):
        seen["type"] = type(res).__name__
        seen["message"] = getattr(res, "message", None)
        return True

    vote = run_matrix_case(sdk, "run_nondet_unsafe", _encode_leader(sdk, user_error=ERR), validator)
    assert vote is True
    assert seen["type"] == "UserError"
    assert seen["message"] == ERR


def test_E_run_nondet_unsafe_validator_raising_propagates_not_silently_false(sdk):
    """Documented trade-off: unsafe has no sandbox, so a validator EXCEPTION is not caught here.
    PROVENANCE's validator_fn already wraps its body in try/except and returns False, so this
    difference does not change our behaviour — but it is why the exception handling must stay."""
    def validator(res):
        raise sdk.UserError(OTHER)

    with pytest.raises(sdk.UserError):
        run_matrix_case(sdk, "run_nondet_unsafe", _encode_leader(sdk, user_error=ERR), validator)
