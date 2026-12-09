"""Atomic Swap: Monero-style shielded ↔ Bitcoin-style UTXO.

Использует HTLC с одинаковым hashlock с обеих сторон.
Claim раскрывает preimage → обе HTLC раскрываются атомарно.
"""
import hashlib
import os
import time
from dataclasses import dataclass, field


@dataclass
class SwapLeg:
    party: str
    amount: int
    timelock: int
    preimage: bytes = b""
    hashlock: bytes = b""
    claimed: bool = False
    refunded: bool = False

    def __post_init__(self):
        if not self.preimage:
            self.preimage = os.urandom(32)
        if not self.hashlock:
            self.hashlock = hashlib.sha256(self.preimage).digest()


@dataclass
class AtomicSwap:
    swap_id: bytes
    alice_leg: SwapLeg          # Monero-side: shielded note
    bob_leg: SwapLeg            # Bitcoin-side: UTXO
    created_at: int = field(default_factory=lambda: int(time.time()))
    completed: bool = False
    refunded: bool = False

    @classmethod
    def create(cls, alice: str, alice_amount: int,
               bob: str, bob_amount: int,
               timelock_sec: int = 3600):
        # Один общий hashlock — обе стороны используют preimage Alice
        preimage = os.urandom(32)
        hashlock = hashlib.sha256(preimage).digest()
        now = int(time.time())
        alice_leg = SwapLeg(alice, alice_amount, now + timelock_sec,
                            preimage=preimage, hashlock=hashlock)
        # Bob получает тот же hashlock (не знает preimage)
        bob_leg = SwapLeg(bob, bob_amount, now + timelock_sec + 60,
                          preimage=b"", hashlock=hashlock)
        bob_leg.preimage = b""   # Bob не знает preimage
        swap_id = hashlib.sha3_256(
            alice.encode() + bob.encode() +
            hashlock + now.to_bytes(8, "big")).digest()[:16]
        return cls(swap_id, alice_leg, bob_leg)

    def claim(self, party: str, preimage: bytes) -> tuple[bool, str]:
        if self.completed or self.refunded:
            return False, "already closed"
        if hashlib.sha256(preimage).digest() != self.alice_leg.hashlock:
            return False, "bad preimage"
        now = int(time.time())
        if now > self.alice_leg.timelock:
            return False, "alice leg expired"
        if now > self.bob_leg.timelock:
            return False, "bob leg expired"
        # Check party owns one of legs
        if party not in (self.alice_leg.party, self.bob_leg.party):
            return False, "unknown party"
        self.alice_leg.claimed = True
        self.bob_leg.claimed = True
        self.completed = True
        return True, "swapped"

    def refund(self, party: str) -> tuple[bool, str]:
        if self.completed:
            return False, "already completed"
        now = int(time.time())
        if party == self.alice_leg.party and now >= self.alice_leg.timelock:
            self.alice_leg.refunded = True
            return True, "alice refunded"
        if party == self.bob_leg.party and now >= self.bob_leg.timelock:
            self.bob_leg.refunded = True
            return True, "bob refunded"
        return False, "timelock not reached or wrong party"

    def to_dict(self):
        return {"swap_id": self.swap_id.hex(),
                "alice": {"party": self.alice_leg.party,
                          "amount": self.alice_leg.amount,
                          "claimed": self.alice_leg.claimed},
                "bob": {"party": self.bob_leg.party,
                        "amount": self.bob_leg.amount,
                        "claimed": self.bob_leg.claimed},
                "completed": self.completed,
                "refunded": self.refunded}
