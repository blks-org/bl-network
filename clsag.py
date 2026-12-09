
"""Linkable ring signature (AOS/FS) over multiplicative group mod p.

Pure stdlib. No external dependencies.

Properties:
  - ring signature: signer hides among n public keys
  - key_image I = Hp(X_s)^x deterministic => double-spend detectable
  - verifier cannot link signature to specific ring member
"""

import hashlib
import os

P = 2**255 - 19          # field prime (Curve25519's field, used as group modulus)
N = P - 1                # multiplicative group order
G_val = 2                # generator (large order, good enough for demo)


class _Point:
    __slots__ = ("value",)
    def __init__(self, value):
        self.value = value % P
    def __mul__(self, k):
        if isinstance(k, _Point):
            return _Point((self.value * k.value) % P)
        return _Point(pow(self.value, k, P))
    def __rmul__(self, k):
        return self.__mul__(k)
    def __eq__(self, other):
        return isinstance(other, _Point) and self.value == other.value
    def __hash__(self):
        return hash(self.value)
    def __repr__(self):
        return "Point(0x%x)" % self.value


G = _Point(G_val)


def _H(*parts):
    h = hashlib.sha3_256()
    for p in parts:
        if isinstance(p, int):
            h.update(p.to_bytes(32, "big"))
        elif isinstance(p, _Point):
            h.update(p.value.to_bytes(32, "big"))
        elif isinstance(p, bytes):
            h.update(p)
        else:
            h.update(str(p).encode())
    return h.digest()


def _H_scalar(*parts):
    return int.from_bytes(_H(*parts), "big") % N


def _H_point(pt):
    return _Point(pow(G_val, _H_scalar(b"h2p", pt.value), P))


def _ser_pt(pt):
    return pt.value.to_bytes(32, "big")


def _deser_pt(data):
    return _Point(int.from_bytes(data, "big"))


def gen_keypair():
    x = 1 + int.from_bytes(os.urandom(32), "big") % (N - 1)
    return x, _Point(pow(G_val, x, P))


def key_image(priv, pub):
    return _H_point(pub) * priv


def sign(priv, signer_idx, ring, msg):
    n = len(ring)
    if not (0 <= signer_idx < n):
        raise ValueError("bad signer_idx")
    P_s = ring[signer_idx]
    if not (G * priv == P_s):
        raise ValueError("priv does not match ring[signer_idx]")
    I = key_image(priv, P_s)
    alpha = 1 + int.from_bytes(os.urandom(32), "big") % (N - 1)
    u = [0] * n
    c = [0] * n
    c[(signer_idx + 1) % n] = _H_scalar(
        b"c", G * alpha, _H_point(P_s) * alpha, msg)
    for k in range(1, n):
        i = (signer_idx + k) % n
        u[i] = 1 + int.from_bytes(os.urandom(32), "big") % (N - 1)
        L_i = (G * u[i]) * (ring[i] * c[i])
        R_i = (_H_point(ring[i]) * u[i]) * (I * c[i])
        c[(i + 1) % n] = _H_scalar(b"c", L_i, R_i, msg)
    c_s = c[signer_idx]
    u[signer_idx] = (alpha - c_s * priv) % N
    return {"n": n, "c_0": c[0], "u": u, "I": _ser_pt(I), "msg": msg}


def verify(ring, sig, msg):
    n = len(ring)
    if sig.get("n") != n or sig.get("msg") != msg:
        return False
    I = _deser_pt(sig["I"])
    c = sig["c_0"]
    for i in range(n):
        L = (G * sig["u"][i]) * (ring[i] * c)
        R = (_H_point(ring[i]) * sig["u"][i]) * (I * c)
        c_next = _H_scalar(b"c", L, R, msg)
        if i < n - 1:
            c = c_next
        elif c_next != sig["c_0"]:
            return False
    return True


def is_double_spend(I_old, I_new):
    return I_old == I_new
