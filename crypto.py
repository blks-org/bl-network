"""Криптографические примитивы BLcoin.

Реально реализовано: Ed25519, X25519+ChaCha20Poly1305, Pedersen на secp256k1.
Заглушка: range proofs (см. комментарий внизу).
"""

import hashlib
import os
import secrets

from cryptography.hazmat.primitives.asymmetric.ed25519 import (
    Ed25519PrivateKey, Ed25519PublicKey,
)
from cryptography.hazmat.primitives.asymmetric.x25519 import (
    X25519PrivateKey, X25519PublicKey,
)
from cryptography.hazmat.primitives.ciphers.aead import ChaCha20Poly1305
from cryptography.hazmat.primitives.kdf.hkdf import HKDF
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.exceptions import InvalidSignature

DOMAIN = b"BLcoin/v1"


def sha3(*parts: bytes) -> bytes:
    h = hashlib.sha3_256()
    h.update(DOMAIN)
    for p in parts:
        h.update(len(p).to_bytes(4, "big"))
        h.update(p)
    return h.digest()


# ============================================================
# Signatures
# ============================================================

class SigningKey:
    def __init__(self, priv: Ed25519PrivateKey):
        self._priv = priv

    @classmethod
    def generate(cls):
        return cls(Ed25519PrivateKey.generate())

    @classmethod
    def from_bytes(cls, b: bytes):
        return cls(Ed25519PrivateKey.from_private_bytes(b))

    def private_bytes(self) -> bytes:
        return self._priv.private_bytes(
            encoding=serialization.Encoding.Raw,
            format=serialization.PrivateFormat.Raw,
            encryption_algorithm=serialization.NoEncryption(),
        )

    def public_bytes(self) -> bytes:
        return self._priv.public_key().public_bytes(
            encoding=serialization.Encoding.Raw,
            format=serialization.PublicFormat.Raw,
        )

    def sign(self, msg: bytes) -> bytes:
        return self._priv.sign(msg)

    @staticmethod
    def verify(pub: bytes, msg: bytes, sig: bytes) -> bool:
        try:
            Ed25519PublicKey.from_public_bytes(pub).verify(sig, msg)
            return True
        except InvalidSignature:
            return False


# ============================================================
# Encryption
# ============================================================

class EncryptionKey:
    def __init__(self, priv: X25519PrivateKey):
        self._priv = priv

    @classmethod
    def generate(cls):
        return cls(X25519PrivateKey.generate())

    @classmethod
    def from_bytes(cls, b: bytes):
        return cls(X25519PrivateKey.from_private_bytes(b))

    def private_bytes(self) -> bytes:
        return self._priv.private_bytes(
            encoding=serialization.Encoding.Raw,
            format=serialization.PrivateFormat.Raw,
            encryption_algorithm=serialization.NoEncryption(),
        )

    def public_bytes(self) -> bytes:
        return self._priv.public_key().public_bytes(
            encoding=serialization.Encoding.Raw,
            format=serialization.PublicFormat.Raw,
        )

    def _shared(self, peer_pub: bytes, info: bytes) -> bytes:
        peer = X25519PublicKey.from_public_bytes(peer_pub)
        shared = self._priv.exchange(peer)
        return HKDF(algorithm=hashes.SHA256(), length=32, salt=None, info=info).derive(shared)

    def encrypt_for(self, peer_pub: bytes, plaintext: bytes,
                    info: bytes = b"blcoin-note") -> bytes:
        nonce = os.urandom(12)
        ct = ChaCha20Poly1305(self._shared(peer_pub, info)).encrypt(nonce, plaintext, None)
        return nonce + ct

    def decrypt_from(self, peer_pub: bytes, ciphertext: bytes,
                     info: bytes = b"blcoin-note") -> bytes:
        nonce, ct = ciphertext[:12], ciphertext[12:]
        return ChaCha20Poly1305(self._shared(peer_pub, info)).decrypt(nonce, ct, None)


# ============================================================
# Pedersen commitments on secp256k1
# C = v*G + r*H,  homomorphic: C1+C2 = (v1+v2)*G + (r1+r2)*H
# ============================================================

_P = 2**256 - 2**32 - 977
_N = 0xFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFEBAAEDCE6AF48A03BBFD25E8CD0364141
_Gx = 0x79BE667EF9DCBBAC55A06295CE870B07029BFCDB2DCE28D959F2815B16F81798
_Gy = 0x483ADA7726A3C4655DA4FBFC0E1108A8FD17B448A68554199C47D08FFB10D4B8
G = (_Gx, _Gy)


def _padd(a, b):
    if a is None: return b
    if b is None: return a
    x1, y1 = a; x2, y2 = b
    if x1 == x2 and (y1 + y2) % _P == 0:
        return None
    if a == b:
        m = (3 * x1 * x1) * pow(2 * y1, -1, _P) % _P
    else:
        m = (y2 - y1) * pow(x2 - x1, -1, _P) % _P
    x3 = (m * m - x1 - x2) % _P
    y3 = (m * (x1 - x3) - y1) % _P
    return (x3, y3)


def _pmul(k: int, p):
    k %= _N
    r, add = None, p
    while k:
        if k & 1: r = _padd(r, add)
        add = _padd(add, add)
        k >>= 1
    return r


def _ser(p) -> bytes:
    if p is None: return b"\x00" * 33
    x, y = p
    return (b"\x02" if y % 2 == 0 else b"\x03") + x.to_bytes(32, "big")


def _de(ser: bytes):
    if ser == b"\x00" * 33: return None
    if len(ser) != 33 or ser[0] not in (2, 3):
        raise ValueError("bad point")
    x = int.from_bytes(ser[1:], "big")
    beta = pow((pow(x, 3, _P) + 7) % _P, (_P + 1) // 4, _P)
    y = beta if beta % 2 == (ser[0] & 1) else _P - beta
    return (x, y)


_H = _pmul(int.from_bytes(sha3(b"pedersen_H"), "big") % _N, G)


def pedersen_commit(value: int, blinding: int) -> bytes:
    return _ser(_padd(_pmul(value, G), _pmul(blinding, _H)))


def pedersen_add(a: bytes, b: bytes) -> bytes:
    return _ser(_padd(_de(a), _de(b)))


def pedersen_scalar_G(k: int) -> bytes:
    return _ser(_pmul(k, G))


def random_scalar() -> int:
    return int.from_bytes(secrets.token_bytes(32), "big") % _N


# NOTE: production path for range proofs — replace b"" in TxOutput.range_proof
# with a Bulletproof (like Monero) or zk-STARK bit-decomposition.