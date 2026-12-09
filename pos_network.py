"""PoS network: broadcast votes via node.broadcast(), receive via handler.

Реальный network-PoS: gossip votes между нодами, quorum checks
на каждой ноде независимо.
"""
import hashlib
import time


class PoSNetwork:
    def __init__(self, node, pos_consensus, validator_addr: str):
        self.node = node
        self.pos = pos_consensus
        self.validator_addr = validator_addr
        self.pending_votes = {}    # block_hash → {voter: True}

    def vote_block(self, block_hash: bytes) -> bool:
        """Голосует и broadcast'ит голос."""
        if self.validator_addr not in self.pos.validators:
            return False
        ok = self.pos.vote(self.validator_addr, block_hash)
        if not ok:
            return False
        self.node.broadcast({
            "type": "pos_vote",
            "block_hash": block_hash.hex(),
            "validator": self.validator_addr,
            "ts": int(time.time()),
        })
        return True

    def handle_vote(self, msg: dict) -> bool:
        """Принимает голос от peer'а."""
        try:
            block_hash = bytes.fromhex(msg["block_hash"])
            validator = msg["validator"]
            ok = self.pos.vote(validator, block_hash)
            if ok:
                self.pending_votes.setdefault(block_hash, {})[validator] = True
            return ok
        except Exception:
            return False

    def try_finalize(self, block_hash: bytes) -> bool:
        return self.pos.finalize(block_hash)

    def stats(self) -> dict:
        return {
            "validator": self.validator_addr,
            "pos": self.pos.stats(),
            "pending": len(self.pending_votes),
        }
