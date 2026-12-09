
"""Hybrid TxInput verifier: CLSAG if ring/clsag present, else Ed25519."""
from blcoin.clsag import (
    sign as clsag_sign, verify as clsag_verify,
    key_image, _ser_pt, _deser_pt)


class HybridInputVerifier:
    @staticmethod
    def verify_input(tx, inp, chain):
        if getattr(inp, "ring", None) and getattr(inp, "clsag", None):
            try:
                ring_pts = [_deser_pt(b) for b in inp.ring]
                sig = inp.clsag
                msg = tx.hash + inp.nullifier
                if not clsag_verify(ring_pts, sig, msg):
                    return False, "CLSAG verify failed"
                ki = sig["I"] if isinstance(sig["I"], bytes) else bytes.fromhex(sig["I"])
                if chain.pool.nullifiers and ki in chain.pool.nullifiers:
                    return False, "CLSAG double-spend: key image spent"
                return True, "ok-clsag"
            except Exception as e:
                return False, "CLSAG error: " + str(e)
        try:
            from blcoin.crypto import SigningKey
            owner = SigningKey.from_public_bytes(inp.owner_pub)
            if not owner.verify(tx.hash + inp.nullifier, inp.signature):
                return False, "Ed25519 verify failed"
            return True, "ok-ed25519"
        except Exception as e:
            return False, "Ed25519 error: " + str(e)


def make_clsag_input(wallet_secp_priv, ring_pubs, signer_idx, tx_hash, nullifier):
    msg = tx_hash + nullifier
    sig = clsag_sign(wallet_secp_priv, signer_idx, ring_pubs, msg)
    return {
        "ring": [_ser_pt(P) for P in ring_pubs],
        "key_image": _ser_pt(key_image(wallet_secp_priv, ring_pubs[signer_idx])),
        "clsag": sig,
    }
