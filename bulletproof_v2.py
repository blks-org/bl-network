"""Borromean range proof (sound ZK, O(n)).

H = 3^4 = 81 — 4-я степень mod P, ord(H) = M = (P-1)/4.
H^M ≡ 1 (mod P), поэтому H^r = H^(r mod M) для любого r.
r_last считается напрямую через inverse 2^(bits-1) в M.

Scalar field: Z_M (M нечётное → 2 invertible).
"""
import hashlib, os

P = 2**255 - 19
M = (P - 1) // 4
G = 2
H = 81    # = 3^4 — 4-я степень


def _ser(x):
    return x.to_bytes(32, "big")


def _deser(b):
    return int.from_bytes(b, "big")


def _rand():
    return int.from_bytes(os.urandom(32), "big") % M


def _H_scalar(*parts):
    h = hashlib.sha3_256()
    for p in parts:
        if isinstance(p, int):
            h.update(_ser(p % (P * 2)))
        elif isinstance(p, bytes):
            h.update(p)
    return int.from_bytes(h.digest(), "big") % M


def commit(v, r):
    return (pow(G, v, P) * pow(H, r, P)) % P


def _cp_or_prove(r_i, b_i, C_i):
    Y_0 = C_i
    Y_1 = (C_i * pow(G, P - 2, P)) % P
    m = _ser(C_i)
    if b_i == 0:
        alpha = _rand()
        c_1 = _rand(); s_1 = _rand()
        L_1 = (pow(H, s_1, P) * pow(Y_1, c_1, P)) % P
        L_0 = pow(H, alpha, P)
        c_full = _H_scalar(b"cp", m, Y_0, Y_1, L_0, L_1)
        c_0 = (c_full - c_1) % M
        s_0 = (alpha - c_0 * r_i) % M
    else:
        alpha = _rand()
        c_0 = _rand(); s_0 = _rand()
        L_0 = (pow(H, s_0, P) * pow(Y_0, c_0, P)) % P
        L_1 = pow(H, alpha, P)
        c_full = _H_scalar(b"cp", m, Y_0, Y_1, L_0, L_1)
        c_1 = (c_full - c_0) % M
        s_1 = (alpha - c_1 * r_i) % M
    return {"c0": c_0, "c1": c_1, "s0": s_0, "s1": s_1}


def _cp_or_verify(C_i, proof):
    Y_0 = C_i
    Y_1 = (C_i * pow(G, P - 2, P)) % P
    m = _ser(C_i)
    c_0 = proof["c0"]; c_1 = proof["c1"]
    s_0 = proof["s0"]; s_1 = proof["s1"]
    L_0 = (pow(H, s_0, P) * pow(Y_0, c_0, P)) % P
    L_1 = (pow(H, s_1, P) * pow(Y_1, c_1, P)) % P
    c_full = _H_scalar(b"cp", m, Y_0, Y_1, L_0, L_1)
    return (c_0 + c_1) % M == c_full


def prove_range(v, r, bits=32):
    if bits < 2:
        raise ValueError("bits must be >= 2")
    if v < 0 or v >= (1 << bits):
        raise ValueError(f"value {v} out of [0, 2^{bits})")

    b = [(v >> i) & 1 for i in range(bits)]
    r_i = [_rand() for _ in range(bits - 1)]

    # r_last: sum_{i<last} r_i·2^i + r_last·2^(bits-1) ≡ r (mod M)
    partial = sum(r_i[i] * (1 << i) for i in range(bits - 1)) % M
    inv_2n = pow(pow(2, bits - 1, M), -1, M)   # 2 invertible in M (M odd)
    r_last = ((r - partial) * inv_2n) % M
    r_i.append(r_last)

    # Sanity: r-invariant
    total = sum(r_i[i] * (1 << i) for i in range(bits)) % M
    if total != r % M:
        raise RuntimeError(f"r-invariant: {total} != {r % M}")

    C_i = [commit(b[i], r_i[i]) for i in range(bits)]
    agg = 1
    for i in range(bits):
        agg = agg * pow(C_i[i], 1 << i, P) % P
    if agg != commit(v, r):
        raise RuntimeError(f"aggregate: {agg} != {commit(v, r)}")

    proofs = [_cp_or_prove(r_i[i], b[i], C_i[i]) for i in range(bits)]
    return {"bits": bits,
            "C_i": [_ser(c).hex() for c in C_i],
            "proofs": proofs}


def verify_range(C, proof):
    bits = proof["bits"]
    try:
        C_i = [_deser(bytes.fromhex(h)) for h in proof["C_i"]]
    except Exception:
        return False
    if len(C_i) != bits:
        return False
    agg = 1
    for i in range(bits):
        agg = agg * pow(C_i[i], 1 << i, P) % P
    if agg != C:
        return False
    for i in range(bits):
        if not _cp_or_verify(C_i[i], proof["proofs"][i]):
            return False
    return True


def proof_to_bytes(proof):
    import json
    return json.dumps(proof).encode()


def proof_from_bytes(b):
    import json
    return json.loads(b)
