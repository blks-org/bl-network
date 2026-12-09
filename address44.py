"""44-char Base58 address. Structure: version(1) | payload_hash(27) | checksum(4) = 32 bytes."""
import hashlib, struct

B58 = "123456789ABCDEFGHJKLMNPQRSTUVWXYZabcdefghijkmnopqrstuvwxyz"
VERSION_MAIN, VERSION_TEST = 0x42, 0x43
ADDR_LEN = 44

def _b58e(data):
    n = int.from_bytes(data, "big"); e = ""
    while n > 0:
        n, r = divmod(n, 58); e = B58[r] + e
    pad = len(data) - len(data.lstrip(b"\x00"))
    return B58[0] * pad + e

def _b58d(s):
    n = 0
    for c in s: n = n * 58 + B58.index(c)
    body = n.to_bytes((n.bit_length() + 7) // 8, "big") if n else b""
    pad = len(s) - len(s.lstrip(B58[0]))
    return b"\x00" * pad + body

def encode_address(spend_pub, view_pub, subaddr_index=0, testnet=False):
    if len(spend_pub) != 32 or len(view_pub) != 32:
        raise ValueError("keys must be 32 bytes")
    v = VERSION_TEST if testnet else VERSION_MAIN
    sub = struct.pack(">I", subaddr_index & 0xFFFFFFFF)
    payload = hashlib.sha256(spend_pub + view_pub + sub).digest()[:27]
    body = bytes([v]) + payload
    cs = hashlib.sha3_256(body).digest()[:4]
    addr = _b58e(body + cs)
    if len(addr) != ADDR_LEN:
        raise ValueError(f"unexpected length: {len(addr)}")
    return addr

def decode_address(addr):
    if len(addr) != ADDR_LEN:
        raise ValueError(f"must be {ADDR_LEN} chars, got {len(addr)}")
    raw = _b58d(addr)
    if len(raw) != 32: raise ValueError("decode length mismatch")
    body, cs = raw[:28], raw[28:]
    if hashlib.sha3_256(body).digest()[:4] != cs:
        raise ValueError("checksum mismatch")
    v = body[0]
    if v not in (VERSION_MAIN, VERSION_TEST):
        raise ValueError(f"unknown version {v:#x}")
    return {"version": v, "testnet": v == VERSION_TEST,
            "payload_hash": body[1:28].hex()}

def verify_subaddress(spend_pub, view_pub, subaddr_index, addr):
    try: return encode_address(spend_pub, view_pub, subaddr_index) == addr
    except ValueError: return False
