"""CLI entry point for `python3 -m larpinstaller`."""

import argparse
import os
from pathlib import Path
import re
import subprocess
import sys
import time
import urllib.request

from . import __full_version__, __version__
from .config import LARPREPO_FALLBACK_URL, LARPREPO_URL
from .tui.menu import run_tui

_LARPREPO_DB_PROBE_URLS = (
    "https://github.com/RDKGL/larprepo/releases/latest/download/larprepo.db",
    "https://raw.githubusercontent.com/RDKGL/larprepo/main/x86_64/larprepo.db",
)


def is_live_iso() -> bool:
    """Return True only when running inside the archiso Live-ISO environment."""
    return Path("/run/archiso").is_dir()


def _ver_is_newer(remote_ver: str, local_ver: str) -> bool:
    """Compare full Arch Linux versions (including pkgrel, e.g. 1.0.0-2 > 1.0.0-1)."""
    if remote_ver == local_ver:
        return False
    try:
        out = subprocess.check_output(
            ["vercmp", remote_ver, local_ver],
            text=True,
            stderr=subprocess.DEVNULL,
            timeout=3,
        ).strip()
        return int(out) > 0
    except Exception:
        def _parts(v: str) -> tuple[int, ...]:
            return tuple(int(n) for n in re.findall(r"\d+", v)) or (0,)
        return _parts(remote_ver) > _parts(local_ver)


def _has_larprepo_network() -> bool:
    """Fast HTTPS reachability check to [larprepo] (Releases primary, Raw fallback)."""
    for url in _LARPREPO_DB_PROBE_URLS:
        try:
            req = urllib.request.Request(
                url,
                method="HEAD",
                headers={"User-Agent": f"larpinstaller/{__full_version__}"},
            )
            with urllib.request.urlopen(req, timeout=5) as resp:
                if 200 <= resp.status < 400:
                    return True
        except Exception:
            continue
    return False


def _write_isolated_larprepo_conf() -> Path:
    """
    Create a minimal temporary pacman.conf containing ONLY [larprepo].
    Syncing only [larprepo] (~3 KB) takes ~1 second and is never stalled by slow Arch mirrors!
    """
    conf_path = Path("/tmp/larprepo-selfupdate.conf")
    conf_path.write_text(
        "[options]\n"
        "Architecture = auto\n"
        "SigLevel = Optional TrustAll\n"
        "LocalFileSigLevel = Optional\n"
        "\n"
        "[larprepo]\n"
        "SigLevel = Optional TrustAll\n"
        f"Server = {LARPREPO_URL}\n"
        f"Server = {LARPREPO_FALLBACK_URL}\n",
        encoding="utf-8",
    )
    return conf_path


def self_update_if_live() -> None:
    """
    Inside Live-ISO only (as root): check [larprepo] for a newer larpinstaller release
    (including pkgrel updates like 1.0.0-1 -> 1.0.0-2).
    Uses an isolated [larprepo]-only pacman config so slow Arch mirrors never block it,
    and passes --overwrite so untracked airootfs files never cause filesystem conflicts.
    """
    if not is_live_iso() or os.geteuid() != 0:
        return

    print("\033[38;2;242;116;136m========================================================\033[0m")
    print(f"  \033[1mLarp Linux Installer v{__full_version__}\033[0m (Live-ISO)")
    print("  Проверка обновлений установщика в [larprepo]...")
    print("\033[38;2;242;116;136m========================================================\033[0m")

    if not _has_larprepo_network():
        print("[larpinstaller] Нет подключения к [larprepo] — запуск встроенной версии.")
        time.sleep(0.8)
        return

    conf_path = _write_isolated_larprepo_conf()
    try:
        sync = subprocess.run(
            ["pacman", "--config", str(conf_path), "-Sy", "--noconfirm"],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.PIPE,
            text=True,
            timeout=15,
            check=False,
        )
        if sync.returncode != 0:
            print("[larpinstaller] Не удалось синхронизировать [larprepo] — запуск текущей версии.")
            time.sleep(0.8)
            return

        proc = subprocess.run(
            ["pacman", "--config", str(conf_path), "-Si", "larprepo/larpinstaller"],
            text=True,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            timeout=8,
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

        if _ver_is_newer(remote_ver, __full_version__):
            print(f"\033[1;32m[larpinstaller] Найдена новая версия: {__full_version__} -> {remote_ver}\033[0m")
            print("[larpinstaller] Загрузка и установка обновления из [larprepo]...")
            upd = subprocess.run(
                [
                    "pacman",
                    "--config", str(conf_path),
                    "-S", "--noconfirm", "--needed",
                    "--overwrite", "/usr/lib/larpinstaller/*",
                    "--overwrite", "/usr/bin/larpinstaller",
                    "--overwrite", "/usr/bin/larp-live-menu",
                    "--overwrite", "/usr/share/larplinux/*",
                    "larprepo/larpinstaller",
                ],
                timeout=60,
                check=False,
            )
            if upd.returncode == 0:
                # Remove any legacy /usr/local/bin shadow launchers so /usr/bin always wins
                for shadow in ("/usr/local/bin/larpinstaller", "/usr/local/bin/larp-live-menu"):
                    p = Path(shadow)
                    if p.exists() or p.is_symlink():
                        try:
                            p.unlink()
                        except Exception:
                            pass

                new_bin = "/usr/bin/larpinstaller" if Path("/usr/bin/larpinstaller").is_file() else sys.argv[0]
                print(f"\033[1;32m[larpinstaller] Обновлено до {remote_ver}! Перезапуск...\033[0m")
                time.sleep(0.6)
                os.execv(new_bin, [new_bin, "--no-self-update", *sys.argv[1:]])
            else:
                print("[larpinstaller] Ошибка установки обновления — запуск текущей версии.")
                time.sleep(1.0)
        else:
            print(f"\033[1;32m[larpinstaller] Установлена актуальная версия ({__full_version__}).\033[0m")
            time.sleep(0.5)
    except Exception as exc:
        print(f"[larpinstaller] Проверка обновлений пропущена ({exc}).")
        time.sleep(0.6)
    finally:
        try:
            conf_path.unlink(missing_ok=True)
        except Exception:
            pass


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
        version=f"larpinstaller {__full_version__}",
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
