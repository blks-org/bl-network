"""PoW consensus: dynamic difficulty. Standalone (не форсит chain.py)."""
import hashlib, json, time
from pathlib import Path

INITIAL_BITS = 16
TARGET_BLOCK_TIME = 15
ADJUST_INTERVAL = 10
MIN_BITS, MAX_BITS = 10, 30


def target_from_bits(bits):
    return (1 << (256 - bits)) - 1


def verify_pow(hash_hex, bits):
    try:
        h = bytes.fromhex(hash_hex)
    except Exception:
        return False
    return int.from_bytes(h, "big") <= target_from_bits(bits)


def find_nonce(prev_hash, timestamp, bits, max_nonce=2_000_000):
    """Найти nonce такой, что sha3(prev‖ts‖nonce) < target."""
    target = target_from_bits(bits)
    header = prev_hash + timestamp.to_bytes(8, "big")
    for nonce in range(max_nonce):
        h = hashlib.sha3_256(header + nonce.to_bytes(8, "big")).digest()
        if int.from_bytes(h, "big") <= target:
            return nonce, h
    raise RuntimeError(f"no solution in {max_nonce} nonces (bits={bits})")


class Difficulty:
    def __init__(self, path="data/difficulty.json"):
        self.path = Path(path)
        self.path.parent.mkdir(exist_ok=True)
        self.state = {"bits": INITIAL_BITS, "last_adjust": 0, "times": []}
        if self.path.exists():
            try:
                self.state = json.loads(self.path.read_text())
            except Exception:
                pass

    @property
    def bits(self):
        return self.state["bits"]

    def record_block(self, timestamp):
        self.state["times"].append(timestamp)
        self.state["times"] = self.state["times"][-ADJUST_INTERVAL * 2:]
        n = len(self.state["times"])
        if n >= ADJUST_INTERVAL and (n - self.state.get("last_adjust", 0)) >= ADJUST_INTERVAL:
            recent = self.state["times"][-ADJUST_INTERVAL:]
            actual = recent[-1] - recent[0]
            if actual > 0:
                expected = TARGET_BLOCK_TIME * (ADJUST_INTERVAL - 1)
                ratio = actual / expected
                new_bits = int(self.state["bits"] + (1 - ratio) * 2)
                new_bits = max(MIN_BITS, min(MAX_BITS, new_bits))
                self.state["bits"] = new_bits
            self.state["last_adjust"] = n
        try:
            self.path.write_text(json.dumps(self.state))
        except Exception:
            pass
