"""Selective disclosure / view-key compliance.

View-ключ раскрывает:
  * входящие ноты держателя (через encrypted_note);
  * исходящие ноты держателя (через disclosure).
"""

import json
from .crypto import sha3, EncryptionKey
from .wallet import Wallet, Note


def export_view_key(wallet: Wallet) -> bytes:
    """Экспорт view-ключа аудитору.

    Продакшн: scoped-деривация HKDF(view_priv, "outgoing", epoch)
    для разграничения входящих/исходящих и временных окон.
    """
    return wallet.view.private_bytes()


def decrypt_tx_with_view_key(view_priv: bytes, tx_dict: dict) -> list:
    """Расшифровать все outputs, доступные этому view-ключу.

    Для каждого output сначала пробуем disclosure (исходящая копия
    отправителя), затем encrypted_note (входящая нота / сдача).
    """
    view = EncryptionKey.from_bytes(view_priv)
    out = []
    for idx, o in enumerate(tx_dict["outputs"]):
        eph = bytes.fromhex(o["ephemeral_pub"])

        # 1) outgoing: disclosure, если присутствует
        disc_hex = o.get("disclosure") or ""
        if disc_hex:
            try:
                plain = view.decrypt_from(
                    eph, bytes.fromhex(disc_hex), info=b"blcoin-outgoing"
                )
                info = json.loads(plain)
                out.append({
                    "output_index": idx,
                    "value": int(info["value"]),
                    "owner_spend_pub": info["owner_spend_pub"],
                    "source": "outgoing",
                })
                continue
            except Exception:
                pass  # не наша disclosure — идём ко второму пути

        # 2) incoming / change: encrypted_note
        try:
            plain = view.decrypt_from(
                eph, bytes.fromhex(o["encrypted_note"]), info=b"blcoin-note"
            )
        except Exception:
            continue
        info = json.loads(plain)
        out.append({
            "output_index": idx,
            "value": int(info["value"]),
            "owner_spend_pub": info["owner_spend_pub"],
            "source": "incoming",
        })
    return out


def prove_ownership_for_disclosure(wallet: Wallet, note: Note) -> dict:
    """Минимальное раскрытие: подписанное заявление о владении нотой."""
    statement = json.dumps({
        "commitment": note.commitment.hex(),
        "value": note.value,
        "spend_pub": wallet.spend.public_bytes().hex(),
    }, sort_keys=True).encode()
    return {"statement": statement.decode(),
            "signature": wallet.spend.sign(sha3(b"disclosure", statement)).hex()}