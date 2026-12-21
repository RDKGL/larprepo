"""Main Larp Linux installation engine (modeled on archinstall/lib/installer.py)."""

from pathlib import Path
import re
import shutil
from typing import Callable, Optional

from ..config import BASE_PACKAGES, DESKTOP_BASE_APPS, LARPREPO_RELEASE_URL, LARPREPO_URL, InstallConfig
from .bootloader import install_limine
from .disk import generate_fstab, mount_manual_partitions, partition_and_mount, unmount_target
from .gpu import GpuPlan, build_gpu_plan, configure_gpu_in_chroot
from .mirrors import configure_mirrors
from .sys_utils import (
    LogCallback,
    detect_cpu_ucode,
    find_fastfetch_config,
    is_root,
    run_chroot,
    run_cmd,
)

ProgressCallback = Callable[[int, str], None]

LIVE_REPO_CANDIDATES = [
    Path("/usr/share/larplinux/repo/x86_64"),
    Path("/opt/larplinux-repo/x86_64"),
]

LIVE_FONTS_CANDIDATES = [
    Path("/usr/share/larplinux/fonts"),
    Path("/usr/share/fonts"),
]


def enable_pacman_repos(
    pacman_conf_path: Path,
    local_repo_dir: Optional[Path] = None,
    include_larprepo: bool = True,
) -> None:
    """
    Ensure [core], [extra], [multilib], and [larprepo] + Color + ParallelDownloads
    are enabled in a pacman.conf file, and optionally attach a local repo during pacstrap.
    """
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
    if include_larprepo and not re.search(r"^\[larprepo\]\s*$", txt, flags=re.MULTILINE):
        txt = txt.rstrip() + (
            "\n\n[larprepo]\n"
            "SigLevel = Optional TrustAll\n"
            f"Server = {LARPREPO_URL}\n"
            f"Server = {LARPREPO_RELEASE_URL}\n"
        )

    # Optionally attach Live ISO local repo (e.g., for prebuilt paru)
    if local_repo_dir and (local_repo_dir / "larplinux.db.tar.gz").is_file():
        if "[larplinux]" not in txt:
            txt = txt.rstrip() + (
                "\n\n[larplinux]\n"
                "SigLevel = Optional TrustAll\n"
                f"Server = file://{local_repo_dir}\n"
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
        self.progress = progress or (lambda pct, msg: None)

    def log(self, msg: str) -> None:
        self._log_buffer.append(msg)
        self._user_log(msg)

    def _step(self, pct: int, msg: str) -> None:
        self.progress(pct, msg)
        self.log(msg)

    def _find_live_repo(self) -> Optional[Path]:
        for p in LIVE_REPO_CANDIDATES:
            if (p / "larplinux.db.tar.gz").is_file():
                return p
        return None

    def _prepare_live_pacman(self) -> None:
        """Enable core, extra, multilib (+ local repo if present) on the Live ISO before pacstrap."""
        live_repo = self._find_live_repo()
        enable_pacman_repos(Path("/etc/pacman.conf"), local_repo_dir=live_repo)
        run_cmd(["pacman", "-Sy", "--noconfirm"], log=self.log, check=False)

    def _collect_packages(self, ucode: Optional[str], gpu_plan: GpuPlan) -> tuple[list[str], bool]:
        # Put concrete GPU & Vulkan driver packages FIRST so pacman --noconfirm
        # never accidentally picks official nvidia-utils (620.xx) as provider #1!
        pkgs: list[str] = []
        if gpu_plan.pacman_packages:
            pkgs.extend(gpu_plan.pacman_packages)

        pkgs.extend(BASE_PACKAGES)

        # Selected kernels + headers (needed for DKMS / NVIDIA)
        for k in self.cfg.kernels:
            pkgs.append(k)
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

        # Selected Desktop Environment / Window Manager from [larprepo]
        wm_pkg_map = {
            "i3": "i3-larp-config",
            "bspwm": "bspwm-larp-config",
            "awesome": "awesome-larp-config",
            "hyprland": "hyprland-larp-config",
            "sway": "sway-larp-config",
            "niri": "niri-larp-config",
        }
        if self.cfg.desktop in wm_pkg_map:
            pkgs.extend([wm_pkg_map[self.cfg.desktop], "sddm", "larp-sddm-theme"])
            pkgs.extend(DESKTOP_BASE_APPS)

        # Include paru directly via pacman if present in configured repos
        paru_from_repo = False
        if run_cmd(["pacman", "-Si", "paru"], check=False).returncode == 0:
            pkgs.append("paru")
            paru_from_repo = True
        elif run_cmd(["pacman", "-Si", "paru-bin"], check=False).returncode == 0:
            pkgs.append("paru-bin")
            paru_from_repo = True

        seen: set[str] = set()
        deduped = [p for p in pkgs if not (p in seen or seen.add(p))]
        return deduped, paru_from_repo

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
        if "en_US.UTF-8 UTF-8" not in locales_to_enable:
            locales_to_enable.append("en_US.UTF-8 UTF-8")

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

        # 4. X11 & Wayland keyboard layouts + toggle shortcut (ready for future WM/DE!)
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

        # 5. Patch Wayland WM configs (Hyprland, Sway, Niri) in /etc/skel so chosen keyboard
        #    layouts & toggle shortcut apply directly inside Wayland compositors too!
        effective_opts = toggle_opt if len(self.cfg.keyboard_layouts) > 1 else ""
        self._patch_wayland_keyboard_configs(target, layouts_csv, effective_opts)

    def _patch_wayland_keyboard_configs(self, target: Path, layouts_csv: str, toggle_opt: str) -> None:
        """Apply chosen XKB layout & toggle option to Wayland WM configs in /etc/skel."""
        skel_cfg = target / "etc" / "skel" / ".config"

        # Hyprland (hyprland.lua)
        hypr_lua = skel_cfg / "hypr" / "hyprland.lua"
        if hypr_lua.is_file():
            txt = hypr_lua.read_text(encoding="utf-8")
            txt = re.sub(r'kb_layout\s*=\s*[^\n]+', f'kb_layout    = os.getenv("XKB_DEFAULT_LAYOUT") or "{layouts_csv}",', txt)
            txt = re.sub(r'kb_options\s*=\s*[^\n]+', f'kb_options   = os.getenv("XKB_DEFAULT_OPTIONS") or "{toggle_opt}",', txt)
            hypr_lua.write_text(txt, encoding="utf-8")

        # Sway (sway/config)
        sway_cfg = skel_cfg / "sway" / "config"
        if sway_cfg.is_file():
            txt = sway_cfg.read_text(encoding="utf-8")
            txt = re.sub(r'xkb_layout\s+"[^"]*"', f'xkb_layout "{layouts_csv}"', txt)
            txt = re.sub(r'xkb_options\s+"[^"]*"', f'xkb_options "{toggle_opt}"', txt)
            sway_cfg.write_text(txt, encoding="utf-8")

        # Niri (niri/config.kdl)
        niri_cfg = skel_cfg / "niri" / "config.kdl"
        if niri_cfg.is_file():
            txt = niri_cfg.read_text(encoding="utf-8")
            txt = re.sub(r'(\bxkb\s*\{[^}]*\blayout\s+)"[^"]*"', rf'\1"{layouts_csv}"', txt, flags=re.DOTALL)
            txt = re.sub(r'(\bxkb\s*\{[^}]*\boptions\s+)"[^"]*"', rf'\1"{toggle_opt}"', txt, flags=re.DOTALL)
            niri_cfg.write_text(txt, encoding="utf-8")

    def _configure_fonts_and_initramfs(self) -> None:
        """
        Copy any custom fonts from Live ISO into target system, refresh fontconfig cache,
        and inject keymap+consolefont hooks into mkinitcpio.conf (like archinstall)
        so console fonts load immediately at boot right after Limine.
        """
        target = Path(self.target)

        # Copy custom Larp Linux fonts from Live ISO if bundled
        custom_fonts_src = Path("/usr/share/larplinux/fonts")
        if custom_fonts_src.is_dir():
            dest_fonts = target / "usr" / "local" / "share" / "fonts" / "larplinux"
            dest_fonts.mkdir(parents=True, exist_ok=True)
            shutil.copytree(custom_fonts_src, dest_fonts, dirs_exist_ok=True)

        # Refresh system font cache inside chroot
        run_chroot(self.target, ["fc-cache", "-fv"], log=self.log, check=False)

        # Enable early-boot consolefont + keymap in mkinitcpio and rebuild initramfs
        inject_mkinitcpio_hooks(target / "etc" / "mkinitcpio.conf")
        run_chroot(self.target, ["mkinitcpio", "-P"], log=self.log)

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

        # Graphical Display Manager (SDDM + Wuthering Waves theme) if a desktop/WM was selected
        if self.cfg.desktop != "console":
            run_chroot(self.target, ["systemctl", "enable", "sddm.service"], log=self.log, check=False)
            env_file = target / "etc" / "environment"
            env_txt = env_file.read_text(encoding="utf-8") if env_file.is_file() else ""
            if "QT_QPA_PLATFORMTHEME" not in env_txt:
                env_file.write_text(env_txt.rstrip() + "\nQT_QPA_PLATFORMTHEME=qt6ct\n", encoding="utf-8")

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

    def _configure_pacman_and_paru(self, paru_already_installed: bool) -> None:
        """Enable core, extra, multilib on target system and ensure paru is installed & configured."""
        target = Path(self.target)

        # 1. Enable core, extra, multilib + Color + ParallelDownloads on target system
        enable_pacman_repos(target / "etc" / "pacman.conf", local_repo_dir=None)
        run_chroot(self.target, ["pacman", "--disable-sandbox", "-Sy", "--noconfirm"], log=self.log, check=False)

        # 2. If paru was not installed from local Live ISO repo, install paru-bin from AUR in chroot
        if not paru_already_installed:
            self.log("[paru] Установка paru-bin из AUR внутри chroot...")
            tmp_sudo = target / "etc" / "sudoers.d" / "99-larpinstaller-nopasswd"
            tmp_sudo.write_text(f"{self.cfg.username} ALL=(ALL) NOPASSWD: ALL\n", encoding="utf-8")
            tmp_sudo.chmod(0o440)
            try:
                build_script = (
                    "set -e; "
                    "cd /tmp; "
                    "rm -rf paru-bin; "
                    "git clone --depth=1 https://aur.archlinux.org/paru-bin.git; "
                    "cd paru-bin; "
                    "makepkg -si --noconfirm; "
                    "cd /tmp && rm -rf paru-bin"
                )
                run_chroot(
                    self.target,
                    ["su", "-", self.cfg.username, "-c", build_script],
                    log=self.log,
                    check=False,
                )
            finally:
                if tmp_sudo.exists():
                    tmp_sudo.unlink()

        # 3. Configure /etc/paru.conf cleanly
        paru_conf = target / "etc" / "paru.conf"
        if paru_conf.is_file():
            ptxt = paru_conf.read_text(encoding="utf-8")
            ptxt = ptxt.replace("#BottomUp", "BottomUp")
            ptxt = ptxt.replace("#SudoLoop", "SudoLoop")
            paru_conf.write_text(ptxt, encoding="utf-8")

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

        # Fallback: copy larp-gaming helper if package wasn't installed from [larprepo]
        if not (target / "usr" / "bin" / "larp-gaming").is_file():
            for gaming_src in (
                Path("/usr/local/bin/larp-gaming"),
                Path(__file__).resolve().parents[2] / "bin" / "larp-gaming",
            ):
                if gaming_src.is_file():
                    gaming_dst = target / "usr" / "local" / "bin" / "larp-gaming"
                    gaming_dst.parent.mkdir(parents=True, exist_ok=True)
                    shutil.copy2(gaming_src, gaming_dst)
                    gaming_dst.chmod(0o755)
                    break

        # Copy fastfetch config into /etc/skel and user's home
        ff_src = find_fastfetch_config()
        if ff_src:
            for dest_base in [
                target / "etc" / "skel" / ".config" / "fastfetch",
                target / "home" / self.cfg.username / ".config" / "fastfetch",
            ]:
                dest_base.parent.mkdir(parents=True, exist_ok=True)
                if ff_src.is_dir():
                    shutil.copytree(ff_src, dest_base, dirs_exist_ok=True)
                else:
                    dest_base.mkdir(parents=True, exist_ok=True)
                    shutil.copy2(ff_src, dest_base / "config.jsonc")

            run_chroot(
                self.target,
                ["chown", "-R", f"{self.cfg.username}:{self.cfg.username}", f"/home/{self.cfg.username}/.config"],
                log=self.log,
                check=False,
            )

    def run(self) -> None:
        """Execute the real Larp Linux installation pipeline."""
        if not is_root():
            raise PermissionError("Реальная установка требует прав root (запустите через sudo larpinstaller).")

        errors = self.cfg.validate(self.cfg.ui_lang)
        if errors:
            raise ValueError("\n- ".join(errors))

        self._step(5, "[mirrors]  Configuring Arch Linux mirrors & repos (core, extra, multilib)...")
        configure_mirrors(self.cfg.mirrors, log=self.log)
        self._prepare_live_pacman()

        if self.cfg.partition_mode == "manual":
            self._step(15, f"[disk]     Mounting manual partitions ({self.cfg.manual_boot_part}, {self.cfg.manual_root_part})...")
            layout = mount_manual_partitions(
                disk=self.cfg.disk,
                boot_part=self.cfg.manual_boot_part,
                root_part=self.cfg.manual_root_part,
                filesystem=self.cfg.filesystem,
                format_boot=self.cfg.manual_format_boot,
                mount_point=self.target,
                log=self.log,
            )
        else:
            self._step(15, f"[disk]     Auto-partitioning {self.cfg.disk}...")
            layout = partition_and_mount(
                disk=self.cfg.disk,
                filesystem=self.cfg.filesystem,
                mount_point=self.target,
                log=self.log,
            )

        ucode = detect_cpu_ucode()
        gpu_plan = build_gpu_plan() if self.cfg.gpu_drivers == "auto" else GpuPlan()
        packages, paru_from_repo = self._collect_packages(ucode, gpu_plan)

        self._step(26, f"[pacstrap] Installing base, PipeWire, fonts, GPU & kernels ({', '.join(self.cfg.kernels)})...")
        run_cmd(["pacstrap", "-K", self.target, *packages], log=self.log)

        self._step(54, "[fstab]    Generating /etc/fstab...")
        generate_fstab(self.target, log=self.log)

        self._step(60, f"[locale]   Locale ({self.cfg.locale}), keyboard ({','.join(self.cfg.keyboard_layouts)}) & timezone...")
        self._configure_locale_time_and_keyboard()

        self._step(66, "[audio]    Enabling PipeWire audio, Bluetooth & networking...")
        self._configure_hostname_network_and_audio()

        self._step(72, f"[users]    Setting root password & creating sudo user '{self.cfg.username}'...")
        self._configure_users()

        self._step(78, "[paru]     Enabling core/extra/multilib/larprepo & configuring paru...")
        self._configure_pacman_and_paru(paru_already_installed=paru_from_repo)

        nvidia_ready = False
        if self.cfg.gpu_drivers == "auto":
            self._step(84, f"[gpu]      Auto-configuring GPU drivers: {gpu_plan.summary('en')}...")
            nvidia_ready = configure_gpu_in_chroot(self.target, self.cfg.username, gpu_plan, log=self.log)

        self._step(90, "[fonts]    Installing fonts, tuning systemd/RAM & regenerating initramfs (mkinitcpio -P)...")
        self._configure_zram_and_branding()
        self._configure_fonts_and_initramfs()

        self._step(95, "[limine]   Installing Limine bootloader (UEFI/BIOS) + Limine.png...")
        install_limine(
            target_mount=self.target,
            layout=layout,
            kernels=self.cfg.kernels,
            ucode_pkg=ucode,
            extra_cmdline=gpu_plan.cmdline_params if nvidia_ready else [],
            log=self.log,
        )

        self._step(98, "[cleanup]  Saving install log, syncing disks & unmounting /mnt...")
        try:
            log_file = Path(self.target) / "var" / "log" / "larpinstaller.log"
            log_file.parent.mkdir(parents=True, exist_ok=True)
            log_file.write_text("\n".join(self._log_buffer) + "\n", encoding="utf-8")
        except Exception:
            pass
        run_cmd(["sync"], log=self.log, check=False)
        unmount_target(self.target, log=self.log)

        self._step(100, "[done]     Larp Linux installation completed!")
