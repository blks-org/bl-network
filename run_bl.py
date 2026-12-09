"""run_bl.py — универсальная обёртка для запуска проекта через .venv.

Использование:
    python run_bl.py -m pytest tests/test_hybrid_state.py -v
    python run_bl.py demo.py
    python run_bl.py unified_explorer.py
    python run_bl.py -c "from blcoin.chain import Blockchain; print('OK')"

Если .venv существует — запускает через .venv\\Scripts\\python.exe (Windows)
или .venv/bin/python (Linux/macOS).
Иначе — через текущий Python (с предупреждением).
"""

import os
import platform
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
VENV_DIR = ROOT / ".venv"


def venv_python() -> Path:
    if platform.system() == "Windows":
        return VENV_DIR / "Scripts" / "python.exe"
    return VENV_DIR / "bin" / "python"


def main() -> int:
    vpy = venv_python()

    if not vpy.exists():
        print(f"[run_bl] .venv не найден в {VENV_DIR}")
        print("[run_bl] Сначала запустите:  python fix_crypto.py")
        print("[run_bl] Пока запускаю через текущий Python (может упасть):")
        print(f"[run_bl]   {sys.executable}")
        vpy = Path(sys.executable)

    args = sys.argv[1:]
    if not args:
        print("Использование: python run_bl.py <команда>")
        print("Примеры:")
        print("  python run_bl.py -m pytest tests/ -v")
        print("  python run_bl.py demo.py")
        print("  python run_bl.py unified_explorer.py")
        return 1

    # venv python — это отдельный исполняемый файл, передаём ему все аргументы
    cmd = [str(vpy)] + args
    # Если текущий Python тоже venv-python, exec'а не будет —
    # запустим как subprocess, чтобы корректно пробросить вывод и код возврата.
    env = os.environ.copy()
    # Не даём PYTHONPATH из текущего окружения утащить не туда
    env.pop("PYTHONPATH", None)

    print(f"[run_bl] {vpy}")
    print(f"[run_bl] $ {' '.join(args)}")
    sys.stdout.flush()

    try:
        r = subprocess.run(cmd, cwd=str(ROOT), env=env)
        return r.returncode
    except KeyboardInterrupt:
        return 130


if __name__ == "__main__":
    sys.exit(main())