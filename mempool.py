"""Mempool: priority queue by fee with TTL."""
import heapq, threading, time
from dataclasses import dataclass, field


@dataclass(order=True)
class _Entry:
    priority: int
    tx_hash: bytes = field(compare=False)
    tx: object = field(compare=False)
    added_at: float = field(compare=False, default_factory=time.time)


class Mempool:
    def __init__(self, max_size=10000, ttl_sec=3600):
        self._heap = []
        self._by_hash = {}
        self._lock = threading.Lock()
        self.max_size = max_size
        self.ttl_sec = ttl_sec

    def add(self, tx, fee=0):
        with self._lock:
            if tx.hash in self._by_hash:
                return False
            if len(self._heap) >= self.max_size:
                self._evict()
            e = _Entry(-fee, tx.hash, tx)
            heapq.heappush(self._heap, e)
            self._by_hash[tx.hash] = e
            return True

    def pop_batch(self, n):
        out = []
        with self._lock:
            while self._heap and len(out) < n:
                e = heapq.heappop(self._heap)
                if time.time() - e.added_at > self.ttl_sec:
                    self._by_hash.pop(e.tx_hash, None)
                    continue
                self._by_hash.pop(e.tx_hash, None)
                out.append(e.tx)
        return out

    def size(self):
        with self._lock:
            return len(self._heap)

    def _evict(self):
        if not self._heap:
            return
        oldest = min(self._heap, key=lambda e: e.added_at)
        self._heap.remove(oldest)
        heapq.heapify(self._heap)
        self._by_hash.pop(oldest.tx_hash, None)
