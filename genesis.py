"""Genesis: pre-mine + validators + airdrop (метаданные, не блоки)."""
import hashlib
import json
import time
from pathlib import Path


PREMINE_AMOUNT = 1_000_000
AIRDROP_PER_VALIDATOR = 100
INITIAL_STAKE = 10_000


def create_genesis(foundation_addr: str = "BL_FOUNDATION_0000",
                   validators: list = None) -> dict:
    """Создаёт genesis.json (метаданные). Перезаписывает если нет."""
    validators = validators or [
        "BL_VALIDATOR_0001",
        "BL_VALIDATOR_0002",
        "BL_VALIDATOR_0003",
    ]
    info = {
        "foundation": foundation_addr,
        "premine": PREMINE_AMOUNT,
        "airdrop": {v: AIRDROP_PER_VALIDATOR for v in validators},
        "validators": list(validators),
        "initial_stake": INITIAL_STAKE,
        "timestamp": int(time.time()),
        "chain_premine_utxo": {
            "tx_hash": hashlib.sha3_256(b"premine").hexdigest(),
            "idx": 0,
            "value": PREMINE_AMOUNT,
            "owner": foundation_addr,
        },
    }
    gp = Path("data/genesis.json")
    gp.parent.mkdir(exist_ok=True)
    gp.write_text(json.dumps(info, indent=2), encoding="utf-8")
    return info


def load_genesis() -> dict | None:
    gp = Path("data/genesis.json")
    if not gp.exists():
        return None
    try:
        return json.loads(gp.read_text(encoding="utf-8"))
    except Exception:
        return None


def ensure_genesis() -> dict:
    """Idempotent: возвращает существующий или создаёт новый."""
    existing = load_genesis()
    if existing:
        return existing
    return create_genesis()
