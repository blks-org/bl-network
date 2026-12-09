"""Block structure."""

import json
from dataclasses import dataclass, field
from typing import List

from .crypto import sha3
from .transaction import ShieldedTx, DepositTx, WithdrawTx


@dataclass
class Block:
    height: int
    prev_hash: bytes
    timestamp: int
    deposits: List[DepositTx] = field(default_factory=list)
    transfers: List[ShieldedTx] = field(default_factory=list)
    withdrawals: List[WithdrawTx] = field(default_factory=list)
    nonce: int = 0
    hash: bytes = b""

    def to_dict(self):
        return {"height": self.height, "prev_hash": self.prev_hash.hex(),
                "timestamp": self.timestamp, "nonce": self.nonce,
                "deposits": [x.to_dict() for x in self.deposits],
                "transfers": [x.to_dict() for x in self.transfers],
                "withdrawals": [x.to_dict() for x in self.withdrawals],
                "hash": self.hash.hex()}

    @classmethod
    def from_dict(cls, d):
        return cls(
            height=int(d["height"]), prev_hash=bytes.fromhex(d["prev_hash"]),
            timestamp=int(d["timestamp"]), nonce=int(d["nonce"]),
            deposits=[DepositTx.from_dict(x) for x in d["deposits"]],
            transfers=[ShieldedTx.from_dict(x) for x in d["transfers"]],
            withdrawals=[WithdrawTx.from_dict(x) for x in d["withdrawals"]],
            hash=bytes.fromhex(d["hash"]),
        )

    def compute_hash(self) -> bytes:
        body = json.dumps({
            "height": self.height, "prev_hash": self.prev_hash.hex(),
            "timestamp": self.timestamp, "nonce": self.nonce,
            "deposits": [x.hash.hex() for x in self.deposits],
            "transfers": [x.hash.hex() for x in self.transfers],
            "withdrawals": [x.hash.hex() for x in self.withdrawals],
        }, sort_keys=True).encode()
        return sha3(b"block", body)

    def finalize(self):
        self.hash = self.compute_hash()