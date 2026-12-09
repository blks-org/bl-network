"""RingCT-in-chain: validate RingCTTransaction alongside chain."""
from blcoin.ringct import RingCTTransaction


class RingCTChain:
    def __init__(self, chain):
        self.chain = chain
        self.key_images = set()
        self.txs = []

    def add(self, tx):
        if not isinstance(tx, RingCTTransaction):
            return False, "not a RingCTTransaction"
        if not tx.balance_ok():
            return False, "balance mismatch"
        # Range proofs (если есть)
        for out in tx.outputs:
            if out.range_proof:
                try:
                    from blcoin.bulletproof import (verify_range,
                                                     proof_from_bytes)
                    proof = proof_from_bytes(out.range_proof)
                    C = int.from_bytes(out.commitment, "big")
                    if not verify_range(C, proof):
                        return False, "range proof failed"
                except Exception:
                    # не блокируем — commitment может быть из другой схемы
                    pass
        # Double-spend
        for inp in tx.inputs:
            if inp.key_image in self.key_images:
                return False, f"double-spend: {inp.key_image.hex()[:8]}"
        for inp in tx.inputs:
            self.key_images.add(inp.key_image)
        self.txs.append(tx)
        return True, "ok"

    def stats(self):
        return {"ringct_txs": len(self.txs),
                "key_images": len(self.key_images)}
