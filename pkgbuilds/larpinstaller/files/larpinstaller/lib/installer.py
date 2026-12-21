"""Main Larp Linux installation engine (modeled on archinstall/lib/installer.py)."""

from pathlib import Path
import re
from tempfile import NamedTemporaryFile, TemporaryDirectory
from typing import Callable, Optional

from ..config import BASE_PACKAGES, LARPREPO_RELEASE_URL, LARPREPO_URL, InstallConfig
from ..sddm import QYLOCK_THEMES
from .bootloader import install_limine
from .disk import generate_fstab, mount_manual_partitions, partition_and_mount, unmount_target
from .gpu import GpuPlan, build_gpu_plan, configure_gpu_in_chroot
from .mirrors import configure_mirrors
from .sys_utils import (
    LogCallback,
    detect_cpu_ucode,
    is_root,
    run_chroot,
    run_cmd,
)

ProgressCallback = Callable[[int, str], None]

def enable_pacman_repos(pacman_conf_path: Path) -> None:
    """Enable the Arch and Larp repositories in a pacman.conf file."""
    if not pacman_conf_path.is_file():
        return

    txt = pacman_conf_path.read_text(encoding="utf-8")

    # Enable Color and ParallelDownloads
    txt = re.sub(r"^#Color\s*$", "Color", txt, flags=re.MULTILINE)
    txt = re.sub(r"^#ParallelDownloads\s*=\s*\d+", "ParallelDownloads = 5", txt, flags=re.MULTILINE)

    # Ensure [core], [extra], [multilib] are uncommented
    for repo in ("core", "extra", "multilib"):
        txt = re.sub(
            rf"^#\[{repo}\]\s*\n#Include\s*=\s*/etc/pacman\.d/mirrorlist",
            f"[{repo}]\nInclude = /etc/pacman.d/mirrorlist",
            txt,
            flags=re.MULTILINE,
        )

    if not re.search(r"^\[multilib\]\s*$", txt, flags=re.MULTILINE):
        txt = txt.rstrip() + "\n\n[multilib]\nInclude = /etc/pacman.d/mirrorlist\n"

    # Official Larp Linux repo [larprepo] (Server 1: main/$arch, Server 2: GitHub Releases for NVIDIA drivers)
    if not re.search(r"^\[larprepo\]\s*$", txt, flags=re.MULTILINE):
        txt = txt.rstrip() + (
            "\n\n[larprepo]\n"
            "SigLevel = Optional TrustAll\n"
            f"Server = {LARPREPO_URL}\n"
            f"Server = {LARPREPO_RELEASE_URL}\n"
        )

    pacman_conf_path.write_text(txt, encoding="utf-8")


def inject_mkinitcpio_hooks(mkinitcpio_conf_path: Path, required_hooks: tuple[str, ...] = ("keymap", "consolefont")) -> None:
    """
    Ensure early-boot console font & keymap hooks + fast zstd initramfs compression
    are configured in /etc/mkinitcpio.conf.
    Automatically supports BOTH modern systemd initramfs (sd-vconsole) and classic udev (keymap consolefont).
    """
    if not mkinitcpio_conf_path.is_file():
        return

    txt = mkinitcpio_conf_path.read_text(encoding="utf-8")

    def _patch_hooks(match: re.Match) -> str:
        hooks = match.group(1).split()
        if "keyboard" in hooks:
            insert_pos = hooks.index("keyboard") + 1
        elif "systemd" in hooks:
            insert_pos = hooks.index("systemd") + 1
        elif "udev" in hooks:
            insert_pos = hooks.index("udev") + 1
        else:
            insert_pos = len(hooks)

        if "systemd" in hooks:
            # Modern Arch systemd initramfs uses sd-vconsole (reads /etc/vconsole.conf automatically)
            hooks = [h for h in hooks if h not in ("keymap", "consolefont")]
            if "sd-vconsole" not in hooks:
                insert_pos = min(insert_pos, len(hooks))
                hooks.insert(insert_pos, "sd-vconsole")
        else:
            for h in required_hooks:
                if h not in hooks:
                    hooks.insert(insert_pos, h)
                    insert_pos += 1
        return f"HOOKS=({' '.join(hooks)})"

    new_txt = re.sub(r"^HOOKS=\(([^)]*)\)", _patch_hooks, txt, count=1, flags=re.MULTILINE)

    # Switch initramfs compression to fast low-RAM zstd (-3 -T0)
    if re.search(r"^#?COMPRESSION=", new_txt, flags=re.MULTILINE):
        new_txt = re.sub(r"^#?COMPRESSION=.*$", 'COMPRESSION="zstd"', new_txt, count=1, flags=re.MULTILINE)
    else:
        new_txt = new_txt.rstrip() + '\nCOMPRESSION="zstd"\n'

    if re.search(r"^#?COMPRESSION_OPTIONS=", new_txt, flags=re.MULTILINE):
        new_txt = re.sub(r"^#?COMPRESSION_OPTIONS=.*$", "COMPRESSION_OPTIONS=(-3 -T0)", new_txt, count=1, flags=re.MULTILINE)
    else:
        new_txt = new_txt.rstrip() + "COMPRESSION_OPTIONS=(-3 -T0)\n"

    mkinitcpio_conf_path.write_text(new_txt, encoding="utf-8")


class LarpInstaller:
    """Orchestrates the full Arch / Larp Linux installation pipeline."""

    def __init__(
        self,
        config: InstallConfig,
        target_mount: str = "/mnt",
        log: Optional[LogCallback] = None,
        progress: Optional[ProgressCallback] = None,
    ) -> None:
        self.cfg = config
        self.target = target_mount
        self._user_log = log or (lambda msg: None)
        self._log_buffer: list[str] = []
        self.failure_log: Optional[Path] = None
        self.progress = progress or (lambda pct, msg: None)

    def log(self, msg: str) -> None:
        self._log_buffer.append(msg)
        self._user_log(msg)

    def _step(self, pct: int, msg: str) -> None:
        self.progress(pct, msg)
        self.log(msg)

    def _prepare_live_pacman(self) -> None:
        enable_pacman_repos(Path("/etc/pacman.conf"))
        run_cmd(["pacman", "-Sy", "--noconfirm"], log=self.log)

    def _check_packages(self, packages: list[str]) -> None:
        """Resolve the install transaction with an empty installed-package database."""
        sync_db = Path(run_cmd(["pacman-conf", "DBPath"]).stdout.strip()) / "sync"
        with TemporaryDirectory(prefix="larp-pacman-") as db:
            (Path(db) / "sync").symlink_to(sync_db, target_is_directory=True)
            result = run_cmd(
                ["pacman", "--dbpath", db, "-Sp", "--noconfirm", "--print-format", "%n", *packages],
                check=False,
            )
        if result.returncode:
            self.log(result.stdout.strip())
            if self.cfg.ui_lang == "ru":
                raise RuntimeError("Не удалось разрешить пакеты и зависимости до разметки диска.")
            raise RuntimeError("Could not resolve packages and dependencies before partitioning.")

    def _collect_packages(self, ucode: Optional[str], gpu_plan: GpuPlan) -> list[str]:
        # Put concrete GPU & Vulkan driver packages FIRST so pacman --noconfirm
        # never accidentally picks official nvidia-utils (620.xx) as provider #1!
        pkgs: list[str] = []
        if gpu_plan.pacman_packages:
            pkgs.extend(gpu_plan.pacman_packages)

        pkgs.extend(BASE_PACKAGES)
        if self.cfg.sddm_theme == "standard":
            pkgs.append("sddm")
        elif self.cfg.sddm_theme in QYLOCK_THEMES:
            pkgs.append(f"larp-sddm-qylock-{self.cfg.sddm_theme}")

        if self.cfg.swap_zram:
            pkgs.append("zram-generator")

        # Headers are needed when building NVIDIA DKMS modules.
        for k in self.cfg.kernels:
            pkgs.append(k)
            if gpu_plan.nvidia_spec:
                pkgs.append(f"{k}-headers")

        # CPU microcode
        if ucode:
            pkgs.append(ucode)

        # Filesystem tools
        if self.cfg.filesystem == "btrfs":
            pkgs.append("btrfs-progs")
        elif self.cfg.filesystem == "xfs":
            pkgs.append("xfsprogs")
        elif self.cfg.filesystem == "ext4":
            pkgs.append("e2fsprogs")

        # Network stack
        if self.cfg.network == "NetworkManager":
            pkgs.append("networkmanager")
        else:
            pkgs.append("iwd")

        return list(dict.fromkeys(pkgs))

    def _configure_locale_time_and_keyboard(self) -> None:
        target = Path(self.target)

        # 1. Timezone & hardware clock
        run_chroot(
            self.target,
            ["ln", "-sf", f"/usr/share/zoneinfo/{self.cfg.timezone}", "/etc/localtime"],
            log=self.log,
        )
        run_chroot(self.target, ["hwclock", "--systohc"], log=self.log, check=False)

        # 2. Locale generation
        locale_gen = target / "etc" / "locale.gen"
        locales_to_enable = [f"{self.cfg.locale} UTF-8"]
        if self.cfg.secondary_locale and self.cfg.secondary_locale != self.cfg.locale:
            locales_to_enable.append(f"{self.cfg.secondary_locale} UTF-8")

        if locale_gen.is_file():
            content = locale_gen.read_text(encoding="utf-8")
            for loc in locales_to_enable:
                content = content.replace(f"#{loc}", loc)
            locale_gen.write_text(content, encoding="utf-8")
        else:
            locale_gen.write_text("\n".join(locales_to_enable) + "\n", encoding="utf-8")

        run_chroot(self.target, ["locale-gen"], log=self.log)
        (target / "etc" / "locale.conf").write_text(f"LANG={self.cfg.locale}\n", encoding="utf-8")

        # 3. Console TTY keyboard + Terminus font (Cyrillic + Unicode half-blocks)
        keymap = self.cfg.vconsole_keymap
        (target / "etc" / "vconsole.conf").write_text(
            f"KEYMAP={keymap}\nFONT=cyr-sun16\n",
            encoding="utf-8",
        )

        # Defaults for graphical sessions added after installation.
        layouts_csv = ",".join(self.cfg.keyboard_layouts) or "us"
        toggle_opt = self.cfg.keyboard_toggle

        xorg_kbd = target / "etc" / "X11" / "xorg.conf.d" / "00-keyboard.conf"
        xorg_kbd.parent.mkdir(parents=True, exist_ok=True)
        xorg_lines = [
            'Section "InputClass"',
            '        Identifier "system-keyboard"',
            '        MatchIsKeyboard "on"',
            f'        Option "XkbLayout" "{layouts_csv}"',
        ]
        if toggle_opt and len(self.cfg.keyboard_layouts) > 1:
            xorg_lines.append(f'        Option "XkbOptions" "{toggle_opt}"')
        xorg_lines.append("EndSection")
        xorg_kbd.write_text("\n".join(xorg_lines) + "\n", encoding="utf-8")

        env_path = target / "etc" / "environment"
        env_lines = [f"XKB_DEFAULT_LAYOUT={layouts_csv}"]
        if toggle_opt and len(self.cfg.keyboard_layouts) > 1:
            env_lines.append(f"XKB_DEFAULT_OPTIONS={toggle_opt}")
        existing_env = env_path.read_text(encoding="utf-8") if env_path.is_file() else ""
        env_path.write_text((existing_env.rstrip() + "\n" + "\n".join(env_lines) + "\n").lstrip(), encoding="utf-8")

    def _configure_initramfs(self) -> None:
        inject_mkinitcpio_hooks(Path(self.target) / "etc" / "mkinitcpio.conf")
        run_chroot(self.target, ["mkinitcpio", "-P"], log=self.log)

    def _configure_sddm(self) -> None:
        theme = self.cfg.sddm_theme
        if theme == "none":
            return
        if theme in QYLOCK_THEMES:
            target = Path(self.target)
            theme_dir = f"qylock-{theme}"
            if not (target / "usr/share/sddm/themes" / theme_dir / "Main.qml").is_file():
                raise RuntimeError(f"SDDM theme is missing: {theme_dir}")
            conf = target / "etc/sddm.conf.d/10-larp-theme.conf"
            conf.parent.mkdir(parents=True, exist_ok=True)
            conf.write_text(f"[Theme]\nCurrent={theme_dir}\n", encoding="utf-8")
        run_chroot(self.target, ["systemctl", "enable", "sddm.service"], log=self.log)

    def _configure_hostname_network_and_audio(self) -> None:
        target = Path(self.target)
        host = self.cfg.hostname.strip() or "larplinux"
        (target / "etc" / "hostname").write_text(f"{host}\n", encoding="utf-8")
        (target / "etc" / "hosts").write_text(
            f"127.0.0.1\tlocalhost\n"
            f"::1\t\tlocalhost\n"
            f"127.0.1.1\t{host}.localdomain\t{host}\n",
            encoding="utf-8",
        )

        # Network services
        if self.cfg.network == "NetworkManager":
            run_chroot(self.target, ["systemctl", "enable", "NetworkManager"], log=self.log)
        else:
            run_chroot(self.target, ["systemctl", "enable", "iwd"], log=self.log)
            run_chroot(self.target, ["systemctl", "enable", "systemd-networkd"], log=self.log)
            run_chroot(self.target, ["systemctl", "enable", "systemd-resolved"], log=self.log)

        # Bluetooth & PipeWire audio services (global user enablement so audio works immediately!)
        run_chroot(self.target, ["systemctl", "enable", "bluetooth"], log=self.log, check=False)
        run_chroot(
            self.target,
            ["systemctl", "--global", "enable", "pipewire.service", "pipewire-pulse.service", "wireplumber.service"],
            log=self.log,
            check=False,
        )

    def _configure_users(self) -> None:
        target = Path(self.target)

        # Set root password
        run_chroot(
            self.target,
            ["chpasswd"],
            input_text=f"root:{self.cfg.root_password}\n",
            log=None,
        )

        # Create regular user (always sudo / wheel + audio/video/storage groups)
        run_chroot(
            self.target,
            ["useradd", "-m", "-s", "/bin/bash", "-G", "wheel,audio,video,storage", self.cfg.username],
            log=self.log,
        )

        # Set regular user password
        run_chroot(
            self.target,
            ["chpasswd"],
            input_text=f"{self.cfg.username}:{self.cfg.user_password}\n",
            log=None,
        )

        # Enable sudo for wheel group
        sudoers_dropin = target / "etc" / "sudoers.d" / "10-larplinux-wheel"
        sudoers_dropin.parent.mkdir(parents=True, exist_ok=True)
        sudoers_dropin.write_text("%wheel ALL=(ALL:ALL) ALL\n", encoding="utf-8")
        sudoers_dropin.chmod(0o440)

    def _configure_pacman(self) -> None:
        """Enable Arch and Larp repositories on the installed system."""
        target = Path(self.target)

        enable_pacman_repos(target / "etc" / "pacman.conf")
        run_chroot(self.target, ["pacman", "--disable-sandbox", "-Sy", "--noconfirm"], log=self.log, check=False)

    def _configure_zram_and_branding(self) -> None:
        target = Path(self.target)

        # ZRAM swap
        if self.cfg.swap_zram:
            zram_conf = target / "etc" / "systemd" / "zram-generator.conf"
            zram_conf.parent.mkdir(parents=True, exist_ok=True)
            zram_conf.write_text(
                "[zram0]\n"
                "zram-size = min(ram / 2, 4096)\n"
                "compression-algorithm = zstd\n",
                encoding="utf-8",
            )

        # Systemd & Kernel fast-boot + low-RAM tuning (WITHOUT disabling any systemd services!)
        journal_dropin = target / "etc" / "systemd" / "journald.conf.d" / "10-larp-ram.conf"
        journal_dropin.parent.mkdir(parents=True, exist_ok=True)
        journal_dropin.write_text(
            "[Journal]\n"
            "SystemMaxUse=64M\n"
            "RuntimeMaxUse=32M\n"
            "Compress=yes\n"
            "MaxRetentionSec=1week\n",
            encoding="utf-8",
        )

        sys_dropin = target / "etc" / "systemd" / "system.conf.d" / "10-larp-fastboot.conf"
        sys_dropin.parent.mkdir(parents=True, exist_ok=True)
        sys_dropin.write_text(
            "[Manager]\n"
            "DefaultTimeoutStartSec=15s\n"
            "DefaultTimeoutStopSec=10s\n"
            "DefaultLimitNOFILE=524288\n",
            encoding="utf-8",
        )

        coredump_dropin = target / "etc" / "systemd" / "coredump.conf.d" / "10-larp-ram.conf"
        coredump_dropin.parent.mkdir(parents=True, exist_ok=True)
        coredump_dropin.write_text(
            "[Coredump]\n"
            "Storage=none\n"
            "ProcessSizeMax=0\n",
            encoding="utf-8",
        )

        sysctl_conf = target / "etc" / "sysctl.d" / "99-larp-tuning.conf"
        sysctl_conf.parent.mkdir(parents=True, exist_ok=True)
        sysctl_conf.write_text(
            "# Larp Linux low-RAM & ZRAM + fast-boot kernel tuning\n"
            "vm.swappiness=100\n"
            "vm.page-cluster=0\n"
            "vm.vfs_cache_pressure=100\n"
            "vm.dirty_background_ratio=5\n"
            "vm.dirty_ratio=10\n"
            "kernel.nmi_watchdog=0\n",
            encoding="utf-8",
        )

        # /etc/os-release branding ("Larp Linux")
        (target / "etc" / "os-release").write_text(
            'NAME="Larp Linux"\n'
            'PRETTY_NAME="Larp Linux"\n'
            'ID=larplinux\n'
            'ID_LIKE=arch\n'
            'BUILD_ID=rolling\n'
            'ANSI_COLOR="38;2;242;116;136"\n'
            'HOME_URL="https://github.com/larplinux"\n',
            encoding="utf-8",
        )

    def run(self) -> None:
        """Execute the real Larp Linux installation pipeline."""
        if not is_root():
            raise PermissionError("Реальная установка требует прав root (запустите через sudo larpinstaller).")

        errors = self.cfg.validate(self.cfg.ui_lang)
        if errors:
            raise ValueError("\n- ".join(errors))

        self.failure_log = None
        try:
            self._step(5, "[mirrors]  Configuring Arch Linux mirrors & repos (core, extra, multilib)...")
            configure_mirrors(self.cfg.mirrors, log=self.log)
            self._prepare_live_pacman()

            ucode = detect_cpu_ucode()
            gpu_plan = build_gpu_plan() if self.cfg.gpu_drivers == "auto" else GpuPlan()
            packages = self._collect_packages(ucode, gpu_plan)
            self._step(10, "[mirrors]  Checking packages and dependencies before partitioning...")
            self._check_packages(packages)

            try:
                self._install_to_disk(ucode, gpu_plan, packages)
            except Exception:
                try:
                    unmount_target(self.target, log=self.log)
                except OSError as cleanup_error:
                    self.log(f"[cleanup]  Could not unmount {self.target}: {cleanup_error}")
                raise
        except Exception as exc:
            self._save_failure_log(exc)
            raise

        self._step(100, "[done]     Larp Linux installation completed!")

    def _save_failure_log(self, error: Exception) -> None:
        self.log(f"[error]    {error}")
        try:
            with NamedTemporaryFile(
                mode="w", encoding="utf-8", prefix="larpinstaller-", suffix=".log", delete=False,
            ) as log_file:
                log_file.write("\n".join(self._log_buffer) + "\n")
            self.failure_log = Path(log_file.name)
        except OSError as exc:
            self.log(f"[error]    Could not save installation log: {exc}")

    def _install_to_disk(
        self, ucode: Optional[str], gpu_plan: GpuPlan, packages: list[str],
    ) -> None:
        preserve_efi = self.cfg.partition_mode == "manual" and not self.cfg.manual_format_boot

        if self.cfg.partition_mode == "manual":
            boot_paths = ["limine.conf", "limine", "EFI/limine"]
            if ucode:
                boot_paths.append(f"{ucode}.img")
            for kernel in self.cfg.kernels:
                boot_paths.extend([
                    f"vmlinuz-{kernel}",
                    f"initramfs-{kernel}.img",
                    f"initramfs-{kernel}-fallback.img",
                ])
            self._step(15, f"[disk]     Mounting manual partitions ({self.cfg.manual_boot_part}, {self.cfg.manual_root_part})...")
            layout = mount_manual_partitions(
                disk=self.cfg.disk,
                boot_part=self.cfg.manual_boot_part,
                root_part=self.cfg.manual_root_part,
                filesystem=self.cfg.filesystem,
                format_boot=self.cfg.manual_format_boot,
                mount_point=self.target,
                log=self.log,
                boot_paths_to_check=tuple(boot_paths),
            )
        else:
            self._step(15, f"[disk]     Auto-partitioning {self.cfg.disk}...")
            layout = partition_and_mount(
                disk=self.cfg.disk,
                filesystem=self.cfg.filesystem,
                mount_point=self.target,
                log=self.log,
            )

        self._step(26, f"[pacstrap] Installing base, PipeWire, fonts, GPU & kernels ({', '.join(self.cfg.kernels)})...")
        run_cmd(["pacstrap", "-K", self.target, *packages], log=self.log)
        self._configure_sddm()

        self._step(54, "[fstab]    Generating /etc/fstab...")
        generate_fstab(self.target, log=self.log)

        self._step(60, f"[locale]   Locale ({self.cfg.locale}), keyboard ({','.join(self.cfg.keyboard_layouts)}) & timezone...")
        self._configure_locale_time_and_keyboard()

        self._step(66, "[audio]    Enabling PipeWire audio, Bluetooth & networking...")
        self._configure_hostname_network_and_audio()

        self._step(72, f"[users]    Setting root password & creating sudo user '{self.cfg.username}'...")
        self._configure_users()

        self._step(78, "[pacman]   Enabling core, extra, multilib & larprepo...")
        self._configure_pacman()

        nvidia_ready = False
        if self.cfg.gpu_drivers == "auto":
            self._step(84, f"[gpu]      Auto-configuring GPU drivers: {gpu_plan.summary('en')}...")
            nvidia_ready = configure_gpu_in_chroot(self.target, self.cfg.username, gpu_plan, log=self.log)

        self._step(90, "[fonts]    Configuring system settings and regenerating initramfs (mkinitcpio -P)...")
        self._configure_zram_and_branding()
        self._configure_initramfs()

        self._step(95, "[limine]   Installing Limine bootloader (UEFI/BIOS) + Limine.png...")
        install_limine(
            target_mount=self.target,
            layout=layout,
            kernels=self.cfg.kernels,
            ucode_pkg=ucode,
            extra_cmdline=gpu_plan.cmdline_params if nvidia_ready else [],
            log=self.log,
            preserve_efi=preserve_efi,
        )

        self._step(98, "[cleanup]  Saving install log, syncing disks & unmounting /mnt...")
        try:
            log_file = Path(self.target) / "var" / "log" / "larpinstaller.log"
            log_file.parent.mkdir(parents=True, exist_ok=True)
            log_file.write_text("\n".join(self._log_buffer) + "\n", encoding="utf-8")
        except Exception:
            pass
        run_cmd(["sync"], log=self.log)
        unmount_target(self.target, log=self.log, check=True)
