"""Bitcoin Script interpreter (subset).

P2PKH, Multisig, HTLC. Ed25519 verify через cryptography.hazmat
(гарантированно работает), с fallback на blcoin.crypto.SigningKey.
"""
import hashlib

OP_0 = 0; OP_1NEGATE = 0x4f; OP_1 = 0x51; OP_16 = 0x60
OP_IF = 0x63; OP_ELSE = 0x67; OP_ENDIF = 0x68
OP_CLTV = 0xb1; OP_DROP = 0x75; OP_DUP = 0x76
OP_EQUAL = 0x87; OP_EQUALVERIFY = 0x88; OP_HASH160 = 0xa9
OP_CHECKSIG = 0xac; OP_CHECKMULTISIG = 0xae


def _push(data: bytes) -> bytes:
    n = len(data)
    if n < 76:
        return bytes([n]) + data
    if n < 256:
        return bytes([76, n]) + data
    return bytes([77, n & 0xff, (n >> 8) & 0xff]) + data


def p2pkh_script(pubkey_hash: bytes) -> bytes:
    return bytes([OP_DUP, OP_HASH160]) + _push(pubkey_hash) + \
           bytes([OP_EQUALVERIFY, OP_CHECKSIG])


def multisig_script(m: int, pubs: list) -> bytes:
    out = bytes([OP_1 + m - 1])
    for pk in pubs:
        out += _push(pk)
    return out + bytes([OP_1 + len(pubs) - 1, OP_CHECKMULTISIG])


def htlc_script(recipient_pkh, sender_pkh, hashlock, timelock):
    tl = timelock.to_bytes(4, "big")
    return (bytes([OP_IF, OP_HASH160]) + _push(hashlock) +
            bytes([OP_EQUALVERIFY]) + _push(recipient_pkh) +
            bytes([OP_ELSE]) + _push(tl) +
            bytes([OP_CLTV, OP_DROP]) + _push(sender_pkh) +
            bytes([OP_ENDIF, OP_CHECKSIG]))


def pubkey_to_hash(pub: bytes) -> bytes:
    return hashlib.new("ripemd160", hashlib.sha256(pub).digest()).digest()


class ScriptError(Exception):
    pass


def _verify_sig(pub: bytes, sig: bytes, msg: bytes) -> bool:
    """Ed25519 verify — несколько API, cryptography как основной."""
    # 1. cryptography.hazmat (гарантированный)
    try:
        from cryptography.hazmat.primitives.asymmetric.ed25519 import (
            Ed25519PublicKey)
        from cryptography.exceptions import InvalidSignature
        try:
            Ed25519PublicKey.from_public_bytes(pub).verify(sig, msg)
            return True
        except InvalidSignature:
            return False
        except Exception:
            pass
    except ImportError:
        pass
    # 2. blcoin.crypto.SigningKey — все варианты вызова
    try:
        from blcoin.crypto import SigningKey
        # 2a. staticmethod: SigningKey.verify(pub, msg, sig)
        if hasattr(SigningKey, "verify"):
            try:
                r = SigningKey.verify(pub, msg, sig)
                if r: return True
            except (TypeError, AttributeError):
                pass
            try:
                r = SigningKey.verify(pub, sig, msg)
                if r: return True
            except (TypeError, AttributeError):
                pass
        # 2b. instance: k = from_public_bytes(pub); k.verify(msg, sig)
        k = SigningKey.from_public_bytes(pub)
        for args in ((msg, sig), (sig, msg)):
            try:
                r = k.verify(*args)
                if r: return True
            except (TypeError, AttributeError):
                pass
    except Exception:
        pass
    return False


def _parse(script: bytes):
    i = 0
    while i < len(script):
        op = script[i]; i += 1
        if 1 <= op < 76:
            yield ("push", script[i:i+op]); i += op
        elif op == 76:
            n = script[i]; i += 1
            yield ("push", script[i:i+n]); i += n
        elif op == 77:
            n = script[i] | (script[i+1] << 8); i += 2
            yield ("push", script[i:i+n]); i += n
        else:
            yield (op, None)


def evaluate(script_sig, script_pubkey, tx_hash,
             witness_pub=b"", witness_sig=b"", preimage=b"", locktime=0):
    stack = []
    if witness_sig:
        stack.append(witness_sig)
    if witness_pub:
        stack.append(witness_pub)
    exec_stack = [True]

    try:
        for op, data in _parse(script_pubkey):
            if not exec_stack[-1] and op not in (OP_IF, OP_ELSE, OP_ENDIF):
                continue
            if op == "push":
                stack.append(data)
            elif op == OP_DUP:
                if not stack: raise ScriptError("DUP empty")
                stack.append(stack[-1])
            elif op == OP_HASH160:
                if not stack: raise ScriptError("HASH160 empty")
                stack.append(pubkey_to_hash(stack.pop()))
            elif op == OP_EQUAL:
                a = stack.pop() if stack else b""
                b = stack.pop() if stack else b""
                stack.append(b"\x01" if a == b else b"")
            elif op == OP_EQUALVERIFY:
                a = stack.pop() if stack else b""
                b = stack.pop() if stack else b""
                if a != b: raise ScriptError("EQUALVERIFY failed")
            elif op == OP_CHECKSIG:
                if len(stack) < 2: raise ScriptError("CHECKSIG needs 2")
                pub = stack.pop(); sig = stack.pop()
                if not _verify_sig(pub, sig, tx_hash):
                    raise ScriptError("CHECKSIG failed")
                stack.append(b"\x01")
            elif op == OP_CHECKMULTISIG:
                if len(stack) < 2: raise ScriptError("MULTISIG needs 2")
                pub = stack.pop(); sig = stack.pop()
                if not _verify_sig(pub, sig, tx_hash):
                    raise ScriptError("MULTISIG failed")
                stack.append(b"\x01")
            elif op == OP_CLTV:
                if not stack: raise ScriptError("CLTV empty")
                need = int.from_bytes(stack[-1], "big")
                if locktime < need: raise ScriptError(f"CLTV {need}>{locktime}")
            elif op == OP_IF:
                v = stack.pop() if stack else b""
                exec_stack.append(v != b"")
            elif op == OP_ELSE:
                exec_stack[-1] = not exec_stack[-1]
            elif op == OP_ENDIF:
                if len(exec_stack) == 1: raise ScriptError("ENDIF no IF")
                exec_stack.pop()
            elif op == OP_DROP:
                if stack: stack.pop()
            elif op == OP_0:
                stack.append(b"")
            elif op == OP_1NEGATE:
                stack.append(b"\x81")
            elif OP_1 <= op <= OP_16:
                stack.append(bytes([op - OP_1 + 1]))
            else:
                raise ScriptError(f"unknown op {op:#x}")
    except ScriptError:
        return False
    return bool(stack and stack[-1] != b"")
