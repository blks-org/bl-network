"""Уникальный BLM-адрес для BLcoin.

Формат: BLM + Base58(version(1) ‖ SHA256(spend_pub)[:20] ‖ SHA3(body)[:4])
Длина: 3 + 28 = 31 символ. Никогда не совпадёт с BTC/TON/ETH/XMR.
"""

import hashlib

B58 = "123456789ABCDEFGHJKLMNPQRSTUVWXYZabcdefghijkmnopqrstuvwxyz"
PREFIX = "BLM"
VERSION_MAIN = 0x42
VERSION_TEST = 0x43


def _b58encode(data: bytes) -> str:
    n = int.from_bytes(data, "big")
    out = ""
    while n > 0:
        n, r = divmod(n, 58)
        out = B58[r] + out
    pad = len(data) - len(data.lstrip(b"\x00"))
    return "1" * pad + out


def _b58decode(s: str) -> bytes:
    n = 0
    for c in s:
        if c not in B58:
            raise ValueError(f"invalid base58 char: {c}")
        n = n * 58 + B58.index(c)
    body = n.to_bytes((n.bit_length() + 7) // 8, "big") if n else b""
    pad = len(s) - len(s.lstrip("1"))
    return b"\x00" * pad + body


def encode_address(spend_pub: bytes, testnet: bool = False) -> str:
    """BLM-адрес из spend_pub (32 байта)."""
    if len(spend_pub) != 32:
        raise ValueError("spend_pub must be 32 bytes")
    version = VERSION_TEST if testnet else VERSION_MAIN
    body = bytes([version]) + hashlib.sha256(spend_pub).digest()[:20]
    checksum = hashlib.sha3_256(body).digest()[:4]
    return PREFIX + _b58encode(body + checksum)


def decode_address(addr: str) -> dict:
    """Валидация и разбор BLM-адреса."""
    if not addr.startswith(PREFIX):
        raise ValueError(f"expected prefix {PREFIX}")
    raw = _b58decode(addr[len(PREFIX):])
    if len(raw) != 25:
        raise ValueError(f"bad length: {len(raw)} (expected 25)")
    body, checksum = raw[:21], raw[21:]
    if hashlib.sha3_256(body).digest()[:4] != checksum:
        raise ValueError("checksum mismatch")
    version = body[0]
    if version not in (VERSION_MAIN, VERSION_TEST):
        raise ValueError(f"unknown version {version:#x}")
    return {
        "version": version,
        "testnet": version == VERSION_TEST,
        "spend_hash": body[1:21].hex(),
    }


def verify_address(addr: str) -> bool:
    try:
        decode_address(addr)
        return True
    except ValueError:
        return False


if __name__ == "__main__":
    import os
    pub = os.urandom(32)
    addr = encode_address(pub)
    print(f"Address: {addr}")
    print(f"Length:  {len(addr)} chars")
    print(f"Decoded: {decode_address(addr)}")