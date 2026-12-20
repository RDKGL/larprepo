"""CLI entry point for `python3 -m larpinstaller`."""

import argparse
import sys

from . import __version__
from .tui.menu import run_tui


def main() -> None:
    parser = argparse.ArgumentParser(
        prog="larpinstaller",
        description="LarpLinux TUI Installer (Arch-based, automatic Limine bootloader)",
    )
    parser.add_argument(
        "--demo",
        action="store_true",
        help="Запустить безопасный визуальный демо-режим (без изменений на диске)",
    )
    parser.add_argument(
        "--demo-nvidia",
        default="",
        metavar="GPU",
        help="Симулировать видеокарту NVIDIA при проверке (напр. 'NVIDIA GeForce GTX 680')",
    )
    parser.add_argument(
        "--version",
        action="version",
        version=f"larpinstaller {__version__}",
    )
    args = parser.parse_args()

    if not sys.stdout.isatty():
        print("Ошибка: larpinstaller нужно запускать в интерактивном терминале.")
        sys.exit(1)

    try:
        run_tui(demo_mode=args.demo, demo_nvidia=args.demo_nvidia)
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
