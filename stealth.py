"""Stealth addresses (Monero-like, hash-based derivation)."""
import hashlib
from cryptography.hazmat.primitives.asymmetric.x25519 import (
    X25519PrivateKey, X25519PublicKey)
from cryptography.hazmat.primitives import serialization

def _raw(priv):
    return priv.public_key().public_bytes(
        serialization.Encoding.Raw, serialization.PublicFormat.Raw)

def derive_stealth_output(recipient_spend_pub, recipient_view_pub):
    eph = X25519PrivateKey.generate()
    eph_pub = _raw(eph)
    shared = eph.exchange(X25519PublicKey.from_public_bytes(recipient_view_pub))
    stealth = hashlib.sha3_256(b"stealth" + shared + recipient_spend_pub).digest()
    return eph_pub, stealth

def scan_stealth_output(ephemeral_pub, view_priv, spend_pub, output_stealth_pub):
    try:
        shared = view_priv.exchange(
            X25519PublicKey.from_public_bytes(ephemeral_pub))
    except Exception:
        return False
    expected = hashlib.sha3_256(b"stealth" + shared + spend_pub).digest()
    return expected == output_stealth_pub
