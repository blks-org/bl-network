"""Cross-shard 2-phase commit (2PC). Atomic across shards."""
import hashlib
import time
from dataclasses import dataclass, field
from enum import Enum


class TxState(str, Enum):
    PREPARED = "PREPARED"
    COMMITTED = "COMMITTED"
    ABORTED = "ABORTED"


@dataclass
class CrossShardTx:
    tx_id: bytes
    source_shard: int
    target_shard: int
    from_addr: str
    to_addr: str
    amount: int
    state: TxState = TxState.PREPARED
    created_at: int = field(default_factory=lambda: int(time.time()))
    prepared_at: int = 0
    committed_at: int = 0


class Shard2PC:
    """Cross-shard atomic transfer via 2-phase commit.

    Phase 1 (prepare): lock funds on both shards. Any failure → abort.
    Phase 2 (commit): apply state changes. Failure here is impossible after prepare.
    """
    def __init__(self, num_shards: int = 4):
        self.num_shards = num_shards
        self.balances = {}    # (shard, addr) → amount
        self.locked = {}      # (shard, addr) → amount
        self.txs = {}         # tx_id → CrossShardTx
        self.committed = []

    def set_balance(self, shard: int, addr: str, amount: int):
        self.balances[(shard, addr)] = amount

    def get_balance(self, shard: int, addr: str) -> int:
        return self.balances.get((shard, addr), 0)

    def initiate(self, from_addr: str, to_addr: str, amount: int,
                 from_shard: int = None, to_shard: int = None) -> CrossShardTx:
        if from_shard is None:
            from_shard = hash(from_addr) % self.num_shards
        if to_shard is None:
            to_shard = hash(to_addr) % self.num_shards
        tx_id = hashlib.sha3_256(
            (from_addr + to_addr + str(amount) +
             str(time.time())).encode()).digest()[:16]
        tx = CrossShardTx(tx_id, from_shard, to_shard,
                          from_addr, to_addr, amount)
        self.txs[tx_id] = tx
        return tx

    def prepare(self, tx_id: bytes) -> tuple[bool, str]:
        tx = self.txs.get(tx_id)
        if tx is None:
            return False, "unknown tx"
        if tx.state != TxState.PREPARED:
            return False, f"state={tx.state}"

        # Check balance
        src_bal = self.get_balance(tx.source_shard, tx.from_addr)
        if src_bal < tx.amount:
            return False, f"insufficient: have {src_bal}, need {tx.amount}"

        # Lock funds on source shard
        self.balances[(tx.source_shard, tx.from_addr)] = src_bal - tx.amount
        self.locked[(tx.source_shard, tx.from_addr)] = \
            self.locked.get((tx.source_shard, tx.from_addr), 0) + tx.amount
        tx.prepared_at = int(time.time())
        return True, "prepared"

    def commit(self, tx_id: bytes) -> tuple[bool, str]:
        tx = self.txs.get(tx_id)
        if tx is None:
            return False, "unknown"
        if tx.state != TxState.PREPARED or tx.prepared_at == 0:
            return False, f"not prepared (state={tx.state})"
        # Release lock, credit target
        self.locked[(tx.source_shard, tx.from_addr)] -= tx.amount
        if self.locked[(tx.source_shard, tx.from_addr)] == 0:
            del self.locked[(tx.source_shard, tx.from_addr)]
        self.balances[(tx.target_shard, tx.to_addr)] = \
            self.get_balance(tx.target_shard, tx.to_addr) + tx.amount
        tx.state = TxState.COMMITTED
        tx.committed_at = int(time.time())
        self.committed.append(tx_id)
        return True, "committed"

    def abort(self, tx_id: bytes) -> tuple[bool, str]:
        tx = self.txs.get(tx_id)
        if tx is None:
            return False, "unknown"
        if tx.state != TxState.PREPARED:
            return False, f"cannot abort state={tx.state}"
        # Unlock funds
        lock = self.locked.get((tx.source_shard, tx.from_addr), 0)
        if lock > 0 and tx.prepared_at > 0:
            self.balances[(tx.source_shard, tx.from_addr)] = \
                self.get_balance(tx.source_shard, tx.from_addr) + tx.amount
            self.locked[(tx.source_shard, tx.from_addr)] -= tx.amount
        tx.state = TxState.ABORTED
        return True, "aborted"

    def stats(self) -> dict:
        by_state = {}
        for tx in self.txs.values():
            by_state[tx.state.value] = by_state.get(tx.state.value, 0) + 1
        return {"total_txs": len(self.txs), "by_state": by_state,
                "locked_total": sum(self.locked.values())}
