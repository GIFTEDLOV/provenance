# { "Depends": "py-genlayer:1jb45aa8ynh2a9c9xn3b7qqh8sm5q93hwfp7jqmwsfhh8jpz09h6" }
"""
PROVENANCE Directory — a stable, resolvable pointer to the current active Provenance contract.

Why it exists: on Bradbury a contract's reads jam once its accepted transactions aggregate past a
node cap (~100KB), so a high-write contract like Provenance has to be rotated to a fresh instance
periodically (see diagnostics/BRADBURY_STATE_READ.md). This directory gives the frontend and any
external integrator ONE address to resolve through, so a rotation is a single pointer update here
instead of a disruptive address change wired into every consumer.

Scope, honestly: the directory only ever takes tiny pointer-update writes, so it accumulates on-chain
footprint at ~1 transaction per ROTATION rather than ~1 per check — extending the usable horizon by
the whole rotation interval (~9 checks). It is NOT immune to the same node limit; it is a bridge
until the node-side fix lands. If even that horizon is a concern, the zero-on-chain alternative is to
keep the pointer in frontend config and skip this contract entirely.
"""

from genlayer import *


class ProvenanceDirectory(gl.Contract):
    owner: str                     # deployer; only address allowed to rotate the pointer
    active: str                    # current active Provenance contract address (0x, lowercased)
    history: TreeMap[str, str]     # index -> superseded address, oldest first
    history_count: u256

    def __init__(self, initial_contract: str) -> None:
        self.owner = gl.message.sender_address.as_hex
        self.active = _validated(initial_contract)
        self.history_count = u256(0)

    @gl.public.write
    def set_active(self, contract_address: str) -> None:
        """Point the directory at a freshly rotated Provenance contract. Owner-only."""
        if gl.message.sender_address.as_hex.lower() != self.owner.lower():
            raise gl.vm.UserError("[EXPECTED] only the directory owner may rotate the pointer")
        addr = _validated(contract_address)
        if self.active and self.active != addr:
            idx = str(int(self.history_count))
            self.history[idx] = self.active
            self.history_count = u256(int(self.history_count) + 1)
        self.active = addr

    @gl.public.view
    def get_active(self) -> str:
        return self.active

    @gl.public.view
    def get_history(self) -> list:
        """Superseded contracts, oldest first — a public audit trail of every rotation."""
        return [self.history[str(i)] for i in range(int(self.history_count))]

    @gl.public.view
    def get_owner(self) -> str:
        return self.owner


def _validated(addr: str) -> str:
    """Accept only a well-formed 0x + 20-byte hex address; store it lowercased and canonical."""
    a = str(addr).strip()
    if not (a.startswith("0x") or a.startswith("0X")):
        raise gl.vm.UserError("[EXPECTED] contract address must be 0x-prefixed")
    body = a[2:]
    if len(body) != 40 or any(c not in "0123456789abcdefABCDEF" for c in body):
        raise gl.vm.UserError("[EXPECTED] contract address must be 20 hex bytes")
    return "0x" + body.lower()
