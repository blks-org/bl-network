"""check.py — диагностика проекта. Запуск: python check.py"""

import importlib
import sys
from pathlib import Path

ROOT = Path(__file__).parent
OK, FAIL = "✅", "❌"

def has(rel):
    return (ROOT / rel).exists()

def try_import(name):
    try:
        importlib.import_module(name)
        return True
    except Exception as e:
        print(f"    {FAIL} {name}: {e}")
        return False

print("=" * 55)
print("  BLcoin + PPN — проверка проекта")
print("=" * 55)
print(f"Python: {sys.version.split()[0]}")
print(f"Корень: {ROOT}\n")

print("Файлы в blcoin\\ppn\\:")
for f in ["__init__", "onion", "htlc", "channel", "payment",
          "timing", "routing", "compliance", "settlement",
          "cli", "explorer", "demo", "demo_htlc", "demo_bridge",
          "tests", "webserver", "persistence", "range_proof"]:
    print(f"  {OK if has(f'blcoin/ppn/{f}.py') else FAIL} {f}.py")

print("\nФайлы в корне:")
for f in ["demo.py", "run.py", "run_explorer.py", "run_all.bat",
          "requirements.txt", "pytest.ini", "README.md"]:
    print(f"  {OK if has(f) else FAIL} {f}")

print("\nДанные (пересоздаются demo.py):")
for f in ["data/chain.json", "data/wallet.json",
          "demo_data/chain.json", "demo_data/alice.json"]:
    print(f"  {OK if has(f) else FAIL} {f}")

print("\nИмпорты:")
mods = [
    ("blcoin", "core"),
    ("blcoin.wallet", "Wallet"),
    ("blcoin.chain", "Blockchain"),
    ("blcoin.ppn", "PaymentSession/HTLC/Channel"),
    ("blcoin.ppn.webserver", "webserver"),
]
for m, desc in mods:
    if try_import(m):
        print(f"    {OK} {m} ({desc})")

print("\n" + "=" * 55)
print("  Что делать:")
print("=" * 55)

if not has("blcoin/ppn/webserver.py"):
    print("  • webserver.py отсутствует — создай (см. чат)")
if not has("run_explorer.py"):
    print("  • run_explorer.py отсутствует — создай (см. чат)")
if not has("data/chain.json"):
    print("  • Нет данных — запусти: python demo.py")
if not has(".gitignore"):
    print("  • Нет .gitignore — создай")

print("\n  Базовый запуск:")
print("    python demo.py                    # BLcoin базовое демо")
print("    python -m blcoin.ppn.demo         # PPN peeling")
print("    python -m blcoin.ppn.demo_htlc    # HTLC atomicity")
print("    python -m blcoin.ppn.demo_bridge  # PHP bridge")
print("    python -m pytest -q blcoin\\ppn\\tests.py   # 14 tests")
print("    python -m pytest -q tests\\                 # 7 tests")