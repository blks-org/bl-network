"""Audit Capsule v1 — verifiable per-address audit envelopes.

Три свойства, которых нет ни в Monero (raw view key), ни в Zcash (memo):
  1. Envelope привязан к commitment через binding = H(C ‖ eph ‖ ct ‖ audit_pub)
     → валидатор проверяет консистентность БЕЗ расшифровки.
  2. Один audit_pub на адрес → аудитор видит только ноты этого адреса,
     а не весь кошелёк.
  3. Scoped capability через HKDF → можно выдавать окно эпох вместо
     вечного view_priv.
"""

import json
from cryptography.hazmat.primitives.kdf.hkdf import HKDF
from cryptography.hazmat.primitives import hashes

from .crypto import sha3, EncryptionKey


AUDIT_INFO = b"blcoin-audit"
CAP_SALT = b"blcoin-scoped-view"


def make_audit_envelope(
    commitment: bytes,
    value: int,
    blinding: int,
    audit_pub: bytes,
    policy: str = "audit_capsule_v1",
) -> tuple[bytes, bytes]:
    """Encrypt (commitment, value, blinding) для аудитора.

    Returns (envelope_bytes, binding_bytes).
    Binding проверяется валидатором без расшифровки.
    """
    eph = EncryptionKey.generate()
    payload = json.dumps({
        "commitment": commitment.hex(),
        "value": value,
        "blinding": hex(blinding),
        "policy": policy,
    }, sort_keys=True).encode()
    ct = eph.encrypt_for(audit_pub, payload, info=AUDIT_INFO)
    binding = sha3(
        b"audit-binding",
        commitment,
        eph.public_bytes(),
        ct,
        audit_pub,
    )
    env = json.dumps({
        "audit_pub": audit_pub.hex(),
        "eph_pub": eph.public_bytes().hex(),
        "ciphertext": ct.hex(),
        "policy": policy,
    }, sort_keys=True).encode()
    return env, binding


def verify_audit_binding(output, expected_audit_pub: bytes | None = None) -> bool:
    """Валидатор: проверить binding БЕЗ расшифровки конверта.

    Если expected_audit_pub передан — проверить, что конверт адресован
    именно ему. Если None — только самосогласованность binding.
    """
    env_b = getattr(output, "audit_envelope", b"")
    bind = getattr(output, "audit_binding", b"")
    if not env_b or not bind:
        return False
    try:
        env = json.loads(env_b)
        audit_pub = bytes.fromhex(env["audit_pub"])
        eph_pub = bytes.fromhex(env["eph_pub"])
        ct = bytes.fromhex(env["ciphertext"])
    except Exception:
        return False
    if expected_audit_pub is not None and audit_pub != expected_audit_pub:
        return False
    expected = sha3(
        b"audit-binding",
        output.commitment,
        eph_pub,
        ct,
        audit_pub,
    )
    return expected == bind


def open_audit_envelope(
    audit_priv: EncryptionKey,
    output,
) -> dict | None:
    """Аудитор: расшифровать свой конверт.

    КРИТИЧНО: проверяем, что commitment внутри совпадает с on-chain
    commitment. Без этой проверки аудитор мог бы быть обманут
    «правильным значением в чужом конверте».
    """
    env_b = getattr(output, "audit_envelope", b"")
    if not env_b:
        return None
    try:
        env = json.loads(env_b)
        eph_pub = bytes.fromhex(env["eph_pub"])
        ct = bytes.fromhex(env["ciphertext"])
        plain = audit_priv.decrypt_from(eph_pub, ct, info=AUDIT_INFO)
        info = json.loads(plain)
        if bytes.fromhex(info["commitment"]) != output.commitment:
            return None
        return info
    except Exception:
        return None


def derive_scoped_view_cap(
    view_priv_bytes: bytes,
    epoch: int,
    purpose: str,
) -> bytes:
    """HKDF-производная capability. Не раскрывает view_priv.

    Аудитор получает cap на (epoch, purpose) и видит только то,
    что попадает в это окно. Отозвать = не выдавать новый cap.
    """
    return HKDF(
        algorithm=hashes.SHA256(),
        length=32,
        salt=CAP_SALT,
        info=f"epoch={epoch};purpose={purpose}".encode(),
    ).derive(view_priv_bytes)