"""fix_crypto.py — автодиагностика и фикс 'DLL load failed' на Python 3.15.

Запуск (любым доступным Python):
    python fix_crypto.py

Что делает:
    1. Проверяет импорт cryptography на текущем Python.
    2. Если импорт работает — выходит с кодом 0.
    3. Если падает с DLL load failed — ищет альтернативные Python
       (в порядке приоритета: 3.14, 3.13, 3.12).
    4. Создаёт .venv на найденном Python.
    5. Устанавливает cryptography + pytest в этот .venv.
    6. Проверяет импорт blcoin.chain через новый .venv.
    7. Печатает инструкцию, как запускать проект дальше.

Совместим с Windows (py launcher) и Linux/macOS (python3.x).
"""

import os
import platform
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
VENV_DIR = ROOT / ".venv"
CANDIDATE_VERSIONS = ["3.14", "3.13", "3.12"]


# ─── helpers ──────────────────────────────────────────────────
def is_windows() -> bool:
    return platform.system() == "Windows"


def venv_python() -> Path:
    if is_windows():
        return VENV_DIR / "Scripts" / "python.exe"
    return VENV_DIR / "bin" / "python"


def check_import(python_exe: Path, code: str) -> tuple[bool, str]:
    """Запустить код в python_exe. Вернуть (ok, stdout+stderr)."""
    try:
        r = subprocess.run(
            [str(python_exe), "-c", code],
            capture_output=True, text=True, timeout=60,
        )
        out = (r.stdout or "") + (r.stderr or "")
        return r.returncode == 0, out.strip()
    except Exception as e:
        return False, f"exception: {e}"


def find_python(version: str) -> str | None:
    """Найти executable для указанной версии.

    Windows: py -3.14
    POSIX:   python3.14
    """
    if is_windows():
        try:
            r = subprocess.run(["py", f"-{version}", "-c", "print('ok')"],
                               capture_output=True, text=True, timeout=10)
            if r.returncode == 0 and "ok" in r.stdout:
                return f"py -{version}"
        except Exception:
            return None
        return None
    # POSIX
    for name in (f"python{version}", f"python{version.replace('.', '')}"):
        path = shutil.which(name)
        if path:
            return path
    return None


def run(cmd: list[str], cwd: Path | None = None) -> tuple[int, str]:
    """Запустить команду, вернуть (rc, вывод)."""
    print(f"  $ {' '.join(cmd)}")
    try:
        r = subprocess.run(cmd, cwd=str(cwd) if cwd else None,
                           capture_output=True, text=True, timeout=600)
        out = (r.stdout or "") + (r.stderr or "")
        if out.strip():
            for line in out.strip().splitlines():
                print(f"    {line}")
        return r.returncode, out
    except Exception as e:
        print(f"    [error] {e}")
        return 1, str(e)


# ─── main ─────────────────────────────────────────────────────
def main() -> int:
    print("=" * 60)
    print("  fix_crypto.py — диагностика cryptography")
    print("=" * 60)
    print(f"  Текущий Python: {sys.executable}")
    print(f"  Версия:         {platform.python_version()}")
    print(f"  Платформа:      {platform.platform()}")
    print(f"  Проект:         {ROOT}")
    print()

    # 1. Проверка текущего Python
    print("[1/5] Проверка импорта cryptography на текущем Python...")
    ok, out = check_import(
        Path(sys.executable),
        "from cryptography.hazmat.primitives.asymmetric.ed25519 "
        "import Ed25519PrivateKey; print('OK')",
    )
    if ok:
        print("  ✓ cryptography работает — фикс не нужен.")
        return check_blcoin(Path(sys.executable))
    print(f"  ✗ Импорт падает: {out.splitlines()[-1] if out else '?'}")

    # 2. Поиск альтернативного Python
    print("\n[2/5] Поиск альтернативного Python (3.14 → 3.13 → 3.12)...")
    chosen = None
    for ver in CANDIDATE_VERSIONS:
        exe = find_python(ver)
        if exe:
            print(f"  ✓ найден: {ver}  ({exe})")
            chosen = (ver, exe)
            break
        print(f"  ✗ {ver}: не установлен")

    if not chosen:
        print("\n[!] Ни один из 3.12/3.13/3.14 не найден.")
        print("    Установите Python 3.14 через:")
        print("        winget install -e --id Python.Python.3.14")
        print("    и запустите fix_crypto.py ещё раз.")
        return 2

    ver, exe = chosen

    # 3. Создание venv
    print(f"\n[3/5] Создание .venv на Python {ver}...")
    if VENV_DIR.exists():
        print(f"  [i] {VENV_DIR} уже существует — удаляю.")
        shutil.rmtree(VENV_DIR, ignore_errors=True)

    if is_windows():
        rc, _ = run(["py", f"-{ver}", "-m", "venv", str(VENV_DIR)])
    else:
        rc, _ = run([exe, "-m", "venv", str(VENV_DIR)])
    if rc != 0:
        print("  ✗ Не удалось создать venv.")
        return 3

    vpy = venv_python()
    if not vpy.exists():
        print(f"  ✗ Не найден {vpy}")
        return 3
    print(f"  ✓ venv создан: {VENV_DIR}")

    # 4. Установка зависимостей
    print("\n[4/5] Установка зависимостей в .venv...")
    run([str(vpy), "-m", "pip", "install", "--upgrade", "pip"], cwd=ROOT)

    if (ROOT / "requirements.txt").exists():
        rc, _ = run([str(vpy), "-m", "pip", "install", "-r",
                     "requirements.txt"], cwd=ROOT)
    else:
        rc, _ = run([str(vpy), "-m", "pip", "install",
                     "cryptography>=41.0.0", "pytest>=7.4.0"], cwd=ROOT)
    if rc != 0:
        print("  ✗ Установка зависимостей провалилась.")
        return 4

    # 5. Проверка
    print("\n[5/5] Проверка импорта через .venv...")
    return check_blcoin(vpy)


def check_blcoin(python_exe: Path) -> int:
    print(f"  Python: {python_exe}")
    ok, out = check_import(
        python_exe,
        "from blcoin.chain import Blockchain; "
        "c = Blockchain(); "
        "print('OK', c.state_root().hex()[:16])",
    )
    if ok:
        print(f"  ✓ blcoin.chain импортируется: {out}")
        print()
        print("=" * 60)
        print("  ГОТОВО. Как запускать дальше:")
        print("=" * 60)
        if is_windows():
            print(f"    {VENV_DIR}\\Scripts\\activate")
            print("    python -m pytest tests/test_hybrid_state.py -v")
            print("    python demo.py")
            print("    python unified_explorer.py")
        else:
            print(f"    source {VENV_DIR}/bin/activate")
            print("    python -m pytest tests/test_hybrid_state.py -v")
            print("    python demo.py")
            print("    python unified_explorer.py")
        print()
        print("  Или через обёртку (без активации venv):")
        print("    python run_bl.py -m pytest tests/test_hybrid_state.py -v")
        print("    python run_bl.py demo.py")
        print()
        return 0
    print(f"  ✗ blcoin.chain всё ещё падает: {out}")
    return 5


if __name__ == "__main__":
    sys.exit(main())