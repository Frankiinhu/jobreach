"""Instalador cross-platform (Windows, Linux e macOS) usando apenas stdlib.

Uso:
  python scripts/setup.py                # instalação padrão
  python scripts/setup.py --dev          # inclui pytest, ruff e mypy
  python scripts/setup.py --semantic     # inclui fastembed (embeddings locais)
  python scripts/setup.py --check        # apenas diagnostica o ambiente
  python scripts/setup.py --no-init      # não executa cli.py init ao final
"""
from __future__ import annotations

import argparse
import os
import platform
import shutil
import subprocess
import sys
import venv
from pathlib import Path
from typing import Optional

BASE_DIR = Path(__file__).resolve().parent.parent
MIN_PYTHON = (3, 11)

TEMPLATES: tuple[tuple[str, str], ...] = (
    (".env.example", ".env"),
    ("profile.example.yaml", "profile.yaml"),
    ("watchlist.example.yaml", "watchlist.yaml"),
)


def is_python_supported(version_info: Optional[tuple[int, ...]] = None) -> bool:
    ver = version_info if version_info is not None else tuple(sys.version_info[:2])
    return (ver[0], ver[1]) >= MIN_PYTHON


def python_install_hint(os_name: Optional[str] = None) -> str:
    system = (os_name or platform.system()).lower()
    if system == "windows":
        return (
            "Instale Python 3.11+ em https://www.python.org/downloads/ "
            '(marque "Add Python to PATH") ou via: winget install Python.Python.3.13'
        )
    if system == "darwin":
        return (
            "Instale Python 3.11+ via Homebrew: brew install python@3.13 "
            "ou baixe em https://www.python.org/downloads/"
        )
    return (
        "Instale Python 3.11+ e venv pelo gerenciador de pacotes:\n"
        "  Debian/Ubuntu: sudo apt update && sudo apt install python3 python3-venv python3-pip\n"
        "  Fedora:        sudo dnf install python3 python3-pip\n"
        "  Arch:          sudo pacman -S python python-pip"
    )


def venv_python_path(venv_dir: Path, os_name: Optional[str] = None) -> Path:
    system = (os_name or platform.system()).lower()
    if system == "windows":
        return venv_dir / "Scripts" / "python.exe"
    return venv_dir / "bin" / "python"


def copy_missing_templates(base_dir: Path, templates: tuple[tuple[str, str], ...] = TEMPLATES) -> list[str]:
    copied: list[str] = []
    for src_name, dst_name in templates:
        src = base_dir / src_name
        dst = base_dir / dst_name
        if src.exists() and not dst.exists():
            shutil.copy2(src, dst)
            copied.append(dst_name)
    return copied


def run_check(base_dir: Path = BASE_DIR) -> int:
    system = platform.system()
    ver = f"{sys.version_info.major}.{sys.version_info.minor}.{sys.version_info.micro}"
    print(f"Sistema: {system} ({platform.machine()}) | Python: {ver}")
    ok = True
    if is_python_supported():
        print("[OK] Versão do Python >= 3.11")
    else:
        print(f"[ERRO] Python {ver} não suportado. {python_install_hint(system)}")
        ok = False

    vpy = venv_python_path(base_dir / ".venv", system)
    if vpy.exists():
        print(f"[OK] Virtualenv encontrada: {vpy}")
    else:
        print(f"[AVISO] Virtualenv ainda não criada ({vpy}). Rode: python scripts/setup.py")

    for _, dst_name in TEMPLATES:
        dst = base_dir / dst_name
        status = "[OK]" if dst.exists() else "[AVISO]"
        print(f"{status} {dst_name} {'presente' if dst.exists() else 'ausente (será criado do .example)'}")
    return 0 if ok else 1


def create_venv(venv_dir: Path) -> Path:
    vpy = venv_python_path(venv_dir)
    if vpy.exists():
        print(f"Reutilizando ambiente virtual existente em {venv_dir}")
        return vpy
    print(f"Criando ambiente virtual em {venv_dir}...")
    try:
        builder = venv.EnvBuilder(with_pip=True)
        builder.create(venv_dir)
    except Exception as exc:
        system = platform.system().lower()
        print(f"[ERRO] Falha ao criar ambiente virtual: {exc}", file=sys.stderr)
        if system == "linux":
            print(
                "Dica Debian/Ubuntu: instale o pacote venv com `sudo apt install python3-venv` e tente novamente.",
                file=sys.stderr,
            )
        raise
    return vpy


def _pip_install(vpy: Path, args: list[str]) -> None:
    env = os.environ.copy()
    env["PYTHONUTF8"] = "1"
    subprocess.run([str(vpy), "-m", "pip", *args], check=True, env=env)


def main(argv: Optional[list[str]] = None) -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    if hasattr(sys.stderr, "reconfigure"):
        sys.stderr.reconfigure(encoding="utf-8", errors="replace")

    parser = argparse.ArgumentParser(description="Instalador cross-platform do JobReach")
    parser.add_argument("--dev", action="store_true", help="instala dependências de desenvolvimento (pytest, ruff, mypy)")
    parser.add_argument("--semantic", action="store_true", help="instala dependências opcionais de embeddings locais")
    parser.add_argument("--check", action="store_true", help="apenas verifica o ambiente sem alterar arquivos")
    parser.add_argument("--no-init", action="store_true", help="não executa `cli.py init` ao final")
    args = parser.parse_args(argv)

    if args.check:
        return run_check(BASE_DIR)

    if not is_python_supported():
        ver = f"{sys.version_info.major}.{sys.version_info.minor}.{sys.version_info.micro}"
        print(f"[ERRO] Python {ver} é antigo. É necessário Python 3.11+.\n{python_install_hint()}", file=sys.stderr)
        return 1

    try:
        vpy = create_venv(BASE_DIR / ".venv")
        _pip_install(vpy, ["install", "--upgrade", "pip"])
        _pip_install(vpy, ["install", "-r", str(BASE_DIR / "requirements.txt")])
        if args.dev:
            _pip_install(vpy, ["install", "-r", str(BASE_DIR / "requirements-dev.txt")])
        if args.semantic:
            _pip_install(vpy, ["install", "-r", str(BASE_DIR / "requirements-semantic.txt")])
    except subprocess.CalledProcessError as exc:
        print(f"[ERRO] Falha durante instalação de dependências (código {exc.returncode}).", file=sys.stderr)
        return exc.returncode or 1
    except Exception:
        return 1

    (BASE_DIR / "data").mkdir(parents=True, exist_ok=True)
    copied = copy_missing_templates(BASE_DIR)
    if copied:
        print("Arquivos criados a partir dos exemplos:", ", ".join(copied))

    if not args.no_init:
        env = os.environ.copy()
        env["PYTHONUTF8"] = "1"
        subprocess.run([str(vpy), str(BASE_DIR / "cli.py"), "init"], check=True, cwd=str(BASE_DIR), env=env)

    print("\nPronto! Edite profile.yaml, watchlist.yaml e .env conforme necessário.")
    if platform.system().lower() == "windows":
        print("Para abrir o dashboard: scripts\\run_dashboard.bat")
    else:
        print("Para abrir o dashboard: ./scripts/run_dashboard.sh")
    return 0


if __name__ == "__main__":
    sys.exit(main())
