"""Dynamic sharding (TON-like simulation).

Каждый аккаунт по hash от адреса попадает в один из N шардов.
При высокой нагрузке шард может быть разделён (simulated).
"""
import hashlib
import threading
from dataclasses import dataclass, field


@dataclass
class Shard:
    shard_id: int
    accounts: set = field(default_factory=set)
    txs: list = field(default_factory=list)
    def add_account(self, addr: str):
        self.accounts.add(addr)
    def process_tx(self, tx):
        self.txs.append(tx)
    def size(self):
        return len(self.accounts), len(self.txs)


class ShardManager:
    def __init__(self, num_shards: int = 4):
        self.num_shards = num_shards
        self.shards = {i: Shard(i) for i in range(num_shards)}
        self._lock = threading.Lock()

    def shard_for(self, address: str) -> int:
        h = hashlib.sha3_256(address.encode()).digest()
        return int.from_bytes(h[:4], "big") % self.num_shards

    def route(self, address: str, tx):
        sid = self.shard_for(address)
        with self._lock:
            self.shards[sid].process_tx(tx)
        return sid

    def register(self, address: str) -> int:
        sid = self.shard_for(address)
        with self._lock:
            self.shards[sid].add_account(address)
        return sid

    def stats(self) -> dict:
        with self._lock:
            return {sid: {"accounts": len(s.accounts), "txs": len(s.txs)}
                    for sid, s in self.shards.items()}

    def split_shard(self, sid: int) -> int:
        """Динамическое разделение: половина accounts → новый шард."""
        if sid not in self.shards:
            raise ValueError("shard not found")
        old = self.shards[sid]
        accounts = list(old.accounts)
        half = accounts[len(accounts)//2:]
        new_id = self.num_shards
        new_shard = Shard(new_id, set(half))
        self.shards[new_id] = new_shard
        self.shards[sid].accounts = set(accounts[:len(accounts)//2])
        self.num_shards += 1
        return new_id
