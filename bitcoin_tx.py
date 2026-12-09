"""Bitcoin-style tx (UTXO model). Отдельно от ShieldedTx.
Используется для P2PKH/multisig/HTLC.
"""
import hashlib
import json
from dataclasses import dataclass, field


@dataclass
class BInput:
    prev_tx_hash: bytes
    prev_index: int
    script_sig: bytes = b""
    witness_pub: bytes = b""
    witness_sig: bytes = b""
    def to_dict(self):
        return {"prev_tx_hash": self.prev_tx_hash.hex(),
                "prev_index": self.prev_index,
                "script_sig": self.script_sig.hex(),
                "witness_pub": self.witness_pub.hex(),
                "witness_sig": self.witness_sig.hex()}
    @classmethod
    def from_dict(cls, d):
        return cls(bytes.fromhex(d["prev_tx_hash"]), int(d["prev_index"]),
                   bytes.fromhex(d["script_sig"]),
                   bytes.fromhex(d["witness_pub"]),
                   bytes.fromhex(d["witness_sig"]))


@dataclass
class BOutput:
    value: int
    script_pubkey: bytes
    def to_dict(self):
        return {"value": self.value, "script_pubkey": self.script_pubkey.hex()}
    @classmethod
    def from_dict(cls, d):
        return cls(int(d["value"]), bytes.fromhex(d["script_pubkey"]))


@dataclass
class BitcoinTx:
    inputs: list
    outputs: list
    locktime: int = 0
    hash: bytes = b""
    def compute_hash(self):
        body = json.dumps({
            "inputs": [i.to_dict() for i in self.inputs],
            "outputs": [o.to_dict() for o in self.outputs],
            "locktime": self.locktime,
        }, sort_keys=True).encode()
        self.hash = hashlib.sha3_256(body).digest()
        return self.hash
    def to_dict(self):
        return {"inputs": [i.to_dict() for i in self.inputs],
                "outputs": [o.to_dict() for o in self.outputs],
                "locktime": self.locktime,
                "hash": self.hash.hex()}
