"""Noise-lite: X25519 + HKDF + ChaCha20Poly1305.

Handshake: both sides send ephemeral pubkey.
Keys derived from shared secret + lex-order of pubkeys
gives directional keys — no send/recv mismatch.
"""
from cryptography.hazmat.primitives.asymmetric.x25519 import (
    X25519PrivateKey, X25519PublicKey)
from cryptography.hazmat.primitives import serialization, hashes
from cryptography.hazmat.primitives.ciphers.aead import ChaCha20Poly1305
from cryptography.hazmat.primitives.kdf.hkdf import HKDF


class SecureChannel:
    def __init__(self, sock):
        self.sock = sock
        self.send_key = None
        self.recv_key = None
        self.send_nonce = 0
        self.recv_nonce = 0

    def _recv_exact(self, n):
        buf = b""
        while len(buf) < n:
            chunk = self.sock.recv(n - len(buf))
            if not chunk:
                raise ConnectionError("peer closed")
            buf += chunk
        return buf

    def handshake(self):
        priv = X25519PrivateKey.generate()
        my_pub = priv.public_key().public_bytes(
            serialization.Encoding.Raw, serialization.PublicFormat.Raw)
        self.sock.sendall(len(my_pub).to_bytes(2, "big") + my_pub)

        n = int.from_bytes(self._recv_exact(2), "big")
        peer_pub = self._recv_exact(n)
        shared = priv.exchange(X25519PublicKey.from_public_bytes(peer_pub))

        keys = HKDF(algorithm=hashes.SHA256(), length=64,
                    salt=None, info=b"blcoin-noise-v1").derive(shared)

        # Directional: lower pubkey uses keys[:32] as send_key
        if my_pub < peer_pub:
            self.send_key = keys[:32]
            self.recv_key = keys[32:]
        else:
            self.send_key = keys[32:]
            self.recv_key = keys[:32]

    def send(self, data):
        if self.send_key is None:
            raise RuntimeError("handshake not complete")
        nonce = self.send_nonce.to_bytes(12, "big")
        self.send_nonce += 1
        ct = ChaCha20Poly1305(self.send_key).encrypt(nonce, data, None)
        self.sock.sendall(len(ct).to_bytes(4, "big") + ct)

    def recv(self):
        if self.recv_key is None:
            raise RuntimeError("handshake not complete")
        n = int.from_bytes(self._recv_exact(4), "big")
        ct = self._recv_exact(n)
        nonce = self.recv_nonce.to_bytes(12, "big")
        self.recv_nonce += 1
        return ChaCha20Poly1305(self.recv_key).decrypt(nonce, ct, None)
