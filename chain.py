"""Chain: state machine + devnet block emission.

Hybrid Asynchronous Sharded Ledger with Confidential Notes (HASL-CN):
    - Account Layer (EVM/TVM)   → account_root
    - Note Layer (ShieldedPool) → note_root
    - Nullifier Layer           → nullifier_root
    - UTXO Layer (Bitcoin)      → utxo_root
    - Public Balances           → balance_root

state_root = H(account_root ‖ note_root ‖ nullifier_root ‖ utxo_root ‖ balance_root)
PoW-якорь фиксирует state_root раз в N блоков (Anchor Layer).

Совместимость:
    - старые chain.json без поля "anchor" загружаются корректно
    - attach_evm/attach_tvm/attach_utxo — опциональны, работают лениво
"""

import json
import time
from pathlib import Path
from typing import Dict, List

from .crypto import SigningKey, pedersen_commit
from .block import Block
from .transaction import ShieldedTx, DepositTx, WithdrawTx, TxOutput
from .shielded import ShieldedPool
from .hybrid_state import HybridState
from .pow_anchor import PoWAnchor


class Blockchain:
    def __init__(self, anchor_interval: int = 10, anchor_bits: int = 12):
        self.blocks: List[Block] = []
        self.public_balances: Dict[bytes, int] = {}
        self.pool = ShieldedPool()

        # Единое состояние трёх слоёв (Account + Note + UTXO)
        self.hybrid = HybridState(self)

        # Периодический PoW-якорь (Anchor Layer)
        self.anchor = PoWAnchor(interval=anchor_interval, bits=anchor_bits)

        # Genesis block
        g = Block(height=0, prev_hash=b"\x00" * 32, timestamp=1_700_000_000)
        g.finalize()
        self.blocks.append(g)

    # ── basics ────────────────────────────────────────────
    def head(self) -> Block:
        return self.blocks[-1]

    def height(self) -> int:
        return self.head().height

    def public_balance(self, pub: bytes) -> int:
        return self.public_balances.get(pub, 0)

    def credit(self, pub: bytes, amt: int):
        self.public_balances[pub] = self.public_balance(pub) + amt

    def debit(self, pub: bytes, amt: int):
        if self.public_balance(pub) < amt:
            raise ValueError("insufficient public balance")
        self.public_balances[pub] -= amt

    def _commit_block(self, **kw):
        """Создать и добавить блок; после — попробовать поставить PoW-якорь."""
        prev = self.head()
        b = Block(height=prev.height + 1, prev_hash=prev.hash,
                  timestamp=int(time.time()), **kw)
        b.finalize()
        self.blocks.append(b)

        # Anchor Layer: раз в N блоков фиксируем state_root в PoW-якоре.
        # Ошибка майнинга (редко при bits>12) не должна ломать коммит блока.
        try:
            anchor = self.anchor.maybe_anchor(b.height, self.state_root())
            if anchor is not None:
                print(f"[chain] anchor #{anchor.height} "
                      f"hash={anchor.hash.hex()[:16]} bits={anchor.bits}")
        except Exception as e:
            print(f"[chain] anchor failed at height {b.height}: {e}")

    # ── submission ────────────────────────────────────────
    def submit_deposit(self, tx: DepositTx):
        if not SigningKey.verify(tx.from_pub, tx.hash, tx.signature):
            raise ValueError("bad deposit signature")
        self.debit(tx.from_pub, tx.value)
        self.pool.add_output(
            TxOutput(tx.commitment, tx.ephemeral_pub, tx.encrypted_note),
            tx.hash,
        )
        self.pool.tx_index[tx.hash] = tx.to_dict()
        self._commit_block(deposits=[tx])

    def submit_transfer(self, tx: ShieldedTx):
        # 1) nullifiers & existence
        for i in tx.inputs:
            if i.nullifier in self.pool.nullifiers:
                raise ValueError(f"double spend: {i.nullifier.hex()[:16]}")
            if i.commitment not in self.pool.commitments:
                raise ValueError("unknown commitment")
        # 2) opening proof (prototype)
        for i in tx.inputs:
            if pedersen_commit(i.value, i.blinding) != i.commitment:
                raise ValueError("invalid opening proof")
            if i.value < 0:
                raise ValueError("negative value")
            if not SigningKey.verify(i.owner_pub, tx.hash + i.nullifier,
                                     i.signature):
                raise ValueError("bad input signature")
        # 3) homomorphic balance
        if not tx.balance_ok():
            raise ValueError("balance mismatch")
        # 4) apply
        for i in tx.inputs:
            self.pool.spend(i.nullifier)
        for o in tx.outputs:
            self.pool.add_output(o, tx.hash)
        self.pool.tx_index[tx.hash] = tx.to_dict()
        self.credit(b"\xFE" * 32, tx.fee)
        self._commit_block(transfers=[tx])

    def submit_withdraw(self, tx: WithdrawTx):
        i = tx.input
        if i.nullifier in self.pool.nullifiers:
            raise ValueError("double spend")
        if i.commitment not in self.pool.commitments:
            raise ValueError("unknown commitment")
        if pedersen_commit(i.value, i.blinding) != i.commitment:
            raise ValueError("invalid opening proof")
        if not SigningKey.verify(i.owner_pub, tx.hash + i.nullifier,
                                 i.signature):
            raise ValueError("bad withdraw signature")
        if tx.value != i.value:
            raise ValueError("withdraw must consume entire note in prototype")
        self.pool.spend(i.nullifier)
        self.credit(tx.to_pub, tx.value)
        self.pool.tx_index[tx.hash] = tx.to_dict()
        self._commit_block(withdrawals=[tx])

    # ── hybrid state ──────────────────────────────────────
    def state_root(self) -> bytes:
        """Единый корень состояния по всем слоям.

        Покрывает: account (EVM/TVM), note, nullifier, utxo, public_balances.
        PoW-якорь фиксирует именно это значение.
        """
        return self.hybrid.state_root()

    def hybrid_stats(self) -> dict:
        """Для explorer/CLI: что видно по слоям."""
        return self.hybrid.stats()

    def attach_evm(self, evm):
        """Подключить EVM-аккаунты (Account Layer)."""
        self.hybrid.attach_evm(evm)

    def attach_tvm(self, tvm):
        """Подключить TVM-аккаунты (TON-слой)."""
        self.hybrid.attach_tvm(tvm)

    def attach_utxo(self, utxo_set):
        """Подключить UTXO-множество (Bitcoin-слой)."""
        self.hybrid.attach_utxo(utxo_set)

    # ── persistence ───────────────────────────────────────
    def save(self, path: str):
        Path(path).write_text(json.dumps({
            "blocks": [b.to_dict() for b in self.blocks],
            "public_balances": {k.hex(): v
                                for k, v in self.public_balances.items()},
            "pool": self.pool.to_dict(),
            "anchor": self.anchor.to_dict(),
        }, indent=2))

    @classmethod
    def load(cls, path: str):
        d = json.loads(Path(path).read_text())
        anchor_data = d.get("anchor", {})

        # Пропускаем __init__ — создадим объект вручную,
        # чтобы не плодить лишний genesis и не терять anchor из файла.
        c = cls.__new__(cls)
        c.blocks = [Block.from_dict(b) for b in d["blocks"]]
        c.public_balances = {bytes.fromhex(k): int(v)
                             for k, v in d["public_balances"].items()}
        c.pool = ShieldedPool.from_dict(d["pool"])

        # HybridState ссылается на c — pool/public_balances уже на месте,
        # поэтому state_root() будет сразу работать корректно.
        c.hybrid = HybridState(c)

        # Anchor: если в файле есть — восстанавливаем как есть.
        # Иначе — создаём пустой с параметрами по умолчанию.
        if anchor_data.get("anchors"):
            c.anchor = PoWAnchor.from_dict(anchor_data)
        else:
            c.anchor = PoWAnchor(
                interval=anchor_data.get("interval", 10),
                bits=anchor_data.get("bits", 12),
            )

        # ВНИМАНИЕ: EVM/TVM/UTXO в HybridState НЕ персистятся —
        # их нужно подключить заново через c.attach_evm/... при необходимости.
        return c