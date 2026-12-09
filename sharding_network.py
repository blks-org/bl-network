"""Sharding network: каждый node отвечает за N шардов, routing по hash.

Cross-shard: через relay — sender шлёт cross-shard message,
target shard обрабатывает, шлёт receipt обратно.
"""
import hashlib
import time


def shard_of(addr: str, num_shards: int) -> int:
    h = hashlib.sha3_256(addr.encode()).digest()
    return int.from_bytes(h[:4], "big") % num_shards


class ShardNode:
    def __init__(self, node, shard_ids: set, num_shards: int = 4):
        self.node = node
        self.shard_ids = set(shard_ids)
        self.num_shards = num_shards
        self.processed = {}       # shard_id → list of tx hashes

    def owns_shard(self, shard_id: int) -> bool:
        return shard_id in self.shard_ids

    def submit_tx(self, tx, target_addr: str):
        target_shard = shard_of(target_addr, self.num_shards)
        if self.owns_shard(target_shard):
            # local
            self.processed.setdefault(target_shard, []).append(
                getattr(tx, "hash", b"?"))
            return {"status": "processed", "shard": target_shard}
        else:
            # cross-shard: broadcast
            self.node.broadcast({
                "type": "shard_route",
                "target_shard": target_shard,
                "target_addr": target_addr,
                "tx_hash": getattr(tx, "hash", b"").hex(),
                "ts": int(time.time()),
            })
            return {"status": "routed", "shard": target_shard}

    def handle_route(self, msg: dict) -> bool:
        target_shard = msg.get("target_shard")
        if target_shard not in self.shard_ids:
            return False
        try:
            tx_hash = bytes.fromhex(msg.get("tx_hash", ""))
        except Exception:
            tx_hash = b"?"
        self.processed.setdefault(target_shard, []).append(tx_hash)
        return True

    def stats(self) -> dict:
        return {
            "shard_ids": sorted(self.shard_ids),
            "num_shards": self.num_shards,
            "processed": {k: len(v) for k, v in self.processed.items()},
        }
