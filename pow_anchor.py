"""PoWAnchor — периодическая фиксация state_root в отдельной «anchor-цепочке».

Реализует Anchor Layer из манифеста HASL-CN:
    раз в N блоков (anchor_interval) вычисляется anchor:
        anchor = PoW(state_root ‖ prev_anchor_hash ‖ height)
    Anchor хранится в списке anchors и доступен через last_anchor().

PoW выполняется с регулируемой сложностью (bits). В production anchor
публикуется в Bitcoin OP_RETURN или в отдельной PoW-цепи; здесь —
внутренний список, который можно якорить во что угодно.
"""

import hashlib
import time
from dataclasses import dataclass, field
from typing import List, Optional


@dataclass
class Anchor:
    height: int
    state_root: bytes
    prev_anchor_hash: bytes
    timestamp: int
    nonce: int
    bits: int
    hash: bytes

    def to_dict(self) -> dict:
        return {
            "height": self.height,
            "state_root": self.state_root.hex(),
            "prev_anchor_hash": self.prev_anchor_hash.hex(),
            "timestamp": self.timestamp,
            "nonce": self.nonce,
            "bits": self.bits,
            "hash": self.hash.hex(),
        }


def _target_from_bits(bits: int) -> int:
    return (1 << (256 - bits)) - 1


def _mine_anchor(state_root: bytes, prev_hash: bytes,
                 height: int, bits: int,
                 max_nonce: int = 5_000_000) -> tuple[int, bytes]:
    """Находит nonce такой, что sha3(header ‖ nonce) ≤ target."""
    target = _target_from_bits(bits)
    header = state_root + prev_hash + height.to_bytes(8, "big")
    for nonce in range(max_nonce):
        h = hashlib.sha3_256(header + nonce.to_bytes(8, "big")).digest()
        if int.from_bytes(h, "big") <= target:
            return nonce, h
    raise RuntimeError(
        f"anchor PoW failed: no nonce in {max_nonce} tries (bits={bits})"
    )


class PoWAnchor:
    """Периодический PoW-якорь. Не влияет на основной консенсус."""

    def __init__(self, interval: int = 10, bits: int = 12):
        self.interval = interval
        self.bits = bits
        self.anchors: List[Anchor] = []

    def maybe_anchor(self, height: int, state_root: bytes,
                     force: bool = False) -> Optional[Anchor]:
        """Если height % interval == 0 или force — создать anchor."""
        if not force and height % self.interval != 0:
            return None

        prev_hash = self.anchors[-1].hash if self.anchors else b"\x00" * 32
        ts = int(time.time())

        nonce, h = _mine_anchor(state_root, prev_hash, height, self.bits)

        anchor = Anchor(
            height=height,
            state_root=state_root,
            prev_anchor_hash=prev_hash,
            timestamp=ts,
            nonce=nonce,
            bits=self.bits,
            hash=h,
        )
        self.anchors.append(anchor)
        return anchor

    def last_anchor(self) -> Optional[Anchor]:
        return self.anchors[-1] if self.anchors else None

    def verify_anchor(self, anchor: Anchor) -> bool:
        """Проверка: hash соответствует PoW и prev_anchor цепочке."""
        header = anchor.state_root + anchor.prev_anchor_hash + \
                 anchor.height.to_bytes(8, "big")
        h = hashlib.sha3_256(header + anchor.nonce.to_bytes(8, "big")).digest()
        if h != anchor.hash:
            return False
        target = _target_from_bits(anchor.bits)
        return int.from_bytes(h, "big") <= target

    def stats(self) -> dict:
        last = self.last_anchor()
        return {
            "anchors": len(self.anchors),
            "interval": self.interval,
            "bits": self.bits,
            "last_height": last.height if last else None,
            "last_hash": last.hash.hex() if last else None,
        }

    # ── persistence ───────────────────────────────────────
    def to_dict(self) -> dict:
        return {
            "interval": self.interval,
            "bits": self.bits,
            "anchors": [a.to_dict() for a in self.anchors],
        }

    @classmethod
    def from_dict(cls, d: dict) -> "PoWAnchor":
        obj = cls(interval=d.get("interval", 10), bits=d.get("bits", 12))
        for a in d.get("anchors", []):
            obj.anchors.append(Anchor(
                height=int(a["height"]),
                state_root=bytes.fromhex(a["state_root"]),
                prev_anchor_hash=bytes.fromhex(a["prev_anchor_hash"]),
                timestamp=int(a["timestamp"]),
                nonce=int(a["nonce"]),
                bits=int(a["bits"]),
                hash=bytes.fromhex(a["hash"]),
            ))
        return obj