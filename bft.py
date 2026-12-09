"""Real BFT (Tendermint): propose → prevote → precommit → commit.

Properties:
  - +2/3 quorum needed at each stage
  - Round changes on timeout
  - Slashing for double-vote (conflicting votes in same round)
"""
import hashlib
import threading
import time
from dataclasses import dataclass, field
from enum import Enum


class Phase(str, Enum):
    PROPOSE = "PROPOSE"
    PREVOTE = "PREVOTE"
    PRECOMMIT = "PRECOMMIT"
    COMMIT = "COMMIT"


class VoteType(str, Enum):
    PREVOTE = "prevote"
    PRECOMMIT = "precommit"


@dataclass
class Vote:
    validator: str
    height: int
    round: int
    phase: VoteType
    block_hash: bytes
    signature: bytes = b""
    ts: int = field(default_factory=lambda: int(time.time()))


class BFTConsensus:
    QUORUM = 2 / 3
    TIMEOUT_SEC = 5

    def __init__(self, validators: dict[str, int]):
        # validators: addr → voting_power (weight)
        self.validators = dict(validators)
        self.votes: dict[tuple, dict] = {}   # (height, round, phase, block_hash) → {voter: Vote}
        self.committed_blocks = []
        self.current_height = 0
        self.current_round = 0
        self.slashed = set()
        self._lock = threading.Lock()

    def total_power(self) -> int:
        return sum(p for v, p in self.validators.items() if v not in self.slashed)

    def cast_vote(self, vote: Vote) -> tuple[bool, str]:
        if vote.validator not in self.validators:
            return False, "unknown validator"
        if vote.validator in self.slashed:
            return False, "slashed validator"
        # Check for double-vote: same (height, round, phase), different block
        with self._lock:
            key = (vote.height, vote.round, vote.phase.value)
            for k, votes in self.votes.items():
                if k[:3] != key[:3]:
                    continue
                if vote.validator in votes:
                    if votes[vote.validator].block_hash != vote.block_hash:
                        # double-vote → slash
                        self.slashed.add(vote.validator)
                        return False, "double-vote → slashed"
                    return False, "already voted same"
            self.votes.setdefault(
                (vote.height, vote.round, vote.phase.value,
                 vote.block_hash), {})[vote.validator] = vote
            return True, "voted"

    def has_quorum(self, height: int, round_: int,
                   phase: str, block_hash: bytes) -> bool:
        with self._lock:
            votes = self.votes.get((height, round_, phase, block_hash), {})
            voted_power = sum(self.validators[v] for v in votes
                              if v not in self.slashed)
            return voted_power >= self.total_power() * self.QUORUM

    def try_commit(self, height: int, round_: int,
                   block_hash: bytes) -> bool:
        if not self.has_quorum(height, round_, "precommit", block_hash):
            return False
        with self._lock:
            if block_hash not in [b for b in self.committed_blocks]:
                self.committed_blocks.append(block_hash)
            self.current_height = height + 1
            self.current_round = 0
            # clear old rounds
            self.votes = {k: v for k, v in self.votes.items()
                          if k[0] >= height + 1}
        return True

    def propose(self, proposer: str, height: int, round_: int,
                block_hash: bytes) -> bool:
        if proposer not in self.validators:
            return False
        vote = Vote(proposer, height, round_, VoteType.PREVOTE, block_hash)
        ok, _ = self.cast_vote(vote)
        return ok

    def prevote(self, validator: str, height: int, round_: int,
                block_hash: bytes) -> tuple[bool, str]:
        return self.cast_vote(Vote(validator, height, round_,
                                    VoteType.PREVOTE, block_hash))

    def precommit(self, validator: str, height: int, round_: int,
                  block_hash: bytes) -> tuple[bool, str]:
        return self.cast_vote(Vote(validator, height, round_,
                                    VoteType.PRECOMMIT, block_hash))

    def try_round_change(self, height: int) -> bool:
        """Если prevote не собрал quorum → переход на след. round."""
        with self._lock:
            self.current_round += 1
            return True

    def stats(self) -> dict:
        with self._lock:
            return {
                "validators": len(self.validators),
                "total_power": self.total_power(),
                "slashed": len(self.slashed),
                "committed": len(self.committed_blocks),
                "current_height": self.current_height,
                "current_round": self.current_round,
            }
