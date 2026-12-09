"""Генератор статического HTML-обозревателя BLcoin.

Использование:
    python -m blcoin.explorer --datadir ./data --output explorer.html
    python -m blcoin.explorer --datadir ./demo_data --output demo_explorer.html
"""

import argparse
import json
from pathlib import Path

from .chain import Blockchain


_TEMPLATE = """<!DOCTYPE html>
<html lang="ru">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>BLcoin Explorer</title>
<style>
  :root {
    --bg: #0a0d14;
    --panel: #11161f;
    --panel-2: #171d29;
    --border: #232c3d;
    --text: #d6deee;
    --muted: #7a89a6;
    --accent: #6ee7b7;
    --accent-2: #60a5fa;
    --warn: #fbbf24;
    --danger: #f87171;
    --mono: ui-monospace, SFMono-Regular, Menlo, Consolas, "Courier New", monospace;
  }
  * { box-sizing: border-box; }
  html, body { margin: 0; padding: 0; }
  body {
    background: var(--bg);
    color: var(--text);
    font: 14px/1.5 system-ui, -apple-system, "Segoe UI", Roboto, sans-serif;
  }
  header {
    padding: 20px 24px;
    border-bottom: 1px solid var(--border);
    background: linear-gradient(180deg, var(--panel), var(--bg));
    display: flex;
    align-items: center;
    gap: 16px;
    flex-wrap: wrap;
  }
  header h1 {
    margin: 0;
    font-size: 20px;
    letter-spacing: 0.5px;
  }
  header h1 span { color: var(--accent); }
  header .tagline {
    color: var(--muted);
    font-size: 12px;
    margin-left: 8px;
  }
  header .head-meta {
    margin-left: auto;
    font-family: var(--mono);
    font-size: 12px;
    color: var(--muted);
  }
  nav {
    display: flex;
    gap: 4px;
    padding: 12px 24px;
    border-bottom: 1px solid var(--border);
    background: var(--panel);
    position: sticky;
    top: 0;
    z-index: 10;
    flex-wrap: wrap;
    align-items: center;
  }
  nav button {
    background: transparent;
    color: var(--text);
    border: 1px solid transparent;
    padding: 6px 14px;
    border-radius: 8px;
    font: inherit;
    cursor: pointer;
  }
  nav button:hover { background: var(--panel-2); }
  nav button.active {
    background: var(--panel-2);
    border-color: var(--border);
    color: var(--accent);
  }
  nav input {
    margin-left: auto;
    background: var(--panel-2);
    border: 1px solid var(--border);
    color: var(--text);
    padding: 6px 12px;
    border-radius: 8px;
    font: inherit;
    min-width: 260px;
    outline: none;
  }
  nav input:focus { border-color: var(--accent-2); }
  main { padding: 24px; max-width: 1200px; margin: 0 auto; }
  h2 { font-size: 16px; color: var(--muted); margin: 24px 0 12px; font-weight: 500; text-transform: uppercase; letter-spacing: 1px; }
  h3 { font-size: 14px; color: var(--muted); margin: 20px 0 8px; }
  h4 { font-size: 13px; color: var(--muted); margin: 12px 0 6px; text-transform: uppercase; letter-spacing: 0.6px; }
  .stats {
    display: grid;
    grid-template-columns: repeat(auto-fill, minmax(160px, 1fr));
    gap: 12px;
    margin-bottom: 24px;
  }
  .stat {
    background: var(--panel);
    border: 1px solid var(--border);
    padding: 12px 14px;
    border-radius: 10px;
  }
  .stat-label { color: var(--muted); font-size: 11px; text-transform: uppercase; letter-spacing: 0.8px; }
  .stat-value { font-size: 20px; font-family: var(--mono); margin-top: 4px; color: var(--accent); }
  .block {
    background: var(--panel);
    border: 1px solid var(--border);
    border-radius: 10px;
    margin-bottom: 10px;
    overflow: hidden;
  }
  .block summary {
    padding: 12px 16px;
    cursor: pointer;
    list-style: none;
    display: flex;
    align-items: center;
    gap: 16px;
  }
  .block summary::-webkit-details-marker { display: none; }
  .block summary:hover { background: var(--panel-2); }
  .block .row { display: flex; align-items: center; gap: 12px; flex: 1; flex-wrap: wrap; }
  .block-height { color: var(--accent-2); font-family: var(--mono); font-weight: 600; min-width: 44px; }
  .block[open] summary { border-bottom: 1px solid var(--border); background: var(--panel-2); }
  .hash { font-family: var(--mono); font-size: 12px; color: var(--text); }
  .muted { color: var(--muted); font-size: 12px; }
  .spacer { flex: 1; }
  .pill {
    background: var(--panel-2);
    border: 1px solid var(--border);
    padding: 2px 10px;
    border-radius: 999px;
    font-size: 11px;
    color: var(--muted);
  }
  .section { padding: 8px 16px 16px; }
  .tx-card {
    background: var(--panel-2);
    border: 1px solid var(--border);
    border-radius: 8px;
    padding: 10px 12px;
    margin-bottom: 8px;
    display: flex;
    gap: 12px;
    align-items: flex-start;
  }
  .badge {
    font-size: 10px;
    font-weight: 700;
    letter-spacing: 0.8px;
    padding: 3px 8px;
    border-radius: 6px;
    white-space: nowrap;
  }
  .badge.green { background: rgba(110,231,183,0.12); color: var(--accent); border: 1px solid rgba(110,231,183,0.3); }
  .badge.blue  { background: rgba(96,165,250,0.12); color: var(--accent-2); border: 1px solid rgba(96,165,250,0.3); }
  .badge.amber { background: rgba(251,191,36,0.12); color: var(--warn); border: 1px solid rgba(251,191,36,0.3); }
  .tx-body { flex: 1; display: grid; gap: 3px; }
  .kv { display: flex; gap: 8px; font-size: 12px; align-items: baseline; }
  .kv .k { color: var(--muted); min-width: 90px; }
  .kv .v { font-family: var(--mono); }
  .sub { color: var(--muted); font-size: 11px; margin-top: 6px; text-transform: uppercase; letter-spacing: 0.5px; }
  .sub-row { font-family: var(--mono); font-size: 11px; color: var(--text); padding-left: 8px; opacity: 0.85; }
  .empty { padding: 16px; color: var(--muted); font-size: 12px; font-style: italic; }
  .mono-list {
    background: var(--panel);
    border: 1px solid var(--border);
    border-radius: 10px;
    padding: 8px 16px;
    font-family: var(--mono);
    font-size: 12px;
  }
  .mono-list .row { padding: 4px 0; border-bottom: 1px solid var(--border); }
  .mono-list .row:last-child { border-bottom: none; }
  .hidden { display: none !important; }
  footer {
    text-align: center;
    color: var(--muted);
    font-size: 11px;
    padding: 32px 24px;
    border-top: 1px solid var(--border);
    margin-top: 32px;
  }
  .note {
    background: rgba(96,165,250,0.06);
    border: 1px solid rgba(96,165,250,0.2);
    border-radius: 10px;
    padding: 12px 16px;
    font-size: 12px;
    color: var(--muted);
    margin-bottom: 20px;
  }
  .note strong { color: var(--accent-2); }
</style>
</head>
<body>
<header>
  <h1><span>◈</span> BLcoin Explorer</h1>
  <span class="tagline">compliant-by-design privacy chain</span>
  <div class="head-meta">
    height <span id="head-height"></span> ·
    <span id="head-hash" title="head hash"></span>
  </div>
</header>
<nav id="tabs"></nav>
<main>
  <div id="view"></div>
</main>
<footer>
  Сгенерировано из chain.json · все суммы shielded-транзакций зашифрованы ·
  view-ключ не входит в публичный обозреватель
</footer>
<script>
const DATA = __BL_DATA__;

const TABS = [
  {id: 'overview', label: 'Overview'},
  {id: 'blocks',   label: 'Blocks'},
  {id: 'txs',      label: 'Transactions'},
  {id: 'pool',     label: 'Shielded pool'},
];

const state = { view: 'overview', q: '' };

function short(s, n) {
  n = n || 10;
  if (s == null) return '';
  s = String(s);
  return s.length > 2*n + 3 ? s.slice(0, n) + '…' + s.slice(-n) : s;
}

function ts(t) {
  const d = new Date(t * 1000);
  return d.toISOString().replace('T', ' ').slice(0, 19) + ' UTC';
}

function el(tag, attrs) {
  const e = document.createElement(tag);
  if (attrs) {
    for (const k in attrs) {
      const v = attrs[k];
      if (k === 'class') e.className = v;
      else if (k === 'title') e.title = v;
      else if (k.startsWith('on')) e.addEventListener(k.slice(2), v);
      else e.setAttribute(k, v);
    }
  }
  for (let i = 2; i < arguments.length; i++) {
    const c = arguments[i];
    if (c == null || c === false) continue;
    if (Array.isArray(c)) {
      for (const cc of c) if (cc != null) e.appendChild(typeof cc === 'string' ? document.createTextNode(cc) : cc);
    } else if (typeof c === 'string') {
      e.appendChild(document.createTextNode(c));
    } else {
      e.appendChild(c);
    }
  }
  return e;
}

function hashSpan(h) { return el('span', {class: 'hash', title: h}, short(h)); }
function badge(text, color) { return el('span', {class: 'badge ' + color}, text); }
function kv(k, v) { return el('div', {class: 'kv'}, el('span', {class: 'k'}, k), el('span', {class: 'v'}, String(v))); }

function statCard(label, value) {
  return el('div', {class: 'stat'},
    el('div', {class: 'stat-label'}, label),
    el('div', {class: 'stat-value'}, String(value)));
}

function totalCounts() {
  let dep = 0, tr = 0, wd = 0;
  for (const b of DATA.blocks) {
    dep += (b.deposits || []).length;
    tr  += (b.transfers || []).length;
    wd  += (b.withdrawals || []).length;
  }
  return { dep, tr, wd, total: dep + tr + wd };
}

function statsCards() {
  const c = totalCounts();
  return el('div', {class: 'stats'},
    statCard('Height', DATA.height),
    statCard('Blocks', DATA.blocks.length),
    statCard('Transactions', c.total),
    statCard('Deposits', c.dep),
    statCard('Shielded transfers', c.tr),
    statCard('Withdrawals', c.wd),
    statCard('Shielded notes', DATA.pool.commitment_count),
    statCard('Spent nullifiers', DATA.pool.nullifier_count));
}

function depositRow(d) {
  return el('div', {class: 'tx-card'},
    badge('DEPOSIT', 'green'),
    el('div', {class: 'tx-body'},
      kv('value', d.value + ' BL'),
      kv('to', short(d.to_spend_pub)),
      kv('commitment', short(d.commitment)),
      kv('tx', short(d.hash))));
}

function transferRow(t) {
  const inputs = (t.inputs || []).map(i =>
    el('div', {class: 'sub-row'}, 'nullifier ' + short(i.nullifier, 8) + '  ·  commitment ' + short(i.commitment, 8)));
  const outputs = (t.outputs || []).map((o, idx) =>
    el('div', {class: 'sub-row'},
      '[' + idx + '] commitment ' + short(o.commitment, 8) +
      (o.disclosure ? '  ·  🔒 outgoing disclosure' : '')));
  return el('div', {class: 'tx-card'},
    badge('TRANSFER', 'blue'),
    el('div', {class: 'tx-body'},
      kv('fee', t.fee + ' BL'),
      kv('inputs', (t.inputs || []).length),
      kv('outputs', (t.outputs || []).length),
      kv('tx', short(t.hash)),
      el('div', {class: 'sub'}, 'Inputs'),
      ...inputs,
      el('div', {class: 'sub'}, 'Outputs'),
      ...outputs));
}

function withdrawRow(w) {
  return el('div', {class: 'tx-card'},
    badge('WITHDRAW', 'amber'),
    el('div', {class: 'tx-body'},
      kv('value', w.value + ' BL'),
      kv('nullifier', short(w.input.nullifier)),
      kv('to', short(w.to_pub)),
      kv('tx', short(w.hash))));
}

function blockCard(b, expand) {
  const c = (b.deposits || []).length + (b.transfers || []).length + (b.withdrawals || []).length;
  const det = el('details', {class: 'block'},
    el('summary', {},
      el('div', {class: 'row'},
        el('span', {class: 'block-height'}, '#' + b.height),
        hashSpan(b.hash),
        el('span', {class: 'muted'}, ts(b.timestamp)),
        el('span', {class: 'spacer'}),
        el('span', {class: 'pill'}, c + ' tx'))));
  if (expand) det.open = true;

  if ((b.deposits || []).length) {
    det.appendChild(el('div', {class: 'section'},
      el('h4', {}, 'Deposits'), ...b.deposits.map(depositRow)));
  }
  if ((b.transfers || []).length) {
    det.appendChild(el('div', {class: 'section'},
      el('h4', {}, 'Shielded transfers'), ...b.transfers.map(transferRow)));
  }
  if ((b.withdrawals || []).length) {
    det.appendChild(el('div', {class: 'section'},
      el('h4', {}, 'Withdrawals'), ...b.withdrawals.map(withdrawRow)));
  }
  if (!c) det.appendChild(el('div', {class: 'empty'}, 'Genesis block — no transactions'));
  return det;
}

function renderOverview() {
  const latest = DATA.blocks.slice().reverse().slice(0, 10);
  return el('div', {},
    statsCards(),
    el('div', {class: 'note'},
      el('strong', {}, 'Приватность: '),
      'суммы и адреса в shielded-транзакциях зашифрованы; обозреватель показывает только commitments и nullifiers. ' +
      'Для расшифровки конкретной транзакции нужен view-ключ владельца (selective disclosure).'),
    el('h2', {}, 'Latest blocks'),
    ...latest.map(function(b, i) { return blockCard(b, i === 0); }));
}

function renderBlocks() {
  return el('div', {},
    el('h2', {}, 'All blocks (' + DATA.blocks.length + ')'),
    ...DATA.blocks.slice().reverse().map(function(b) { return blockCard(b, false); }));
}

function renderTxs() {
  const items = [];
  for (const b of DATA.blocks.slice().reverse()) {
    for (const d of (b.deposits || []))    items.push({kind: 'deposit',  h: b.height, d: d});
    for (const t of (b.transfers || []))   items.push({kind: 'transfer', h: b.height, d: t});
    for (const w of (b.withdrawals || [])) items.push({kind: 'withdraw', h: b.height, d: w});
  }
  return el('div', {},
    el('h2', {}, 'All transactions (' + items.length + ')'),
    ...items.map(function(it) {
      const row = it.kind === 'deposit' ? depositRow(it.d)
                : it.kind === 'transfer' ? transferRow(it.d)
                : withdrawRow(it.d);
      row.appendChild(el('div', {class: 'muted', style: 'align-self:center;font-size:11px'}, 'block #' + it.h));
      return row;
    }));
}

function renderPool() {
  const commitments = Object.keys(DATA.pool.commitments);
  const nullifiers = DATA.pool.nullifiers;
  return el('div', {},
    el('h2', {}, 'Shielded pool'),
    el('div', {class: 'stats'},
      statCard('Commitments (notes)', commitments.length),
      statCard('Nullifiers (spent)', nullifiers.length),
      statCard('Anonymity set (proxy)', commitments.length)),
    el('div', {class: 'note'},
      el('strong', {}, 'Anonymity set: '),
      'размер shielded-пула. Чем больше нот, тем сложнее связать вход с выходом по таймингам. ' +
      'Nullifier — детерминированный маркер потраченной ноты; его связь с commitment известна только владельцу view-ключа.'),
    el('h3', {}, 'Commitments (' + commitments.length + ')'),
    commitments.length
      ? el('div', {class: 'mono-list'}, ...commitments.map(function(c) {
          const entry = DATA.pool.commitments[c];
          return el('div', {class: 'row'}, short(c, 20) + '  ·  tx ' + short(entry.tx_hash, 6));
        }))
      : el('div', {class: 'empty'}, 'Пул пуст'),
    el('h3', {}, 'Spent nullifiers (' + nullifiers.length + ')'),
    nullifiers.length
      ? el('div', {class: 'mono-list'}, ...nullifiers.map(function(n) {
          return el('div', {class: 'row'}, short(n, 20));
        }))
      : el('div', {class: 'empty'}, 'Нет потраченных нот'));
}

function renderTabs() {
  const nav = document.getElementById('tabs');
  nav.innerHTML = '';
  for (const t of TABS) {
    const btn = el('button', {
      class: state.view === t.id ? 'active' : '',
      onclick: function() { state.view = t.id; renderTabs(); renderView(); }
    }, t.label);
    nav.appendChild(btn);
  }
  const input = el('input', {
    placeholder: '🔎 поиск по hash / commitment / nullifier',
    value: state.q,
    oninput: function(e) { state.q = e.target.value; applyFilter(); }
  });
  nav.appendChild(input);
}

function renderView() {
  const root = document.getElementById('view');
  root.innerHTML = '';
  let body;
  switch (state.view) {
    case 'blocks': body = renderBlocks(); break;
    case 'txs':    body = renderTxs();    break;
    case 'pool':   body = renderPool();   break;
    default:       body = renderOverview();
  }
  root.appendChild(body);
  applyFilter();
}

function applyFilter() {
  const q = state.q.trim().toLowerCase();
  const root = document.getElementById('view');
  root.querySelectorAll('.block, .tx-card').forEach(function(node) {
    if (!q) { node.classList.remove('hidden'); return; }
    const t = (node.textContent || '').toLowerCase();
    node.classList.toggle('hidden', t.indexOf(q) === -1);
  });
}

// Header meta
document.getElementById('head-height').textContent = DATA.height;
const hh = document.getElementById('head-hash');
hh.textContent = short(DATA.head, 8);
hh.title = DATA.head;

// Initial render
renderTabs();
renderView();
</script>
</body>
</html>
"""


def build_payload(chain: Blockchain) -> dict:
    """Сериализует состояние цепи в JSON-безопасный формат для встраивания в HTML."""
    pool = chain.pool.to_dict()
    return {
        "height": chain.height(),
        "head": chain.head().hash.hex(),
        "blocks": [b.to_dict() for b in chain.blocks],
        "pool": {
            "commitments": pool["commitments"],
            "nullifiers": pool["nullifiers"],
            "tx_index": pool["tx_index"],
            "commitment_count": len(pool["commitments"]),
            "nullifier_count": len(pool["nullifiers"]),
        },
        "public_balances": {k.hex(): v for k, v in chain.public_balances.items()},
    }


def generate_html(chain: Blockchain) -> str:
    payload = build_payload(chain)
    # json.dumps безопасен для встраивания в <script>: hex/int, без '<' и '</script>'
    return _TEMPLATE.replace("__BL_DATA__", json.dumps(payload, separators=(",", ":")))


def main(argv=None):
    ap = argparse.ArgumentParser(prog="blcoin-explorer")
    ap.add_argument("--datadir", default="./data")
    ap.add_argument("--output", default="explorer.html")
    args = ap.parse_args(argv)

    chain_path = Path(args.datadir) / "chain.json"
    if not chain_path.exists():
        raise SystemExit(
            f"chain.json не найден: {chain_path}\n"
            f"Сначала запустите: python -m blcoin --datadir {args.datadir} init"
        )

    chain = Blockchain.load(str(chain_path))
    html = generate_html(chain)
    Path(args.output).write_text(html, encoding="utf-8")
    print(
        f"wrote {args.output}  "
        f"({chain.height()} blocks, "
        f"{len(chain.pool.commitments)} commitments, "
        f"{len(chain.pool.nullifiers)} nullifiers)"
    )


if __name__ == "__main__":
    main()