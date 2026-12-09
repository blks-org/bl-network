"""Shielded pool builder + note scanning + создание депозитов и переводов.

Инварианты:
    Pedersen: sum(blinding входов) == sum(blinding выходов)   (mod N)
    Disclosure: для каждой исходящей ноты в output кладётся копия,
                зашифрованная view-ключом ОТПРАВИТЕЛЯ (outgoing view key).
"""

import json
import time
from typing import Dict, List

from .crypto import (
    pedersen_commit,
    random_scalar,
    EncryptionKey,
    _N,
)
from .transaction import TxInput, TxOutput, ShieldedTx, DepositTx
from .wallet import Wallet, Note


class ShieldedPool:
    def __init__(self):
        self.commitments: Dict[bytes, dict] = {}
        self.nullifiers: set = set()
        self.tx_index: Dict[bytes, dict] = {}

    def add_output(self, out: TxOutput, tx_hash: bytes):
        self.commitments[out.commitment] = {
            "output": out.to_dict(), "tx_hash": tx_hash.hex(),
        }

    def spend(self, nullifier: bytes):
        self.nullifiers.add(nullifier)

    def to_dict(self):
        return {
            "commitments": {k.hex(): v for k, v in self.commitments.items()},
            "nullifiers": [n.hex() for n in self.nullifiers],
            "tx_index": {k.hex(): v for k, v in self.tx_index.items()},
        }

    @classmethod
    def from_dict(cls, d):
        p = cls()
        p.commitments = {bytes.fromhex(k): v for k, v in d["commitments"].items()}
        p.nullifiers = {bytes.fromhex(n) for n in d["nullifiers"]}
        p.tx_index = {bytes.fromhex(k): v for k, v in d["tx_index"].items()}
        return p


def _note_payload(value, blinding, owner_spend_pub, info_extra=b"") -> bytes:
    return json.dumps({
        "value": value,
        "blinding": hex(blinding),
        "owner_spend_pub": owner_spend_pub.hex(),
        "extra": info_extra.hex() if info_extra else "",
    }, sort_keys=True).encode()


def create_deposit(wallet: Wallet, to_addr: str, value: int) -> DepositTx:
    """Публичный BL → shielded-нота на to_addr.

    Disclosure не нужен: нота шифруется view-ключом получателя, и если
    получатель == отправитель, он и так увидит её через обычный scan.
    """
    to_spend, to_view = Wallet.parse_address(to_addr)
    blinding = random_scalar()
    commitment = pedersen_commit(value, blinding)
    eph = EncryptionKey.generate()
    plain = _note_payload(value, blinding, to_spend)
    ct = eph.encrypt_for(to_view, plain, info=b"blcoin-deposit")
    tx = DepositTx(
        to_spend_pub=to_spend, to_view_pub=to_view, value=value,
        commitment=commitment, ephemeral_pub=eph.public_bytes(),
        encrypted_note=ct, from_pub=wallet.spend.public_bytes(),
        timestamp=int(time.time()),
    )
    tx.hash = tx.compute_hash()
    tx.signature = wallet.spend.sign(tx.hash)
    return tx


def create_shielded_transfer(wallet: Wallet, to_addr: str,
                              value: int, fee: int) -> ShieldedTx:
    """Приватный перевод value получателю to_addr с комиссией fee.

    Инвариант blinding'ов: r_recv + r_change == sum(r_inputs)  (mod N).
    Для recv_out создаётся disclosure (копия для view-ключа отправителя),
    чтобы аудитор Alice видел исходящие суммы.
    """
    to_spend, to_view = Wallet.parse_address(to_addr)
    notes = wallet.select_notes(value + fee)
    total = sum(n.value for n in notes)
    change = total - value - fee

    if change < 0:
        raise ValueError("insufficient notes")

    r_in_total = sum(n.blinding for n in notes) % _N

    inputs = [
        TxInput(commitment=n.commitment, nullifier=n.nullifier(),
                owner_pub=wallet.spend.public_bytes(),
                value=n.value, blinding=n.blinding, signature=b"")
        for n in notes
    ]

    if change > 0:
        r_recv = random_scalar()
        r_change = (r_in_total - r_recv) % _N
    else:
        r_recv = r_in_total
        r_change = 0

    def make_output(target_spend, target_view, amount, blinding,
                    disclosure_view=None):
        c = pedersen_commit(amount, blinding)
        e = EncryptionKey.generate()
        payload = _note_payload(amount, blinding, target_spend)
        ct = e.encrypt_for(target_view, payload, info=b"blcoin-note")
        disc = b""
        # disclosure делаем только если получатель — НЕ сам отправитель
        if disclosure_view is not None and disclosure_view != target_view:
            disc = e.encrypt_for(disclosure_view, payload, info=b"blcoin-outgoing")
        return TxOutput(commitment=c, ephemeral_pub=e.public_bytes(),
                        encrypted_note=ct, disclosure=disc)

    recv_out = make_output(
        to_spend, to_view, value, r_recv,
        disclosure_view=wallet.view.public_bytes(),
    )
    outputs = [recv_out]

    if change > 0:
        # сдача уже шифруется view-ключом Alice через encrypted_note —
        # отдельный disclosure не нужен (target_view == disclosure_view).
        ch_out = make_output(
            wallet.spend.public_bytes(),
            wallet.view.public_bytes(),
            change, r_change,
        )
        outputs.append(ch_out)

    tx = ShieldedTx(inputs=inputs, outputs=outputs, fee=fee,
                    timestamp=int(time.time()))
    tx.hash = tx.compute_hash()
    for i in tx.inputs:
        i.signature = wallet.spend.sign(tx.hash + i.nullifier)

    if change > 0:
        wallet.notes.append(Note(
            commitment=outputs[1].commitment, value=change,
            blinding=r_change, ephemeral_pub=outputs[1].ephemeral_pub,
            tx_hash=tx.hash,
        ))
    wallet.remove_notes(notes)
    return tx


def create_withdraw(wallet: Wallet, value: int):
    """Shielded-нота → публичный BL. Прототип: нота тратится целиком."""
    from .transaction import WithdrawTx
    note = wallet.select_notes(value)[0]
    if note.value != value:
        raise ValueError(
            f"prototype: withdraw entire note only "
            f"(note={note.value}, request={value})"
        )
    nullifier = note.nullifier()
    tx = WithdrawTx(
        input=TxInput(commitment=note.commitment, nullifier=nullifier,
                      owner_pub=wallet.spend.public_bytes(),
                      value=note.value, blinding=note.blinding, signature=b""),
        to_pub=wallet.spend.public_bytes(), value=value,
    )
    tx.hash = tx.compute_hash()
    tx.input.signature = wallet.spend.sign(tx.hash + nullifier)
    return tx, note


def scan_outputs_for_wallet(wallet: Wallet, outputs: List[TxOutput],
                             tx_hash: bytes) -> int:
    """Пробует расшифровать каждый encrypted_note view-ключом кошелька.

    Disclosure НЕ пытаемся расшифровать: это копия для отправителя,
    и она не должна попадать в wallet.notes (иначе double-counting).
    """
    known = {n.commitment for n in wallet.notes}
    added = 0
    for out in outputs:
        if out.commitment in known:
            continue
        try:
            plain = wallet.view.decrypt_from(
                out.ephemeral_pub, out.encrypted_note, info=b"blcoin-note"
            )
        except Exception:
            continue
        info = json.loads(plain)
        if bytes.fromhex(info["owner_spend_pub"]) != wallet.spend.public_bytes():
            continue
        wallet.notes.append(Note(
            commitment=out.commitment, value=int(info["value"]),
            blinding=int(info["blinding"], 16),
            ephemeral_pub=out.ephemeral_pub, tx_hash=tx_hash,
        ))
        added += 1
    return added