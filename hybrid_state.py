"""HybridState — единое дерево состояния для Account + Note + UTXO слоёв.

Реализует ключевое решение из манифеста HASL-CN:
    state_root = H(account_root ‖ note_root ‖ nullifier_root ‖ utxo_root)

Account Layer: commitments от MiniEVM/TVM аккаунтов (Ethereum/TON-слой).
Note Layer: commitments от ShieldedPool (Monero-слой).
Nullifier Layer: потраченные nullifiers (защита от double-spend).
UTXO Layer: commitments от UTXOSet (Bitcoin-слой).

Это даёт единый якорь безопасности: PoW-блок фиксирует ОДИН корень,
покрывающий все слои. Атака на любой слой = атака на общий state_root.
"""

import hashlib
from typing import Optional

from .crypto import sha3


def _merkle_root(items: list[bytes]) -> bytes:
    """Merkle root по списку листьев. Пустой список → sha3(b'empty')."""
    if not items:
        return sha3(b"empty-merkle")
    layer = list(items)
    while len(layer) > 1:
        if len(layer) % 2:
            layer.append(layer[-1])
        layer = [sha3(b"m", layer[i], layer[i + 1])
                 for i in range(0, len(layer), 2)]
    return layer[0]


class HybridState:
    """Обёртка над тремя слоями состояния. Даёт единый state_root()."""

    def __init__(self, chain):
        """
        chain: Blockchain — источник публичных балансов и pool.
        Аккаунты и UTXO — опциональны (подключаются через attach_*).
        """
        self.chain = chain
        self._evm: Optional[object] = None       # MiniEVM / EVM
        self._tvm: Optional[object] = None       # TVM
        self._utxo: Optional[object] = None      # UTXOSet

    def attach_evm(self, evm):
        self._evm = evm

    def attach_tvm(self, tvm):
        self._tvm = tvm

    def attach_utxo(self, utxo_set):
        self._utxo = utxo_set

    # ── Account layer (EVM + TVM) ─────────────────────────
    def account_root(self) -> bytes:
        leaves: list[bytes] = []

        if self._evm is not None:
            accounts = getattr(self._evm, "accounts", {})
            for addr in sorted(accounts):
                acc = accounts[addr]
                code = getattr(acc, "code", b"") or b""
                # storage сериализуем детерминированно
                storage = getattr(acc, "storage", {}) or {}
                st_bytes = b"".join(
                    str(k).encode() + b"=" + str(storage[k]).encode()
                    for k in sorted(storage)
                )
                leaves.append(sha3(b"evm", addr.encode(), code, st_bytes))

        if self._tvm is not None:
            accounts = getattr(self._tvm, "accounts", {})
            for addr in sorted(accounts):
                acc = accounts[addr]
                code = acc.get("code", b"") or b""
                data_cell = acc.get("data")
                data_bits = getattr(data_cell, "bits", b"") if data_cell else b""
                leaves.append(sha3(b"tvm", addr.encode(), code, data_bits))

        return _merkle_root(leaves)

    # ── Note layer (ShieldedPool) ─────────────────────────
    def note_root(self) -> bytes:
        pool = getattr(self.chain, "pool", None)
        if pool is None:
            return _merkle_root([])
        commitments = sorted(pool.commitments.keys())
        leaves = [sha3(b"note", c) for c in commitments]
        return _merkle_root(leaves)

    # ── Nullifier layer ───────────────────────────────────
    def nullifier_root(self) -> bytes:
        pool = getattr(self.chain, "pool", None)
        if pool is None:
            return _merkle_root([])
        nullifiers = sorted(pool.nullifiers)
        leaves = [sha3(b"null", n) for n in nullifiers]
        return _merkle_root(leaves)

    # ── UTXO layer (Bitcoin) ──────────────────────────────
    def utxo_root(self) -> bytes:
        if self._utxo is None:
            return _merkle_root([])
        # UTXOSet хранит {OutPoint: UTXO}
        utxos = getattr(self._utxo, "_set", {}) or {}
        leaves = []
        for op in sorted(utxos.keys(), key=lambda o: (o.tx_hash, o.index)):
            u = utxos[op]
            leaves.append(sha3(
                b"utxo",
                op.tx_hash,
                op.index.to_bytes(4, "big"),
                u.value.to_bytes(8, "big"),
                u.script_pubkey,
            ))
        return _merkle_root(leaves)

    # ── Public balances layer ─────────────────────────────
    def balance_root(self) -> bytes:
        balances = getattr(self.chain, "public_balances", {}) or {}
        leaves = [sha3(b"bal", pub, str(balances[pub]).encode())
                  for pub in sorted(balances)]
        return _merkle_root(leaves)

    # ── Единый state_root ─────────────────────────────────
    def state_root(self) -> bytes:
        return sha3(
            b"hybrid-state-v1",
            self.account_root(),
            self.note_root(),
            self.nullifier_root(),
            self.utxo_root(),
            self.balance_root(),
        )

    def stats(self) -> dict:
        """Для explorer/CLI: что видно по слоям."""
        pool = getattr(self.chain, "pool", None)
        evm_accounts = len(getattr(self._evm, "accounts", {}) or {})
        tvm_accounts = len(getattr(self._tvm, "accounts", {}) or {})
        utxo_count = len(getattr(self._utxo, "_set", {}) or {})
        return {
            "evm_accounts": evm_accounts,
            "tvm_accounts": tvm_accounts,
            "notes": len(pool.commitments) if pool else 0,
            "nullifiers": len(pool.nullifiers) if pool else 0,
            "utxos": utxo_count,
            "public_balances": len(getattr(self.chain, "public_balances", {}) or {}),
            "state_root": self.state_root().hex(),
        }