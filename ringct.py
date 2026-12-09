"""RingCT: скрытые суммы через Pedersen + range proof stub.
Использует существующий crypto.pedersen_commit.
"""
import json
from dataclasses import dataclass, field
from blcoin.crypto import pedersen_commit, pedersen_add, random_scalar, _N
from blcoin.crypto import EncryptionKey


@dataclass
class RingCTOutput:
    """Один output: commitment + зашифрованная сумма для получателя."""
    commitment: bytes
    encrypted_amount: bytes       # зашифровано view-ключом получателя
    range_proof: bytes = b""      # stub (в проде — Bulletproofs)
    def to_dict(self):
        return {"commitment": self.commitment.hex(),
                "encrypted_amount": self.encrypted_amount.hex(),
                "range_proof": self.range_proof.hex()}
    @classmethod
    def from_dict(cls, d):
        return cls(bytes.fromhex(d["commitment"]),
                   bytes.fromhex(d["encrypted_amount"]),
                   bytes.fromhex(d["range_proof"]) if d["range_proof"] else b"")


@dataclass
class RingCTInput:
    """Один вход: commitment, key image, ring signature."""
    commitment: bytes
    key_image: bytes
    signature: dict = field(default_factory=dict)
    def to_dict(self):
        return {"commitment": self.commitment.hex(),
                "key_image": self.key_image.hex(),
                "signature": {k: (v.hex() if isinstance(v, bytes) else v)
                             for k, v in self.signature.items()}}
    @classmethod
    def from_dict(cls, d):
        return cls(bytes.fromhex(d["commitment"]),
                   bytes.fromhex(d["key_image"]),
                   d.get("signature", {}))


@dataclass
class RingCTTransaction:
    inputs: list
    outputs: list
    fee: int = 0
    def hash(self):
        import hashlib
        body = json.dumps({
            "inputs": [i.to_dict() for i in self.inputs],
            "outputs": [o.to_dict() for o in self.outputs],
            "fee": self.fee,
        }, sort_keys=True).encode()
        return hashlib.sha3_256(body).digest()

    def balance_ok(self) -> bool:
        """Homomorphic check: sum(C_in) == sum(C_out) + fee*G.
        Не раскрывая значений."""
        if not self.inputs or not self.outputs:
            return False
        c_in = self.inputs[0].commitment
        for i in self.inputs[1:]:
            c_in = pedersen_add(c_in, i.commitment)
        c_out = self.outputs[0].commitment
        for o in self.outputs[1:]:
            c_out = pedersen_add(c_out, o.commitment)
        # fee * G: Pedersen с value=fee, blinding=0
        c_fee = pedersen_commit(self.fee, 0)
        c_out = pedersen_add(c_out, c_fee)
        return c_in == c_out

    def range_ok(self) -> bool:
        """Stub: в проде — verify Bulletproofs."""
        return all(o.range_proof for o in self.outputs)

    def verify(self) -> bool:
        return self.balance_ok()


def create_ringct_transfer(sender_wallet, recipient_address: str,
                           value: int, fee: int,
                           input_commitments: list,
                           input_blindings: list,
                           input_key_images: list):
    """Создаёт RingCT-транзакцию. Суммы скрыты для всех, кроме view-key.

    Возвращает RingCTTransaction или бросает ValueError.
    """
    from blcoin.wallet import Wallet, Note
    total_in = sum(value for _, value in [(c, v) for c, v in
                    zip(input_commitments, [v for v in []] )]) if False else 0
    # Проще: caller передаёт уже известные суммы через wallet.notes
    to_spend, to_view = Wallet.parse_address(recipient_address)

    total_in = 0
    for c in input_commitments:
        pass  # unknown без знания notes
    # В прототипе требуем, чтобы caller дал значения в wallet.notes
    # (упрощение: используем input_commitments + wallet.notes filter)
    known_values = {n.commitment: n.value for n in sender_wallet.notes}
    total_in = sum(known_values.get(c, 0) for c in input_commitments)

    if total_in < value + fee:
        raise ValueError("insufficient (ringct needs known values)")

    change = total_in - value - fee
    r_recv = random_scalar()
    r_change = random_scalar() if change > 0 else 0

    # Encrypt amounts для получателя
    eph = EncryptionKey.generate()
    ct_recv = eph.encrypt_for(
        to_view,
        json.dumps({"value": value, "blinding": hex(r_recv)}).encode(),
        info=b"ringct-amount")

    outputs = [RingCTOutput(
        commitment=pedersen_commit(value, r_recv),
        encrypted_amount=ct_recv,
        range_proof=b"\x01" * 32,   # stub
    )]

    if change > 0:
        eph2 = EncryptionKey.generate()
        ct_ch = eph2.encrypt_for(
            sender_wallet.view.public_bytes(),
            json.dumps({"value": change, "blinding": hex(r_change)}).encode(),
            info=b"ringct-amount")
        outputs.append(RingCTOutput(
            commitment=pedersen_commit(change, r_change),
            encrypted_amount=ct_ch,
            range_proof=b"\x01" * 32,
        ))

    inputs = [
        RingCTInput(commitment=c, key_image=ki, signature={})
        for c, ki in zip(input_commitments, input_key_images)
    ]
    return RingCTTransaction(inputs=inputs, outputs=outputs, fee=fee)
