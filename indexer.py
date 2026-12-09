"""SQLite indexer: blocks, txs, outputs, addresses."""
import sqlite3


SCHEMA = """
CREATE TABLE IF NOT EXISTS blocks (
  height INTEGER PRIMARY KEY, hash BLOB UNIQUE, prev_hash BLOB,
  timestamp INTEGER, nonce INTEGER, tx_count INTEGER);
CREATE TABLE IF NOT EXISTS txs (
  hash BLOB PRIMARY KEY, block_height INTEGER, kind TEXT,
  fee INTEGER, timestamp INTEGER);
CREATE TABLE IF NOT EXISTS outputs (
  commitment BLOB PRIMARY KEY, tx_hash BLOB, block_height INTEGER,
  owner_tag BLOB, spent_nullifier BLOB, spent_at INTEGER);
CREATE TABLE IF NOT EXISTS addresses (
  tag BLOB PRIMARY KEY, first_seen INTEGER, last_seen INTEGER,
  tx_count INTEGER DEFAULT 0);
CREATE INDEX IF NOT EXISTS idx_txs_block ON txs(block_height);
CREATE INDEX IF NOT EXISTS idx_outputs_owner ON outputs(owner_tag);
"""


class Indexer:
    def __init__(self, db_path="index.db"):
        self._lock = __import__("threading").Lock()
        self.conn = sqlite3.connect(db_path, check_same_thread=False)
        try:
            self.conn.execute("PRAGMA journal_mode=WAL")
        except Exception:
            pass
        self.conn.executescript(SCHEMA)
        self.conn.commit()

    def sync_chain(self, chain):
        with self._lock:
            self._sync_chain_unlocked(chain)

    def _sync_chain_unlocked(self, chain):
        cur = self.conn.execute("SELECT MAX(height) FROM blocks")
        row = cur.fetchone()[0]
        last = -1 if row is None else row
        for i, blk in enumerate(chain.blocks):
            if i <= last:
                continue
            self._index_block(blk)
        self.conn.commit()

    def _index_block(self, blk):
        c = self.conn
        n_tx = (len(getattr(blk, "deposits", [])) +
                len(getattr(blk, "transfers", [])) +
                len(getattr(blk, "withdrawals", [])))
        c.execute("INSERT OR REPLACE INTO blocks VALUES (?,?,?,?,?,?)",
                  (blk.height, blk.hash, blk.prev_hash,
                   blk.timestamp, blk.nonce, n_tx))
        for d in getattr(blk, "deposits", []):
            self._index_tx(d, blk, "deposit")
        for t in getattr(blk, "transfers", []):
            self._index_tx(t, blk, "transfer")
        for w in getattr(blk, "withdrawals", []):
            self._index_tx(w, blk, "withdraw")

    def _index_tx(self, tx, blk, kind):
        c = self.conn
        c.execute("INSERT OR REPLACE INTO txs VALUES (?,?,?,?,?)",
                  (tx.hash, blk.height, kind,
                   getattr(tx, "fee", 0), blk.timestamp))
        for out in getattr(tx, "outputs", []):
            owner = self._owner_tag(out)
            c.execute("INSERT OR IGNORE INTO outputs VALUES (?,?,?,?,?,?)",
                      (out.commitment, tx.hash, blk.height, owner, None, None))
        for inp in getattr(tx, "inputs", []):
            c.execute("UPDATE outputs SET spent_nullifier=?, spent_at=? "
                      "WHERE commitment=?",
                      (inp.nullifier, blk.timestamp, inp.commitment))

    @staticmethod
    def _owner_tag(out):
        disc = getattr(out, "disclosure", b"")
        if disc:
            return disc[:8]
        return getattr(out, "commitment", b"")[:8]

    def stats(self):
        with self._lock:
            return self._stats_unlocked()

    def _stats_unlocked(self):
        c = self.conn
        return {
            "height": c.execute("SELECT MAX(height) FROM blocks").fetchone()[0] or 0,
            "blocks": c.execute("SELECT COUNT(*) FROM blocks").fetchone()[0],
            "txs": c.execute("SELECT COUNT(*) FROM txs").fetchone()[0],
            "outputs": c.execute("SELECT COUNT(*) FROM outputs").fetchone()[0],
            "addresses": c.execute("SELECT COUNT(*) FROM addresses").fetchone()[0],
        }

    def get_blocks(self, limit=100, offset=0):
        with self._lock:
            rows = self.conn.execute(
            "SELECT height, hash, prev_hash, timestamp, tx_count "
            "FROM blocks ORDER BY height DESC LIMIT ? OFFSET ?",
                (limit, offset)).fetchall()
            return [{"height": r[0], "hash": r[1].hex(),
                 "prev_hash": r[2].hex() if r[2] else "",
                 "timestamp": r[3], "tx_count": r[4]} for r in rows]

    def get_tx(self, tx_hash):
        with self._lock:
            r = self.conn.execute("SELECT * FROM txs WHERE hash=?",
                                  (tx_hash,)).fetchone()
            if not r:
                return None
            outs = self.conn.execute(
            "SELECT commitment, owner_tag, spent_nullifier, spent_at "
            "FROM outputs WHERE tx_hash=?", (tx_hash,)).fetchall()
        return {"hash": r[0].hex(), "block": r[1], "kind": r[2],
                "fee": r[3], "timestamp": r[4],
                "outputs": [{"commitment": o[0].hex(),
                             "owner": o[1].hex() if o[1] else None,
                             "spent": o[2] is not None,
                             "spent_at": o[3]} for o in outs]}

    def get_address(self, tag):
        with self._lock:
            rows = self.conn.execute(
            "SELECT commitment, tx_hash, block_height, spent_nullifier "
            "FROM outputs WHERE owner_tag=? ORDER BY block_height DESC LIMIT 100",
                (tag,)).fetchall()
            return [{"commitment": r[0].hex(), "tx": r[1].hex(),
                 "block": r[2], "spent": r[3] is not None} for r in rows]

    def reindex_from(self, chain, start_height):
        """Удалить blocks/txs/outputs с height >= start_height, переиндексировать."""
        with self._lock:
            c = self.conn
            c.execute("DELETE FROM outputs WHERE block_height >= ?",
                      (start_height,))
            c.execute("DELETE FROM txs WHERE block_height >= ?",
                      (start_height,))
            c.execute("DELETE FROM blocks WHERE height >= ?",
                      (start_height,))
            c.commit()
            for i, b in enumerate(chain.blocks):
                if i >= start_height:
                    self._index_block(b)
            c.commit()

    def close(self):
        self.conn.close()
