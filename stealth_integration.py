
"""Stealth transfers: unlinkable outputs via view-key-derived stealth."""
import json, time
from cryptography.hazmat.primitives.asymmetric.x25519 import (
    X25519PrivateKey, X25519PublicKey)
from cryptography.hazmat.primitives import serialization

from .crypto import sha3, pedersen_commit, random_scalar, EncryptionKey, _N
from .wallet import Wallet, Note
from .transaction import TxInput, TxOutput, ShieldedTx


def _raw_pub(priv):
    return priv.public_key().public_bytes(
        serialization.Encoding.Raw, serialization.PublicFormat.Raw)


def _payload_stealth(value, blinding, stealth_pub, eph_stealth_pub):
    return json.dumps({
        "value": value, "blinding": hex(blinding),
        "owner_spend_pub": stealth_pub.hex(),
        "eph_stealth_pub": eph_stealth_pub.hex(),
    }, sort_keys=True).encode()


def create_shielded_transfer_stealth(wallet, to_addr, value, fee):
    to_spend, to_view = Wallet.parse_address(to_addr)
    notes = wallet.select_notes(value + fee)
    total = sum(n.value for n in notes)
    change = total - value - fee
    if change < 0:
        raise ValueError("insufficient notes")
    r_in = sum(n.blinding for n in notes) % _N
    inputs = [
        TxInput(commitment=n.commitment, nullifier=n.nullifier(),
                owner_pub=wallet.spend.public_bytes(),
                value=n.value, blinding=n.blinding, signature=b"")
        for n in notes
    ]
    if change > 0:
        r_recv = random_scalar()
        r_change = (r_in - r_recv) % _N
    else:
        r_recv = r_in
        r_change = 0

    eph_x = X25519PrivateKey.generate()
    eph_x_pub = _raw_pub(eph_x)
    shared = eph_x.exchange(X25519PublicKey.from_public_bytes(to_view))
    stealth_pub = sha3(b"stealth", shared, to_spend)

    eph_enc = EncryptionKey.generate()
    eph_enc_pub = eph_enc.public_bytes()
    payload = _payload_stealth(value, r_recv, stealth_pub, eph_x_pub)
    ct = eph_enc.encrypt_for(to_view, payload, info=b"blcoin-note")
    recv_commit = pedersen_commit(value, r_recv)
    outputs = [TxOutput(commitment=recv_commit,
                        ephemeral_pub=eph_enc_pub,
                        encrypted_note=ct)]

    if change > 0:
        eph_ch = EncryptionKey.generate()
        ch_payload = json.dumps({
            "value": change, "blinding": hex(r_change),
            "owner_spend_pub": wallet.spend.public_bytes().hex(),
        }, sort_keys=True).encode()
        ch_ct = eph_ch.encrypt_for(wallet.view.public_bytes(),
                                   ch_payload, info=b"blcoin-note")
        ch_commit = pedersen_commit(change, r_change)
        outputs.append(TxOutput(commitment=ch_commit,
                                ephemeral_pub=eph_ch.public_bytes(),
                                encrypted_note=ch_ct))

    tx = ShieldedTx(inputs=inputs, outputs=outputs, fee=fee,
                    timestamp=int(time.time()))
    tx.hash = tx.compute_hash()
    for i in tx.inputs:
        i.signature = wallet.spend.sign(tx.hash + i.nullifier)
    if change > 0:
        wallet.notes.append(Note(
            commitment=outputs[1].commitment, value=change,
            blinding=r_change, ephemeral_pub=outputs[1].ephemeral_pub,
            tx_hash=tx.hash,
        ))
    wallet.remove_notes(notes)
    return tx


def scan_outputs_for_wallet_stealth(wallet, outputs, tx_hash):
    known = {n.commitment for n in wallet.notes}
    added = 0
    for out in outputs:
        if out.commitment in known:
            continue
        try:
            plain = wallet.view.decrypt_from(
                out.ephemeral_pub, out.encrypted_note, info=b"blcoin-note")
        except Exception:
            continue
        info = json.loads(plain)
        owner_pub = bytes.fromhex(info["owner_spend_pub"])

        if owner_pub != wallet.spend.public_bytes():
            eph_hex = info.get("eph_stealth_pub")
            if not eph_hex:
                continue
            try:
                x_priv = X25519PrivateKey.from_private_bytes(
                    wallet.view.private_bytes())
                shared = x_priv.exchange(
                    X25519PublicKey.from_public_bytes(bytes.fromhex(eph_hex)))
                expected = sha3(b"stealth", shared,
                                wallet.spend.public_bytes())
                if expected != owner_pub:
                    continue
            except Exception:
                pass

        wallet.notes.append(Note(
            commitment=out.commitment, value=int(info["value"]),
            blinding=int(info["blinding"], 16),
            ephemeral_pub=out.ephemeral_pub, tx_hash=tx_hash,
        ))
        added += 1
    return added
