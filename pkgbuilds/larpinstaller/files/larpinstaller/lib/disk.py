"""Disk discovery, GPT partitioning, formatting, Btrfs subvolumes, and mounting."""

from dataclasses import dataclass
import json
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory
import time
from typing import Optional

from .sys_utils import LogCallback, is_uefi, run_cmd


@dataclass
class DiskInfo:
    path: str      # e.g. /dev/nvme0n1
    size: str      # e.g. 512G
    model: str     # e.g. Samsung SSD 980
    tran: str      # e.g. nvme, sata, usb, virtio

    @property
    def label(self) -> str:
        parts = [self.path, f"({self.size})"]
        if self.model:
            parts.append(self.model)
        if self.tran:
            parts.append(f"[{self.tran}]")
        return " ".join(parts)


@dataclass
class PartitionLayout:
    disk: str
    boot_part: str
    root_part: str
    root_uuid: str
    uefi: bool
    filesystem: str


def list_block_devices(demo_mode: bool = False) -> list[DiskInfo]:
    """Return physical block devices via lsblk (or mock disks in demo mode)."""
    if demo_mode:
        return [
            DiskInfo("/dev/nvme0n1", "512G", "Samsung SSD 980 PRO (DEMO)", "nvme"),
            DiskInfo("/dev/sda", "1.0T", "WD Blue SATA (DEMO)", "sata"),
            DiskInfo("/dev/vda", "64G", "QEMU HARDDISK (DEMO)", "virtio"),
        ]

    try:
        out = subprocess.check_output(
            ["lsblk", "-J", "-d", "-o", "PATH,SIZE,MODEL,TRAN,TYPE,RM"],
            text=True,
        )
        data = json.loads(out)
    except Exception:
        return []

    disks: list[DiskInfo] = []
    for dev in data.get("blockdevices", []):
        if dev.get("type") != "disk":
            continue
        path = dev.get("path", "")
        if not path or path.startswith("/dev/loop") or path.startswith("/dev/zram"):
            continue
        disks.append(
            DiskInfo(
                path=path,
                size=(dev.get("size") or "?").strip(),
                model=(dev.get("model") or "Unknown").strip(),
                tran=(dev.get("tran") or "").strip(),
            )
        )
    return disks


def partition_path(disk: str, part_num: int) -> str:
    """Return proper partition path (/dev/nvme0n1p1 vs /dev/sda1)."""
    if disk[-1].isdigit():
        return f"{disk}p{part_num}"
    return f"{disk}{part_num}"


def list_partitions(disk: str, demo_mode: bool = False) -> list[tuple[str, str]]:
    """List partitions on a specific disk (real lsblk -J or mock partitions in demo mode)."""
    if demo_mode:
        p1 = partition_path(disk, 1)
        p2 = partition_path(disk, 2)
        p3 = partition_path(disk, 3)
        return [
            (p1, "1G - FAT32 / EFI (DEMO)"),
            (p2, "200G - Linux Root (DEMO)"),
            (p3, "300G - Linux Data (DEMO)"),
        ]

    try:
        out = subprocess.check_output(
            ["lsblk", "-J", "-o", "PATH,SIZE,FSTYPE,PARTTYPENAME,TYPE", disk],
            text=True,
        )
        data = json.loads(out)
    except Exception:
        return []

    parts: list[tuple[str, str]] = []
    for dev in data.get("blockdevices", []):
        for child in dev.get("children", []) or []:
            if child.get("type") != "part":
                continue
            p_path = child.get("path", "")
            size = (child.get("size") or "?").strip()
            fstype = (child.get("fstype") or "unformatted").strip()
            ptype = (child.get("parttypename") or "").strip()
            desc = f"{size} - {fstype}" + (f" ({ptype})" if ptype else "")
            if p_path:
                parts.append((p_path, desc))
    return parts


def get_uuid(device: str) -> str:
    out = subprocess.check_output(
        ["blkid", "-s", "UUID", "-o", "value", device],
        text=True,
    ).strip()
    if not out:
        raise RuntimeError(f"Не удалось получить UUID для {device}")
    return out


def unmount_target(
    mount_point: str = "/mnt", log: Optional[LogCallback] = None, *, check: bool = False,
) -> None:
    run_cmd(["umount", "-R", mount_point], log=log, check=check)


def _release_disk_busy(disk: str, log: Optional[LogCallback] = None) -> None:
    """Turn off swap and unmount any active partitions on target disk so sgdisk/mkfs never hit 'device busy'."""
    run_cmd(["swapoff", "-a"], log=log, check=False)
    try:
        out = subprocess.check_output(["lsblk", "-ln", "-o", "PATH,MOUNTPOINT", disk], text=True)
        for line in out.splitlines():
            parts = line.split(None, 1)
            if len(parts) == 2 and parts[1].strip():
                run_cmd(["umount", "-l", parts[0]], log=log, check=False)
    except Exception:
        pass


def partition_and_mount(
    disk: str,
    filesystem: str,
    mount_point: str = "/mnt",
    log: Optional[LogCallback] = None,
) -> PartitionLayout:
    """
    Wipe target disk, create clean GPT layout for Limine (UEFI or BIOS),
    format partitions, create Btrfs subvolumes if selected, and mount to /mnt.
    """
    uefi = is_uefi()
    unmount_target(mount_point, log=log)
    _release_disk_busy(disk, log=log)

    if log:
        mode = "UEFI" if uefi else "Legacy BIOS (GPT + bios_boot)"
        log(f"[disk] Разметка {disk} ({mode}, ФС: {filesystem})...")

    # Wipe existing signatures & partition table
    run_cmd(["wipefs", "-af", disk], log=log)
    run_cmd(["sgdisk", "--zap-all", disk], log=log)

    if uefi:
        # Part 1: 1GiB EFI System Partition (FAT32) - plenty of space for multiple kernels + Limine.png
        # Part 2: Remaining space for Root
        run_cmd(["sgdisk", "-n", "1:0:+1G", "-t", "1:ef00", "-c", "1:LARP_EFI", disk], log=log)
        run_cmd(["sgdisk", "-n", "2:0:0", "-t", "2:8300", "-c", "2:LARP_ROOT", disk], log=log)
        boot_part = partition_path(disk, 1)
        root_part = partition_path(disk, 2)
    else:
        # Part 1: 2MiB BIOS Boot partition (ef02) for Limine GPT BIOS stage
        # Part 2: 1GiB FAT32 /boot partition (Limine reads FAT32 natively)
        # Part 3: Remaining space for Root
        run_cmd(["sgdisk", "-n", "1:0:+2M", "-t", "1:ef02", "-c", "1:BIOS_BOOT", disk], log=log)
        run_cmd(["sgdisk", "-n", "2:0:+1G", "-t", "2:0700", "-c", "2:LARP_BOOT", disk], log=log)
        run_cmd(["sgdisk", "-n", "3:0:0", "-t", "3:8300", "-c", "3:LARP_ROOT", disk], log=log)
        boot_part = partition_path(disk, 2)
        root_part = partition_path(disk, 3)

    run_cmd(["partprobe", disk], log=log, check=False)
    run_cmd(["udevadm", "settle"], log=log, check=False)
    time.sleep(1.0)

    # Format boot/EFI partition (FAT32)
    run_cmd(["mkfs.fat", "-F", "32", "-n", "LARPBOOT", boot_part], log=log)

    # Format root partition
    if filesystem == "btrfs":
        run_cmd(["mkfs.btrfs", "-f", "-L", "LARPROOT", root_part], log=log)
    elif filesystem == "ext4":
        run_cmd(["mkfs.ext4", "-F", "-L", "LARPROOT", root_part], log=log)
    elif filesystem == "xfs":
        run_cmd(["mkfs.xfs", "-f", "-L", "LARPROOT", root_part], log=log)
    else:
        raise ValueError(f"Неподдерживаемая файловая система: {filesystem}")

    Path(mount_point).mkdir(parents=True, exist_ok=True)

    # Mount root (+ Btrfs subvolumes @ and @home)
    if filesystem == "btrfs":
        run_cmd(["mount", root_part, mount_point], log=log)
        run_cmd(["btrfs", "subvolume", "create", f"{mount_point}/@"], log=log)
        run_cmd(["btrfs", "subvolume", "create", f"{mount_point}/@home"], log=log)
        run_cmd(["umount", mount_point], log=log)

        btrfs_opts = "noatime,compress=zstd,space_cache=v2"
        run_cmd(["mount", "-o", f"{btrfs_opts},subvol=@", root_part, mount_point], log=log)
        Path(f"{mount_point}/home").mkdir(parents=True, exist_ok=True)
        run_cmd(["mount", "-o", f"{btrfs_opts},subvol=@home", root_part, f"{mount_point}/home"], log=log)
    else:
        run_cmd(["mount", root_part, mount_point], log=log)

    # Mount boot partition at /mnt/boot
    boot_dir = Path(f"{mount_point}/boot")
    boot_dir.mkdir(parents=True, exist_ok=True)
    run_cmd(["mount", boot_part, str(boot_dir)], log=log)

    root_uuid = get_uuid(root_part)

    return PartitionLayout(
        disk=disk,
        boot_part=boot_part,
        root_part=root_part,
        root_uuid=root_uuid,
        uefi=uefi,
        filesystem=filesystem,
    )


def mount_manual_partitions(
    disk: str,
    boot_part: str,
    root_part: str,
    filesystem: str,
    format_boot: bool = True,
    mount_point: str = "/mnt",
    log: Optional[LogCallback] = None,
    *,
    boot_paths_to_check: tuple[str, ...] = (),
) -> PartitionLayout:
    """Format and mount user-selected Boot/EFI and Root partitions from manual partitioning."""
    uefi = is_uefi()
    unmount_target(mount_point, log=log)
    run_cmd(["swapoff", "-a"], log=log, check=False)
    run_cmd(["umount", "-l", boot_part], log=log, check=False)
    run_cmd(["umount", "-l", root_part], log=log, check=False)

    if format_boot:
        if log:
            log(f"[disk] Ручная разметка: форматирование {boot_part} (FAT32) и {root_part} ({filesystem})...")
        run_cmd(["mkfs.fat", "-F", "32", "-n", "LARPBOOT", boot_part], log=log)
    else:
        if uefi and boot_paths_to_check:
            with TemporaryDirectory(prefix="larp-esp-") as esp:
                run_cmd(["mount", "-t", "vfat", "-o", "ro", boot_part, esp], log=log)
                try:
                    conflicts = [name for name in boot_paths_to_check if (Path(esp) / name).exists()]
                finally:
                    run_cmd(["umount", esp], log=log)
                if conflicts:
                    raise RuntimeError(
                        f"EFI partition {boot_part} already contains: {', '.join(conflicts)}. "
                        "Select a separate boot partition for Larp Linux."
                    )
        if log:
            log(f"[disk] Ручная разметка: сохранение существующего {boot_part} (dual-boot), форматирование {root_part} ({filesystem})...")

    if filesystem == "btrfs":
        run_cmd(["mkfs.btrfs", "-f", "-L", "LARPROOT", root_part], log=log)
    elif filesystem == "ext4":
        run_cmd(["mkfs.ext4", "-F", "-L", "LARPROOT", root_part], log=log)
    elif filesystem == "xfs":
        run_cmd(["mkfs.xfs", "-f", "-L", "LARPROOT", root_part], log=log)
    else:
        raise ValueError(f"Unsupported filesystem: {filesystem}")

    Path(mount_point).mkdir(parents=True, exist_ok=True)

    if filesystem == "btrfs":
        run_cmd(["mount", root_part, mount_point], log=log)
        run_cmd(["btrfs", "subvolume", "create", f"{mount_point}/@"], log=log)
        run_cmd(["btrfs", "subvolume", "create", f"{mount_point}/@home"], log=log)
        run_cmd(["umount", mount_point], log=log)

        btrfs_opts = "noatime,compress=zstd,space_cache=v2"
        run_cmd(["mount", "-o", f"{btrfs_opts},subvol=@", root_part, mount_point], log=log)
        Path(f"{mount_point}/home").mkdir(parents=True, exist_ok=True)
        run_cmd(["mount", "-o", f"{btrfs_opts},subvol=@home", root_part, f"{mount_point}/home"], log=log)
    else:
        run_cmd(["mount", root_part, mount_point], log=log)

    boot_dir = Path(f"{mount_point}/boot")
    boot_dir.mkdir(parents=True, exist_ok=True)
    run_cmd(["mount", boot_part, str(boot_dir)], log=log)

    root_uuid = get_uuid(root_part)

    return PartitionLayout(
        disk=disk,
        boot_part=boot_part,
        root_part=root_part,
        root_uuid=root_uuid,
        uefi=uefi,
        filesystem=filesystem,
    )


def generate_fstab(mount_point: str = "/mnt", log: Optional[LogCallback] = None) -> None:
    if log:
        log("[fstab] Генерация /etc/fstab...")
    proc = run_cmd(["genfstab", "-U", mount_point], log=None, check=True)
    fstab_path = Path(mount_point) / "etc" / "fstab"
    fstab_path.parent.mkdir(parents=True, exist_ok=True)
    fstab_path.write_text(proc.stdout, encoding="utf-8")
