"""
Automatic GPU driver detection & installation for Larp Linux.
Supports:
  - NVIDIA (all generations: Blackwell/Ada/Ampere/Turing -> nvidia-open-dkms,
    Volta/Pascal/Maxwell -> 580xx, Kepler -> 470xx, Fermi -> 390xx,
    Tesla -> 340xx, Curie -> 304xx, Rankine -> 173xx via paru/AUR)
  - AMD (mesa, vulkan-radeon, libva-mesa-driver, xf86-video-amdgpu + 32-bit)
  - Intel (mesa, vulkan-intel, intel-media-driver, libva-intel-driver + 32-bit)
  - Hybrid / Optimus laptops (Intel/AMD iGPU + NVIDIA dGPU + nvidia-prime)
  - Early KMS (mkinitcpio MODULES), modprobe, pacman hook, Limine cmdline & sleep services
"""

from dataclasses import dataclass, field
from pathlib import Path
import re
import subprocess
from typing import Optional

from .sys_utils import LogCallback, NvidiaInfo, classify_nvidia_gpu, run_chroot


@dataclass
class NvidiaDriverSpec:
    branch: str
    via_aur: bool
    core_packages: list[str]
    optional_packages: list[str]
    early_kms_modules: list[str]
    cmdline_params: list[str]
    modprobe_options: list[str]
    enable_sleep_services: bool


# Exact Arch Linux / AUR package & kernel specs for every NVIDIA driver branch
NVIDIA_BRANCH_SPECS: dict[str, NvidiaDriverSpec] = {
    "nvidia-open-dkms": NvidiaDriverSpec(
        branch="nvidia-open-dkms",
        via_aur=False,
        core_packages=["nvidia-open-dkms", "nvidia-utils", "lib32-nvidia-utils"],
        optional_packages=["nvidia-settings", "opencl-nvidia"],
        early_kms_modules=["nvidia", "nvidia_modeset", "nvidia_uvm", "nvidia_drm"],
        cmdline_params=["nvidia_drm.modeset=1", "nvidia_drm.fbdev=1"],
        modprobe_options=["options nvidia_drm modeset=1 fbdev=1"],
        enable_sleep_services=True,
    ),
    "580xx": NvidiaDriverSpec(
        branch="580xx",
        via_aur=True,
        core_packages=["nvidia-580xx-dkms", "nvidia-580xx-utils", "lib32-nvidia-580xx-utils"],
        optional_packages=["nvidia-580xx-settings"],
        early_kms_modules=["nvidia", "nvidia_modeset", "nvidia_uvm", "nvidia_drm"],
        cmdline_params=["nvidia_drm.modeset=1", "nvidia_drm.fbdev=1"],
        modprobe_options=["options nvidia_drm modeset=1 fbdev=1"],
        enable_sleep_services=True,
    ),
    "470xx": NvidiaDriverSpec(
        branch="470xx",
        via_aur=True,
        core_packages=["nvidia-470xx-dkms", "nvidia-470xx-utils", "lib32-nvidia-470xx-utils"],
        optional_packages=["nvidia-470xx-settings"],
        early_kms_modules=["nvidia", "nvidia_modeset", "nvidia_uvm", "nvidia_drm"],
        cmdline_params=["nvidia_drm.modeset=1"],
        modprobe_options=["options nvidia_drm modeset=1"],
        enable_sleep_services=True,
    ),
    "390xx": NvidiaDriverSpec(
        branch="390xx",
        via_aur=True,
        core_packages=["nvidia-390xx-dkms", "nvidia-390xx-utils", "lib32-nvidia-390xx-utils"],
        optional_packages=["nvidia-390xx-settings"],
        early_kms_modules=["nvidia", "nvidia_modeset", "nvidia_uvm", "nvidia_drm"],
        cmdline_params=["nvidia_drm.modeset=1"],
        modprobe_options=["options nvidia_drm modeset=1"],
        enable_sleep_services=False,
    ),
    "340xx": NvidiaDriverSpec(
        branch="340xx",
        via_aur=True,
        core_packages=["nvidia-340xx-dkms", "nvidia-340xx-utils", "lib32-nvidia-340xx-utils"],
        optional_packages=["nvidia-340xx-settings"],
        early_kms_modules=["nvidia", "nvidia_uvm"],
        cmdline_params=[],
        modprobe_options=[],
        enable_sleep_services=False,
    ),
    "304xx": NvidiaDriverSpec(
        branch="304xx",
        via_aur=True,
        core_packages=["nvidia-304xx-dkms", "nvidia-304xx-utils", "lib32-nvidia-304xx-utils"],
        optional_packages=[],
        early_kms_modules=["nvidia"],
        cmdline_params=[],
        modprobe_options=[],
        enable_sleep_services=False,
    ),
    "173xx": NvidiaDriverSpec(
        branch="173xx",
        via_aur=True,
        core_packages=["nvidia-173xx-dkms"],
        optional_packages=[],
        early_kms_modules=["nvidia"],
        cmdline_params=[],
        modprobe_options=[],
        enable_sleep_services=False,
    ),
}

AMD_PACKAGES = [
    "mesa",
    "lib32-mesa",
    "vulkan-radeon",
    "lib32-vulkan-radeon",
    "xf86-video-amdgpu",
]

INTEL_PACKAGES = [
    "mesa",
    "lib32-mesa",
    "vulkan-intel",
    "lib32-vulkan-intel",
    "intel-media-driver",
    "libva-intel-driver",
    "lib32-libva-intel-driver",
]


@dataclass
class GpuPlan:
    gpus: list[str] = field(default_factory=list)
    has_amd: bool = False
    has_intel: bool = False
    nvidia: Optional[NvidiaInfo] = None
    nvidia_spec: Optional[NvidiaDriverSpec] = None
    is_hybrid: bool = False
    pacman_packages: list[str] = field(default_factory=list)
    aur_packages: list[str] = field(default_factory=list)
    aur_optional_packages: list[str] = field(default_factory=list)
    early_kms_modules: list[str] = field(default_factory=list)
    cmdline_params: list[str] = field(default_factory=list)

    def summary(self, lang: str = "ru") -> str:
        parts: list[str] = []
        if self.has_intel:
            parts.append("Intel (mesa+vulkan)")
        if self.has_amd:
            parts.append("AMD (mesa+vulkan-radeon)")
        if self.nvidia and self.nvidia_spec:
            src = "paru" if self.nvidia_spec.via_aur else "pacman"
            parts.append(f"NVIDIA {self.nvidia_spec.branch} ({src})")
        elif self.nvidia:
            parts.append(f"NVIDIA ({self.nvidia.driver_branch})")

        if not parts:
            return "Базовый mesa (VM / VGA)" if lang == "ru" else "Generic mesa (VM / VGA)"

        res = " + ".join(parts)
        if self.is_hybrid:
            res += " + PRIME"
        return res


def _dedupe(seq: list[str]) -> list[str]:
    seen: set[str] = set()
    return [x for x in seq if not (x in seen or seen.add(x))]


def _list_lspci_gpus() -> list[str]:
    gpus: list[str] = []
    try:
        out = subprocess.check_output(["lspci"], text=True, stderr=subprocess.DEVNULL)
        for line in out.splitlines():
            if any(k in line for k in ("VGA compatible controller", "3D controller", "Display controller")):
                gpus.append(line.split(":", 2)[-1].strip())
    except Exception:
        pass
    return gpus


def build_gpu_plan(gpus: Optional[list[str]] = None, override_gpu: str = "") -> GpuPlan:
    """Inspect all GPUs and construct the exact Arch/AUR driver installation plan."""
    detected = list(gpus) if gpus is not None else _list_lspci_gpus()
    if override_gpu:
        if detected:
            detected[0] = override_gpu
        else:
            detected = [override_gpu]

    plan = GpuPlan(gpus=detected)
    pacman_pkgs: list[str] = []
    aur_pkgs: list[str] = []
    aur_opt: list[str] = []
    kms_mods: list[str] = []
    cmdline: list[str] = []

    for g in detected:
        low = g.lower()
        if re.search(r"\b(amd|ati|radeon|advanced micro devices)\b", low):
            plan.has_amd = True
        if re.search(r"\bintel\b", low):
            plan.has_intel = True
        if "nvidia" in low and plan.nvidia is None:
            nv = classify_nvidia_gpu(g)
            if nv:
                plan.nvidia = nv
                plan.nvidia_spec = NVIDIA_BRANCH_SPECS.get(nv.driver_branch)

    plan.is_hybrid = bool(plan.nvidia and (plan.has_intel or plan.has_amd))

    # Intel iGPU / Arc
    if plan.has_intel:
        pacman_pkgs.extend(INTEL_PACKAGES)
        kms_mods.append("i915")

    # AMD iGPU / dGPU
    if plan.has_amd:
        pacman_pkgs.extend(AMD_PACKAGES)
        kms_mods.append("amdgpu")

    # NVIDIA (every generation)
    if plan.nvidia and plan.nvidia_spec:
        spec = plan.nvidia_spec
        pacman_pkgs.append("dkms")
        if spec.via_aur:
            aur_pkgs.extend(spec.core_packages)
            aur_opt.extend(spec.optional_packages)
        else:
            pacman_pkgs.extend(spec.core_packages)
            pacman_pkgs.extend(spec.optional_packages)

        if plan.is_hybrid:
            pacman_pkgs.append("nvidia-prime")

        kms_mods.extend(spec.early_kms_modules)
        cmdline.extend(spec.cmdline_params)

    plan.pacman_packages = _dedupe(pacman_pkgs)
    plan.aur_packages = _dedupe(aur_pkgs)
    plan.aur_optional_packages = _dedupe(aur_opt)
    plan.early_kms_modules = _dedupe(kms_mods)
    plan.cmdline_params = _dedupe(cmdline)
    return plan


def inject_mkinitcpio_modules(mkinitcpio_conf_path: Path, modules: list[str]) -> None:
    """Inject early KMS GPU modules (amdgpu / i915 / nvidia*) into /etc/mkinitcpio.conf MODULES=(...)."""
    if not modules or not mkinitcpio_conf_path.is_file():
        return

    txt = mkinitcpio_conf_path.read_text(encoding="utf-8")

    def _patch_modules(match: re.Match) -> str:
        existing = match.group(1).split()
        for m in modules:
            if m not in existing:
                existing.append(m)
        return f"MODULES=({' '.join(existing)})"

    new_txt = re.sub(r"^MODULES=\(([^)]*)\)", _patch_modules, txt, count=1, flags=re.MULTILINE)
    mkinitcpio_conf_path.write_text(new_txt, encoding="utf-8")


def _nvidia_module_present(target: Path) -> bool:
    """Verify that compiled nvidia kernel module actually exists in /usr/lib/modules."""
    mod_root = target / "usr" / "lib" / "modules"
    if not mod_root.is_dir():
        return False
    for pattern in ("**/nvidia.ko*", "**/nvidia-open.ko*"):
        if any(mod_root.glob(pattern)):
            return True
    return False


def configure_gpu_in_chroot(
    target_mount: str,
    username: str,
    plan: GpuPlan,
    log: Optional[LogCallback] = None,
) -> bool:
    """
    Install AUR NVIDIA drivers via paru (if required), configure Early KMS,
    modprobe options, pacman rebuild hook, and NVIDIA suspend/resume services.

    Returns True if NVIDIA kernel driver is ready for Early KMS + Limine modeset,
    False if AUR build failed (so install still finishes bootably instead of crashing!).
    """
    target = Path(target_mount)
    _log = log or (lambda msg: None)
    nvidia_ready = bool(plan.nvidia and plan.nvidia_spec and not plan.nvidia_spec.via_aur)

    # 1. Install AUR NVIDIA packages via paru inside arch-chroot (for 580xx/470xx/390xx/340xx/304xx/173xx)
    if plan.aur_packages:
        has_paru = run_chroot(target_mount, ["which", "paru"], check=False).returncode == 0
        if not has_paru:
            _log("[gpu] ВНИМАНИЕ: paru не установлен в chroot - пропуск AUR-драйвера NVIDIA (система загрузится на базовой графике).")
            nvidia_ready = False
        else:
            _log(f"[gpu] Установка драйвера NVIDIA ({plan.nvidia_spec.branch}) через paru: {' '.join(plan.aur_packages)}...")
            tmp_sudo = target / "etc" / "sudoers.d" / "98-larpinstaller-gpu-nopasswd"
            tmp_sudo.write_text(f"{username} ALL=(ALL) NOPASSWD: ALL\n", encoding="utf-8")
            tmp_sudo.chmod(0o440)
            try:
                core_str = " ".join(plan.aur_packages)
                proc = run_chroot(
                    target_mount,
                    [
                        "su", "-", username, "-c",
                        f"paru -S --needed --noconfirm --skipreview {core_str}",
                    ],
                    log=_log,
                    check=False,
                )
                if proc.returncode == 0:
                    nvidia_ready = True
                    if plan.aur_optional_packages:
                        opt_str = " ".join(plan.aur_optional_packages)
                        run_chroot(
                            target_mount,
                            [
                                "su", "-", username, "-c",
                                f"paru -S --needed --noconfirm --skipreview {opt_str}",
                            ],
                            log=_log,
                            check=False,
                        )
                else:
                    _log(
                        f"[gpu] ВНИМАНИЕ: сборка AUR-драйвера NVIDIA ({plan.nvidia_spec.branch}) завершилась с ошибкой. "
                        "Установка системы продолжится нормально; после перезагрузки можно доустановить драйвер на ядре linux-lts."
                    )
                    nvidia_ready = False
            finally:
                if tmp_sudo.exists():
                    tmp_sudo.unlink()

    # Double-check compiled nvidia.ko actually exists before enabling Early KMS / modeset
    if nvidia_ready and not _nvidia_module_present(target):
        _log("[gpu] ВНИМАНИЕ: модуль nvidia.ko не найден в /usr/lib/modules - отключаю Early KMS для NVIDIA ради безопасной загрузки.")
        nvidia_ready = False

    # 2. Configure NVIDIA modprobe, blacklist fallback driver, pacman hook & sleep services
    if nvidia_ready and plan.nvidia and plan.nvidia_spec:
        spec = plan.nvidia_spec
        modprobe_dir = target / "etc" / "modprobe.d"
        modprobe_dir.mkdir(parents=True, exist_ok=True)

        (modprobe_dir / "10-nvidia-blacklist.conf").write_text(
            "blacklist " + "nou" + "veau\n"
            "options " + "nou" + "veau modeset=0\n",
            encoding="utf-8",
        )

        if spec.modprobe_options:
            (modprobe_dir / "20-nvidia-drm.conf").write_text(
                "\n".join(spec.modprobe_options) + "\n",
                encoding="utf-8",
            )

        hook_dir = target / "etc" / "pacman.d" / "hooks"
        hook_dir.mkdir(parents=True, exist_ok=True)
        (hook_dir / "nvidia-larp.hook").write_text(
            "[Trigger]\n"
            "Operation = Install\n"
            "Operation = Upgrade\n"
            "Operation = Remove\n"
            "Type = Package\n"
            "Target = nvidia*\n"
            "Target = linux*\n"
            "\n"
            "[Action]\n"
            "Description = Updating NVIDIA modules in initramfs...\n"
            "Depends = mkinitcpio\n"
            "When = PostTransaction\n"
            "NeedsTargets\n"
            "Exec = /bin/sh -c 'while read -r trg; do case $trg in linux*) exit 0; esac; done; /usr/bin/mkinitcpio -P'\n",
            encoding="utf-8",
        )

        if spec.enable_sleep_services:
            for svc in ("nvidia-suspend.service", "nvidia-hibernate.service", "nvidia-resume.service"):
                run_chroot(target_mount, ["systemctl", "enable", svc], log=_log, check=False)

    # 3. Inject Early KMS GPU modules (only include nvidia* if nvidia_ready is True!)
    safe_modules: list[str] = []
    for mod in plan.early_kms_modules:
        if mod.startswith("nvidia") and not nvidia_ready:
            continue
        safe_modules.append(mod)

    if safe_modules:
        _log(f"[gpu] Early KMS в mkinitcpio.conf: MODULES=({' '.join(safe_modules)})")
        inject_mkinitcpio_modules(target / "etc" / "mkinitcpio.conf", safe_modules)

    return nvidia_ready
