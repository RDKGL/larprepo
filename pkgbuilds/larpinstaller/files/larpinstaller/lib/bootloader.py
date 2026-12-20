"""Automatic Limine bootloader installation & configuration (UEFI + Legacy BIOS)."""

import json
from pathlib import Path
import re
import shutil
import subprocess
from typing import Optional

from .disk import PartitionLayout
from .sys_utils import LogCallback, find_limine_wallpaper, run_chroot, run_cmd


def _extract_part_number(part_device: str) -> str:
    """Extract numeric partition index from /dev/nvme0n1p2 or /dev/sda1."""
    m = re.search(r"(\d+)$", part_device)
    return m.group(1) if m else "1"


def _find_bios_boot_part_index(disk: str) -> Optional[str]:
    """Return 1-based partition number of GPT BIOS boot (ef02) partition if present."""
    try:
        out = subprocess.check_output(["lsblk", "-J", "-o", "NAME,PARTTYPE,PTTYPE", disk], text=True)
        data = json.loads(out)
        for dev in data.get("blockdevices", []):
            if (dev.get("pttype") or "").lower() != "gpt":
                return None  # MBR disk -> no partition index needed
            children = dev.get("children", []) or []
            for idx, child in enumerate(children, start=1):
                ptype = (child.get("parttype") or "").lower()
                # Standard GPT BIOS Boot partition GUID
                if ptype == "21686148-6449-6e6f-744e-656564454649":
                    return str(idx)
            # On GPT auto-layout, part 1 is always EF02 BIOS boot
            return "1"
    except Exception:
        return "1"
    return None


KERNEL_TITLES = {
    "linux": "Larp Linux (linux)",
    "linux-lts": "Larp Linux (linux-lts)",
    "linux-zen": "Larp Linux (linux-zen)",
}


def build_limine_conf(
    layout: PartitionLayout,
    kernels: list[str],
    ucode_pkg: Optional[str] = None,
    has_wallpaper: bool = False,
    extra_cmdline: Optional[list[str]] = None,
) -> str:
    """Generate modern Limine v8+ limine.conf for all selected kernels."""
    lines: list[str] = [
        "# Generated automatically by larpinstaller",
        "timeout: 3",
        "default_entry: 1",
        "interface_branding: Larp Linux",
        "interface_branding_color: 5",
    ]

    if has_wallpaper:
        lines.extend([
            "wallpaper: boot():/limine/Limine.png",
            "wallpaper_style: stretched",
            "backdrop: 121121",
        ])

    lines.append("")

    cmdline_parts = [f"root=UUID={layout.root_uuid}"]
    if layout.filesystem == "btrfs":
        cmdline_parts.append("rootflags=subvol=@")
    cmdline_parts.extend(["rw", "quiet", "loglevel=3", "nowatchdog"])
    if extra_cmdline:
        for param in extra_cmdline:
            if param not in cmdline_parts:
                cmdline_parts.append(param)
    cmdline = " ".join(cmdline_parts)

    ucode_img = f"{ucode_pkg}.img" if ucode_pkg else None

    for kernel in kernels:
        title = KERNEL_TITLES.get(kernel, f"Larp Linux ({kernel})")

        # Primary entry
        lines.append(f"/{title}")
        lines.append("    protocol: linux")
        lines.append(f"    path: boot():/vmlinuz-{kernel}")
        lines.append(f"    cmdline: {cmdline}")
        if ucode_img:
            lines.append(f"    module_path: boot():/{ucode_img}")
        lines.append(f"    module_path: boot():/initramfs-{kernel}.img")
        lines.append("")

        # Fallback entry
        lines.append(f"/{title} (fallback)")
        lines.append("    protocol: linux")
        lines.append(f"    path: boot():/vmlinuz-{kernel}")
        lines.append(f"    cmdline: {cmdline}")
        if ucode_img:
            lines.append(f"    module_path: boot():/{ucode_img}")
        lines.append(f"    module_path: boot():/initramfs-{kernel}-fallback.img")
        lines.append("")

    return "\n".join(lines)


def install_limine(
    target_mount: str,
    layout: PartitionLayout,
    kernels: list[str],
    ucode_pkg: Optional[str] = None,
    extra_cmdline: Optional[list[str]] = None,
    log: Optional[LogCallback] = None,
) -> None:
    """Install Limine bootloader automatically (UEFI or BIOS) + apply Limine.png wallpaper."""
    target = Path(target_mount)
    boot_dir = target / "boot"
    limine_dir = boot_dir / "limine"
    limine_dir.mkdir(parents=True, exist_ok=True)

    # Copy Limine.png wallpaper if present
    wallpaper = find_limine_wallpaper()
    has_wallpaper = False
    if wallpaper:
        shutil.copy2(wallpaper, limine_dir / "Limine.png")
        has_wallpaper = True
        if log:
            log(f"[limine] Применён фон загрузчика: {wallpaper.name}")

    # Write limine.conf to /boot/limine/limine.conf (and /boot/limine.conf for fallback discovery)
    conf_text = build_limine_conf(
        layout=layout,
        kernels=kernels,
        ucode_pkg=ucode_pkg,
        has_wallpaper=has_wallpaper,
        extra_cmdline=extra_cmdline,
    )
    (limine_dir / "limine.conf").write_text(conf_text, encoding="utf-8")
    (boot_dir / "limine.conf").write_text(conf_text, encoding="utf-8")
    if log:
        log(f"[limine] Сгенерирован limine.conf для ядер: {', '.join(kernels)}")

    limine_share = target / "usr" / "share" / "limine"

    if layout.uefi:
        if log:
            log("[limine] Установка UEFI-загрузчика Limine...")
        efi_src = limine_share / "BOOTX64.EFI"
        if not efi_src.is_file():
            raise RuntimeError(f"Не найден {efi_src} — проверьте, установлен ли пакет limine")

        # Install both to /EFI/limine and fallback /EFI/BOOT + limine.conf right next to BOOTX64.EFI
        efi_limine_dir = boot_dir / "EFI" / "limine"
        efi_boot_dir = boot_dir / "EFI" / "BOOT"
        efi_limine_dir.mkdir(parents=True, exist_ok=True)
        efi_boot_dir.mkdir(parents=True, exist_ok=True)

        shutil.copy2(efi_src, efi_limine_dir / "BOOTX64.EFI")
        shutil.copy2(efi_src, efi_boot_dir / "BOOTX64.EFI")
        (efi_limine_dir / "limine.conf").write_text(conf_text, encoding="utf-8")

        efi_part_num = _extract_part_number(layout.boot_part)

        # Register NVRAM entry via efibootmgr using actual EFI partition number
        run_cmd(
            [
                "efibootmgr",
                "--create",
                "--disk", layout.disk,
                "--part", efi_part_num,
                "--label", "Larp Linux (Limine)",
                "--loader", r"\EFI\limine\BOOTX64.EFI",
                "--unicode",
            ],
            log=log,
            check=False,
        )
    else:
        if log:
            log("[limine] Установка Legacy BIOS-загрузчика Limine...")
        bios_sys = limine_share / "limine-bios.sys"
        if not bios_sys.is_file():
            raise RuntimeError(f"Не найден {bios_sys} — проверьте, установлен ли пакет limine")

        shutil.copy2(bios_sys, limine_dir / "limine-bios.sys")
        shutil.copy2(bios_sys, boot_dir / "limine-bios.sys")
        bios_part_idx = _find_bios_boot_part_index(layout.disk)
        bios_cmd = ["limine", "bios-install", layout.disk]
        if bios_part_idx:
            bios_cmd.append(bios_part_idx)
        run_chroot(
            target_mount,
            bios_cmd,
            log=log,
            check=True,
        )
