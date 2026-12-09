"""Unified Wallet: UTXO + Shielded + RingCT + NFT + Jetton + Staking."""
import json
import os
from pathlib import Path

from blcoin.wallet import Wallet as ShieldedWallet, Note
from blcoin.crypto import pedersen_commit, random_scalar, _N


class BCWallet:
    """Единый кошелёк поверх всех слоёв."""

    def __init__(self, wallet_path: str = "data/wallet_v11.json"):
        self.path = Path(wallet_path)
        self.path.parent.mkdir(exist_ok=True)
        self.shielded = ShieldedWallet.generate()
        self.utxos = []       # list of {tx_hash, idx, value, script}
        self.nfts = []        # list of {collection, id, uri, sbt}
        self.jettons = {}     # token_id -> amount
        self.stake = 0
        self.rewards = 0
        self._load()

    @classmethod
    def load_or_create(cls, path: str = "data/wallet_v11.json"):
        w = cls(path)
        return w

    @property
    def address(self) -> str:
        return self.shielded.address

    def utxo_balance(self) -> int:
        return sum(u["value"] for u in self.utxos)

    def shielded_balance(self) -> int:
        return sum(n.value for n in self.shielded.notes)

    def total_balance(self) -> int:
        return self.utxo_balance() + self.shielded_balance()

    def utxo_send(self, to_addr: str, amount: int) -> dict:
        if self.utxo_balance() < amount:
            raise ValueError(f"insufficient UTXO: have {self.utxo_balance()}")
        # берём первый UTXO достаточного размера
        for u in list(self.utxos):
            if u["value"] >= amount:
                self.utxos.remove(u)
                new_tx = os.urandom(32).hex()[:16]
                if u["value"] > amount:
                    self.utxos.append({
                        "tx_hash": new_tx, "idx": 0,
                        "value": u["value"] - amount,
                        "script": self.shielded.spend.public_bytes().hex(),
                    })
                self._save()
                return {"tx": new_tx, "to": to_addr, "amount": amount,
                        "change": u["value"] - amount}
        raise ValueError("no single UTXO covers amount (split needed)")

    def shielded_send(self, to_addr: str, amount: int, fee: int = 0) -> dict:
        if self.shielded_balance() < amount + fee:
            raise ValueError("insufficient shielded")
        self.shielded.notes.sort(key=lambda n: n.value)
        total = 0
        used = []
        for n in self.shielded.notes:
            used.append(n)
            total += n.value
            if total >= amount + fee:
                break
        change = total - amount - fee
        self.shielded.remove_notes(used)
        if change > 0:
            r = random_scalar()
            self.shielded.notes.append(Note(
                commitment=pedersen_commit(change, r),
                value=change, blinding=r,
                ephemeral_pub=b"\x00" * 32, tx_hash=os.urandom(32),
            ))
        self._save()
        return {"to": to_addr, "amount": amount, "change": change, "fee": fee}

    def stake_bl(self, amount: int) -> dict:
        if self.shielded_balance() < amount:
            raise ValueError("insufficient for staking")
        self.shielded.notes.sort(key=lambda n: n.value)
        total = 0
        used = []
        for n in self.shielded.notes:
            used.append(n)
            total += n.value
            if total >= amount:
                break
        change = total - amount
        self.shielded.remove_notes(used)
        if change > 0:
            r = random_scalar()
            self.shielded.notes.append(Note(
                commitment=pedersen_commit(change, r),
                value=change, blinding=r,
                ephemeral_pub=b"\x00" * 32, tx_hash=os.urandom(32),
            ))
        self.stake += amount
        self._save()
        return {"staked": amount, "total_stake": self.stake}

    def claim_reward(self, amount: int):
        self.rewards += amount
        self._save()

    def _save(self):
        data = {
            "spend_priv": self.shielded.spend.private_bytes().hex(),
            "view_priv": self.shielded.view.private_bytes().hex(),
            "utxos": self.utxos,
            "notes": [n.to_dict() for n in self.shielded.notes],
            "nfts": self.nfts,
            "jettons": self.jettons,
            "stake": self.stake,
            "rewards": self.rewards,
        }
        self.path.write_text(json.dumps(data, indent=2), encoding="utf-8")

    def _load(self):
        if not self.path.exists():
            return
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
            from blcoin.crypto import SigningKey, EncryptionKey
            self.shielded = ShieldedWallet(
                SigningKey.from_bytes(bytes.fromhex(data["spend_priv"])),
                EncryptionKey.from_bytes(bytes.fromhex(data["view_priv"])))
            self.shielded.notes = [Note.from_dict(x) for x in data.get("notes", [])]
            self.utxos = data.get("utxos", [])
            self.nfts = data.get("nfts", [])
            self.jettons = data.get("jettons", {})
            self.stake = data.get("stake", 0)
            self.rewards = data.get("rewards", 0)
        except Exception:
            pass

    def summary(self) -> dict:
        return {
            "address": self.address,
            "utxo_balance": self.utxo_balance(),
            "shielded_balance": self.shielded_balance(),
            "total_balance": self.total_balance(),
            "utxo_count": len(self.utxos),
            "notes_count": len(self.shielded.notes),
            "nfts": len(self.nfts),
            "jettons": self.jettons,
            "stake": self.stake,
            "rewards": self.rewards,
        }
