"""Reorg handling: find common ancestor, replace tail, rollback indexer.

Не модифицирует chain.py. Работает с chain.blocks как со списком.
"""
import threading


class ReorgResult:
    def __init__(self, fork_point, old_len, new_len, reorged):
        self.fork_point = fork_point
        self.old_len = old_len
        self.new_len = new_len
        self.reorged = reorged

    def to_dict(self):
        return {"fork_point": self.fork_point, "old_length": self.old_len,
                "new_length": self.new_len, "reorged": self.reorged}


def find_fork_point(old_blocks, new_blocks):
    """Вернуть (i_old, i_new) — common ancestor, или (-1, -1)."""
    new_by_hash = {b.hash: i for i, b in enumerate(new_blocks)}
    for i in range(len(old_blocks) - 1, -1, -1):
        if old_blocks[i].hash in new_by_hash:
            return i, new_by_hash[old_blocks[i].hash]
    return -1, -1


def apply_reorg(chain, new_blocks, indexer=None):
    """Заменить tail chain на new_blocks от common ancestor.

    Возвращает ReorgResult. Не reorg'ит, если new_blocks не длиннее.
    """
    old_blocks = list(chain.blocks)
    if not new_blocks:
        return ReorgResult(-1, len(old_blocks), len(old_blocks), False)

    i_old, i_new = find_fork_point(old_blocks, new_blocks)
    if i_old < 0:
        raise ValueError("no common ancestor — reorg rejected")

    # Reorg только если новая цепь длиннее
    if len(new_blocks) <= len(old_blocks):
        return ReorgResult(i_old, len(old_blocks), len(old_blocks), False)

    # Обрезать и добавить
    chain.blocks = old_blocks[:i_old + 1]
    for b in new_blocks[i_new + 1:]:
        chain.blocks.append(b)

    # Откатить indexer
    if indexer is not None:
        try:
            if hasattr(indexer, "reindex_from"):
                indexer.reindex_from(chain, i_old + 1)
            else:
                indexer.sync_chain(chain)
        except Exception as e:
            print(f"[reorg] indexer failed: {e}")

    return ReorgResult(i_old, len(old_blocks), len(chain.blocks), True)


class ReorgGuard:
    """Обёртка для node: проверять и применять reorg при получении блоков."""
    def __init__(self):
        self._lock = threading.Lock()

    def consider(self, chain, indexer, peer_blocks):
        """Принять peer_blocks если длиннее. Возвращает ReorgResult или None."""
        with self._lock:
            if len(peer_blocks) <= len(chain.blocks):
                return None
            return apply_reorg(chain, peer_blocks, indexer)
