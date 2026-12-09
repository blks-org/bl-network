"""P2P node: mempool + PoW mining (best-effort) + gossip + RPC.

Совместимость: не трогает chain.py. Mining — мягкий:
если Block-конструктор не принимает нужные kwargs, пишет warning и не падает.
"""
import json, socket, threading, time
from pathlib import Path

from .chain import Blockchain
from .mempool import Mempool
from .consensus import Difficulty, find_nonce, verify_pow


class Node:
    def __init__(self, chain_path="data/chain.json", p2p_port=9333,
                 rpc_port=9332, peers=None, miner=False):
        self.chain_path = Path(chain_path)
        self.chain_path.parent.mkdir(exist_ok=True)
        self.chain = (Blockchain.load(str(self.chain_path))
                      if self.chain_path.exists() else Blockchain())
        self.mempool = Mempool()
        self.difficulty = Difficulty(str(self.chain_path.parent / "difficulty.json"))
        self.peers = []
        self.peer_addrs = peers or []
        self.p2p_port = p2p_port
        self.rpc_port = rpc_port
        self.miner = miner
        self._stop = threading.Event()
        self._lock = threading.Lock()

    def start(self):
        threading.Thread(target=self._p2p_server, daemon=True).start()
        threading.Thread(target=self._rpc_server, daemon=True).start()
        if self.miner:
            threading.Thread(target=self._mining_loop, daemon=True).start()
        for addr in self.peer_addrs:
            self._connect_peer(addr)
        print(f"[node] p2p :{self.p2p_port}  rpc :{self.rpc_port}  "
              f"miner={self.miner}  height={self.chain.height()}  "
              f"bits={self.difficulty.bits}")

    def stop(self):
        self._stop.set()
        with self._lock:
            for s in self.peers:
                try: s.close()
                except Exception: pass
            self.peers.clear()

    # ── P2P ─────────────────────────────────────────────
    def _p2p_server(self):
        srv = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        srv.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        srv.bind(("0.0.0.0", self.p2p_port))
        srv.listen(16)
        while not self._stop.is_set():
            try:
                conn, addr = srv.accept()
                threading.Thread(target=self._handle_peer,
                                 args=(conn, addr), daemon=True).start()
            except OSError:
                break

    def _connect_peer(self, addr):
        try:
            host, port = addr.split(":")
            s = socket.create_connection((host, int(port)), timeout=5)
            with self._lock:
                self.peers.append(s)
            threading.Thread(target=self._handle_peer,
                             args=(s, (host, int(port))), daemon=True).start()
        except Exception as e:
            print(f"[node] peer {addr} failed: {e}")

    def _handle_peer(self, conn, addr):
        self._send(conn, {"type": "hello", "height": self.chain.height(),
                          "head": self.chain.head().hash.hex()})
        f = conn.makefile("rwb")
        try:
            while not self._stop.is_set():
                line = f.readline()
                if not line:
                    break
                self._on_message(json.loads(line), conn)
        except Exception:
            pass
        finally:
            with self._lock:
                if conn in self.peers:
                    self.peers.remove(conn)
            try: conn.close()
            except Exception: pass

    def _on_message(self, msg, conn):
        t = msg.get("type")
        if t == "get_blocks":
            start = int(msg.get("from", 0))
            blks = [b.to_dict() for b in self.chain.blocks[start:]]
            self._send(conn, {"type": "blocks", "blocks": blks})
        elif t == "blocks":
            for bd in msg.get("blocks", []):
                self._try_add_block(bd)
        elif t == "new_block":
            self._try_add_block(msg["block"])
        elif t == "new_tx":
            td = msg["tx"]
            from .transaction import ShieldedTx, DepositTx, WithdrawTx
            cls = {"shielded": ShieldedTx, "deposit": DepositTx,
                   "withdraw": WithdrawTx}.get(td.get("type"))
            if cls:
                try:
                    self.mempool.add(cls.from_dict(td), fee=td.get("fee", 0))
                except Exception:
                    pass

    def _send(self, conn, obj):
        try:
            conn.sendall((json.dumps(obj) + "\n").encode())
        except Exception:
            pass

    def broadcast(self, obj):
        with self._lock:
            for s in list(self.peers):
                self._send(s, obj)

    # ── chain ───────────────────────────────────────────
    def _try_add_block(self, block_dict):
        try:
            from .block import Block
            if hasattr(Block, "from_dict"):
                blk = Block.from_dict(block_dict)
            else:
                blk = Block(**block_dict)
            with self._lock:
                if blk.prev_hash != self.chain.head().hash:
                    return False
                self.chain.add_block(blk)
                self.chain.save(str(self.chain_path))
                self.difficulty.record_block(blk.timestamp)
            self.broadcast({"type": "new_block", "block": block_dict})
            return True
        except Exception as e:
            print(f"[node] block rejected: {e}")
            return False

    def submit_tx(self, tx):
        if not self.mempool.add(tx, fee=getattr(tx, "fee", 0)):
            return False
        self.broadcast({"type": "new_tx", "tx": tx.to_dict()})
        return True

    # ── RPC ─────────────────────────────────────────────
    def _rpc_server(self):
        srv = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        srv.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        srv.bind(("127.0.0.1", self.rpc_port))
        srv.listen(8)
        while not self._stop.is_set():
            try:
                conn, _ = srv.accept()
                threading.Thread(target=self._handle_rpc,
                                 args=(conn,), daemon=True).start()
            except OSError:
                break

    def _handle_rpc(self, conn):
        f = conn.makefile("rwb")
        try:
            req = json.loads(f.readline())
            conn.sendall((json.dumps(self._rpc_dispatch(req)) + "\n").encode())
        except Exception as e:
            conn.sendall((json.dumps({"error": str(e)}) + "\n").encode())
        finally:
            conn.close()

    def _rpc_dispatch(self, req):
        m = req.get("method")
        if m == "getheight":
            return {"height": self.chain.height(),
                    "head": self.chain.head().hash.hex(),
                    "bits": self.difficulty.bits}
        if m == "getblock":
            h = int(req["height"])
            if 0 <= h < len(self.chain.blocks):
                return {"block": self.chain.blocks[h].to_dict()}
            return {"error": "not found"}
        if m == "getmempool":
            return {"size": self.mempool.size()}
        if m == "submitblock":
            return {"ok": self._try_add_block(req["block"])}
        return {"error": f"unknown method {m}"}

    # ── mining (best-effort) ─────────────────────────────
    def _mining_loop(self):
        while not self._stop.is_set():
            try:
                self._mine_one()
            except Exception as e:
                print(f"[node] mining: {e}")
            time.sleep(2)

    def _mine_one(self):
        txs = self.mempool.pop_batch(50)
        if not txs:
            return
        from .block import Block
        prev = self.chain.head().hash
        ts = int(time.time())
        bits = self.difficulty.bits

        # PoW: ищем nonce
        nonce, h = find_nonce(prev, ts, bits)

        # Пытаемся сконструировать Block разными способами
        blk = None
        try:
            blk = Block(prev_hash=prev, timestamp=ts, nonce=nonce,
                        deposits=[], transfers=[], withdrawals=[], hash=h)
        except TypeError:
            try:
                blk = Block(prev, ts, nonce, [], [], [])
            except TypeError as e:
                raise RuntimeError(
                    f"Block signature unknown: {e}. "
                    f"Создай пустой блок через chain.add_block()") from e

        # Установить hash если есть поле
        if hasattr(blk, "hash"):
            try: blk.hash = h
            except Exception: pass

        with self._lock:
            self.chain.add_block(blk)
            self.chain.save(str(self.chain_path))
            self.difficulty.record_block(ts)
        self.broadcast({"type": "new_block", "block": blk.to_dict()})
        print(f"[node] mined #{len(self.chain.blocks)-1} "
              f"hash={h.hex()[:16]} bits={bits} txs={len(txs)}")
