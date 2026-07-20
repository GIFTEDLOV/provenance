"""Offline tests for the leader-stage timing harness. No network, no chain, no .env."""

import sys
from pathlib import Path

SCRIPTS = Path(__file__).resolve().parents[2] / "scripts"
sys.path.insert(0, str(SCRIPTS))

import leader_stages as L  # noqa: E402


def test_harness_never_touches_keys_or_chain():
    """It mirrors the contract's fetch logic; it must not import gl.py (which reads .env)."""
    src = (SCRIPTS / "leader_stages.py").read_text(encoding="utf-8")
    for forbidden in ("ACCOUNT_PRIVATE_KEY", "load_env", "os.environ", "from gl import", "genlayer_py"):
        assert forbidden not in src, forbidden


def test_normalize_matches_the_contract_rules():
    for raw in ("https://github.com/Alice/Repo", "http://www.github.com/alice/repo.git",
                "github.com/ALICE/Repo/tree/main/src"):
        norm, owner, repo = L.normalize(raw)
        assert (norm, owner, repo) == ("github.com/alice/repo", "alice", "repo")


def test_code_file_picker_prefers_contracts_and_core_extensions():
    paths = ["contracts/main.py", "src/deep/nested/util.ts", "app.ts", "README.md",
             "tests/test_x.py", "node_modules/lib.js", "docs/guide.py"]
    picked = L.pick_code_files(paths)
    assert picked[0] == "contracts/main.py"          # contracts/ + core ext scores highest
    assert "tests/test_x.py" not in picked           # excluded
    assert "node_modules/lib.js" not in picked       # excluded
    assert "docs/guide.py" not in picked             # excluded
    assert "README.md" not in picked                 # readme handled separately


def test_code_file_picker_caps_at_the_file_limit():
    # V3 trimmed the evidence caps to shrink each check's on-chain footprint (see
    # scripts/payload_budget.py); the picker must honour the current MAX_FILES, whatever it is.
    paths = [f"contracts/c{i}.py" for i in range(10)]
    assert len(L.pick_code_files(paths)) == L.MAX_FILES == 2


def test_picker_is_deterministic_for_the_same_tree():
    paths = ["b.py", "a.py", "contracts/z.py", "src/c.ts"]
    assert L.pick_code_files(paths) == L.pick_code_files(list(reversed(paths)))


def test_clip_respects_the_contract_caps():
    # _clip caps on JSON-ENCODED bytes now, so ASCII (1 byte/char) under the budget is untouched...
    assert L._clip("x" * 10, 20) == "x" * 10
    # ...and content over budget is clipped to fit, with the marker.
    clipped = L._clip("x" * 100, 40)
    assert clipped.startswith("x") and "truncated" in clipped
    assert L._encoded_len(clipped) <= 40


def test_clip_bounds_encoded_bytes_not_characters():
    # A control char costs 6 encoded bytes (\uXXXX). A character-count cap would let 100 of them
    # through as ~600 bytes; the encoded-byte cap holds the field to its budget regardless.
    hostile = L._clip("\x01" * 100, 60)
    assert L._encoded_len(hostile) <= 60


def test_caps_match_the_production_contract():
    contract = (SCRIPTS.parent / "contracts" / "provenance.py").read_text(encoding="utf-8")
    assert f"_MAX_README_CHARS = {L.MAX_README}" in contract
    assert f"_MAX_FILE_CHARS = {L.MAX_FILE}" in contract
    assert f"_MAX_CODE_FILES = {L.MAX_FILES}" in contract
