"""DAO: proposals + token-weighted voting. Использует actors."""
import hashlib
import threading
import time
from dataclasses import dataclass, field


@dataclass
class Proposal:
    proposal_id: bytes
    title: str
    description: str
    creator: str
    created_at: int
    deadline: int
    votes_for: int = 0
    votes_against: int = 0
    executed: bool = False
    votes_by: dict = field(default_factory=dict)

    def is_active(self, now=None):
        now = now or int(time.time())
        return not self.executed and now < self.deadline


class DAO:
    QUORUM = 100           # мин. голосов для валидности
    THRESHOLD = 0.51       # 51% за

    def __init__(self, token_balances: dict):
        """token_balances: addr → amount (для voting power)."""
        self.token_balances = dict(token_balances)
        self.proposals = {}
        self._lock = threading.Lock()

    def _pid(self, title: str) -> bytes:
        h = hashlib.sha3_256(f"{title}:{time.time()}".encode()).digest()
        return h[:16]

    def create(self, creator: str, title: str, description: str,
               voting_seconds: int = 3600) -> bytes:
        pid = self._pid(title)
        with self._lock:
            self.proposals[pid] = Proposal(
                proposal_id=pid, title=title, description=description,
                creator=creator, created_at=int(time.time()),
                deadline=int(time.time()) + voting_seconds)
        return pid

    def vote(self, voter: str, pid: bytes, support: bool) -> bool:
        with self._lock:
            if pid not in self.proposals:
                raise ValueError("proposal not found")
            p = self.proposals[pid]
            if p.executed:
                raise ValueError("already executed")
            if voter in p.votes_by:
                raise ValueError("already voted")
            power = self.token_balances.get(voter, 0)
            if power == 0:
                raise ValueError("no voting power")
            p.votes_by[voter] = power
            if support:
                p.votes_for += power
            else:
                p.votes_against += power
        return True

    def execute(self, pid: bytes) -> bool:
        with self._lock:
            p = self.proposals[pid]
            if p.executed:
                return False
            if int(time.time()) < p.deadline:
                return False    # голосование ещё идёт
            total = p.votes_for + p.votes_against
            if total < self.QUORUM:
                return False
            if p.votes_for / total < self.THRESHOLD:
                return False
            p.executed = True
            return True

    def get(self, pid: bytes):
        with self._lock:
            return self.proposals.get(pid)

    def stats(self):
        with self._lock:
            return {"proposals": len(self.proposals),
                    "executed": sum(1 for p in self.proposals.values()
                                    if p.executed)}
