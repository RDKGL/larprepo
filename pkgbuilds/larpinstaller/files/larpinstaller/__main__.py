"""CLI entry point for `python3 -m larpinstaller`."""

import argparse
import os
from pathlib import Path
import re
import subprocess
import sys

from . import __version__
from .tui.menu import run_tui


def is_live_iso() -> bool:
    """Return True only when running inside the archiso Live-ISO environment."""
    return Path("/run/archiso").is_dir()


def _parse_ver_tuple(ver_str: str) -> tuple[int, ...]:
    """Extract numeric version tuple from '1.2.3-1' -> (1, 2, 3)."""
    base = ver_str.split("-", 1)[0]
    nums = re.findall(r"\d+", base)
    return tuple(int(n) for n in nums) if nums else (0,)


def self_update_if_live() -> None:
    """
    Inside Live-ISO only (as root): check [larprepo] for a newer larpinstaller version.
    If available, update via pacman and re-exec the new binary automatically.
    Never blocks if offline or on error.
    """
    if not is_live_iso() or os.geteuid() != 0:
        return

    print(f"[larpinstaller v{__version__}] Проверка обновлений установщика в [larprepo]...")
    try:
        subprocess.run(
            ["pacman", "-Sy", "--noconfirm"],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            timeout=12,
            check=False,
        )
        proc = subprocess.run(
            ["pacman", "-Si", "larprepo/larpinstaller"],
            text=True,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            timeout=5,
            check=False,
        )
        if proc.returncode != 0:
            return

        remote_ver = ""
        for line in proc.stdout.splitlines():
            if line.lower().startswith("version"):
                remote_ver = line.split(":", 1)[1].strip()
                break

        if not remote_ver:
            return

        if _parse_ver_tuple(remote_ver) > _parse_ver_tuple(__version__):
            print(f"[larpinstaller] Найдена новая версия {remote_ver} (текущая {__version__}) - обновляюсь...")
            upd = subprocess.run(
                ["pacman", "-S", "--noconfirm", "larprepo/larpinstaller"],
                timeout=30,
                check=False,
            )
            if upd.returncode == 0:
                new_bin = "/usr/bin/larpinstaller" if Path("/usr/bin/larpinstaller").is_file() else sys.argv[0]
                print("[larpinstaller] Обновлено! Перезапуск новой версии...")
                os.execv(new_bin, [new_bin, "--no-self-update", *sys.argv[1:]])
        else:
            print(f"[larpinstaller] Установлена актуальная версия ({__version__}).")
    except Exception:
        # Offline or timeout - continue smoothly with bundled version
        return


def main() -> None:
    parser = argparse.ArgumentParser(
        prog="larpinstaller",
        description="Larp Linux Step-by-Step TUI Installer (Live-ISO only)",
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
        help="Симулировать видеокарту NVIDIA при проверке (напр. 'NVIDIA GeForce RTX 3060')",
    )
    parser.add_argument(
        "--no-self-update",
        action="store_true",
        help=argparse.SUPPRESS,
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

    # Strictly allow real installer ONLY inside the Live-ISO environment (never on installed OS!)
    if not args.demo:
        if not is_live_iso():
            print("Ошибка: larpinstaller предназначен для запуска исключительно внутри Live-образа Larp Linux.")
            print("Из установленной системы он не запускается и не обновляется.")
            print("Для безопасного просмотра интерфейса используйте: larpinstaller --demo")
            sys.exit(1)

        if not args.no_self_update:
            self_update_if_live()

    # Load cyr-sun16 on real Linux TTY so Cyrillic + half-blocks (▀▄█) + box-drawing render cleanly
    if os.environ.get("TERM") == "linux":
        try:
            subprocess.run(
                ["setfont", "cyr-sun16"],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                timeout=3,
                check=False,
            )
        except Exception:
            pass

    try:
        run_tui(demo_mode=args.demo, demo_nvidia=args.demo_nvidia)
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
