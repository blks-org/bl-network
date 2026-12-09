"""UTXO set (Bitcoin model). Не трогает shielded pool.
Ортогональный слой: используется Script-транзакциями.
"""
import threading
from dataclasses import dataclass


@dataclass(frozen=True)
class OutPoint:
    tx_hash: bytes
    index: int
    def to_dict(self):
        return {"tx_hash": self.tx_hash.hex(), "index": self.index}
    @classmethod
    def from_dict(cls, d):
        return cls(bytes.fromhex(d["tx_hash"]), int(d["index"]))


@dataclass
class UTXO:
    outpoint: OutPoint
    value: int
    script_pubkey: bytes
    height: int
    def to_dict(self):
        return {"outpoint": self.outpoint.to_dict(), "value": self.value,
                "script_pubkey": self.script_pubkey.hex(), "height": self.height}


class UTXOSet:
    def __init__(self):
        self._lock = threading.Lock()
        self._set = {}
        self.spent = {}

    def add(self, utxo):
        with self._lock:
            if utxo.outpoint in self._set:
                raise ValueError("utxo already exists")
            self._set[utxo.outpoint] = utxo

    def get(self, outpoint):
        with self._lock:
            return self._set.get(outpoint)

    def spend(self, outpoint, tx_hash):
        with self._lock:
            utxo = self._set.pop(outpoint, None)
            if utxo is None:
                raise ValueError("utxo not found or already spent")
            self.spent[outpoint] = tx_hash
            return utxo

    def balance(self, script_hash):
        with self._lock:
            return sum(u.value for u in self._set.values()
                       if u.script_pubkey == script_hash)

    def size(self):
        with self._lock:
            return len(self._set)

    def stats(self):
        with self._lock:
            return {"utxos": len(self._set), "spent": len(self.spent),
                    "total_value": sum(u.value for u in self._set.values())}
