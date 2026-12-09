"""Transaction dataclasses."""

from dataclasses import dataclass
from typing import List
import json

from .crypto import sha3, pedersen_commit, pedersen_add, pedersen_scalar_G


@dataclass
class TxInput:
    """Spends an existing on-chain note.

    PROTOTYPE NOTE: value/blinding раскрыты для проверки "knowledge of opening".
    Продакшн: zk-SNARK подтверждает это без раскрытия.
    """
    commitment: bytes
    nullifier: bytes
    owner_pub: bytes
    value: int
    blinding: int
    signature: bytes

    def to_dict(self):
        return {"commitment": self.commitment.hex(), "nullifier": self.nullifier.hex(),
                "owner_pub": self.owner_pub.hex(), "value": self.value,
                "blinding": hex(self.blinding), "signature": self.signature.hex()}

    @classmethod
    def from_dict(cls, d):
        return cls(bytes.fromhex(d["commitment"]), bytes.fromhex(d["nullifier"]),
                   bytes.fromhex(d["owner_pub"]), int(d["value"]),
                   int(d["blinding"], 16), bytes.fromhex(d["signature"]))


@dataclass
class TxOutput:
    commitment: bytes
    ephemeral_pub: bytes
    encrypted_note: bytes          # зашифровано view-ключом ПОЛУЧАТЕЛЯ
    range_proof: bytes = b""       # STUB
    disclosure: bytes = b""        # зашифровано view-ключом ОТПРАВИТЕЛЯ (исходящая копия)

    def to_dict(self):
        return {"commitment": self.commitment.hex(),
                "ephemeral_pub": self.ephemeral_pub.hex(),
                "encrypted_note": self.encrypted_note.hex(),
                "range_proof": self.range_proof.hex(),
                "disclosure": self.disclosure.hex()}

    @classmethod
    def from_dict(cls, d):
        rp = bytes.fromhex(d["range_proof"]) if d.get("range_proof") else b""
        disc = bytes.fromhex(d["disclosure"]) if d.get("disclosure") else b""
        return cls(bytes.fromhex(d["commitment"]),
                   bytes.fromhex(d["ephemeral_pub"]),
                   bytes.fromhex(d["encrypted_note"]),
                   rp, disc)


@dataclass
class ShieldedTx:
    inputs: List[TxInput]
    outputs: List[TxOutput]
    fee: int
    timestamp: int = 0
    hash: bytes = b""

    def to_dict(self):
        return {"type": "shielded",
                "inputs": [i.to_dict() for i in self.inputs],
                "outputs": [o.to_dict() for o in self.outputs],
                "fee": self.fee, "timestamp": self.timestamp,
                "hash": self.hash.hex()}

    @classmethod
    def from_dict(cls, d):
        return cls([TxInput.from_dict(x) for x in d["inputs"]],
                   [TxOutput.from_dict(x) for x in d["outputs"]],
                   int(d["fee"]), int(d["timestamp"]), bytes.fromhex(d["hash"]))

    def compute_hash(self) -> bytes:
        body = json.dumps({
            "inputs": [i.to_dict() for i in self.inputs],
            "outputs": [o.to_dict() for o in self.outputs],
            "fee": self.fee, "timestamp": self.timestamp,
        }, sort_keys=True).encode()
        return sha3(b"tx", body)

    def balance_ok(self) -> bool:
        """sum(C_in) == sum(C_out) + fee*G  (гомоморфно, без раскрытия values)."""
        c_in = pedersen_commit(0, 0)
        for i in self.inputs:
            c_in = pedersen_add(c_in, i.commitment)
        c_out = pedersen_commit(0, 0)
        for o in self.outputs:
            c_out = pedersen_add(c_out, o.commitment)
        c_out = pedersen_add(c_out, pedersen_scalar_G(self.fee))
        return c_in == c_out


@dataclass
class DepositTx:
    to_spend_pub: bytes
    to_view_pub: bytes
    value: int
    commitment: bytes
    ephemeral_pub: bytes
    encrypted_note: bytes
    from_pub: bytes
    timestamp: int = 0
    hash: bytes = b""
    signature: bytes = b""

    def to_dict(self):
        return {"type": "deposit",
                "to_spend_pub": self.to_spend_pub.hex(),
                "to_view_pub": self.to_view_pub.hex(),
                "value": self.value,
                "commitment": self.commitment.hex(),
                "ephemeral_pub": self.ephemeral_pub.hex(),
                "encrypted_note": self.encrypted_note.hex(),
                "from_pub": self.from_pub.hex(),
                "timestamp": self.timestamp,
                "hash": self.hash.hex(),
                "signature": self.signature.hex()}

    @classmethod
    def from_dict(cls, d):
        return cls(bytes.fromhex(d["to_spend_pub"]), bytes.fromhex(d["to_view_pub"]),
                   int(d["value"]), bytes.fromhex(d["commitment"]),
                   bytes.fromhex(d["ephemeral_pub"]), bytes.fromhex(d["encrypted_note"]),
                   bytes.fromhex(d["from_pub"]), int(d["timestamp"]),
                   bytes.fromhex(d["hash"]), bytes.fromhex(d["signature"]))

    def compute_hash(self) -> bytes:
        body = json.dumps({
            "to_spend_pub": self.to_spend_pub.hex(),
            "to_view_pub": self.to_view_pub.hex(),
            "value": self.value,
            "commitment": self.commitment.hex(),
            "ephemeral_pub": self.ephemeral_pub.hex(),
            "encrypted_note": self.encrypted_note.hex(),
            "from_pub": self.from_pub.hex(),
            "timestamp": self.timestamp,
        }, sort_keys=True).encode()
        return sha3(b"deposit", body)


@dataclass
class WithdrawTx:
    input: TxInput
    to_pub: bytes
    value: int
    timestamp: int = 0
    hash: bytes = b""

    def to_dict(self):
        return {"type": "withdraw", "input": self.input.to_dict(),
                "to_pub": self.to_pub.hex(), "value": self.value,
                "timestamp": self.timestamp, "hash": self.hash.hex()}

    @classmethod
    def from_dict(cls, d):
        return cls(TxInput.from_dict(d["input"]), bytes.fromhex(d["to_pub"]),
                   int(d["value"]), int(d["timestamp"]), bytes.fromhex(d["hash"]))

    def compute_hash(self) -> bytes:
        body = json.dumps({"input": self.input.to_dict(),
                           "to_pub": self.to_pub.hex(),
                           "value": self.value,
                           "timestamp": self.timestamp}, sort_keys=True).encode()
        return sha3(b"withdraw", body)