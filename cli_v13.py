"""Unified CLI для BLcoin.

Команды:
    status       — краткий статус
    info         — подробно
    doctor       — диагностика
    init         — genesis + wallet
    demo         — запустить demo.py
    send <to> <amt>   — shielded transfer
    stake <amt>  — stake BL
    validators   — PoS валидаторы
    bft-demo     — демо BFT
    node         — P2P нода
    explorer     — explorer
"""
import argparse
import json
import sys
from pathlib import Path


def _find_chain():
    """Ищет chain.json в data/ и demo_data/, возвращает (path, height)."""
    from blcoin.chain import Blockchain
    best_path = None
    best_height = -1
    for p in ("data/chain.json", "demo_data/chain.json"):
        if not Path(p).exists():
            continue
        try:
            c = Blockchain.load(p)
            h = c.height()
            if h > best_height:
                best_path, best_height = p, h
        except Exception:
            pass
    return best_path, best_height


def cmd_status(args):
    from blcoin.wallet_v11 import BCWallet
    from blcoin.genesis import load_genesis

    w = BCWallet.load_or_create()
    gen = load_genesis() or {}
    best_path, best_height = _find_chain()

    print("=" * 55)
    print("  BLcoin status")
    print("=" * 55)
    print(f"  wallet:  {w.address[:32]}...")
    print(f"  utxo:    {w.utxo_balance()} BL")
    print(f"  shielded:{w.shielded_balance()} BL")
    print(f"  staked:  {w.stake} BL")
    print(f"  rewards: {w.rewards} BL")
    if best_path:
        print(f"  chain:   height={best_height} ({best_path})")
    else:
        print(f"  chain:   not found (run `python -m blcoin.cli_v13 init`)")
    if gen:
        print(f"  genesis: premine={gen.get('premine', 0)} BL")
        print(f"  validators: {len(gen.get('validators', []))}")


def cmd_info(args):
    from blcoin.wallet_v11 import BCWallet
    from blcoin.genesis import load_genesis
    from blcoin.chain import Blockchain

    w = BCWallet.load_or_create()
    gen = load_genesis() or {}
    best_path, best_height = _find_chain()

    print("=" * 55)
    print("  BLcoin info (detailed)")
    print("=" * 55)
    print(f"  Wallet:")
    print(f"    address:   {w.address}")
    print(f"    utxo:      {len(w.utxos)} coins, {w.utxo_balance()} BL")
    print(f"    shielded:  {len(w.shielded.notes)} notes, {w.shielded_balance()} BL")
    print(f"    staked:    {w.stake} BL")
    print(f"    rewards:   {w.rewards} BL")
    print(f"    total:     {w.total_balance()} BL")

    print(f"  Chain:")
    if best_path:
        try:
            c = Blockchain.load(best_path)
            print(f"    file:      {best_path}")
            print(f"    height:    {c.height()}")
            print(f"    blocks:    {len(c.blocks)}")
            if c.blocks:
                print(f"    head:      {c.blocks[-1].hash.hex()[:32]}...")
        except Exception as e:
            print(f"    error:     {e}")
    else:
        print(f"    not found")

    print(f"  Genesis:")
    if gen:
        print(f"    foundation: {gen.get('foundation', '?')}")
        print(f"    premine:    {gen.get('premine', 0)} BL")
        print(f"    validators: {len(gen.get('validators', []))}")
        print(f"    stake each: {gen.get('initial_stake', 0)} BL")


def cmd_doctor(args):
    print("=" * 55)
    print("  BLcoin doctor")
    print("=" * 55)
    issues = []

    # 1. Deps
    try:
        import cryptography
        print(f"  ✓ cryptography {cryptography.__version__}")
    except ImportError:
        print(f"  ✗ cryptography missing")
        issues.append("pip install cryptography")

    # 2. Chain
    best_path, best_height = _find_chain()
    if best_path:
        print(f"  ✓ chain: {best_path} ({best_height} blocks)")
    else:
        print(f"  ✗ chain: not found")
        issues.append("python -m blcoin.cli_v13 init")

    # 3. Genesis
    from blcoin.genesis import load_genesis
    gen = load_genesis()
    if gen:
        print(f"  ✓ genesis: {gen['premine']} BL premine, "
              f"{len(gen['validators'])} validators")
    else:
        print(f"  ✗ genesis: not found")
        issues.append("python -m blcoin.cli_v13 init")

    # 4. Wallet
    try:
        from blcoin.wallet_v11 import BCWallet
        w = BCWallet.load_or_create()
        bal = w.total_balance()
        print(f"  ✓ wallet: {w.address[:24]}... ({bal} BL)")
        if bal == 0:
            print(f"  ! wallet balance 0 — run `python -m blcoin.cli_v13 demo`")
    except Exception as e:
        print(f"  ✗ wallet: {e}")
        issues.append(f"delete data/wallet_v11.json: {e}")

    # 5. Tests
    import subprocess
    r = subprocess.run(
        [sys.executable, "-m", "pytest", "-q", "tests/",
         "--tb=no", "-p", "no:cacheprovider"],
        cwd=".", capture_output=True, text=True)
    if r.returncode == 0:
        last = [l for l in r.stdout.strip().split("\n") if l][-1]
        print(f"  ✓ tests: {last}")
    else:
        print(f"  ✗ tests failed")
        issues.append("python -m pytest tests/")

    print()
    if issues:
        print(f"  {len(issues)} issues found:")
        for i in issues:
            print(f"    • {i}")
        sys.exit(1)
    else:
        print("  All checks passed.")


def cmd_init(args):
    from blcoin.genesis import ensure_genesis
    from blcoin.wallet_v11 import BCWallet
    from blcoin.chain import Blockchain

    Path("data").mkdir(exist_ok=True)
    cp = Path("data/chain.json")
    if not cp.exists() or cp.stat().st_size < 10:
        try:
            chain = Blockchain()
            chain.save(str(cp))
        except Exception as e:
            print(f"chain init: {e}")

    gen = ensure_genesis()
    print(f"genesis: premine={gen['premine']} BL, "
          f"validators={len(gen['validators'])}")

    w = BCWallet.load_or_create()
    print(f"wallet: {w.address}")


def cmd_demo(args):
    import subprocess
    r = subprocess.run([sys.executable, "demo.py"])
    sys.exit(r.returncode)


def cmd_send(args):
    from blcoin.wallet_v11 import BCWallet
    w = BCWallet.load_or_create()
    try:
        r = w.shielded_send(args.to, args.amount, fee=0)
        print(f"sent: {r['amount']} BL → {args.to[:16]}...")
        print(f"change: {r['change']} BL")
    except Exception as e:
        print(f"[error] {e}")
        sys.exit(1)


def cmd_stake(args):
    from blcoin.wallet_v11 import BCWallet
    w = BCWallet.load_or_create()
    try:
        r = w.stake_bl(args.amount)
        print(f"staked: {r['staked']} BL")
        print(f"total:  {r['total_stake']} BL")
    except Exception as e:
        print(f"[error] {e}")
        sys.exit(1)


def cmd_validators(args):
    from blcoin.genesis import load_genesis
    gen = load_genesis()
    if not gen:
        print("[error] no genesis — run `python -m blcoin.cli_v13 init`")
        return
    print(f"Validators ({len(gen['validators'])}):")
    for i, v in enumerate(gen["validators"], 1):
        print(f"  {i}. {v} — stake {gen['initial_stake']} BL")


def cmd_bft_demo(args):
    from blcoin.bft import BFTConsensus
    bft = BFTConsensus({"v1": 1, "v2": 1, "v3": 1})
    block = b"\xaa" * 32
    print("BFT demo:")
    for v in ("v1", "v2", "v3"):
        ok, _ = bft.prevote(v, 0, 0, block)
        print(f"  prevote {v}: {ok}")
    for v in ("v1", "v2", "v3"):
        ok, _ = bft.precommit(v, 0, 0, block)
        print(f"  precommit {v}: {ok}")
    committed = bft.try_commit(0, 0, block)
    print(f"  commit: {committed}")
    print(f"  stats: {bft.stats()}")


def cmd_node(args):
    from blcoin.node import Node
    import time
    n = Node("data/chain.json", p2p_port=9333, rpc_port=9332, miner=False)
    n.start()
    print("[node] running on :9333. Ctrl+C to stop")
    try:
        time.sleep(3600)
    except KeyboardInterrupt:
        n.stop()


def cmd_explorer(args):
    import subprocess
    subprocess.run([sys.executable, "unified_explorer.py"])


def main(argv=None):
    ap = argparse.ArgumentParser(prog="blcoin")
    sub = ap.add_subparsers(dest="cmd")

    sub.add_parser("status").set_defaults(func=cmd_status)
    sub.add_parser("info").set_defaults(func=cmd_info)
    sub.add_parser("doctor").set_defaults(func=cmd_doctor)
    sub.add_parser("init").set_defaults(func=cmd_init)
    sub.add_parser("demo").set_defaults(func=cmd_demo)

    p = sub.add_parser("send"); p.set_defaults(func=cmd_send)
    p.add_argument("to"); p.add_argument("amount", type=int)

    p = sub.add_parser("stake"); p.set_defaults(func=cmd_stake)
    p.add_argument("amount", type=int)

    sub.add_parser("validators").set_defaults(func=cmd_validators)
    sub.add_parser("bft-demo").set_defaults(func=cmd_bft_demo)
    sub.add_parser("node").set_defaults(func=cmd_node)
    sub.add_parser("explorer").set_defaults(func=cmd_explorer)

    args = ap.parse_args(argv)
    if not args.cmd:
        ap.print_help()
        sys.exit(1)
    args.func(args)


if __name__ == "__main__":
    main()
