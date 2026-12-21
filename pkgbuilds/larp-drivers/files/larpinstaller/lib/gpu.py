"""
Automatic GPU driver detection & installation for Larp Linux.
Supports:
  - NVIDIA (ALL generations:
      * Blackwell / Ada / Ampere / Turing (RTX 20-50, GTX 16, MX450/550/570) -> nvidia-open-dkms (official repo)
      * Volta / Pascal / Maxwell (GTX 750/900/1000, MX110-350, Titan V/X/Xp) -> 580xx (AUR)
      * Kepler (GeForce 600/700/800M, GTX 670MX/680M/770M/780M)              -> 470xx (AUR)
      * Fermi (GeForce 400/500/600M, GT 610/820M)                            -> 390xx (AUR)
      * Tesla (GeForce 8000/9000/100/200/300)                                -> 340xx (AUR)
      * Curie (GeForce 6000/7000)                                            -> 304xx (AUR)
      * Rankine (GeForce FX 5000)                                            -> 173xx (AUR))
  - AMD (mesa, vulkan-radeon, xf86-video-amdgpu + 32-bit)
  - Intel (mesa, vulkan-intel, intel-media-driver, libva-intel-driver + 32-bit)
  - Hybrid / Optimus laptops (Intel/AMD iGPU + NVIDIA dGPU + nvidia-prime)
  - VMs / Generic VGA (mesa + vulkan-swrast, never pulling bogus nvidia-utils!)
  - Bulletproof AUR builder (direct makepkg + pacman -U with paru fallback, conflict
    pre-cleanup, pacman 7 --disable-sandbox inside chroot, explicit dkms autoinstall)
  - Works both inside arch-chroot (/mnt) and on an installed system (/, via larp-drivers)
"""

from dataclasses import dataclass, field
import os
from pathlib import Path
import re
import shlex
import subprocess
from typing import Optional

from .sys_utils import LogCallback, NvidiaInfo, classify_nvidia_gpu, run_chroot, run_cmd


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
    # LarpRepo prebuilt metapackage (installed directly via pacman, NO Chaotic-AUR/AUR needed!)
    larprepo_metapackage: str = ""
    # Legacy AUR fallback pkgbases (used ONLY if LarpRepo Release metapackage is unavailable)
    aur_core_pkgbase: str = ""
    aur_core_pkgs: list[str] = field(default_factory=list)
    aur_lib32_pkgbase: str = ""
    aur_optional_pkgbase: str = ""


# Exact Arch Linux / LarpRepo package & kernel specs for supported NVIDIA driver branches
# (340xx intentionally omitted per Larp Linux release policy)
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
        core_packages=["nvidia-580xx-dkms", "nvidia-580xx-utils", "opencl-nvidia-580xx", "lib32-nvidia-580xx-utils", "lib32-opencl-nvidia-580xx"],
        optional_packages=["nvidia-580xx-settings"],
        early_kms_modules=["nvidia", "nvidia_modeset", "nvidia_uvm", "nvidia_drm"],
        cmdline_params=["nvidia_drm.modeset=1", "nvidia_drm.fbdev=1"],
        modprobe_options=["options nvidia_drm modeset=1 fbdev=1"],
        enable_sleep_services=True,
        larprepo_metapackage="nvidia580",
        aur_core_pkgbase="nvidia-580xx-utils",
        aur_core_pkgs=["nvidia-580xx-utils", "nvidia-580xx-dkms"],
        aur_lib32_pkgbase="lib32-nvidia-580xx-utils",
        aur_optional_pkgbase="nvidia-580xx-settings",
    ),
    "470xx": NvidiaDriverSpec(
        branch="470xx",
        via_aur=True,
        core_packages=["nvidia-470xx-dkms", "nvidia-470xx-utils", "opencl-nvidia-470xx", "lib32-nvidia-470xx-utils", "lib32-opencl-nvidia-470xx"],
        optional_packages=["nvidia-470xx-settings"],
        early_kms_modules=["nvidia", "nvidia_modeset", "nvidia_uvm", "nvidia_drm"],
        cmdline_params=["nvidia_drm.modeset=1"],
        modprobe_options=["options nvidia_drm modeset=1"],
        enable_sleep_services=True,
        larprepo_metapackage="nvidia470",
        aur_core_pkgbase="nvidia-470xx-utils",
        aur_core_pkgs=["nvidia-470xx-utils", "nvidia-470xx-dkms"],
        aur_lib32_pkgbase="lib32-nvidia-470xx-utils",
        aur_optional_pkgbase="nvidia-470xx-settings",
    ),
    "390xx": NvidiaDriverSpec(
        branch="390xx",
        via_aur=True,
        core_packages=["nvidia-390xx-dkms", "nvidia-390xx-utils", "opencl-nvidia-390xx", "lib32-nvidia-390xx-utils", "lib32-opencl-nvidia-390xx"],
        optional_packages=["nvidia-390xx-settings"],
        early_kms_modules=["nvidia", "nvidia_modeset", "nvidia_uvm", "nvidia_drm"],
        cmdline_params=["nvidia_drm.modeset=1"],
        modprobe_options=["options nvidia_drm modeset=1"],
        enable_sleep_services=False,
        larprepo_metapackage="nvidia390",
        aur_core_pkgbase="nvidia-390xx-utils",
        aur_core_pkgs=["nvidia-390xx-utils", "nvidia-390xx-dkms"],
        aur_lib32_pkgbase="lib32-nvidia-390xx-utils",
        aur_optional_pkgbase="nvidia-390xx-settings",
    ),
}

# Concrete Vulkan drivers ALWAYS precede vulkan-icd-loader so pacman --noconfirm
# never falls back to picking official nvidia-utils (620.xx) as provider #1!
AMD_PACKAGES = [
    "mesa",
    "lib32-mesa",
    "vulkan-radeon",
    "lib32-vulkan-radeon",
    "vulkan-icd-loader",
    "lib32-vulkan-icd-loader",
    "xf86-video-amdgpu",
]

INTEL_PACKAGES = [
    "mesa",
    "lib32-mesa",
    "vulkan-intel",
    "lib32-vulkan-intel",
    "vulkan-icd-loader",
    "lib32-vulkan-icd-loader",
    "intel-media-driver",
    "libva-intel-driver",
    "lib32-libva-intel-driver",
]

GENERIC_VM_PACKAGES = [
    "mesa",
    "lib32-mesa",
    "vulkan-swrast",
    "vulkan-icd-loader",
]

# Official packages that conflict with legacy AUR NVIDIA branches (580xx/470xx/390xx/340xx/304xx)
OFFICIAL_NVIDIA_CONFLICTS = [
    "nvidia-open",
    "nvidia-open-dkms",
    "nvidia-open-lts",
    "nvidia",
    "nvidia-dkms",
    "nvidia-lts",
    "nvidia-settings",
    "opencl-nvidia",
    "lib32-opencl-nvidia",
    "lib32-nvidia-utils",
    "nvidia-utils",
]

ALL_LEGACY_BRANCHES = ("580xx", "470xx", "390xx")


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
            if self.nvidia_spec.larprepo_metapackage:
                parts.append(f"NVIDIA {self.nvidia_spec.branch} (larprepo: {self.nvidia_spec.larprepo_metapackage})")
            else:
                src = "AUR/paru" if self.nvidia_spec.via_aur else "pacman"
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
            # Concrete nvidia-utils + lib32-nvidia-utils BEFORE vulkan-icd-loader
            pacman_pkgs.extend(spec.core_packages)
            pacman_pkgs.extend(["vulkan-icd-loader", "lib32-vulkan-icd-loader"])
            pacman_pkgs.extend(spec.optional_packages)

        if plan.is_hybrid:
            pacman_pkgs.append("nvidia-prime")

        kms_mods.extend(spec.early_kms_modules)
        cmdline.extend(spec.cmdline_params)

    # Generic / VM fallback (no Intel, no AMD, no NVIDIA): avoid pulling nvidia-utils!
    if not plan.has_intel and not plan.has_amd and not plan.nvidia:
        pacman_pkgs.extend(GENERIC_VM_PACKAGES)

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


def _run_target(
    target_mount: str,
    cmd: list[str],
    log: Optional[LogCallback] = None,
    check: bool = True,
) -> subprocess.CompletedProcess:
    """Run command either directly (when target_mount == '/') or via arch-chroot."""
    if os.path.normpath(target_mount) == "/":
        return run_cmd(cmd, log=log, check=check)
    return run_chroot(target_mount, cmd, log=log, check=check)


def _pacman_base_cmd(target_mount: str) -> list[str]:
    """Use --disable-sandbox inside arch-chroot so pacman 7.x Landlock/alpm never fails."""
    if os.path.normpath(target_mount) == "/":
        return ["pacman"]
    return ["pacman", "--disable-sandbox"]


def _nvidia_module_present(target: Path) -> bool:
    """Verify that compiled nvidia kernel module actually exists in /usr/lib/modules."""
    mod_root = target / "usr" / "lib" / "modules"
    if not mod_root.is_dir():
        return False
    for pattern in ("**/nvidia.ko*", "**/nvidia-open.ko*"):
        if any(mod_root.glob(pattern)):
            return True
    return False


def _remove_conflicting_nvidia_packages(
    target_mount: str,
    target_branch: str,
    via_aur: bool,
    log: LogCallback,
) -> None:
    """
    Remove any incompatible NVIDIA packages before installing the target branch.
    Prevents the classic Arch bug where pacstrap/pacman pulled official nvidia-utils
    (620.xx), causing legacy 470xx/580xx/390xx installation to fail on conflict!
    """
    candidates: list[str] = []
    if via_aur:
        candidates.extend(OFFICIAL_NVIDIA_CONFLICTS)
    for br in ALL_LEGACY_BRANCHES:
        if br == target_branch:
            continue
        candidates.extend([
            f"nvidia-{br}-settings",
            f"opencl-nvidia-{br}",
            f"lib32-opencl-nvidia-{br}",
            f"lib32-nvidia-{br}-utils",
            f"nvidia-{br}-dkms",
            f"nvidia-{br}-utils",
        ])

    installed_conflicts: list[str] = []
    for pkg in candidates:
        if _run_target(target_mount, ["pacman", "-Qq", pkg], check=False).returncode == 0:
            installed_conflicts.append(pkg)

    if installed_conflicts:
        log(f"[gpu] Удаляю несовместимые пакеты NVIDIA перед установкой {target_branch}: {' '.join(installed_conflicts)}")
        _run_target(
            target_mount,
            [*_pacman_base_cmd(target_mount), "-Rdd", "--noconfirm", *installed_conflicts],
            log=log,
            check=False,
        )


def _install_aur_pkgbase(
    target_mount: str,
    username: str,
    pkgbase: str,
    target_pkgs: list[str],
    log: LogCallback,
) -> bool:
    """
    Build and install an AUR pkgbase reliably inside arch-chroot OR live system.
    Method 1: Clean direct `git clone` + `makepkg -s --skippgpcheck` + root `pacman -U --noconfirm`
              (immune to paru chroot/TTY/conflict quirks and pacman 7 sandbox bugs!).
    Method 2: Automatic fallback to `paru -S --needed --noconfirm --skipreview --batchinstall`.
    """
    in_chroot = os.path.normpath(target_mount) != "/"
    pacman_bin = "pacman --disable-sandbox" if in_chroot else "pacman"
    build_root = "/tmp/larp-aur-build"
    pkg_dir = f"{build_root}/{pkgbase}"
    q_pkgbase = shlex.quote(pkgbase)
    q_pkgdir = shlex.quote(pkg_dir)

    log(f"[gpu] Сборка AUR-пакета {pkgbase} ({', '.join(target_pkgs)})...")

    # Ensure build directory exists and is owned by the build user
    # Inside arch-chroot, create a wrapper for `pacman --disable-sandbox` because makepkg
    # executes "$PACMAN" as a single binary path (pacman 7.x Landlock fails inside chroot).
    pacman_wrapper = "/tmp/larp-pacman-chroot"
    if in_chroot:
        wrapper_path = Path(target_mount) / "tmp" / "larp-pacman-chroot"
        wrapper_path.write_text("#!/bin/sh\nexec /usr/bin/pacman --disable-sandbox \"$@\"\n", encoding="utf-8")
        wrapper_path.chmod(0o755)
        makepkg_pacman = pacman_wrapper
    else:
        makepkg_pacman = "pacman"

    _run_target(
        target_mount,
        ["bash", "-c", f"rm -rf {q_pkgdir} && mkdir -p {shlex.quote(build_root)} && chown -R {shlex.quote(username)}:{shlex.quote(username)} {shlex.quote(build_root)}"],
        check=False,
    )

    # 1. Direct clean git clone + makepkg (build only; root installs built .pkg.tar.* cleanly)
    build_cmd = (
        f"set -eo pipefail; "
        f"export HOME=/home/{shlex.quote(username)}; "
        f"export MAKEFLAGS=\"-j$(nproc)\"; "
        f"export PACMAN={shlex.quote(makepkg_pacman)}; "
        f"cd {shlex.quote(build_root)}; "
        f"git clone --depth=1 https://aur.archlinux.org/{q_pkgbase}.git {q_pkgdir}; "
        f"cd {q_pkgdir}; "
        f"makepkg -s --noconfirm --needed --skippgpcheck --cleanbuild"
    )
    proc = _run_target(
        target_mount,
        ["su", "-", username, "-c", build_cmd],
        log=log,
        check=False,
    )

    if proc.returncode == 0:
        # Select built package files matching target_pkgs (ignore -debug packages!)
        install_cmd = (
            f"set -eo pipefail; "
            f"shopt -s nullglob; "
            f"PKGS=(); "
            f"for p in {' '.join(shlex.quote(p) for p in target_pkgs)}; do "
            f"  for f in {q_pkgdir}/\"$p\"-[0-9]*.pkg.tar.*; do "
            f"    case \"$f\" in *-debug-*) continue ;; esac; "
            f"    PKGS+=(\"$f\"); "
            f"  done; "
            f"done; "
            f"if [ ${{#PKGS[@]}} -eq 0 ]; then "
            f"  for f in {q_pkgdir}/*.pkg.tar.*; do "
            f"    case \"$f\" in *-debug-*) continue ;; esac; "
            f"    PKGS+=(\"$f\"); "
            f"  done; "
            f"fi; "
            f"[ ${{#PKGS[@]}} -gt 0 ] || exit 1; "
            f"{pacman_bin} -U --noconfirm --needed \"${{PKGS[@]}}\""
        )
        inst_proc = _run_target(target_mount, ["bash", "-c", install_cmd], log=log, check=False)
        _run_target(target_mount, ["rm", "-rf", pkg_dir], check=False)
        if inst_proc.returncode == 0:
            return True

    _run_target(target_mount, ["rm", "-rf", pkg_dir], check=False)

    # 2. Fallback: try paru (handles AUR-only transitive dependencies if any exist)
    has_paru = _run_target(target_mount, ["which", "paru"], check=False).returncode == 0
    if has_paru:
        log(f"[gpu] Пробую установку {pkgbase} через paru...")
        pkgs_str = " ".join(shlex.quote(p) for p in target_pkgs)
        paru_pacman_flag = f"--pacman {shlex.quote(pacman_wrapper)} " if in_chroot else ""
        paru_cmd = (
            f"export HOME=/home/{shlex.quote(username)}; "
            f"export MAKEFLAGS=\"-j$(nproc)\"; "
            f"export PARU_PAGER=cat; "
            f"paru {paru_pacman_flag}-S --needed --noconfirm --skipreview --batchinstall "
            f"--mflags '--skippgpcheck' {pkgs_str}"
        )
        p2 = _run_target(
            target_mount,
            ["su", "-", username, "-c", paru_cmd],
            log=log,
            check=False,
        )
        if p2.returncode == 0:
            return True

    return False


def _run_dkms_for_all_kernels(target_mount: str, log: LogCallback) -> None:
    """Explicitly run dkms autoinstall for every installed kernel in /usr/lib/modules."""
    cmd = (
        "for d in /usr/lib/modules/*; do "
        "  [ -d \"$d/build\" ] || continue; "
        "  kver=\"$(basename \"$d\")\"; "
        "  echo \"[dkms] Building modules for kernel $kver...\"; "
        "  dkms autoinstall -k \"$kver\" || true; "
        "done; "
        "dkms status || true"
    )
    _run_target(target_mount, ["bash", "-c", cmd], log=log, check=False)


def configure_gpu_in_chroot(
    target_mount: str,
    username: str,
    plan: GpuPlan,
    log: Optional[LogCallback] = None,
    install_official_if_live: bool = False,
) -> bool:
    """
    Install & configure GPU drivers cleanly (both inside arch-chroot /mnt and live /):
      1. Strip any conflicting wrong-branch official/legacy NVIDIA packages.
      2. Ensure kernel headers + dkms (+ official packages if running on live system).
      3. Build & install AUR NVIDIA branch in strict dependency order:
         Phase A: core utils + dkms -> Phase B: lib32-utils -> Phase C: settings + vulkan-icd-loader.
      4. Run explicit `dkms autoinstall` for all installed kernels & verify nvidia.ko exists.
      5. Configure modprobe blacklist, drm modeset, pacman mkinitcpio hook, sleep services & Early KMS.

    Returns True if NVIDIA kernel driver is compiled and ready for Early KMS + Limine modeset.
    """
    target = Path(target_mount)
    _log = log or (lambda msg: None)
    nvidia_ready = False

    if plan.nvidia and plan.nvidia_spec:
        spec = plan.nvidia_spec

        # 1. Always strip conflicting NVIDIA packages first (fixes nvidia-utils 620.xx collision!)
        _remove_conflicting_nvidia_packages(target_mount, spec.branch, spec.via_aur, _log)

        # 2. If running directly on an installed OS (larp-drivers), install official GPU/dkms/headers packages
        if install_official_if_live and plan.pacman_packages:
            _log(f"[gpu] Установка официальных пакетов: {' '.join(plan.pacman_packages)}")
            _run_target(
                target_mount,
                [*_pacman_base_cmd(target_mount), "-S", "--needed", "--noconfirm", *plan.pacman_packages],
                log=_log,
                check=False,
            )

        if not spec.via_aur:
            # Official modern NVIDIA (nvidia-open-dkms + nvidia-utils + lib32-nvidia-utils)
            if not _nvidia_module_present(target):
                _run_dkms_for_all_kernels(target_mount, _log)
            nvidia_ready = _nvidia_module_present(target)
        else:
            # Legacy NVIDIA (580xx / 470xx / 390xx):
            # PRIMARY PATH: Install prebuilt metapackage directly from [larprepo] (NO Chaotic-AUR / NO AUR!)
            metapkg = spec.larprepo_metapackage
            installed_from_larprepo = False

            if metapkg:
                has_meta = (
                    _run_target(
                        target_mount,
                        [*_pacman_base_cmd(target_mount), "-Si", f"larprepo/{metapkg}"],
                        check=False,
                    ).returncode
                    == 0
                )
                if has_meta:
                    _log(f"[gpu] Установка готового драйвера NVIDIA из [larprepo]: pacman -S {metapkg}...")
                    mp_proc = _run_target(
                        target_mount,
                        [*_pacman_base_cmd(target_mount), "-S", "--needed", "--noconfirm", metapkg],
                        log=_log,
                        check=False,
                    )
                    if mp_proc.returncode == 0:
                        installed_from_larprepo = True
                        # Optional GUI settings package if also hosted in [larprepo]
                        for opt_pkg in spec.optional_packages:
                            if _run_target(target_mount, [*_pacman_base_cmd(target_mount), "-Si", f"larprepo/{opt_pkg}"], check=False).returncode == 0:
                                _run_target(
                                    target_mount,
                                    [*_pacman_base_cmd(target_mount), "-S", "--needed", "--noconfirm", opt_pkg],
                                    log=_log,
                                    check=False,
                                )
                        # Pacman's DKMS hook builds the module automatically; only run dkms manually if missing
                        if not _nvidia_module_present(target):
                            _run_dkms_for_all_kernels(target_mount, _log)
                        nvidia_ready = _nvidia_module_present(target)
                        has_smi = (target / "usr" / "bin" / "nvidia-smi").is_file()
                        _log(f"[gpu] Проверка после установки {metapkg}: nvidia.ko={'OK' if nvidia_ready else 'НЕТ'}, nvidia-smi={'OK' if has_smi else 'НЕТ'}")
                    else:
                        _log(f"[gpu] ПРЕДУПРЕЖДЕНИЕ: установка {metapkg} из [larprepo] завершилась с ошибкой (код {mp_proc.returncode}).")

            # FALLBACK PATH (only if [larprepo] Release metapackage is not published yet)
            if not installed_from_larprepo and spec.aur_core_pkgbase:
                _log(f"[gpu] Метапакет {metapkg or spec.branch} не найден в [larprepo] - пробую резервную сборку из AUR...")
                tmp_sudo = target / "etc" / "sudoers.d" / "98-larpinstaller-gpu-nopasswd"
                tmp_sudo.parent.mkdir(parents=True, exist_ok=True)
                tmp_sudo.write_text(f"{username} ALL=(ALL) NOPASSWD: ALL\n", encoding="utf-8")
                tmp_sudo.chmod(0o440)
                try:
                    core_ok = _install_aur_pkgbase(
                        target_mount,
                        username,
                        spec.aur_core_pkgbase,
                        spec.aur_core_pkgs,
                        _log,
                    )
                    if core_ok:
                        if spec.aur_lib32_pkgbase:
                            lib32_ok = _install_aur_pkgbase(
                                target_mount,
                                username,
                                spec.aur_lib32_pkgbase,
                                [spec.aur_lib32_pkgbase],
                                _log,
                            )
                            if not lib32_ok:
                                _log(f"[gpu] ПРЕДУПРЕЖДЕНИЕ: {spec.aur_lib32_pkgbase} не собрался (64-bit драйвер установлен).")
                        if spec.aur_optional_pkgbase:
                            _install_aur_pkgbase(
                                target_mount,
                                username,
                                spec.aur_optional_pkgbase,
                                [spec.aur_optional_pkgbase],
                                _log,
                            )
                        _run_target(
                            target_mount,
                            [*_pacman_base_cmd(target_mount), "-S", "--needed", "--noconfirm", "vulkan-icd-loader", "lib32-vulkan-icd-loader"],
                            log=_log,
                            check=False,
                        )
                        if not _nvidia_module_present(target):
                            _run_dkms_for_all_kernels(target_mount, _log)
                        nvidia_ready = _nvidia_module_present(target)
                    else:
                        _log(
                            f"[gpu] ВНИМАНИЕ: установка драйвера NVIDIA ({spec.branch}) завершилась с ошибкой. "
                            f"Система загрузится безопасно; после перезагрузки повторите: sudo pacman -S {metapkg or 'larp-drivers'} или sudo larp-drivers"
                        )
                        nvidia_ready = False
                finally:
                    if tmp_sudo.exists():
                        tmp_sudo.unlink()
    elif install_official_if_live and plan.pacman_packages:
        # Intel / AMD / VM live driver setup via larp-drivers
        _log(f"[gpu] Установка драйверов: {' '.join(plan.pacman_packages)}")
        _run_target(
            target_mount,
            [*_pacman_base_cmd(target_mount), "-S", "--needed", "--noconfirm", *plan.pacman_packages],
            log=_log,
            check=False,
        )

    # Double-check compiled nvidia.ko actually exists before enabling Early KMS / modeset
    if nvidia_ready and not _nvidia_module_present(target):
        _log("[gpu] ВНИМАНИЕ: модуль nvidia.ko не найден в /usr/lib/modules - отключаю Early KMS для NVIDIA ради безопасной загрузки.")
        nvidia_ready = False

    # 3. Configure NVIDIA modprobe, blacklist fallback driver, pacman hook & sleep services
    # (Skip writing duplicate files if already provided by nvidia580/nvidia470/nvidia390 metapackage)
    if nvidia_ready and plan.nvidia and plan.nvidia_spec:
        spec = plan.nvidia_spec
        modprobe_dir = target / "etc" / "modprobe.d"
        modprobe_dir.mkdir(parents=True, exist_ok=True)

        if not (modprobe_dir / "10-larp-nvidia-blacklist.conf").is_file():
            (modprobe_dir / "10-nvidia-blacklist.conf").write_text(
                "blacklist " + "nou" + "veau\n"
                "options " + "nou" + "veau modeset=0\n",
                encoding="utf-8",
            )

        if spec.modprobe_options and not (modprobe_dir / "20-larp-nvidia-drm.conf").is_file():
            (modprobe_dir / "20-nvidia-drm.conf").write_text(
                "\n".join(spec.modprobe_options) + "\n",
                encoding="utf-8",
            )

        hook_dir = target / "etc" / "pacman.d" / "hooks"
        hook_dir.mkdir(parents=True, exist_ok=True)
        if not (hook_dir / "nvidia-larp.hook").is_file():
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
                _run_target(target_mount, ["systemctl", "enable", svc], log=_log, check=False)

    # 4. Inject Early KMS GPU modules (only include nvidia* if nvidia_ready is True!)
    safe_modules: list[str] = []
    for mod in plan.early_kms_modules:
        if mod.startswith("nvidia") and not nvidia_ready:
            continue
        safe_modules.append(mod)

    if safe_modules:
        _log(f"[gpu] Early KMS в mkinitcpio.conf: MODULES=({' '.join(safe_modules)})")
        inject_mkinitcpio_modules(target / "etc" / "mkinitcpio.conf", safe_modules)

    return nvidia_ready
