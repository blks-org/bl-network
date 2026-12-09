"""Proof-of-Stake: validators, staking, voting, slashing.

Совместим с существующим PoW-консенсусом — оба работают параллельно.
PoS обеспечивает быструю финализацию, PoW — защиту от Sybil.
"""
import hashlib
import os
import random
import threading
import time


class Validator:
    def __init__(self, address: str, stake: int):
        self.address = address
        self.stake = stake
        self.initial_stake = stake
        self.slash_count = 0
        self.joined_at = int(time.time())
        self.last_vote = None   # block_hash
        self.rewards = 0

    def slash(self, fraction: float = 0.5):
        slash = int(self.stake * fraction)
        self.stake -= slash
        self.slash_count += 1
        return slash

    def to_dict(self):
        return {"address": self.address, "stake": self.stake,
                "initial_stake": self.initial_stake,
                "slash_count": self.slash_count,
                "joined_at": self.joined_at, "rewards": self.rewards}


class PoSConsensus:
    QUORUM = 2 / 3
    REWARD_APR = 0.05
    MIN_STAKE = 1000

    def __init__(self, chain):
        self.chain = chain
        self.validators: dict[str, Validator] = {}
        self.votes: dict[bytes, dict[str, bytes]] = {}   # block_hash → voter → sig
        self._lock = threading.Lock()

    def register(self, address: str, stake: int) -> bool:
        if stake < self.MIN_STAKE:
            raise ValueError(f"stake {stake} < MIN_STAKE {self.MIN_STAKE}")
        with self._lock:
            if address in self.validators:
                return False
            self.validators[address] = Validator(address, stake)
            return True

    def unregister(self, address: str) -> int:
        with self._lock:
            v = self.validators.pop(address, None)
            return v.stake if v else 0

    def total_stake(self) -> int:
        with self._lock:
            return sum(v.stake for v in self.validators.values())

    def select_proposer(self, seed: bytes = None) -> Validator | None:
        """Stake-weighted random selection."""
        with self._lock:
            if not self.validators:
                return None
            total = sum(v.stake for v in self.validators.values())
            if total == 0:
                return None
            if seed is None:
                seed = os.urandom(32)
            r = int.from_bytes(hashlib.sha3_256(seed).digest(), "big") % total
            cum = 0
            for v in self.validators.values():
                cum += v.stake
                if r < cum:
                    return v
        return None

    def vote(self, validator_addr: str, block_hash: bytes) -> bool:
        """Валидатор голосует за блок. Двойной голос = slashing."""
        with self._lock:
            v = self.validators.get(validator_addr)
            if v is None:
                return False
            if v.last_vote is not None and v.last_vote != block_hash:
                # double-sign → slashing
                v.slash(0.5)
                return False
            v.last_vote = block_hash
            self.votes.setdefault(block_hash, {})[validator_addr] = block_hash
            return True

    def has_quorum(self, block_hash: bytes) -> bool:
        with self._lock:
            total = sum(v.stake for v in self.validators.values())
            if total == 0:
                return False
            voted = 0
            for addr in self.votes.get(block_hash, {}):
                if addr in self.validators:
                    voted += self.validators[addr].stake
            return voted >= total * self.QUORUM

    def finalize(self, block_hash: bytes) -> bool:
        if not self.has_quorum(block_hash):
            return False
        # distribute rewards
        with self._lock:
            total = sum(v.stake for v in self.validators.values())
            voters = self.votes.get(block_hash, {})
            for addr in voters:
                v = self.validators.get(addr)
                if v:
                    reward = int(v.stake * self.REWARD_APR * 0.01)
                    v.rewards += reward
            # reset last_vote для следующего блока
            for v in self.validators.values():
                v.last_vote = None
            self.votes.pop(block_hash, None)
        return True

    def stats(self) -> dict:
        with self._lock:
            return {
                "validators": len(self.validators),
                "total_stake": sum(v.stake for v in self.validators.values()),
                "quorum": self.QUORUM,
                "total_rewards": sum(v.rewards for v in self.validators.values()),
                "slashed": sum(v.slash_count for v in self.validators.values()),
            }
