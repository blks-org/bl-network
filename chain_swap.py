"""On-chain atomic swap через UTXO + HTLC.

Обе стороны блокируют свои UTXO в swap-скрипте с одинаковым hashlock.
Claim раскрывает preimage → обе UTXO разблокируются.
Refund после timelock → возврат владельцам.
"""
import hashlib
import os
import time
from dataclasses import dataclass, field


@dataclass
class ChainSwap:
    swap_id: bytes
    alice: str
    bob: str
    alice_amount: int
    bob_amount: int
    hashlock: bytes
    alice_timelock: int
    bob_timelock: int
    alice_locked: bool = False
    bob_locked: bool = False
    alice_claimed: bool = False
    bob_claimed: bool = False
    refunded: bool = False
    alice_utxo: tuple = None    # (tx_hash, idx)
    bob_utxo: tuple = None
    created_at: int = field(default_factory=lambda: int(time.time()))

    def to_dict(self):
        return {
            "swap_id": self.swap_id.hex(),
            "alice": self.alice, "bob": self.bob,
            "alice_amount": self.alice_amount, "bob_amount": self.bob_amount,
            "hashlock": self.hashlock.hex(),
            "alice_locked": self.alice_locked, "bob_locked": self.bob_locked,
            "alice_claimed": self.alice_claimed, "bob_claimed": self.bob_claimed,
            "refunded": self.refunded,
        }


class ChainSwapManager:
    def __init__(self, utxo_set):
        self.utxo_set = utxo_set
        self.swaps = {}
        self._swap_utxos = {}    # (tx_hash, idx) → swap_id

    def initiate(self, alice: str, alice_utxo: tuple,
                 bob: str, bob_utxo: tuple,
                 hashlock: bytes, timelock_sec: int = 3600) -> ChainSwap:
        """Lock both UTXOs. Both must exist in utxo_set."""
        a = self.utxo_set.get(_OutPoint(*alice_utxo))
        b = self.utxo_set.get(_OutPoint(*bob_utxo))
        if a is None:
            raise ValueError(f"alice utxo not found: {alice_utxo}")
        if b is None:
            raise ValueError(f"bob utxo not found: {bob_utxo}")

        now = int(time.time())
        swap_id = hashlib.sha3_256(
            alice.encode() + bob.encode() + hashlock +
            now.to_bytes(8, "big")).digest()[:16]

        swap = ChainSwap(
            swap_id=swap_id,
            alice=alice, bob=bob,
            alice_amount=a.value, bob_amount=b.value,
            hashlock=hashlock,
            alice_timelock=now + timelock_sec,
            bob_timelock=now + timelock_sec + 60,
            alice_utxo=alice_utxo, bob_utxo=bob_utxo,
        )

        # Remove UTXOs from active set (lock)
        self.utxo_set.spend(_OutPoint(*alice_utxo), b"chain_swap_lock")
        self.utxo_set.spend(_OutPoint(*bob_utxo), b"chain_swap_lock")

        swap.alice_locked = True
        swap.bob_locked = True
        self.swaps[swap_id] = swap
        self._swap_utxos[alice_utxo] = swap_id
        self._swap_utxos[bob_utxo] = swap_id
        return swap

    def claim(self, swap_id: bytes, preimage: bytes) -> tuple[bool, str]:
        swap = self.swaps.get(swap_id)
        if swap is None:
            return False, "unknown swap"
        if swap.refunded:
            return False, "already refunded"
        if swap.alice_claimed and swap.bob_claimed:
            return False, "already claimed"
        if hashlib.sha256(preimage).digest() != swap.hashlock:
            return False, "bad preimage"
        now = int(time.time())
        if now > swap.alice_timelock:
            return False, "alice leg expired"

        # Release: alice_amount → bob, bob_amount → alice
        self._mint_utxo(swap.bob, swap.alice_amount)
        self._mint_utxo(swap.alice, swap.bob_amount)
        swap.alice_claimed = True
        swap.bob_claimed = True
        return True, "swapped"

    def refund(self, swap_id: bytes) -> tuple[bool, str]:
        swap = self.swaps.get(swap_id)
        if swap is None:
            return False, "unknown swap"
        if swap.alice_claimed and swap.bob_claimed:
            return False, "already claimed"
        if swap.refunded:
            return False, "already refunded"
        now = int(time.time())
        if now < swap.alice_timelock:
            return False, "not expired yet"

        # Return locked funds
        self._mint_utxo(swap.alice, swap.alice_amount)
        self._mint_utxo(swap.bob, swap.bob_amount)
        swap.refunded = True
        return True, "refunded"

    def _mint_utxo(self, owner: str, amount: int):
        """Создаёт новый UTXO для owner с данным value."""
        tx_hash = hashlib.sha3_256(
            owner.encode() + os.urandom(32)).digest()
        from blcoin.utxo import UTXO
        op = _OutPoint(tx_hash, 0)
        script = hashlib.sha3_256(owner.encode()).digest()
        self.utxo_set.add(UTXO(op, amount, script, height=0))

    def list_swaps(self):
        return [s.to_dict() for s in self.swaps.values()]


def _OutPoint(tx_hash: bytes, idx: int):
    from blcoin.utxo import OutPoint
    return OutPoint(tx_hash, idx)
