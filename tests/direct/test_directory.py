"""
Directory contract — the stable pointer the frontend and integrators resolve through, so a contract
rotation (see diagnostics/BRADBURY_STATE_READ.md) is one pointer update instead of a disruptive
address change everywhere. These tests cover the two things that make it trustworthy: only the owner
can rotate it, and every supersede is recorded.
"""

from pathlib import Path

import pytest
from gltest.direct.loader import create_address

DIRECTORY_PATH = Path(__file__).resolve().parents[2] / "contracts" / "directory.py"

V3A = "0x" + "a1" * 20
V3B = "0x" + "b2" * 20


def test_deploy_sets_active_and_records_no_history_yet(direct_vm, direct_deploy):
    d = direct_deploy(str(DIRECTORY_PATH), initial_contract=V3A)
    assert d.get_active() == V3A.lower()
    assert d.get_history() == []


def test_mixed_case_address_is_normalized_to_lowercase(direct_vm, direct_deploy):
    d = direct_deploy(str(DIRECTORY_PATH), initial_contract="0x" + "Ab" * 20)
    assert d.get_active() == "0x" + "ab" * 20


def test_owner_can_rotate_and_the_supersede_is_recorded(direct_vm, direct_deploy):
    d = direct_deploy(str(DIRECTORY_PATH), initial_contract=V3A)
    d.set_active(V3B)
    assert d.get_active() == V3B.lower()
    assert d.get_history() == [V3A.lower()]


def test_non_owner_cannot_rotate_the_pointer(direct_vm, direct_deploy):
    d = direct_deploy(str(DIRECTORY_PATH), initial_contract=V3A)
    direct_vm.sender = create_address("mallory")
    with pytest.raises(Exception, match="only the directory owner"):
        d.set_active(V3B)
    # And the pointer is unchanged.
    direct_vm.sender = create_address("default_sender")
    assert d.get_active() == V3A.lower()


def test_malformed_addresses_are_rejected(direct_vm, direct_deploy):
    d = direct_deploy(str(DIRECTORY_PATH), initial_contract=V3A)
    with pytest.raises(Exception, match="20 hex bytes"):
        d.set_active("0xdeadbeef")            # too short
    with pytest.raises(Exception, match="0x-prefixed"):
        d.set_active("mallory-contract")      # not hex at all
    assert d.get_active() == V3A.lower()      # nothing partial committed
