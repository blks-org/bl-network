"""CLI for BLcoin devnet."""

import argparse
import json
from pathlib import Path

from .wallet import Wallet, Note
from .chain import Blockchain
from .shielded import create_deposit, create_shielded_transfer
from .transaction import WithdrawTx, TxInput


def _wp(d): return str(Path(d) / "wallet.json")
def _cp(d): return str(Path(d) / "chain.json")


def cmd_init(a):
    Path(a.datadir).mkdir(parents=True, exist_ok=True)
    if not Path(_cp(a.datadir)).exists():
        Blockchain().save(_cp(a.datadir))
        print(f"initialized {_cp(a.datadir)}")


def cmd_new_wallet(a):
    Path(a.datadir).mkdir(parents=True, exist_ok=True)
    w = Wallet.generate()
    w.save(_wp(a.datadir))
    print(f"address: {w.address}")


def cmd_address(a):
    print(Wallet.load(_wp(a.datadir)).address)


def cmd_faucet(a):
    c = Blockchain.load(_cp(a.datadir))
    w = Wallet.load(_wp(a.datadir))
    c.credit(w.spend.public_bytes(), a.value)
    c.save(_cp(a.datadir))
    print(f"public balance: {c.public_balance(w.spend.public_bytes())}")


def cmd_balance(a):
    w = Wallet.load(_wp(a.datadir))
    print(f"shielded: {w.balance()} BL   addr: {w.address}")


def cmd_deposit(a):
    c = Blockchain.load(_cp(a.datadir))
    w = Wallet.load(_wp(a.datadir))
    tx = create_deposit(w, w.address, a.value)
    c.submit_deposit(tx)
    plain = json.loads(w.view.decrypt_from(tx.ephemeral_pub, tx.encrypted_note,
                                            info=b"blcoin-deposit"))
    w.notes.append(Note(tx.commitment, tx.value, int(plain["blinding"], 16),
                         tx.ephemeral_pub, tx.hash))
    c.save(_cp(a.datadir)); w.save(_wp(a.datadir))
    print(f"deposited {a.value}. shielded: {w.balance()}")


def cmd_send(a):
    c = Blockchain.load(_cp(a.datadir))
    w = Wallet.load(_wp(a.datadir))
    tx = create_shielded_transfer(w, a.to, a.value, a.fee)
    c.submit_transfer(tx)
    c.save(_cp(a.datadir)); w.save(_wp(a.datadir))
    print(f"sent {a.value} (fee {a.fee}) tx: {tx.hash.hex()[:16]}...")


def cmd_withdraw(a):
    c = Blockchain.load(_cp(a.datadir))
    w = Wallet.load(_wp(a.datadir))
    note = w.select_notes(a.value)[0]
    if note.value != a.value:
        raise SystemExit("prototype: withdraw entire note only")
    nullifier = note.nullifier()
    tx = WithdrawTx(input=TxInput(note.commitment, nullifier,
                                   w.spend.public_bytes(), note.value,
                                   note.blinding, b""),
                    to_pub=w.spend.public_bytes(), value=a.value)
    tx.hash = tx.compute_hash()
    tx.input.signature = w.spend.sign(tx.hash + nullifier)
    c.submit_withdraw(tx)
    w.remove_notes([note])
    c.save(_cp(a.datadir)); w.save(_wp(a.datadir))
    print(f"withdrew {a.value}. public: {c.public_balance(w.spend.public_bytes())}")


def main(argv=None):
    ap = argparse.ArgumentParser(prog="blcoin")
    ap.add_argument("--datadir", default="./data")
    sp = ap.add_subparsers(dest="cmd", required=True)
    sp.add_parser("init").set_defaults(fn=cmd_init)
    sp.add_parser("new-wallet").set_defaults(fn=cmd_new_wallet)
    sp.add_parser("address").set_defaults(fn=cmd_address)
    p = sp.add_parser("faucet"); p.add_argument("--value", type=int, default=100); p.set_defaults(fn=cmd_faucet)
    sp.add_parser("balance").set_defaults(fn=cmd_balance)
    p = sp.add_parser("deposit"); p.add_argument("--value", type=int, required=True); p.set_defaults(fn=cmd_deposit)
    p = sp.add_parser("send"); p.add_argument("--to", required=True); p.add_argument("--value", type=int, required=True); p.add_argument("--fee", type=int, default=1); p.set_defaults(fn=cmd_send)
    p = sp.add_parser("withdraw"); p.add_argument("--value", type=int, required=True); p.set_defaults(fn=cmd_withdraw)
    args = ap.parse_args(argv)
    args.fn(args)


if __name__ == "__main__":
    main()