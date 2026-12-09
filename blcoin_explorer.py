"""blcoin_explorer.py — BLcoin Explorer + некастодиальный кошелёк.

Запуск:
    python blcoin_explorer.py

Что работает:
    • Create / Import / Export wallet (Ed25519 + X25519 в браузере)
    • Faucet: +100 BL на публичный баланс
    • Deposit: public → shielded (2 раунда, подпись Ed25519)
    • Transfer: shielded → shielded (1 раунд, подпись Ed25519)
    • Withdraw: shielded → public (1 раунд, подпись Ed25519)
    • Explorer: blocks, txs, pool, validators, anchors
    • Автосохранение chain.json после каждой операции

Браузер: Chrome 113+ / Firefox 129+ / Safari 17+ (Ed25519 + X25519 в Web Crypto).
"""
import argparse, json, threading, time, webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlparse, unquote

PORT = 8080
RELOAD_SEC = 2.0

STATE = {
    "chain": None, "chain_path": None,
    "last_mtime": 0.0, "last_reload": 0.0,
    "started_at": 0, "lock": threading.Lock(),
    "pending_deposits": {},
}


# ─── Bootstrap ───────────────────────────────────────────────
def _find_chain():
    from blcoin.chain import Blockchain
    for p in ("data/chain.json", "demo_data/chain.json"):
        if Path(p).exists():
            try:
                return p, Blockchain.load(p)
            except Exception as e:
                print(f"[explorer] {p} failed: {e}")
    return None, None


def bootstrap():
    STATE["started_at"] = int(time.time())
    path, chain = _find_chain()
    if path:
        STATE["chain_path"] = path
        STATE["chain"] = chain
        STATE["last_mtime"] = Path(path).stat().st_mtime
        print(f"[explorer] chain: {path} ({chain.height()} blocks)")
    else:
        from blcoin.chain import Blockchain
        Path("data").mkdir(exist_ok=True)
        STATE["chain_path"] = "data/chain.json"
        STATE["chain"] = Blockchain()
        STATE["chain"].save(STATE["chain_path"])
        STATE["last_mtime"] = Path(STATE["chain_path"]).stat().st_mtime
        print(f"[explorer] created new chain at {STATE['chain_path']}")


def _maybe_reload():
    now = time.time()
    if now - STATE["last_reload"] < RELOAD_SEC:
        return
    with STATE["lock"]:
        STATE["last_reload"] = now
        path = STATE["chain_path"]
        if not path or not Path(path).exists():
            return
        try:
            m = Path(path).stat().st_mtime
            if m > STATE["last_mtime"]:
                from blcoin.chain import Blockchain
                STATE["chain"] = Blockchain.load(path)
                STATE["last_mtime"] = m
        except Exception as e:
            print(f"[explorer] reload: {e}")


def _persist():
    if STATE["chain_path"] and STATE["chain"]:
        try:
            STATE["chain"].save(STATE["chain_path"])
            STATE["last_mtime"] = Path(STATE["chain_path"]).stat().st_mtime
        except Exception as e:
            print(f"[explorer] save: {e}")


# ─── Helpers ─────────────────────────────────────────────────
def js(o):
    if isinstance(o, bytes):
        return o.hex()
    if hasattr(o, "to_dict"):
        return o.to_dict()
    return str(o)


def _tx_count(b):
    return (len(getattr(b, "deposits", []))
            + len(getattr(b, "transfers", []))
            + len(getattr(b, "withdrawals", [])))


# ─── API: stats / blocks / txs / address / pool ─────────────
def api_stats():
    _maybe_reload()
    c = STATE["chain"]
    if not c:
        return {"height": 0, "blocks": 0, "txs": 0, "pool": 0,
                "nullifiers": 0, "balances": 0, "anchors": 0,
                "hybrid_root": "", "uptime": 0}
    pool = getattr(c, "pool", None)
    anchor = getattr(c, "anchor", None)
    return {
        "height": c.height(), "blocks": len(c.blocks),
        "txs": sum(_tx_count(b) for b in c.blocks),
        "pool": len(pool.commitments) if pool else 0,
        "nullifiers": len(pool.nullifiers) if pool else 0,
        "balances": len(getattr(c, "public_balances", {})),
        "anchors": len(anchor.anchors) if anchor else 0,
        "hybrid_root": c.state_root().hex(),
        "uptime": int(time.time()) - STATE["started_at"],
    }


def api_blocks():
    _maybe_reload()
    c = STATE["chain"]
    if not c:
        return {"blocks": []}
    return {"blocks": [{"height": b.height, "hash": b.hash.hex(),
                        "prev_hash": b.prev_hash.hex() if b.prev_hash else "",
                        "timestamp": b.timestamp, "tx_count": _tx_count(b)}
                       for b in reversed(c.blocks[-100:])]}


def api_block(h):
    _maybe_reload()
    c = STATE["chain"]
    if not c or h < 0 or h >= len(c.blocks):
        return {"error": "not found"}
    b = c.blocks[h]
    return {"height": b.height, "hash": b.hash.hex(),
            "prev_hash": b.prev_hash.hex() if b.prev_hash else "",
            "timestamp": b.timestamp, "nonce": b.nonce,
            "deposits": [d.to_dict() for d in getattr(b, "deposits", [])],
            "transfers": [t.to_dict() for t in getattr(b, "transfers", [])],
            "withdrawals": [w.to_dict() for w in getattr(b, "withdrawals", [])]}


def api_txs():
    _maybe_reload()
    c = STATE["chain"]
    if not c:
        return {"txs": []}
    out = []
    for b in reversed(c.blocks[-50:]):
        for d in getattr(b, "deposits", []):
            out.append({"kind": "deposit", "hash": d.hash.hex(), "block": b.height,
                        "value": d.value, "timestamp": b.timestamp})
        for t in getattr(b, "transfers", []):
            out.append({"kind": "transfer", "hash": t.hash.hex(), "block": b.height,
                        "fee": t.fee, "inputs": len(getattr(t, "inputs", [])),
                        "outputs": len(getattr(t, "outputs", [])),
                        "timestamp": b.timestamp})
        for w in getattr(b, "withdrawals", []):
            out.append({"kind": "withdraw", "hash": w.hash.hex(), "block": b.height,
                        "value": w.value, "timestamp": b.timestamp})
    return {"txs": out[:200]}


def api_tx(tx_hash):
    _maybe_reload()
    c = STATE["chain"]
    if not c:
        return {"error": "no chain"}
    try:
        h = bytes.fromhex(tx_hash)
    except ValueError:
        return {"error": "bad hash"}
    for b in reversed(c.blocks):
        for d in getattr(b, "deposits", []):
            if d.hash == h:
                return {"kind": "deposit", "block": b.height,
                        "timestamp": b.timestamp, **d.to_dict()}
        for t in getattr(b, "transfers", []):
            if t.hash == h:
                return {"kind": "transfer", "block": b.height,
                        "timestamp": b.timestamp, **t.to_dict()}
        for w in getattr(b, "withdrawals", []):
            if w.hash == h:
                return {"kind": "withdraw", "block": b.height,
                        "timestamp": b.timestamp, **w.to_dict()}
    return {"error": "not found"}


def api_address(addr):
    _maybe_reload()
    c = STATE["chain"]
    if not c:
        return {"error": "no chain"}
    pub = None
    if len(addr) == 64:
        try:
            pub = bytes.fromhex(addr)
        except ValueError:
            pass
    if pub is None:
        try:
            from blcoin.wallet import Wallet
            pub, _ = Wallet.parse_address(addr)
        except Exception:
            pass
    result = {"address": addr, "public_balance": 0,
              "pub_hex": pub.hex() if pub else "",
              "deposits": 0, "transfers_out": 0, "withdrawals": 0,
              "recent_txs": []}
    if not pub:
        return result
    result["public_balance"] = c.public_balance(pub)
    for b in reversed(c.blocks[-100:]):
        for d in getattr(b, "deposits", []):
            if hasattr(d, "to_spend_pub") and d.to_spend_pub == pub:
                result["deposits"] += 1
                result["recent_txs"].append({"kind": "deposit", "direction": "in",
                    "hash": d.hash.hex(), "block": b.height, "value": d.value,
                    "timestamp": b.timestamp})
        for w in getattr(b, "withdrawals", []):
            if hasattr(w, "to_pub") and w.to_pub == pub:
                result["withdrawals"] += 1
                result["recent_txs"].append({"kind": "withdraw", "direction": "out",
                    "hash": w.hash.hex(), "block": b.height, "value": w.value,
                    "timestamp": b.timestamp})
        for t in getattr(b, "transfers", []):
            for inp in getattr(t, "inputs", []):
                if hasattr(inp, "owner_pub") and inp.owner_pub == pub:
                    result["transfers_out"] += 1
                    result["recent_txs"].append({"kind": "transfer", "direction": "out",
                        "hash": t.hash.hex(), "block": b.height, "fee": t.fee,
                        "timestamp": b.timestamp})
                    break
    result["recent_txs"] = result["recent_txs"][:30]
    return result


def api_pool():
    _maybe_reload()
    c = STATE["chain"]
    if not c or not getattr(c, "pool", None):
        return {"commitments": 0, "nullifiers": 0, "list": []}
    return {"commitments": len(c.pool.commitments),
            "nullifiers": len(c.pool.nullifiers),
            "list": [x.hex() for x in list(c.pool.commitments.keys())[:200]]}


def api_validators():
    gen = {}
    try:
        from blcoin.genesis import load_genesis
        gen = load_genesis() or {}
    except Exception:
        pass
    validators = gen.get("validators", [])
    return {"validators": [{"address": v, "stake": gen.get("initial_stake", 0)}
                           for v in validators],
            "stats": {"total": len(validators),
                      "initial_stake": gen.get("initial_stake", 0)}}


def api_anchor():
    _maybe_reload()
    c = STATE["chain"]
    anchor = getattr(c, "anchor", None)
    if not anchor:
        return {"anchors": [], "stats": {}}
    return {"anchors": [a.to_dict() for a in anchor.anchors],
            "stats": anchor.stats()}


def api_search(q):
    q = (q or "").strip()
    if not q:
        return {"results": []}
    out = []
    c = STATE["chain"]
    if q.isdigit() and c:
        h = int(q)
        if 0 <= h < len(c.blocks):
            out.append({"type": "block", "value": h, "label": f"Block #{h}"})
    if len(q) == 64:
        try:
            bytes.fromhex(q)
            out.append({"type": "tx", "value": q, "label": f"TX {q[:16]}..."})
            out.append({"type": "address", "value": q, "label": f"Address {q[:16]}..."})
        except ValueError:
            pass
    if q.startswith("bl1"):
        out.append({"type": "address", "value": q, "label": f"Address {q[:20]}..."})
    return {"results": out[:8]}


# ══════════════════════════════════════════════════════════════
# WALLET API
# ══════════════════════════════════════════════════════════════
def api_wallet_balance(addr):
    _maybe_reload()
    c = STATE["chain"]
    if not c:
        return {"error": "no chain"}
    pub = None
    if len(addr) == 64:
        try:
            pub = bytes.fromhex(addr)
        except ValueError:
            pass
    if pub is None:
        try:
            from blcoin.wallet import Wallet
            pub, _ = Wallet.parse_address(addr)
        except Exception:
            return {"error": "bad address"}
    return {"pub_hex": pub.hex(), "public_balance": c.public_balance(pub)}


def api_wallet_faucet(body):
    _maybe_reload()
    c = STATE["chain"]
    if not c:
        return {"error": "no chain"}
    try:
        from_pub = bytes.fromhex(body["from_pub"])
        value = int(body["value"])
    except Exception as e:
        return {"error": f"bad input: {e}"}
    if value > 100000:
        return {"error": "faucet limit 100000"}
    c.credit(from_pub, value)
    _persist()
    return {"ok": True, "new_public_balance": c.public_balance(from_pub)}


def api_wallet_prepare_deposit(body):
    _maybe_reload()
    c = STATE["chain"]
    if not c:
        return {"error": "no chain"}
    try:
        from_pub = bytes.fromhex(body["from_pub"])
        view_pub = bytes.fromhex(body["view_pub"])
        value = int(body["value"])
    except Exception as e:
        return {"error": f"bad input: {e}"}

    if value <= 0:
        return {"error": "value must be > 0"}
    if c.public_balance(from_pub) < value:
        return {"error": f"insufficient public balance: {c.public_balance(from_pub)}"}

    from blcoin.crypto import pedersen_commit, random_scalar, EncryptionKey
    from blcoin.transaction import DepositTx

    blinding = random_scalar()
    commitment = pedersen_commit(value, blinding)
    eph = EncryptionKey.generate()
    payload = json.dumps({
        "value": value,
        "blinding": hex(blinding),
        "owner_spend_pub": from_pub.hex(),
    }, sort_keys=True).encode()
    ct = eph.encrypt_for(view_pub, payload, info=b"blcoin-deposit")
    ts = int(time.time())

    tx = DepositTx(
        to_spend_pub=from_pub, to_view_pub=view_pub, value=value,
        commitment=commitment, ephemeral_pub=eph.public_bytes(),
        encrypted_note=ct, from_pub=from_pub, timestamp=ts,
    )
    tx.hash = tx.compute_hash()

    key = f"{from_pub.hex()}:{ts}"
    STATE["pending_deposits"][key] = {
        "tx": tx, "from_pub_hex": from_pub.hex(),
        "value": value, "blinding_hex": hex(blinding),
        "commitment": commitment.hex(),
        "eph_pub": eph.public_bytes().hex(),
        "encrypted_note": ct.hex(),
        "hash_to_sign": tx.hash.hex(), "ts": ts,
    }
    return {
        "hash_to_sign": tx.hash.hex(), "ts": ts,
        "blinding_hex": hex(blinding),
        "commitment": commitment.hex(),
        "ephemeral_pub": eph.public_bytes().hex(),
        "encrypted_note": ct.hex(),
        "value": value,
    }


def api_wallet_deposit(body):
    _maybe_reload()
    c = STATE["chain"]
    if not c:
        return {"error": "no chain"}
    try:
        from_pub = bytes.fromhex(body["from_pub"])
        ts = int(body["ts"])
        signature = bytes.fromhex(body["signature"])
    except Exception as e:
        return {"error": f"bad input: {e}"}

    key = f"{from_pub.hex()}:{ts}"
    pending = STATE["pending_deposits"].get(key)
    if not pending:
        return {"error": "pending deposit not found (expired)"}

    tx = pending["tx"]
    from blcoin.crypto import SigningKey
    if not SigningKey.verify(from_pub, tx.hash, signature):
        return {"error": "bad signature"}

    try:
        tx.signature = signature
        c.submit_deposit(tx)
        _persist()
    except Exception as e:
        return {"error": f"submit failed: {e}"}

    del STATE["pending_deposits"][key]
    return {"ok": True, "tx_hash": tx.hash.hex(),
            "new_public_balance": c.public_balance(from_pub)}


def api_wallet_withdraw(body):
    _maybe_reload()
    c = STATE["chain"]
    if not c:
        return {"error": "no chain"}
    try:
        from_pub = bytes.fromhex(body["from_pub"])
        note_commitment = bytes.fromhex(body["note_commitment"])
        note_value = int(body["note_value"])
        note_blinding_hex = body["note_blinding"]
        signature = bytes.fromhex(body["signature"])
    except Exception as e:
        return {"error": f"bad input: {e}"}

    from blcoin.crypto import pedersen_commit, SigningKey, sha3
    from blcoin.transaction import WithdrawTx, TxInput

    blinding = int(note_blinding_hex, 16)
    if pedersen_commit(note_value, blinding) != note_commitment:
        return {"error": "opening mismatch"}

    expected_msg = sha3(b"withdraw", note_commitment)
    if not SigningKey.verify(from_pub, expected_msg, signature):
        return {"error": "bad signature"}

    nullifier = sha3(b"nullifier", note_commitment)
    inp = TxInput(commitment=note_commitment, nullifier=nullifier,
                  owner_pub=from_pub, value=note_value,
                  blinding=blinding, signature=b"")
    tx = WithdrawTx(input=inp, to_pub=from_pub, value=note_value)
    tx.hash = tx.compute_hash()

    try:
        if inp.nullifier in c.pool.nullifiers:
            return {"error": "double spend"}
        if inp.commitment not in c.pool.commitments:
            return {"error": "unknown commitment"}
        c.pool.spend(inp.nullifier)
        c.credit(tx.to_pub, tx.value)
        c.pool.tx_index[tx.hash] = tx.to_dict()
        c._commit_block(withdrawals=[tx])
        _persist()
    except Exception as e:
        return {"error": f"submit failed: {e}"}

    return {"ok": True, "tx_hash": tx.hash.hex(),
            "new_public_balance": c.public_balance(from_pub)}


def api_wallet_transfer(body):
    _maybe_reload()
    c = STATE["chain"]
    if not c:
        return {"error": "no chain"}
    try:
        from_pub = bytes.fromhex(body["from_pub"])
        view_pub = bytes.fromhex(body["view_pub"])
        recipient_address = body["recipient_address"]
        amount = int(body["amount"])
        fee = int(body.get("fee", 0))
        inputs = body["inputs"]
        signature = bytes.fromhex(body["signature"])
    except Exception as e:
        return {"error": f"bad input: {e}"}

    from blcoin.crypto import (pedersen_commit, random_scalar, EncryptionKey,
                                 SigningKey, sha3, _N)
    from blcoin.wallet import Wallet
    from blcoin.transaction import TxInput, TxOutput, ShieldedTx

    if amount <= 0:
        return {"error": "amount must be > 0"}
    if not inputs:
        return {"error": "no inputs"}

    parsed_inputs = []
    for n in inputs:
        try:
            comm = bytes.fromhex(n["commitment"])
            val = int(n["value"])
            blind = int(n["blinding"], 16)
        except Exception as e:
            return {"error": f"bad input field: {e}"}
        if pedersen_commit(val, blind) != comm:
            return {"error": f"opening mismatch on {comm.hex()[:16]}"}
        parsed_inputs.append({"commitment": comm, "value": val, "blinding": blind})

    total_in = sum(n["value"] for n in parsed_inputs)
    if total_in < amount + fee:
        return {"error": f"insufficient: have {total_in}, need {amount + fee}"}

    for n in parsed_inputs:
        null = sha3(b"nullifier", n["commitment"])
        if null in c.pool.nullifiers:
            return {"error": f"double spend: {null.hex()[:16]}"}
        if n["commitment"] not in c.pool.commitments:
            return {"error": f"unknown commitment: {n['commitment'].hex()[:16]}"}

    msg = sha3(b"transfer", recipient_address.encode(),
               amount.to_bytes(8, "big"), fee.to_bytes(8, "big"),
               b"".join(n["commitment"] for n in parsed_inputs))
    if not SigningKey.verify(from_pub, msg, signature):
        return {"error": "bad signature"}

    try:
        to_spend, to_view = Wallet.parse_address(recipient_address)
    except Exception as e:
        return {"error": f"bad recipient: {e}"}

    change = total_in - amount - fee
    r_in_total = sum(n["blinding"] for n in parsed_inputs) % _N

    if change > 0:
        r_recv = random_scalar()
        r_change = (r_in_total - r_recv) % _N
    else:
        r_recv = r_in_total
        r_change = 0

    c_recv = pedersen_commit(amount, r_recv)
    eph_r = EncryptionKey.generate()
    payload_r = json.dumps({"value": amount, "blinding": hex(r_recv),
                            "owner_spend_pub": to_spend.hex()},
                           sort_keys=True).encode()
    ct_recv = eph_r.encrypt_for(to_view, payload_r, info=b"blcoin-note")
    out_recv = TxOutput(commitment=c_recv, ephemeral_pub=eph_r.public_bytes(),
                        encrypted_note=ct_recv)

    outputs = [out_recv]
    change_info = None

    if change > 0:
        c_change = pedersen_commit(change, r_change)
        eph_c = EncryptionKey.generate()
        payload_c = json.dumps({"value": change, "blinding": hex(r_change),
                                "owner_spend_pub": from_pub.hex()},
                               sort_keys=True).encode()
        ct_change = eph_c.encrypt_for(view_pub, payload_c, info=b"blcoin-note")
        out_change = TxOutput(commitment=c_change,
                              ephemeral_pub=eph_c.public_bytes(),
                              encrypted_note=ct_change)
        outputs.append(out_change)
        change_info = {
            "commitment": c_change.hex(),
            "value": change,
            "blinding_hex": hex(r_change),
            "ephemeral_pub": eph_c.public_bytes().hex(),
            "encrypted_note": ct_change.hex(),
        }

    tx_inputs = [
        TxInput(commitment=n["commitment"],
                nullifier=sha3(b"nullifier", n["commitment"]),
                owner_pub=from_pub, value=n["value"],
                blinding=n["blinding"], signature=b"")
        for n in parsed_inputs
    ]

    tx = ShieldedTx(inputs=tx_inputs, outputs=outputs, fee=fee,
                    timestamp=int(time.time()))
    tx.hash = tx.compute_hash()

    for i in tx.inputs:
        i.signature = signature

    try:
        for i in tx.inputs:
            c.pool.spend(i.nullifier)
        for o in tx.outputs:
            c.pool.add_output(o, tx.hash)
        c.pool.tx_index[tx.hash] = tx.to_dict()
        c.credit(b"\xFE" * 32, tx.fee)
        c._commit_block(transfers=[tx])
        _persist()
    except Exception as e:
        return {"error": f"submit failed: {e}"}

    return {"ok": True, "tx_hash": tx.hash.hex(),
            "change": change_info, "recipient_commitment": c_recv.hex()}


# ─── HTML (полный, с кошельком и explorer) ─────────────────
HTML = r"""<!DOCTYPE html>
<html lang="ru">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>BLcoin Explorer</title>
<style>
:root{--bg:#f8fafc;--panel:#fff;--panel-2:#f1f5f9;--panel-3:#e2e8f0;
--border:#e2e8f0;--text:#0c0f14;--muted:#64748b;--accent:#0088cc;
--accent-dark:#0066a3;--accent-soft:#e0f2fe;--green:#22c55e;--red:#ef4444;
--amber:#f59e0b;--violet:#8b5cf6;--mono:ui-monospace,SFMono-Regular,Menlo,Consolas,monospace}
*{box-sizing:border-box;margin:0;padding:0}
body{background:var(--bg);color:var(--text);font:14px/1.5 system-ui,-apple-system,sans-serif;min-height:100vh}
a{color:var(--accent);text-decoration:none}a:hover{text-decoration:underline}
header{position:sticky;top:0;z-index:100;background:var(--panel);border-bottom:1px solid var(--border);
padding:0 24px;display:flex;align-items:center;gap:20px;height:64px}
.logo{display:flex;align-items:center;gap:10px;font-size:17px;font-weight:600}
.logo-mark{width:34px;height:34px;border-radius:10px;background:linear-gradient(135deg,var(--accent),#00b4e6);
display:flex;align-items:center;justify-content:center;color:#fff;font-weight:700}
.search{flex:1;max-width:560px;position:relative}
.search input{width:100%;padding:10px 14px 10px 40px;border:1px solid var(--border);border-radius:10px;
background:var(--panel-2);color:var(--text);font:inherit;font-size:13px;outline:none}
.search input:focus{border-color:var(--accent);background:#fff}
.search::before{content:"⌕";position:absolute;left:14px;top:50%;transform:translateY(-50%);color:var(--muted);font-size:18px}
.search-drop{position:absolute;top:100%;left:0;right:0;margin-top:6px;background:#fff;
border:1px solid var(--border);border-radius:10px;box-shadow:0 8px 24px rgba(15,23,42,.12);overflow:hidden;display:none;z-index:200}
.search-drop.show{display:block}
.search-item{padding:10px 14px;cursor:pointer;display:flex;justify-content:space-between;
border-bottom:1px solid var(--border);font-size:13px}
.search-item:last-child{border-bottom:none}
.search-item:hover{background:var(--panel-2)}
.search-item .type{color:var(--muted);font-size:11px;text-transform:uppercase}
.live{display:flex;align-items:center;gap:8px;font-size:12px;color:var(--muted)}
.live .dot{width:8px;height:8px;border-radius:50%;background:var(--green);animation:pulse 2s infinite}
@keyframes pulse{50%{opacity:.5}}

.wallet-btn{padding:10px 18px;background:linear-gradient(135deg,var(--accent),#00b4e6);color:#fff;
border:none;border-radius:10px;font:inherit;font-size:13px;font-weight:600;cursor:pointer;
display:flex;align-items:center;gap:8px;transition:.15s}
.wallet-btn:hover{transform:translateY(-1px);box-shadow:0 4px 12px rgba(0,136,204,.3)}
.wallet-btn.connected{background:var(--panel);color:var(--text);border:1px solid var(--border)}
.wallet-btn.connected:hover{box-shadow:none;transform:none;border-color:var(--accent)}
.wallet-btn .addr{font-family:var(--mono);font-size:12px}

.modal-bg{position:fixed;inset:0;background:rgba(15,23,42,.6);backdrop-filter:blur(4px);
display:none;align-items:center;justify-content:center;z-index:1000;padding:20px}
.modal-bg.show{display:flex}
.modal{background:#fff;border-radius:16px;max-width:520px;width:100%;max-height:90vh;overflow:auto;
box-shadow:0 20px 60px rgba(0,0,0,.3)}
.modal-head{padding:20px 24px;border-bottom:1px solid var(--border);display:flex;align-items:center;justify-content:space-between}
.modal-head h2{font-size:18px}
.modal-close{background:none;border:none;font-size:24px;color:var(--muted);cursor:pointer;padding:0 8px}
.modal-body{padding:24px}
.modal-foot{padding:16px 24px;border-top:1px solid var(--border);display:flex;gap:8px;justify-content:flex-end}
.form-group{margin-bottom:16px}
.form-group label{display:block;font-size:12px;color:var(--muted);text-transform:uppercase;
letter-spacing:.5px;margin-bottom:6px;font-weight:500}
.form-group input{width:100%;padding:12px 14px;border:1px solid var(--border);border-radius:10px;
font:inherit;font-size:14px;background:var(--panel-2);outline:none}
.form-group input:focus{border-color:var(--accent);background:#fff;box-shadow:0 0 0 3px var(--accent-soft)}
.btn{padding:10px 18px;border:none;border-radius:10px;font:inherit;font-size:14px;font-weight:600;cursor:pointer}
.btn-primary{background:var(--accent);color:#fff}
.btn-primary:hover{background:var(--accent-dark)}
.btn-ghost{background:var(--panel-2);color:var(--text);border:1px solid var(--border)}
.btn-ghost:hover{background:var(--panel-3)}
.btn:disabled{opacity:.5;cursor:not-allowed}
.alert{padding:10px 14px;border-radius:8px;font-size:13px;margin-bottom:12px}
.alert-info{background:var(--accent-soft);color:var(--accent-dark);border:1px solid rgba(0,136,204,.2)}
.alert-err{background:#fef2f2;color:#b91c1c;border:1px solid #fecaca}
.alert-ok{background:#f0fdf4;color:#15803d;border:1px solid #bbf7d0}
.wallet-addr-box{background:var(--panel-2);padding:14px;border-radius:10px;font-family:var(--mono);
font-size:12px;word-break:break-all;margin-bottom:16px;position:relative;border:1px solid var(--border)}
.wallet-balance{display:grid;grid-template-columns:1fr 1fr;gap:12px;margin-bottom:16px}
.wallet-balance .item{padding:14px;background:var(--panel-2);border-radius:10px;text-align:center}
.wallet-balance .lbl{font-size:11px;color:var(--muted);text-transform:uppercase;letter-spacing:.5px;margin-bottom:4px}
.wallet-balance .val{font-family:var(--mono);font-size:22px;font-weight:700;color:var(--text)}
.dropdown{position:absolute;top:calc(100% + 8px);right:0;background:#fff;border:1px solid var(--border);
border-radius:12px;box-shadow:0 8px 24px rgba(15,23,42,.15);min-width:340px;overflow:hidden;z-index:150;display:none}
.dropdown.show{display:block}
.dd-head{padding:16px;border-bottom:1px solid var(--border);background:var(--panel-2)}
.dd-addr{font-family:var(--mono);font-size:12px;word-break:break-all;color:var(--muted)}
.dd-bal{font-family:var(--mono);font-size:18px;font-weight:700;margin-top:6px}
.dd-bal.shielded{font-size:14px;color:var(--accent)}
.dd-item{padding:12px 16px;cursor:pointer;border-bottom:1px solid var(--border);font-size:13px;
display:flex;align-items:center;gap:10px}
.dd-item:last-child{border-bottom:none}
.dd-item:hover{background:var(--panel-2)}
.dd-icon{width:32px;height:32px;border-radius:8px;display:flex;align-items:center;justify-content:center;color:#fff;font-size:14px}
.wallet-wrapper{position:relative}

nav{background:var(--panel);border-bottom:1px solid var(--border);padding:0 24px;display:flex;gap:2px;overflow-x:auto}
nav a{padding:12px 14px;font-size:13px;color:var(--muted);border-bottom:2px solid transparent;white-space:nowrap}
nav a:hover{color:var(--text);text-decoration:none}
nav a.active{color:var(--accent);border-bottom-color:var(--accent);font-weight:600}

main{max-width:1280px;margin:0 auto;padding:24px}
h1{font-size:22px;font-weight:600;margin-bottom:4px}
.subtitle{color:var(--muted);font-size:13px;margin-bottom:20px}
.card{background:var(--panel);border:1px solid var(--border);border-radius:14px;overflow:hidden;margin-bottom:16px}
.card-head{padding:16px 20px;border-bottom:1px solid var(--border);font-weight:600;font-size:14px;
display:flex;align-items:center;gap:10px;justify-content:space-between}
.card-body{padding:20px}
.stats{display:grid;grid-template-columns:repeat(auto-fit,minmax(150px,1fr));gap:12px;margin-bottom:20px}
.stat{background:var(--panel);border:1px solid var(--border);border-radius:12px;padding:14px 16px;transition:.15s}
.stat:hover{border-color:var(--accent);box-shadow:0 2px 8px rgba(0,136,204,.08)}
.stat-label{font-size:11px;color:var(--muted);text-transform:uppercase;letter-spacing:.5px;margin-bottom:6px;font-weight:500}
.stat-value{font-size:22px;font-family:var(--mono);font-weight:600}
table{width:100%;border-collapse:collapse}
th,td{padding:12px 16px;text-align:left;border-bottom:1px solid var(--border);font-size:13px}
th{color:var(--muted);font-size:11px;text-transform:uppercase;letter-spacing:.5px;font-weight:500;background:var(--panel-2)}
tr:last-child td{border-bottom:none}
tbody tr:hover td{background:var(--panel-2)}
td.mono{font-family:var(--mono);font-size:12px}
td.hash a{color:var(--accent);font-family:var(--mono);font-size:12px}
.badge{display:inline-flex;align-items:center;gap:4px;padding:3px 8px;border-radius:6px;
font-size:11px;font-weight:600;text-transform:uppercase;letter-spacing:.3px}
.badge-deposit{background:rgba(34,197,94,.12);color:#15803d}
.badge-transfer{background:rgba(0,136,204,.12);color:var(--accent-dark)}
.badge-withdraw{background:rgba(245,158,11,.12);color:#b45309}
.badge-block{background:rgba(100,116,139,.12);color:var(--muted)}
.empty{padding:60px 20px;text-align:center;color:var(--muted)}
.empty h3{font-size:16px;margin-bottom:8px;color:var(--text)}
.mono-list{font-family:var(--mono);font-size:12px;background:var(--panel-2);border-radius:8px;
padding:12px 16px;max-height:400px;overflow:auto}
.mono-list .row{padding:6px 0;border-bottom:1px solid var(--border)}
.spinner{display:inline-block;width:16px;height:16px;border:2px solid var(--border);
border-top-color:var(--accent);border-radius:50%;animation:spin .8s linear infinite}
@keyframes spin{to{transform:rotate(360deg)}}
.info-row{display:flex;padding:8px 0;border-bottom:1px solid var(--border);font-size:13px}
.info-label{width:180px;color:var(--muted);flex-shrink:0}
.info-value{font-family:var(--mono);flex:1;word-break:break-all}
footer{max-width:1280px;margin:40px auto 20px;padding:0 24px;text-align:center;color:var(--muted);font-size:12px}
</style>
</head>
<body>
<header>
  <a href="/" class="logo" onclick="return nav(event,'/')">
    <div class="logo-mark">◆</div>
    <span>BLcoin</span>
  </a>
  <div class="search">
    <input id="q" placeholder="Поиск: block height, tx hash, address..." autocomplete="off">
    <div class="search-drop" id="q-drop"></div>
  </div>
  <div class="live"><span class="dot"></span><span id="live-status">live</span></div>
  <div class="wallet-wrapper">
    <button class="wallet-btn" id="wallet-btn" onclick="toggleWalletDropdown(event)">
      <span id="wallet-icon">🔌</span>
      <span id="wallet-label">Подключить кошелёк</span>
    </button>
    <div class="dropdown" id="wallet-dropdown"></div>
  </div>
</header>
<nav id="nav"></nav>
<main id="app"><div class="empty"><span class="spinner"></span> Loading...</div></main>
<footer>BLcoin Explorer · Connect Wallet · <span id="footer-root"></span></footer>

<div class="modal-bg" id="wallet-modal">
  <div class="modal">
    <div class="modal-head">
      <h2 id="modal-title">Кошелёк</h2>
      <button class="modal-close" onclick="closeWalletModal()">×</button>
    </div>
    <div class="modal-body" id="modal-body"></div>
    <div class="modal-foot" id="modal-foot"></div>
  </div>
</div>

<script>
const $ = id => document.getElementById(id);
const short = (s, n=8) => { s=String(s); return s.length>2*n+3 ? s.slice(0,n)+'…'+s.slice(-n) : s; };
const fmtTime = t => t ? new Date(t*1000).toISOString().replace('T',' ').slice(0,19)+' UTC' : '-';
const fmtNum = n => Number(n||0).toLocaleString('en-US');
const el = (tag, attrs, ...children) => {
  const e = document.createElement(tag);
  if (attrs) for (const k in attrs) {
    if (k === 'class') e.className = attrs[k];
    else if (k.startsWith('on')) e.addEventListener(k.slice(2), attrs[k]);
    else e.setAttribute(k, attrs[k]);
  }
  for (const c of children) {
    if (c == null || c === false) continue;
    e.appendChild(typeof c === 'string' ? document.createTextNode(c) : c);
  }
  return e;
};
async function api(path) {
  const r = await fetch(path);
  if (!r.ok) throw new Error(await r.text());
  return r.json();
}
async function apiPost(path, body) {
  const r = await fetch(path, {method:'POST', headers:{'Content-Type':'application/json'}, body: JSON.stringify(body)});
  const data = await r.json();
  if (data.error) throw new Error(data.error);
  return data;
}
function spinner(){ return el('div', {class:'empty'}, el('span', {class:'spinner'}), ' Loading...'); }
function empty(msg){ return el('div', {class:'empty'}, el('h3', null, 'Nothing here'), el('p', null, msg)); }
function nav(e, href){ if(e) e.preventDefault(); history.pushState({}, '', href); route(); }
window.addEventListener('popstate', () => route());

// SHA3-256
const SHA3 = (() => {
  const RC = [0x0000000000000001n,0x0000000000008082n,0x800000000000808an,0x8000000080008000n,
    0x000000000000808bn,0x0000000080000001n,0x8000000080008081n,0x8000000000008009n,
    0x000000000000008an,0x0000000000000088n,0x0000000080008009n,0x000000008000000an,
    0x000000008000808bn,0x800000000000008bn,0x8000000000008089n,0x8000000000008003n,
    0x8000000000008002n,0x8000000000000080n,0x000000000000800an,0x800000008000000an,
    0x8000000080008081n,0x8000000000008080n,0x0000000080000001n,0x8000000080008008n];
  const rot = [[0,36,3,41,18],[1,44,10,45,2],[62,6,43,15,61],[28,55,25,21,56],[27,20,39,8,14]];
  function keccakF1600(a) {
    for (let round = 0; round < 24; round++) {
      const C = new Array(5);
      for (let x = 0; x < 5; x++) C[x] = a[x] ^ a[x+5] ^ a[x+10] ^ a[x+15] ^ a[x+20];
      const D = new Array(5);
      for (let x = 0; x < 5; x++) D[x] = C[(x+4)%5] ^ ((C[(x+1)%5] << 1n | C[(x+1)%5] >> 63n) & 0xFFFFFFFFFFFFFFFFn);
      for (let x = 0; x < 5; x++) for (let y = 0; y < 5; y++) a[x + 5*y] ^= D[x];
      const B = new Array(25).fill(0n);
      for (let x = 0; x < 5; x++) for (let y = 0; y < 5; y++) {
        const r = rot[x][y], v = a[x + 5*y];
        B[y + 5*((2*x + 3*y) % 5)] = ((v << r) | (v >> (64n - r))) & 0xFFFFFFFFFFFFFFFFn;
      }
      for (let x = 0; x < 5; x++) for (let y = 0; y < 5; y++) {
        a[x + 5*y] = B[x + 5*y] ^ ((~B[(x+1)%5 + 5*y]) & B[(x+2)%5 + 5*y]);
        a[x + 5*y] &= 0xFFFFFFFFFFFFFFFFn;
      }
      a[0] ^= RC[round];
    }
  }
  function toBigInt(u8) { let v = 0n; for (let i = u8.length - 1; i >= 0; i--) v = (v << 8n) | BigInt(u8[i]); return v; }
  return function hash256(input) {
    const msg = typeof input === 'string' ? new TextEncoder().encode(input) : input;
    const rate = 136;
    const state = new Array(25).fill(0n);
    const padded = new Uint8Array(Math.ceil((msg.length + 1) / rate) * rate);
    padded.set(msg);
    padded[msg.length] ^= 0x06;
    padded[padded.length - 1] ^= 0x80;
    for (let off = 0; off < padded.length; off += rate) {
      for (let i = 0; i < rate / 8; i++) state[i] ^= toBigInt(padded.slice(off + i*8, off + i*8 + 8));
      keccakF1600(state);
    }
    const out = new Uint8Array(32);
    for (let i = 0; i < 4; i++) {
      let v = state[i];
      for (let j = 0; j < 8; j++) { out[i*8 + j] = Number(v & 0xFFn); v >>= 8n; }
    }
    return out;
  };
})();

// Crypto
const ED25519_PKCS8_PREFIX = new Uint8Array([0x30,0x2e,0x02,0x01,0x00,0x30,0x05,0x06,0x03,0x2b,0x65,0x70,0x04,0x22,0x04,0x20]);
const X25519_PKCS8_PREFIX = new Uint8Array([0x30,0x2e,0x02,0x01,0x00,0x30,0x05,0x06,0x03,0x2b,0x65,0x6e,0x04,0x22,0x04,0x20]);

async function generateEd25519() {
  const kp = await crypto.subtle.generateKey({name: "Ed25519"}, true, ["sign", "verify"]);
  const pkcs8 = new Uint8Array(await crypto.subtle.exportKey("pkcs8", kp.privateKey));
  const spki = new Uint8Array(await crypto.subtle.exportKey("spki", kp.publicKey));
  return {privateKey: kp.privateKey, publicKey: kp.publicKey,
          seed: pkcs8.slice(-32), pub: spki.slice(-32)};
}
async function importEd25519FromSeed(seed) {
  const pkcs8 = new Uint8Array(ED25519_PKCS8_PREFIX.length + seed.length);
  pkcs8.set(ED25519_PKCS8_PREFIX); pkcs8.set(seed, ED25519_PKCS8_PREFIX.length);
  const privateKey = await crypto.subtle.importKey("pkcs8", pkcs8, {name: "Ed25519"}, true, ["sign"]);
  return {privateKey, seed};
}
async function signEd25519(privateKey, msgBytes) {
  return new Uint8Array(await crypto.subtle.sign({name: "Ed25519"}, privateKey, msgBytes));
}
async function generateX25519() {
  try {
    const kp = await crypto.subtle.generateKey({name: "X25519"}, true, ["deriveKey", "deriveBits"]);
    const pkcs8 = new Uint8Array(await crypto.subtle.exportKey("pkcs8", kp.privateKey));
    const spki = new Uint8Array(await crypto.subtle.exportKey("spki", kp.publicKey));
    return {privateKey: kp.privateKey, publicKey: kp.publicKey,
            priv: pkcs8.slice(-32), pub: spki.slice(-32)};
  } catch (e) {
    const fake = crypto.getRandomValues(new Uint8Array(64));
    return {privateKey: null, publicKey: null, priv: fake.slice(0,32), pub: fake.slice(32,64), _fallback: true};
  }
}

// Base58
const B58 = "123456789ABCDEFGHJKLMNPQRSTUVWXYZabcdefghijkmnopqrstuvwxyz";
function base58encode(bytes) {
  let n = 0n;
  for (const b of bytes) n = (n << 8n) | BigInt(b);
  let out = "";
  while (n > 0n) { out = B58[Number(n % 58n)] + out; n /= 58n; }
  let pad = 0;
  for (const b of bytes) { if (b === 0) pad++; else break; }
  return "1".repeat(pad) + out;
}

const ADDR_VERSION = 0x2A;
function computeAddress(spendPub, viewPub) {
  const raw = new Uint8Array(1 + 32 + 32);
  raw[0] = ADDR_VERSION;
  raw.set(spendPub, 1); raw.set(viewPub, 33);
  const withTag = new Uint8Array(4 + raw.length);
  withTag.set(new TextEncoder().encode("addr"));
  withTag.set(raw, 4);
  const checksum = SHA3(withTag).slice(0, 4);
  const full = new Uint8Array(raw.length + 4);
  full.set(raw); full.set(checksum, raw.length);
  return "bl1" + base58encode(full);
}

// WALLET
const STORAGE_KEY = "blcoin_wallet_v3";

const Wallet = {
  state: null, _ed: null, notes: [],

  load() {
    try {
      const raw = localStorage.getItem(STORAGE_KEY);
      if (!raw) return null;
      const data = JSON.parse(raw);
      this.notes = data.notes || [];
      return data;
    } catch (e) { return null; }
  },
  save() {
    if (!this.state) return;
    localStorage.setItem(STORAGE_KEY, JSON.stringify({
      seed_hex: this._hex(this.state.seed),
      pub_hex: this._hex(this.state.pub),
      view_priv_hex: this._hex(this.state.view_priv),
      view_pub_hex: this._hex(this.state.view_pub),
      address: this.state.address,
      notes: this.notes,
    }));
  },
  async create() {
    const ed = await generateEd25519();
    const x = await generateX25519();
    this._ed = ed.privateKey;
    this.state = {seed: ed.seed, pub: ed.pub,
                  view_priv: x.priv, view_pub: x.pub,
                  address: computeAddress(ed.pub, x.pub), unlocked: true};
    this.notes = [];
    this.save();
    return this.state.address;
  },
  async import(seedHex, pubHex, viewPrivHex, viewPubHex) {
    const seed = this._unhex(seedHex);
    const pub = this._unhex(pubHex);
    const view_priv = this._unhex(viewPrivHex);
    const view_pub = this._unhex(viewPubHex);
    const ed = await importEd25519FromSeed(seed);
    this._ed = ed.privateKey;
    this.state = {seed, pub, view_priv, view_pub,
                  address: computeAddress(pub, view_pub), unlocked: true};
    this.save();
    return this.state.address;
  },
  lock() { this._ed = null; if (this.state) this.state.unlocked = false; },
  async sign(msgBytes) {
    if (!this._ed) throw new Error("wallet locked");
    return await signEd25519(this._ed, msgBytes);
  },
  getAddress() { return this.state ? this.state.address : null; },
  getPublicHex() { return this.state ? this._hex(this.state.pub) : null; },
  getViewHex() { return this.state ? this._hex(this.state.view_pub) : null; },
  _hex(u8) { return Array.from(u8).map(b=>b.toString(16).padStart(2,'0')).join(''); },
  _unhex(s) {
    s = s.replace(/\s/g,'');
    if (s.startsWith('0x')) s = s.slice(2);
    if (s.length % 2) s = '0'+s;
    const out = new Uint8Array(s.length/2);
    for (let i=0;i<out.length;i++) out[i]=parseInt(s.substr(i*2,2),16);
    return out;
  },
};

// UI Wallet
function updateWalletUI() {
  const btn = $('wallet-btn'), lbl = $('wallet-label'), icon = $('wallet-icon');
  if (Wallet.state && Wallet.state.unlocked) {
    btn.classList.add('connected');
    icon.textContent = '◆';
    lbl.innerHTML = `<span class="addr">${short(Wallet.getAddress(), 8)}</span>`;
    refreshDropdown();
  } else {
    btn.classList.remove('connected');
    icon.textContent = '🔌';
    lbl.textContent = 'Подключить кошелёк';
    $('wallet-dropdown').classList.remove('show');
  }
}

function toggleWalletDropdown(e) {
  e.stopPropagation();
  if (!Wallet.state || !Wallet.state.unlocked) { openWalletModal(); return; }
  $('wallet-dropdown').classList.toggle('show');
}
document.addEventListener('click', e => {
  if (!e.target.closest('.wallet-wrapper')) $('wallet-dropdown').classList.remove('show');
});

async function refreshDropdown() {
  const dd = $('wallet-dropdown');
  if (!Wallet.state || !Wallet.state.unlocked) { dd.classList.remove('show'); return; }
  let pubBal = 0;
  try {
    const r = await api('/api/wallet/balance?addr=' + encodeURIComponent(Wallet.getAddress()));
    pubBal = r.public_balance || 0;
  } catch(e) {}
  const shielded = Wallet.notes.reduce((s,n)=>s+Number(n.value||0),0);
  dd.innerHTML = `
    <div class="dd-head">
      <div class="dd-addr">${Wallet.getAddress()}</div>
      <div class="dd-bal">${fmtNum(pubBal)} <span style="font-size:12px;color:var(--muted)">BL public</span></div>
      <div class="dd-bal shielded">${fmtNum(shielded)} <span style="font-size:11px;color:var(--muted)">BL shielded</span></div>
    </div>
    <div class="dd-item" onclick="walletAction('faucet')">
      <div class="dd-icon" style="background:#22c55e">💰</div><div>Faucet: +100 BL</div>
    </div>
    <div class="dd-item" onclick="walletAction('deposit')">
      <div class="dd-icon" style="background:#3b82f6">↓</div><div>Deposit (public → shielded)</div>
    </div>
    <div class="dd-item" onclick="walletAction('transfer')">
      <div class="dd-icon" style="background:#8b5cf6">⇄</div><div>Transfer (shielded → shielded)</div>
    </div>
    <div class="dd-item" onclick="walletAction('withdraw')">
      <div class="dd-icon" style="background:#f59e0b">↑</div><div>Withdraw (shielded → public)</div>
    </div>
    <div class="dd-item" onclick="walletAction('export')">
      <div class="dd-icon" style="background:#64748b">📋</div><div>Экспорт ключей</div>
    </div>
    <div class="dd-item" onclick="walletAction('disconnect')">
      <div class="dd-icon" style="background:#ef4444">✕</div><div>Отключить</div>
    </div>
  `;
}

function walletAction(action) {
  $('wallet-dropdown').classList.remove('show');
  if (action === 'faucet') return doFaucet();
  if (action === 'deposit') return doDeposit();
  if (action === 'transfer') return doTransfer();
  if (action === 'withdraw') return doWithdraw();
  if (action === 'export') return doExport();
  if (action === 'disconnect') { Wallet.lock(); updateWalletUI(); }
}

async function doFaucet() {
  try {
    const r = await apiPost('/api/wallet/faucet', {from_pub: Wallet.getPublicHex(), value: 100});
    toast(`+100 BL. Баланс: ${r.new_public_balance} BL`, 'ok');
    refreshDropdown();
  } catch (e) { toast(e.message, 'err'); }
}

async function doDeposit() {
  const amount = prompt('Сколько BL депонировать?', '10');
  if (!amount || isNaN(+amount) || +amount <= 0) return;
  const value = parseInt(amount);
  try {
    const prep = await apiPost('/api/wallet/prepare-deposit', {
      from_pub: Wallet.getPublicHex(), view_pub: Wallet.getViewHex(), value,
    });
    const hashBytes = Wallet._unhex(prep.hash_to_sign);
    const sig = await Wallet.sign(hashBytes);
    const sigHex = Wallet._hex(sig);
    const res = await apiPost('/api/wallet/deposit', {
      from_pub: Wallet.getPublicHex(), ts: prep.ts, signature: sigHex,
    });
    Wallet.notes.push({
      commitment: prep.commitment, value: prep.value,
      blinding_hex: prep.blinding_hex, ephemeral_pub: prep.ephemeral_pub,
      encrypted_note: prep.encrypted_note, tx_hash: res.tx_hash,
    });
    Wallet.save();
    toast(`Deposit OK. Public: ${res.new_public_balance} BL`, 'ok');
    refreshDropdown();
  } catch (e) { toast(e.message, 'err'); }
}

async function doTransfer() {
  if (!Wallet.notes.length) { toast('Нет shielded-нот.', 'err'); return; }
  const to = prompt('Адрес получателя (bl1...):');
  if (!to || !to.startsWith('bl1')) { toast('Неверный адрес', 'err'); return; }
  const amountStr = prompt('Сумма:');
  if (!amountStr || isNaN(+amountStr) || +amountStr <= 0) return;
  const amount = parseInt(amountStr);
  const fee = 1;

  let total = 0;
  const inputs = [];
  for (const n of Wallet.notes) {
    inputs.push(n);
    total += n.value;
    if (total >= amount + fee) break;
  }
  if (total < amount + fee) { toast(`Недостаточно: есть ${total}, нужно ${amount + fee}`, 'err'); return; }

  try {
    const commitments = inputs.map(n => Wallet._unhex(n.commitment));
    const totalCommLen = commitments.reduce((s,c)=>s+c.length, 0);
    const concat = new Uint8Array(totalCommLen);
    let off = 0;
    for (const c of commitments) { concat.set(c, off); off += c.length; }

    const amountBytes = new Uint8Array(8);
    new DataView(amountBytes.buffer).setBigUint64(0, BigInt(amount), false);
    const feeBytes = new Uint8Array(8);
    new DataView(feeBytes.buffer).setBigUint64(0, BigInt(fee), false);
    const tag = new TextEncoder().encode("transfer");
    const recipBytes = new TextEncoder().encode(to);

    const msgParts = [tag, recipBytes, amountBytes, feeBytes, concat];
    const totalLen = msgParts.reduce((s,p)=>s+p.length, 0);
    const msg = new Uint8Array(totalLen);
    off = 0;
    for (const p of msgParts) { msg.set(p, off); off += p.length; }
    const msgHash = SHA3(msg);
    const sig = await Wallet.sign(msgHash);
    const sigHex = Wallet._hex(sig);

    const res = await apiPost('/api/wallet/transfer', {
      from_pub: Wallet.getPublicHex(), view_pub: Wallet.getViewHex(),
      recipient_address: to, amount, fee,
      inputs: inputs.map(n => ({
        commitment: n.commitment, value: n.value, blinding: n.blinding_hex,
      })),
      signature: sigHex,
    });

    const inputComms = new Set(inputs.map(n => n.commitment));
    Wallet.notes = Wallet.notes.filter(n => !inputComms.has(n.commitment));
    if (res.change) {
      Wallet.notes.push({
        commitment: res.change.commitment, value: res.change.value,
        blinding_hex: res.change.blinding_hex, ephemeral_pub: res.change.ephemeral_pub,
        encrypted_note: res.change.encrypted_note, tx_hash: res.tx_hash,
      });
    }
    Wallet.save();
    toast(`Transfer OK! Tx: ${short(res.tx_hash, 8)}`, 'ok');
    refreshDropdown();
  } catch (e) { toast(e.message, 'err'); }
}

async function doWithdraw() {
  if (!Wallet.notes.length) { toast('Нет shielded-нот.', 'err'); return; }
  const note = Wallet.notes[0];
  if (!confirm(`Withdraw ноту ${note.value} BL?`)) return;
  try {
    const tag = new TextEncoder().encode("withdraw");
    const comm = Wallet._unhex(note.commitment);
    const msg = new Uint8Array(tag.length + comm.length);
    msg.set(tag); msg.set(comm, tag.length);
    const msgHash = SHA3(msg);
    const sig = await Wallet.sign(msgHash);

    const res = await apiPost('/api/wallet/withdraw', {
      from_pub: Wallet.getPublicHex(),
      note_commitment: note.commitment,
      note_value: note.value,
      note_blinding: note.blinding_hex,
      signature: Wallet._hex(sig),
    });
    Wallet.notes = Wallet.notes.filter(n => n.commitment !== note.commitment);
    Wallet.save();
    toast(`Withdraw OK. Public: ${res.new_public_balance} BL`, 'ok');
    refreshDropdown();
  } catch (e) { toast(e.message, 'err'); }
}

function doExport() {
  if (!confirm('Показать ключи? НЕ показывайте никому!')) return;
  const st = Wallet.state;
  alert(JSON.stringify({
    seed_hex: Wallet._hex(st.seed), pub_hex: Wallet._hex(st.pub),
    view_priv_hex: Wallet._hex(st.view_priv), view_pub_hex: Wallet._hex(st.view_pub),
    address: st.address,
  }, null, 2));
}

function openWalletModal() { $('wallet-modal').classList.add('show'); renderModal('intro'); }
function closeWalletModal() { $('wallet-modal').classList.remove('show'); }

function renderModal(view, error) {
  const body = $('modal-body'), foot = $('modal-foot'), title = $('modal-title');
  if (view === 'intro') {
    title.textContent = 'Подключить кошелёк';
    body.innerHTML = `<div class="alert alert-info">Ключи генерируются в браузере и никогда не покидают его. Сервер получает только подписи.</div>
      <p style="margin:16px 0;color:var(--muted);font-size:13px">Создайте новый кошелёк или импортируйте существующий.</p>`;
    foot.innerHTML = `<button class="btn btn-ghost" onclick="renderModal('import')">Импорт</button>
      <button class="btn btn-primary" onclick="createWallet()">Создать</button>`;
  } else if (view === 'import') {
    title.textContent = 'Импорт';
    body.innerHTML = `
      <div class="form-group"><label>Seed (hex, 64)</label><input id="imp-seed" placeholder="..."/></div>
      <div class="form-group"><label>Public key (hex, 64)</label><input id="imp-pub" placeholder="..."/></div>
      <div class="form-group"><label>View private (hex, 64)</label><input id="imp-vpriv" placeholder="..."/></div>
      <div class="form-group"><label>View public (hex, 64)</label><input id="imp-vpub" placeholder="..."/></div>
      ${error ? `<div class="alert alert-err">${error}</div>` : ''}`;
    foot.innerHTML = `<button class="btn btn-ghost" onclick="renderModal('intro')">Назад</button>
      <button class="btn btn-primary" onclick="doImport()">Импорт</button>`;
  } else if (view === 'created') {
    title.textContent = 'Кошелёк создан';
    body.innerHTML = `
      <div class="alert alert-ok">Сохраните seed — иначе потеряете доступ!</div>
      <div class="wallet-addr-box">${Wallet.getAddress()}</div>
      <div class="alert alert-info">Seed:<br><code style="font-size:11px;word-break:break-all">${Wallet._hex(Wallet.state.seed)}</code></div>`;
    foot.innerHTML = `<button class="btn btn-primary" onclick="closeWalletModal(); updateWalletUI();">Готово</button>`;
  }
}

async function createWallet() {
  try { await Wallet.create(); renderModal('created'); }
  catch (e) { renderModal('intro', e.message); }
}

async function doImport() {
  const s = $('imp-seed').value.trim(), p = $('imp-pub').value.trim(),
        vp = $('imp-vpriv').value.trim(), vpb = $('imp-vpub').value.trim();
  if (!s || !p || !vp || !vpb) { renderModal('import', 'Заполните все поля'); return; }
  try { await Wallet.import(s, p, vp, vpb); renderModal('created'); }
  catch (e) { renderModal('import', e.message); }
}

function toast(msg, kind='info') {
  const colors = {ok:'#22c55e', err:'#ef4444', info:'#0088cc'};
  const t = document.createElement('div');
  t.style.cssText = `position:fixed;bottom:20px;right:20px;background:${colors[kind]||colors.info};color:#fff;padding:12px 18px;border-radius:10px;font-size:13px;z-index:2000;max-width:400px;box-shadow:0 8px 24px rgba(0,0,0,.2)`;
  t.textContent = msg;
  document.body.appendChild(t);
  setTimeout(()=>t.remove(), 4000);
}

// NAV / Router
const NAV = [
  {id:'overview', label:'Overview', path:'/'},
  {id:'blocks', label:'Blocks', path:'/blocks'},
  {id:'txs', label:'Transactions', path:'/txs'},
  {id:'pool', label:'Shielded', path:'/pool'},
  {id:'validators', label:'Validators', path:'/validators'},
  {id:'anchor', label:'Anchors', path:'/anchor'},
];
function renderNav() {
  const nav = $('nav'); nav.innerHTML = '';
  const path = window.location.pathname;
  let active = 'overview';
  if (path.startsWith('/block') || path === '/blocks') active = 'blocks';
  else if (path.startsWith('/tx')) active = 'txs';
  else if (path.startsWith('/pool')) active = 'pool';
  else if (path.startsWith('/validators')) active = 'validators';
  else if (path.startsWith('/anchor')) active = 'anchor';
  else if (path.startsWith('/address')) active = '';
  for (const n of NAV) nav.appendChild(el('a', {href:n.path, class:n.id===active?'active':'', onclick:e=>nav(e,n.path)}, n.label));
}
async function updateLive() {
  try {
    const s = await api('/api/stats');
    $('live-status').textContent = `height ${fmtNum(s.height)} · ${fmtNum(s.txs)} tx`;
    $('footer-root').textContent = s.hybrid_root ? `root ${s.hybrid_root.slice(0,16)}…` : '';
  } catch(e) {}
}
setInterval(updateLive, 3000);

async function route() {
  renderNav(); updateWalletUI();
  const path = window.location.pathname, app = $('app');
  if (path === '/' || path === '') return renderOverview(app);
  if (path === '/blocks') return renderBlocks(app);
  if (path === '/txs') return renderTxs(app);
  if (path === '/pool') return renderPool(app);
  if (path === '/validators') return renderValidators(app);
  if (path === '/anchor') return renderAnchor(app);
  const m = path.match(/^\/block\/(\d+)$/); if (m) return renderBlock(app, +m[1]);
  const t = path.match(/^\/tx\/([0-9a-fA-F]{64})$/); if (t) return renderTx(app, t[1]);
  const a = path.match(/^\/address\/(.+)$/); if (a) return renderAddress(app, a[1]);
  app.innerHTML = ''; app.appendChild(el('div', {class:'card'}, el('div', {class:'card-body'}, el('h1', null, '404'))));
}

async function renderOverview(app) {
  app.innerHTML = '';
  app.appendChild(el('h1', null, 'Overview'));
  app.appendChild(el('p', {class:'subtitle'}, 'Hybrid Asynchronous Sharded Ledger with Confidential Notes'));
  const s = await api('/api/stats');
  app.appendChild(el('div', {class:'stats'},
    statCard('Height', fmtNum(s.height)), statCard('Blocks', fmtNum(s.blocks)),
    statCard('Transactions', fmtNum(s.txs)), statCard('Shielded notes', fmtNum(s.pool)),
    statCard('Spent nullifiers', fmtNum(s.nullifiers)), statCard('Public balances', fmtNum(s.balances)),
    statCard('PoW anchors', fmtNum(s.anchors)), statCard('Uptime', s.uptime + 's')));
  const box1 = el('div', {class:'card'}, el('div', {class:'card-head'}, el('span', null, 'Latest blocks')),
    el('div', {class:'card-body'}, spinner()));
  const box2 = el('div', {class:'card'}, el('div', {class:'card-head'}, el('span', null, 'Latest transactions')),
    el('div', {class:'card-body'}, spinner()));
  app.appendChild(el('div', {style:'display:grid;grid-template-columns:1fr 1fr;gap:16px'}, box1, box2));
  const blocks = await api('/api/blocks'), txs = await api('/api/txs');
  box1.querySelector('.card-body').innerHTML = '';
  box2.querySelector('.card-body').innerHTML = '';
  if (!blocks.blocks.length) box1.querySelector('.card-body').appendChild(empty('Run demo.py'));
  else box1.querySelector('.card-body').appendChild(el('table', null, el('tbody', null),
    ...blocks.blocks.slice(0, 8).map(b => el('tr', null,
      el('td', {class:'mono'}, el('a', {href:`/block/${b.height}`, onclick:e=>nav(e,`/block/${b.height}`)}, `#${b.height}`)),
      el('td', {class:'hash'}, el('a', {href:`/block/${b.height}`, onclick:e=>nav(e,`/block/${b.height}`)}, short(b.hash, 12))),
      el('td', {style:'color:var(--muted)'}, fmtTime(b.timestamp)),
      el('td', null, el('span', {class:'badge badge-block'}, `${b.tx_count} tx`))))));
  if (!txs.txs.length) box2.querySelector('.card-body').appendChild(empty('No txs'));
  else box2.querySelector('.card-body').appendChild(el('table', null, el('tbody', null),
    ...txs.txs.slice(0, 8).map(t => el('tr', null,
      el('td', null, el('span', {class:`badge badge-${t.kind}`}, t.kind)),
      el('td', {class:'hash'}, el('a', {href:`/tx/${t.hash}`, onclick:e=>nav(e,`/tx/${t.hash}`)}, short(t.hash, 12))),
      el('td', {class:'mono'}, t.value !== undefined ? `${t.value} BL` : `${t.fee} fee`)))));
}

async function renderBlocks(app) {
  app.innerHTML = '';
  app.appendChild(el('h1', null, 'Blocks'));
  const d = await api('/api/blocks');
  app.appendChild(el('div', {class:'card'}, el('table', null,
    el('thead', null, el('tr', null, el('th',null,'Height'), el('th',null,'Hash'), el('th',null,'Time'), el('th',null,'TXs'))),
    el('tbody', null, ...d.blocks.map(b => el('tr', null,
      el('td', {class:'mono'}, el('a', {href:`/block/${b.height}`, onclick:e=>nav(e,`/block/${b.height}`)}, `#${b.height}`)),
      el('td', {class:'hash'}, el('a', {href:`/block/${b.height}`, onclick:e=>nav(e,`/block/${b.height}`)}, short(b.hash, 12))),
      el('td', {style:'color:var(--muted)'}, fmtTime(b.timestamp)),
      el('td', null, el('span', {class:'badge badge-block'}, `${b.tx_count} tx`))))))));
}

async function renderTxs(app) {
  app.innerHTML = '';
  app.appendChild(el('h1', null, 'Transactions'));
  const d = await api('/api/txs');
  if (!d.txs.length) { app.appendChild(el('div', {class:'card'}, empty('No txs'))); return; }
  app.appendChild(el('div', {class:'card'}, el('table', null,
    el('thead', null, el('tr', null, el('th',null,'Type'), el('th',null,'Hash'), el('th',null,'Info'), el('th',null,'Block'), el('th',null,'Time'))),
    el('tbody', null, ...d.txs.map(t => el('tr', null,
      el('td', null, el('span', {class:`badge badge-${t.kind}`}, t.kind)),
      el('td', {class:'hash'}, el('a', {href:`/tx/${t.hash}`, onclick:e=>nav(e,`/tx/${t.hash}`)}, short(t.hash, 12))),
      el('td', {class:'mono'}, t.value !== undefined ? `${t.value} BL` : `${t.fee} fee`),
      el('td', {class:'mono'}, el('a', {href:`/block/${t.block}`, onclick:e=>nav(e,`/block/${t.block}`)}, `#${t.block}`)),
      el('td', {style:'color:var(--muted)'}, fmtTime(t.timestamp))))))));
}

async function renderBlock(app, h) {
  app.innerHTML = '';
  const d = await api(`/api/block/${h}`);
  if (d.error) { app.appendChild(el('div', {class:'card'}, empty(d.error))); return; }
  app.appendChild(el('h1', null, `Block #${h}`));
  app.appendChild(el('div', {class:'card'}, el('div', {class:'card-body'},
    infoRow('Hash', d.hash), infoRow('Prev', d.prev_hash), infoRow('Nonce', d.nonce), infoRow('Time', fmtTime(d.timestamp)))));
  const total = d.deposits.length + d.transfers.length + d.withdrawals.length;
  if (!total) { app.appendChild(el('div', {class:'card'}, empty('No txs'))); return; }
  for (const [name, list, kind] of [['Deposits', d.deposits, 'deposit'], ['Transfers', d.transfers, 'transfer'], ['Withdrawals', d.withdrawals, 'withdraw']]) {
    if (!list.length) continue;
    app.appendChild(el('div', {class:'card'}, el('div', {class:'card-head'}, `${name} (${list.length})`),
      el('div', {class:'card-body'}, el('table', null,
        el('tbody', null, ...list.map(x => el('tr', null,
          el('td', {class:'hash'}, el('a', {href:`/tx/${x.hash}`, onclick:e=>nav(e,`/tx/${x.hash}`)}, short(x.hash, 12))),
          el('td', {class:'mono'}, kind==='transfer' ? `${x.fee} fee` : `${x.value} BL`))))))));
  }
}

async function renderTx(app, hash) {
  app.innerHTML = '';
  const d = await api(`/api/tx/${hash}`);
  if (d.error) { app.appendChild(el('div', {class:'card'}, empty(d.error))); return; }
  app.appendChild(el('h1', null, `Transaction ${short(hash, 16)}`));
  app.appendChild(el('p', {class:'subtitle'}, el('span', {class:`badge badge-${d.kind}`}, d.kind)));
  const rows = [infoRow('Hash', d.hash), infoRow('Block', `#${d.block}`), infoRow('Time', fmtTime(d.timestamp))];
  if (d.value !== undefined) rows.push(infoRow('Value', `${d.value} BL`));
  if (d.fee !== undefined) rows.push(infoRow('Fee', `${d.fee} BL`));
  if (d.commitment) rows.push(infoRow('Commitment', d.commitment));
  if (d.to_spend_pub) rows.push(infoRow('To pub', d.to_spend_pub));
  if (d.from_pub) rows.push(infoRow('From pub', d.from_pub));
  app.appendChild(el('div', {class:'card'}, el('div', {class:'card-body'}, ...rows)));
}

async function renderAddress(app, addr) {
  app.innerHTML = '';
  const d = await api(`/api/address/${encodeURIComponent(addr)}`);
  app.appendChild(el('h1', null, 'Account'));
  app.appendChild(el('div', {class:'card'}, el('div', {class:'card-body'},
    el('div', {style:'font-family:var(--mono);font-size:12px;word-break:break-all'}, d.address),
    el('div', {style:'font-size:32px;font-weight:700;font-family:var(--mono);margin-top:12px'}, fmtNum(d.public_balance) + ' BL'))));
  app.appendChild(el('div', {class:'stats'},
    statCard('Deposits', fmtNum(d.deposits)), statCard('Transfers out', fmtNum(d.transfers_out)),
    statCard('Withdrawals', fmtNum(d.withdrawals))));
  if (!d.recent_txs.length) { app.appendChild(el('div', {class:'card'}, empty('No txs'))); return; }
  app.appendChild(el('div', {class:'card'}, el('table', null,
    el('thead', null, el('tr', null, el('th',null,'Type'), el('th',null,'Hash'), el('th',null,'Amount'), el('th',null,'Block'))),
    el('tbody', null, ...d.recent_txs.map(t => el('tr', null,
      el('td', null, el('span', {class:`badge badge-${t.kind}`}, t.kind)),
      el('td', {class:'hash'}, el('a', {href:`/tx/${t.hash}`, onclick:e=>nav(e,`/tx/${t.hash}`)}, short(t.hash, 12))),
      el('td', {class:'mono'}, t.value !== undefined ? `${t.value} BL` : `${t.fee} fee`),
      el('td', {class:'mono'}, `#${t.block}`)))))));
}

async function renderPool(app) {
  app.innerHTML = '';
  app.appendChild(el('h1', null, 'Shielded Pool'));
  const d = await api('/api/pool');
  app.appendChild(el('div', {class:'stats'},
    statCard('Commitments', fmtNum(d.commitments)),
    statCard('Nullifiers', fmtNum(d.nullifiers))));
  if (d.list.length) app.appendChild(el('div', {class:'card'}, el('div', {class:'card-body'},
    el('div', {class:'mono-list'}, ...d.list.map(c => el('div', {class:'row'}, c))))));
}

async function renderValidators(app) {
  app.innerHTML = '';
  app.appendChild(el('h1', null, 'Validators'));
  const d = await api('/api/validators');
  if (!d.validators.length) { app.appendChild(el('div', {class:'card'}, empty('No validators'))); return; }
  app.appendChild(el('div', {class:'card'}, el('table', null,
    el('tbody', null, ...d.validators.map(v => el('tr', null,
      el('td', {class:'mono'}, v.address), el('td', {class:'mono'}, `${v.stake} BL`)))))));
}

async function renderAnchor(app) {
  app.innerHTML = '';
  app.appendChild(el('h1', null, 'PoW Anchors'));
  const d = await api('/api/anchor');
  if (!d.anchors.length) { app.appendChild(el('div', {class:'card'}, empty('No anchors'))); return; }
  app.appendChild(el('div', {class:'card'}, el('table', null,
    el('thead', null, el('tr', null, el('th',null,'Height'), el('th',null,'Root'), el('th',null,'Hash'), el('th',null,'Bits'))),
    el('tbody', null, ...d.anchors.slice().reverse().map(a => el('tr', null,
      el('td', {class:'mono'}, `#${a.height}`),
      el('td', {class:'mono'}, short(a.state_root, 12)),
      el('td', {class:'mono'}, short(a.hash, 12)),
      el('td', {class:'mono'}, a.bits)))))));
}

function statCard(label, value) {
  return el('div', {class:'stat'}, el('div', {class:'stat-label'}, label), el('div', {class:'stat-value'}, value));
}
function infoRow(label, value) {
  return el('div', {class:'info-row'}, el('div', {class:'info-label'}, label), el('div', {class:'info-value'}, String(value)));
}

// Search
let searchTimer;
$('q').addEventListener('input', e => {
  clearTimeout(searchTimer);
  const q = e.target.value.trim();
  if (q.length < 2) { $('q-drop').classList.remove('show'); return; }
  searchTimer = setTimeout(async () => {
    const d = await api('/api/search?q=' + encodeURIComponent(q));
    if (!d.results.length) { $('q-drop').classList.remove('show'); return; }
    $('q-drop').innerHTML = d.results.map(r =>
      `<div class="search-item" data-type="${r.type}" data-value="${r.value}">
        <span>${r.label}</span><span class="type">${r.type}</span>
      </div>`).join('');
    $('q-drop').classList.add('show');
    $('q-drop').querySelectorAll('.search-item').forEach(item => {
      item.onclick = () => {
        const t = item.dataset.type, v = item.dataset.value;
        $('q-drop').classList.remove('show'); $('q').value = '';
        const url = t === 'block' ? `/block/${v}` : t === 'tx' ? `/tx/${v}` : `/address/${v}`;
        nav(null, url);
      };
    });
  }, 200);
});
document.addEventListener('click', e => {
  if (!e.target.closest('.search')) $('q-drop').classList.remove('show');
});

// Init
(async function() {
  const loaded = Wallet.load();
  if (loaded) {
    try { await Wallet.import(loaded.seed_hex, loaded.pub_hex, loaded.view_priv_hex, loaded.view_pub_hex); }
    catch(e) { console.error(e); }
  }
  updateLive();
  route();
})();
</script>
</body>
</html>
"""


# ─── HTTP Handler ────────────────────────────────────────────
class Handler(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def _send(self, status, body, ctype="application/json"):
        self.send_response(status)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Access-Control-Allow-Origin", "*")
        self.end_headers()
        try:
            self.wfile.write(body)
        except Exception:
            pass

    def do_GET(self):
        parsed = urlparse(self.path)
        path = parsed.path
        try:
            if path == "/api/stats":
                return self._send(200, json.dumps(api_stats(), default=js).encode())
            if path == "/api/blocks":
                return self._send(200, json.dumps(api_blocks(), default=js).encode())
            if path.startswith("/api/block/"):
                return self._send(200, json.dumps(api_block(int(path.split("/")[-1])), default=js).encode())
            if path == "/api/txs":
                return self._send(200, json.dumps(api_txs(), default=js).encode())
            if path.startswith("/api/tx/"):
                return self._send(200, json.dumps(api_tx(path.split("/")[-1]), default=js).encode())
            if path.startswith("/api/address/"):
                return self._send(200, json.dumps(api_address(path[len("/api/address/"):]), default=js).encode())
            if path == "/api/pool":
                return self._send(200, json.dumps(api_pool(), default=js).encode())
            if path == "/api/validators":
                return self._send(200, json.dumps(api_validators(), default=js).encode())
            if path == "/api/anchor":
                return self._send(200, json.dumps(api_anchor(), default=js).encode())
            if path.startswith("/api/wallet/balance"):
                q = parsed.query
                addr = unquote(q.split("addr=")[1].split("&")[0]) if "addr=" in q else ""
                return self._send(200, json.dumps(api_wallet_balance(addr), default=js).encode())
            if path == "/api/search":
                q = parsed.query[2:] if parsed.query.startswith("q=") else parsed.query
                return self._send(200, json.dumps(api_search(unquote(q)), default=js).encode())
        except Exception as e:
            return self._send(500, json.dumps({"error": str(e)}).encode())
        return self._send(200, HTML.encode("utf-8"), "text/html; charset=utf-8")

    def do_POST(self):
        parsed = urlparse(self.path)
        path = parsed.path
        try:
            n = int(self.headers.get("Content-Length", 0))
            body = json.loads(self.rfile.read(n)) if n else {}
        except Exception:
            body = {}
        try:
            if path == "/api/wallet/prepare-deposit":
                return self._send(200, json.dumps(api_wallet_prepare_deposit(body), default=js).encode())
            if path == "/api/wallet/deposit":
                return self._send(200, json.dumps(api_wallet_deposit(body), default=js).encode())
            if path == "/api/wallet/withdraw":
                return self._send(200, json.dumps(api_wallet_withdraw(body), default=js).encode())
            if path == "/api/wallet/transfer":
                return self._send(200, json.dumps(api_wallet_transfer(body), default=js).encode())
            if path == "/api/wallet/faucet":
                return self._send(200, json.dumps(api_wallet_faucet(body), default=js).encode())
        except Exception as e:
            return self._send(500, json.dumps({"error": str(e)}).encode())
        return self._send(404, b'{"error":"not found"}')


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--port", type=int, default=PORT)
    ap.add_argument("--open", action="store_true", default=True)
    args = ap.parse_args()
    print("=" * 55)
    print("  BLcoin Explorer — Full Wallet + Explorer")
    print("=" * 55)
    bootstrap()
    url = f"http://localhost:{args.port}/"
    print(f"\n[explorer] {url}")
    print("[explorer] Ctrl+C — stop\n")
    if args.open:
        threading.Timer(1.5, lambda: webbrowser.open(url)).start()
    srv = ThreadingHTTPServer(("localhost", args.port), Handler)
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        print("\n[explorer] stopped")


if __name__ == "__main__":
    main()