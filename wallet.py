"""Wallet: spend key (Ed25519), view key (X25519), shielded notes."""

import json
from dataclasses import dataclass
from pathlib import Path
from typing import List

from .crypto import SigningKey, EncryptionKey, sha3

B58 = "123456789ABCDEFGHJKLMNPQRSTUVWXYZabcdefghijkmnopqrstuvwxyz"


def b58encode(data: bytes) -> str:
    n = int.from_bytes(data, "big")
    enc = ""
    while n > 0:
        n, r = divmod(n, 58)
        enc = B58[r] + enc
    pad = 0
    for b in data:
        if b == 0: pad += 1
        else: break
    return B58[0] * pad + enc


def b58decode(s: str) -> bytes:
    n = 0
    for c in s:
        n = n * 58 + B58.index(c)
    body = n.to_bytes((n.bit_length() + 7) // 8, "big") if n else b""
    pad = len(s) - len(s.lstrip(B58[0]))
    return b"\x00" * pad + body


ADDR_PREFIX = "bl1"
ADDR_VERSION = 0x2A


@dataclass
class Note:
    """Shielded UTXO held by this wallet."""
    commitment: bytes
    value: int
    blinding: int
    ephemeral_pub: bytes
    tx_hash: bytes

    def nullifier(self) -> bytes:
        # deterministic; anyone can compute it, only the owner can sign the spend
        return sha3(b"nullifier", self.commitment)

    def to_dict(self):
        return {
            "commitment": self.commitment.hex(),
            "value": self.value,
            "blinding": hex(self.blinding),
            "ephemeral_pub": self.ephemeral_pub.hex(),
            "tx_hash": self.tx_hash.hex(),
        }

    @classmethod
    def from_dict(cls, d):
        return cls(
            commitment=bytes.fromhex(d["commitment"]),
            value=int(d["value"]),
            blinding=int(d["blinding"], 16),
            ephemeral_pub=bytes.fromhex(d["ephemeral_pub"]),
            tx_hash=bytes.fromhex(d["tx_hash"]),
        )


class Wallet:
    def __init__(self, spend: SigningKey, view: EncryptionKey):
        self.spend = spend
        self.view = view
        self.notes: List[Note] = []

    @classmethod
    def generate(cls):
        return cls(SigningKey.generate(), EncryptionKey.generate())

    @property
    def address(self) -> str:
        raw = bytes([ADDR_VERSION]) + self.spend.public_bytes() + self.view.public_bytes()
        return ADDR_PREFIX + b58encode(raw + sha3(b"addr", raw)[:4])

    @classmethod
    def parse_address(cls, addr: str):
        if not addr.startswith(ADDR_PREFIX):
            raise ValueError("bad prefix")
        raw = b58decode(addr[len(ADDR_PREFIX):])
        body, checksum = raw[:-4], raw[-4:]
        if sha3(b"addr", body)[:4] != checksum:
            raise ValueError("bad checksum")
        if body[0] != ADDR_VERSION:
            raise ValueError("bad version")
        return body[1:33], body[33:65]

    def balance(self) -> int:
        return sum(n.value for n in self.notes)

    def select_notes(self, target: int) -> List[Note]:
        picked, total = [], 0
        for n in sorted(self.notes, key=lambda x: -x.value):
            if total >= target: break
            picked.append(n); total += n.value
        if total < target:
            raise ValueError(f"insufficient: have {total}, need {target}")
        return picked

    def remove_notes(self, notes: List[Note]):
        ids = {n.commitment for n in notes}
        self.notes = [n for n in self.notes if n.commitment not in ids]

    def save(self, path: str):
        Path(path).write_text(json.dumps({
            "spend": self.spend.private_bytes().hex(),
            "view": self.view.private_bytes().hex(),
            "notes": [n.to_dict() for n in self.notes],
        }, indent=2))

    @classmethod
    def load(cls, path: str):
        d = json.loads(Path(path).read_text())
        w = cls(SigningKey.from_bytes(bytes.fromhex(d["spend"])),
                EncryptionKey.from_bytes(bytes.fromhex(d["view"])))
        w.notes = [Note.from_dict(x) for x in d["notes"]]
        return w