"""SQLite persistence for UTXO set and DAO."""
import sqlite3
import threading
import time


class PersistentUTXO:
    def __init__(self, db_path="utxo_v2.db"):
        self._lock = threading.Lock()
        self.conn = sqlite3.connect(db_path, check_same_thread=False)
        self.conn.executescript("""
            CREATE TABLE IF NOT EXISTS utxo (
                tx_hash BLOB, idx INTEGER, value INTEGER,
                script BLOB, height INTEGER,
                PRIMARY KEY (tx_hash, idx));
            CREATE TABLE IF NOT EXISTS spent (
                tx_hash BLOB, idx INTEGER, spent_by BLOB,
                PRIMARY KEY (tx_hash, idx));
        """)
        self.conn.commit()

    def add(self, tx_hash, idx, value, script, height):
        with self._lock:
            self.conn.execute(
                "INSERT OR REPLACE INTO utxo VALUES (?,?,?,?,?)",
                (tx_hash, idx, value, script, height))
            self.conn.commit()

    def spend(self, tx_hash, idx, spent_by):
        with self._lock:
            row = self.conn.execute(
                "SELECT value FROM utxo WHERE tx_hash=? AND idx=?",
                (tx_hash, idx)).fetchone()
            if not row:
                raise ValueError("utxo not found")
            self.conn.execute(
                "INSERT INTO spent VALUES (?,?,?)", (tx_hash, idx, spent_by))
            self.conn.execute(
                "DELETE FROM utxo WHERE tx_hash=? AND idx=?", (tx_hash, idx))
            self.conn.commit()
            return row[0]

    def stats(self):
        with self._lock:
            n = self.conn.execute("SELECT COUNT(*) FROM utxo").fetchone()[0]
            s = self.conn.execute("SELECT COUNT(*) FROM spent").fetchone()[0]
            t = self.conn.execute(
                "SELECT COALESCE(SUM(value),0) FROM utxo").fetchone()[0]
            return {"utxos": n, "spent": s, "total_value": t}


class PersistentDAO:
    def __init__(self, db_path="dao_v2.db"):
        self._lock = threading.Lock()
        self.conn = sqlite3.connect(db_path, check_same_thread=False)
        self.conn.executescript("""
            CREATE TABLE IF NOT EXISTS proposals (
                id BLOB PRIMARY KEY, title TEXT, description TEXT,
                creator TEXT, created_at INTEGER, deadline INTEGER,
                votes_for INTEGER DEFAULT 0, votes_against INTEGER DEFAULT 0,
                executed INTEGER DEFAULT 0);
            CREATE TABLE IF NOT EXISTS votes (
                proposal_id BLOB, voter TEXT, support INTEGER, power INTEGER,
                PRIMARY KEY (proposal_id, voter));
        """)
        self.conn.commit()

    def create(self, pid, title, description, creator, deadline):
        with self._lock:
            self.conn.execute(
                "INSERT INTO proposals VALUES (?,?,?,?,?,?,0,0,0)",
                (pid, title, description, creator, int(time.time()), deadline))
            self.conn.commit()

    def vote(self, pid, voter, support, power):
        with self._lock:
            row = self.conn.execute(
                "SELECT executed FROM proposals WHERE id=?", (pid,)).fetchone()
            if not row:
                raise ValueError("proposal not found")
            if row[0]:
                raise ValueError("already executed")
            try:
                self.conn.execute(
                    "INSERT INTO votes VALUES (?,?,?,?)",
                    (pid, voter, int(support), power))
            except sqlite3.IntegrityError:
                raise ValueError("already voted")
            col = "votes_for" if support else "votes_against"
            self.conn.execute(
                f"UPDATE proposals SET {col} = {col} + ? WHERE id=?",
                (power, pid))
            self.conn.commit()

    def all(self):
        with self._lock:
            rows = self.conn.execute(
                "SELECT id, title, votes_for, votes_against, executed "
                "FROM proposals").fetchall()
            return [{"id": r[0].hex()[:16], "title": r[1],
                     "votes_for": r[2], "votes_against": r[3],
                     "executed": bool(r[4])} for r in rows]

    def stats(self):
        with self._lock:
            n = self.conn.execute("SELECT COUNT(*) FROM proposals").fetchone()[0]
            e = self.conn.execute(
                "SELECT COUNT(*) FROM proposals WHERE executed=1").fetchone()[0]
            return {"proposals": n, "executed": e}
