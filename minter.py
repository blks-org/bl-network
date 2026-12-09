"""BL Minter — TEP-74 (Jetton) + TEP-62 (NFT) в стиле tonviewer/minter.ton.org.

Хранится в data/minter.json. Каждый токен/коллекция — persistent.
"""

import hashlib
import json
import secrets
import threading
import time
from pathlib import Path

STORE_PATH = Path("data/minter.json")


class BLMinter:
    def __init__(self):
        self._lock = threading.Lock()
        self.tokens: dict[str, dict] = {}
        self.collections: dict[str, dict] = {}
        self._load()

    def _load(self):
        if STORE_PATH.exists():
            try:
                d = json.loads(STORE_PATH.read_text(encoding="utf-8"))
                self.tokens = d.get("tokens", {})
                self.collections = d.get("collections", {})
            except Exception:
                pass

    def _save(self):
        STORE_PATH.parent.mkdir(exist_ok=True)
        STORE_PATH.write_text(
            json.dumps({"tokens": self.tokens,
                        "collections": self.collections}, indent=2),
            encoding="utf-8")

    # ── Jetton (TEP-74) ─────────────────────────────────────
    def mint_jetton(self, issuer: str, name: str, symbol: str,
                    supply: int, decimals: int = 9,
                    description: str = "", image: str = "") -> dict:
        with self._lock:
            tid = hashlib.sha3_256(
                f"{issuer}:{name}:{secrets.token_hex(8)}".encode()
            ).hexdigest()[:32]
            self.tokens[tid] = {
                "type": "jetton",
                "name": name, "symbol": symbol,
                "decimals": decimals,
                "supply": supply, "minted": supply,
                "issuer": issuer, "controller": issuer,
                "description": description, "image": image,
                "balances": {issuer: supply},
                "created_at": int(time.time()),
            }
            self._save()
            return {"token_id": tid, **self.tokens[tid]}

    def transfer_jetton(self, tid: str, frm: str, to: str, amount: int) -> bool:
        with self._lock:
            t = self.tokens.get(tid)
            if not t or amount <= 0:
                return False
            if t["balances"].get(frm, 0) < amount:
                return False
            t["balances"][frm] -= amount
            t["balances"][to] = t["balances"].get(to, 0) + amount
            self._save()
            return True

    def burn_jetton(self, tid: str, caller: str, amount: int) -> bool:
        with self._lock:
            t = self.tokens.get(tid)
            if not t or t["controller"] != caller:
                return False
            if t["balances"].get(caller, 0) < amount:
                return False
            t["balances"][caller] -= amount
            t["supply"] -= amount
            t["minted"] -= amount
            self._save()
            return True

    # ── NFT (TEP-62) ────────────────────────────────────────
    def create_collection(self, issuer: str, name: str,
                          description: str = "", image: str = "") -> dict:
        with self._lock:
            cid = hashlib.sha3_256(
                f"col:{issuer}:{name}:{secrets.token_hex(4)}".encode()
            ).hexdigest()[:32]
            self.collections[cid] = {
                "name": name, "description": description, "image": image,
                "issuer": issuer, "items": {},
                "created_at": int(time.time()),
            }
            self._save()
            return {"collection_id": cid, **self.collections[cid]}

    def mint_nft(self, cid: str, issuer: str, index: int,
                 uri: str, name: str = "") -> dict:
        with self._lock:
            c = self.collections.get(cid)
            if not c or c["issuer"] != issuer:
                return {"error": "not owner"}
            if str(index) in c["items"]:
                return {"error": "index taken"}
            nft_id = hashlib.sha3_256(
                f"nft:{cid}:{index}".encode()).hexdigest()[:32]
            c["items"][str(index)] = {
                "nft_id": nft_id, "index": index, "owner": issuer,
                "uri": uri, "name": name or f"{c['name']} #{index}",
            }
            self._save()
            return {"nft_id": nft_id, **c["items"][str(index)]}

    def transfer_nft(self, cid: str, index: int,
                     frm: str, to: str) -> bool:
        with self._lock:
            c = self.collections.get(cid)
            if not c:
                return False
            item = c["items"].get(str(index))
            if not item or item["owner"] != frm:
                return False
            item["owner"] = to
            self._save()
            return True

    # ── Queries ─────────────────────────────────────────────
    def list_tokens(self) -> list:
        return [{
            "token_id": tid, "name": t["name"], "symbol": t["symbol"],
            "supply": t["supply"], "issuer": t["issuer"],
            "holders": sum(1 for b in t["balances"].values() if b > 0),
        } for tid, t in self.tokens.items()]

    def list_collections(self) -> list:
        return [{
            "collection_id": cid, "name": c["name"],
            "issuer": c["issuer"], "count": len(c["items"]),
            "image": c.get("image", ""),
        } for cid, c in self.collections.items()]

    def balance_of(self, addr: str) -> dict:
        out = {}
        for tid, t in self.tokens.items():
            bal = t["balances"].get(addr, 0)
            if bal > 0:
                out[tid] = {"symbol": t["symbol"], "name": t["name"],
                            "balance": bal, "decimals": t["decimals"]}
        return out

    def nfts_of(self, addr: str) -> list:
        out = []
        for cid, c in self.collections.items():
            for item in c["items"].values():
                if item["owner"] == addr:
                    out.append({"collection": cid,
                                "collection_name": c["name"], **item})
        return out


# Singleton
_minter = None
def get_minter() -> BLMinter:
    global _minter
    if _minter is None:
        _minter = BLMinter()
    return _minter