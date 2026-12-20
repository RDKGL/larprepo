"""Low-level system helpers: command execution, UEFI/CPU detection, chroot."""

from dataclasses import dataclass
from pathlib import Path
import os
import re
import subprocess
from typing import Callable, Optional

LogCallback = Callable[[str], None]


@dataclass
class NvidiaInfo:
    gpu_name: str
    series: str          # e.g. "Kepler", "Maxwell / Pascal / Volta"
    driver_branch: str   # e.g. "470xx", "580xx", "nvidia-open-dkms"
    driver_ru: str       # Human-readable exact driver description (RU)
    driver_en: str       # Human-readable exact driver description (EN)
    ai_prompt_ru: str
    ai_prompt_en: str


def classify_nvidia_gpu(gpu_name: str) -> Optional[NvidiaInfo]:
    """
    Classify any NVIDIA GPU string (desktop, mobile M/MX, Ti, SUPER, Max-Q, Quadro, Titan)
    into its architecture & exact Arch Linux NVIDIA driver branch.
    Returns None if the GPU is not NVIDIA.
    """
    if "nvidia" not in gpu_name.lower():
        return None

    u = gpu_name.upper()

    # -----------------------------------------------------------------------
    # Pass 1: Exact chip codenames (handles mobile suffixes like GK104M, GP107M, TU117M)
    # -----------------------------------------------------------------------
    if re.search(r"\b(GB|AD|GA|TU)\d{2,3}[A-Z0-9]*\b", u):
        return NvidiaInfo(
            gpu_name=gpu_name,
            series="Turing / Ampere / Ada / Blackwell (RTX 20-50 / GTX 16)",
            driver_branch="nvidia-open-dkms",
            driver_ru="nvidia-open-dkms + nvidia-utils (открытые модули ядра NVIDIA)",
            driver_en="nvidia-open-dkms + nvidia-utils (official open kernel modules)",
            ai_prompt_ru=f"Установка драйвера nvidia-open-dkms для {gpu_name} с помощью paru",
            ai_prompt_en=f"How to install nvidia-open-dkms driver for {gpu_name} using paru on Arch Linux",
        )

    if re.search(r"\b(GV|GP|GM)\d{2,3}[A-Z0-9]*\b", u):
        return NvidiaInfo(
            gpu_name=gpu_name,
            series="Maxwell / Pascal / Volta (GTX 750 / 900 / 1000 / MX100-300)",
            driver_branch="580xx",
            driver_ru="nvidia-580xx-dkms + nvidia-580xx-utils (ветка 580xx из AUR)",
            driver_en="nvidia-580xx-dkms + nvidia-580xx-utils (580xx legacy AUR branch)",
            ai_prompt_ru=f"Установка 580xx драйверов NVIDIA для {gpu_name} с помощью paru",
            ai_prompt_en=f"How to install NVIDIA 580xx drivers for {gpu_name} using paru on Arch Linux",
        )

    if re.search(r"\bGK\d{2,3}[A-Z0-9]*\b", u):
        return NvidiaInfo(
            gpu_name=gpu_name,
            series="Kepler (GeForce 600 / 700 / 800M)",
            driver_branch="470xx",
            driver_ru="nvidia-470xx-dkms + nvidia-470xx-utils (ветка 470xx из AUR)",
            driver_en="nvidia-470xx-dkms + nvidia-470xx-utils (470xx legacy AUR branch)",
            ai_prompt_ru="Установка 470xx драйверов NVIDIA с помощью paru",
            ai_prompt_en="How to install NVIDIA 470xx drivers using paru on Arch Linux",
        )

    if re.search(r"\bGF\d{2,3}[A-Z0-9]*\b", u):
        return NvidiaInfo(
            gpu_name=gpu_name,
            series="Fermi (GeForce 400 / 500 / 600M)",
            driver_branch="390xx",
            driver_ru="nvidia-390xx-dkms + nvidia-390xx-utils (ветка 390xx из AUR)",
            driver_en="nvidia-390xx-dkms + nvidia-390xx-utils (390xx legacy AUR branch)",
            ai_prompt_ru="Установка 390xx драйверов NVIDIA с помощью paru",
            ai_prompt_en="How to install NVIDIA 390xx drivers using paru on Arch Linux",
        )

    if re.search(r"\b(GT2\d{2}|G9\d|G8\d|C7[79]|MCP7[79])[A-Z0-9]*\b", u):
        return NvidiaInfo(
            gpu_name=gpu_name,
            series="Tesla (GeForce 8000 / 9000 / 100 / 200 / 300)",
            driver_branch="340xx",
            driver_ru="nvidia-340xx-dkms + nvidia-340xx-utils (ветка 340xx из AUR)",
            driver_en="nvidia-340xx-dkms + nvidia-340xx-utils (340xx legacy AUR branch)",
            ai_prompt_ru="Установка 340xx драйверов NVIDIA с помощью paru",
            ai_prompt_en="How to install NVIDIA 340xx drivers using paru on Arch Linux",
        )

    if re.search(r"\b(NV4\d|G7\d|C51|C61|MCP6[17])[A-Z0-9]*\b", u):
        return NvidiaInfo(
            gpu_name=gpu_name,
            series="Curie (GeForce 6000 / 7000)",
            driver_branch="304xx",
            driver_ru="nvidia-304xx-dkms + nvidia-304xx-utils (ветка 304xx из AUR)",
            driver_en="nvidia-304xx-dkms + nvidia-304xx-utils (304xx legacy AUR branch)",
            ai_prompt_ru="Установка 304xx драйверов NVIDIA с помощью paru",
            ai_prompt_en="How to install NVIDIA 304xx drivers using paru on Arch Linux",
        )

    if re.search(r"\bNV3\d[A-Z0-9]*\b", u):
        return NvidiaInfo(
            gpu_name=gpu_name,
            series="Rankine (GeForce FX 5000)",
            driver_branch="173xx",
            driver_ru="nvidia-173xx-dkms (ветка 173xx из AUR)",
            driver_en="nvidia-173xx-dkms (173xx legacy AUR branch)",
            ai_prompt_ru="Установка 173xx драйверов NVIDIA с помощью paru",
            ai_prompt_en="How to install NVIDIA 173xx drivers using paru on Arch Linux",
        )

    if re.search(r"\bNV[12]\d[A-Z0-9]*\b", u):
        return NvidiaInfo(
            gpu_name=gpu_name,
            series="Celsius / Kelvin (GeForce 2 / 3 / 4)",
            driver_branch="96xx / 71xx",
            driver_ru="nvidia-96xx / nvidia-71xx (архивная ветка NVIDIA)",
            driver_en="nvidia-96xx / nvidia-71xx (legacy NVIDIA branch)",
            ai_prompt_ru="Установка 96xx драйверов NVIDIA с помощью paru",
            ai_prompt_en="How to install NVIDIA 96xx drivers using paru on Arch Linux",
        )

    # -----------------------------------------------------------------------
    # Pass 2: Marketing model names (supports M, MX, Ti, SUPER, Max-Q, Laptop)
    # -----------------------------------------------------------------------

    # 1. Turing / Ampere / Ada / Blackwell -> nvidia-open-dkms
    if (
        re.search(r"\bRTX\s*(50|40|30|20)\d{2}(M|MX)?\b", u)
        or re.search(r"\bGTX\s*16\d{2}(M|MX)?\b", u)
        or re.search(r"\bMX\s*(450|550|570)\b", u)
        or re.search(r"\bRTX\s*(A\d{3,4}|PRO|ADA|[2-6]000\s*ADA)\b", u)
        or re.search(r"\b(T400|T500|T550|T600|T1000|T1200|T2000|L4|L40|A100|H100|H200|B100|B200)\b", u)
    ):
        return NvidiaInfo(
            gpu_name=gpu_name,
            series="Turing / Ampere / Ada / Blackwell (RTX 20-50 / GTX 16)",
            driver_branch="nvidia-open-dkms",
            driver_ru="nvidia-open-dkms + nvidia-utils (открытые модули ядра NVIDIA)",
            driver_en="nvidia-open-dkms + nvidia-utils (official open kernel modules)",
            ai_prompt_ru=f"Установка драйвера nvidia-open-dkms для {gpu_name} с помощью paru",
            ai_prompt_en=f"How to install nvidia-open-dkms driver for {gpu_name} using paru on Arch Linux",
        )

    # 2. Maxwell / Pascal / Volta -> 580xx
    if (
        re.search(r"\bGTX\s*(10[5-8]\d|9[5-8]\d|8[56]0|750|745)(M|MX)?\b", u)
        or re.search(r"\bGT\s*(1030|940MX|940M|930MX|930M|920MX|840M|830M)\b", u)
        or re.search(r"\b(940MX|940M|930MX|930M|920MX|840M|830M)\b", u)
        or re.search(r"\bMX\s*(110|130|150|230|250|330|350)\b", u)
        or re.search(r"\bTITAN\s*(X|XP|V)\b", u)
        or re.search(r"\bQUADRO\s*[PM]\d{3,4}M?\b", u)
    ):
        return NvidiaInfo(
            gpu_name=gpu_name,
            series="Maxwell / Pascal / Volta (GTX 750 / 900 / 1000 / MX100-300)",
            driver_branch="580xx",
            driver_ru="nvidia-580xx-dkms + nvidia-580xx-utils (ветка 580xx из AUR)",
            driver_en="nvidia-580xx-dkms + nvidia-580xx-utils (580xx legacy AUR branch)",
            ai_prompt_ru=f"Установка 580xx драйверов NVIDIA для {gpu_name} с помощью paru",
            ai_prompt_en=f"How to install NVIDIA 580xx drivers for {gpu_name} using paru on Arch Linux",
        )

    # 3. Kepler -> 470xx (includes 670MX, 675MX, 680MX, 880M, 870M, 7xxM, etc.)
    if (
        re.search(r"\bGTX\s*(880M|870M|780M?|770M?|765M|760M?|690|680(MX|M)?|675MX|670MX|670(?!M\b)|660M?|650M?|645)\b", u)
        or re.search(r"\bGT\s*(755M|750M|745M|740M?|735M|730M?|720M?|710M?|645M|640M?|630M?|920M|825M)\b", u)
        or re.search(r"\b(920M|825M)\b", u)
        or re.search(r"\bTITAN\s*(BLACK|Z)?\b", u)
        or re.search(r"\bQUADRO\s*K\d{3,4}M?\b", u)
    ):
        return NvidiaInfo(
            gpu_name=gpu_name,
            series="Kepler (GeForce 600 / 700 / 800M)",
            driver_branch="470xx",
            driver_ru="nvidia-470xx-dkms + nvidia-470xx-utils (ветка 470xx из AUR)",
            driver_en="nvidia-470xx-dkms + nvidia-470xx-utils (470xx legacy AUR branch)",
            ai_prompt_ru="Установка 470xx драйверов NVIDIA с помощью paru",
            ai_prompt_en="How to install NVIDIA 470xx drivers using paru on Arch Linux",
        )

    # 4. Fermi -> 390xx (includes 820M, 675M/670M non-MX, 5xxM, 4xxM, 610M/620M/635M)
    if (
        re.search(r"\bGTX\s*(675M|670M|590|580M?|570M?|560M?|550|485M|480M?|470M?|465|460M?)\b", u)
        or re.search(r"\bGTS\s*450M?\b", u)
        or re.search(r"\bGT\s*(820M|705M?|635M|625M|620M?|610M?|555M|550M|545|540M|530|525M|520M?|445M|440|435M|430|425M|420|415M)\b", u)
        or re.search(r"\b820M\b", u)
        or re.search(r"\bQUADRO\s*(410|600|1000M|2000M?|3000M|4000M?|5000M?|6000)\b", u)
    ):
        return NvidiaInfo(
            gpu_name=gpu_name,
            series="Fermi (GeForce 400 / 500 / 600M)",
            driver_branch="390xx",
            driver_ru="nvidia-390xx-dkms + nvidia-390xx-utils (ветка 390xx из AUR)",
            driver_en="nvidia-390xx-dkms + nvidia-390xx-utils (390xx legacy AUR branch)",
            ai_prompt_ru="Установка 390xx драйверов NVIDIA с помощью paru",
            ai_prompt_en="How to install NVIDIA 390xx drivers using paru on Arch Linux",
        )

    # 5. Tesla -> 340xx
    if (
        re.search(r"\b(GTX|GTS|GT|GS|G)\s*(3\d{2}|2\d{2}|1\d{2})(M|MX)?\b", u)
        or re.search(r"\b(9[1-8]00|8[1-8]00)(M|MX|GT|GS|GTX)?\b", u)
        or re.search(r"\bQUADRO\s*(FX\s*[1-5][78]00M?|NVS\s*(29[05]|3[01][05]))\b", u)
    ):
        return NvidiaInfo(
            gpu_name=gpu_name,
            series="Tesla (GeForce 8000 / 9000 / 100 / 200 / 300)",
            driver_branch="340xx",
            driver_ru="nvidia-340xx-dkms + nvidia-340xx-utils (ветка 340xx из AUR)",
            driver_en="nvidia-340xx-dkms + nvidia-340xx-utils (340xx legacy AUR branch)",
            ai_prompt_ru="Установка 340xx драйверов NVIDIA с помощью paru",
            ai_prompt_en="How to install NVIDIA 340xx drivers using paru on Arch Linux",
        )

    # 6. Curie -> 304xx
    if (
        re.search(r"\b(7[1-9][05]0|6[1-8][05]0)(M|GO|GT|GS|GTX)?\b", u)
        or re.search(r"\bQUADRO\s*FX\s*(540|550|560|1400|1500|3400|3450|3500|4000|4400|4500|5500)\b", u)
    ):
        return NvidiaInfo(
            gpu_name=gpu_name,
            series="Curie (GeForce 6000 / 7000)",
            driver_branch="304xx",
            driver_ru="nvidia-304xx-dkms + nvidia-304xx-utils (ветка 304xx из AUR)",
            driver_en="nvidia-304xx-dkms + nvidia-304xx-utils (304xx legacy AUR branch)",
            ai_prompt_ru="Установка 304xx драйверов NVIDIA с помощью paru",
            ai_prompt_en="How to install NVIDIA 304xx drivers using paru on Arch Linux",
        )

    # 7. Rankine -> 173xx
    if re.search(r"\bFX\s*5\d{3}\b", u):
        return NvidiaInfo(
            gpu_name=gpu_name,
            series="Rankine (GeForce FX 5000)",
            driver_branch="173xx",
            driver_ru="nvidia-173xx-dkms (ветка 173xx из AUR)",
            driver_en="nvidia-173xx-dkms (173xx legacy AUR branch)",
            ai_prompt_ru="Установка 173xx драйверов NVIDIA с помощью paru",
            ai_prompt_en="How to install NVIDIA 173xx drivers using paru on Arch Linux",
        )

    # 8. Celsius / Kelvin -> 96xx / 71xx
    if re.search(r"\bGEFORCE\s*(2|3|4|256)\b", u):
        return NvidiaInfo(
            gpu_name=gpu_name,
            series="Celsius / Kelvin (GeForce 2 / 3 / 4)",
            driver_branch="96xx / 71xx",
            driver_ru="nvidia-96xx / nvidia-71xx (архивная ветка NVIDIA)",
            driver_en="nvidia-96xx / nvidia-71xx (legacy NVIDIA branch)",
            ai_prompt_ru="Установка 96xx драйверов NVIDIA с помощью paru",
            ai_prompt_en="How to install NVIDIA 96xx drivers using paru on Arch Linux",
        )

    # 9. Unrecognized NVIDIA GPU
    return NvidiaInfo(
        gpu_name=gpu_name,
        series="NVIDIA GPU",
        driver_branch="NVIDIA (paru / AUR)",
        driver_ru="проприетарный драйвер NVIDIA (уточните ветку под вашу модель через paru)",
        driver_en="proprietary NVIDIA driver (check exact branch for your model via paru)",
        ai_prompt_ru=f"Установка драйверов NVIDIA для {gpu_name} с помощью paru на Arch Linux",
        ai_prompt_en=f"How to install NVIDIA drivers for {gpu_name} using paru on Arch Linux",
    )


def detect_nvidia_gpu(override_gpu: Optional[str] = None) -> Optional[NvidiaInfo]:
    """Check all detected GPUs (or an override string for testing) for NVIDIA hardware."""
    if override_gpu:
        return classify_nvidia_gpu(override_gpu)

    try:
        out = subprocess.check_output(["lspci"], text=True, stderr=subprocess.DEVNULL)
        for line in out.splitlines():
            if any(k in line for k in ("VGA compatible controller", "3D controller", "Display controller")):
                gpu_str = line.split(":", 2)[-1].strip()
                info = classify_nvidia_gpu(gpu_str)
                if info:
                    return info
    except Exception:
        pass
    return None


def is_root() -> bool:
    return os.geteuid() == 0


def is_uefi() -> bool:
    return Path("/sys/firmware/efi/efivars").is_dir()


def detect_cpu_ucode() -> Optional[str]:
    """Detect Intel or AMD CPU to install matching microcode package."""
    try:
        cpuinfo = Path("/proc/cpuinfo").read_text(encoding="utf-8", errors="ignore")
        if "AuthenticAMD" in cpuinfo:
            return "amd-ucode"
        if "GenuineIntel" in cpuinfo:
            return "intel-ucode"
    except OSError:
        pass
    return None


def detect_hardware_steps() -> list[tuple[str, str]]:
    """Detect real system hardware (CPU, GPU, RAM, Firmware, Network) for startup probe."""
    results: list[tuple[str, str]] = []

    # 1. CPU
    cpu_name = "Unknown CPU"
    try:
        for line in Path("/proc/cpuinfo").read_text(encoding="utf-8", errors="ignore").splitlines():
            if line.lower().startswith("model name"):
                cpu_name = line.split(":", 1)[1].strip()
                break
    except OSError:
        pass
    results.append(("CPU", cpu_name))

    # 2. All GPUs (via lspci - handles hybrid iGPU + NVIDIA / AMD dual-GPU setups)
    gpus: list[str] = []
    try:
        out = subprocess.check_output(["lspci"], text=True, stderr=subprocess.DEVNULL)
        for line in out.splitlines():
            if any(k in line for k in ("VGA compatible controller", "3D controller", "Display controller")):
                part = line.split(":", 2)[-1].strip()
                gpus.append(part)
    except Exception:
        pass

    if not gpus:
        results.append(("GPU", "Standard VGA / Framebuffer"))
    elif len(gpus) == 1:
        results.append(("GPU", gpus[0]))
    else:
        for idx, g in enumerate(gpus, start=1):
            results.append((f"GPU {idx}", g))

    # 3. RAM
    ram_str = "Unknown"
    try:
        for line in Path("/proc/meminfo").read_text(encoding="utf-8", errors="ignore").splitlines():
            if line.startswith("MemTotal:"):
                kb = int(line.split()[1])
                gb = kb / (1024 * 1024)
                ram_str = f"{gb:.1f} GiB"
                break
    except Exception:
        pass
    results.append(("RAM", ram_str))

    # 4. Firmware
    results.append(("Boot", "UEFI (64-bit)" if is_uefi() else "Legacy BIOS"))

    # 5. Network interfaces
    net_str = "No active link"
    try:
        net_dir = Path("/sys/class/net")
        if net_dir.is_dir():
            ifaces = [p.name for p in sorted(net_dir.iterdir()) if p.name != "lo"]
            if ifaces:
                net_str = ", ".join(ifaces[:3])
    except OSError:
        pass
    results.append(("Net", net_str))

    return results


def find_limine_wallpaper() -> Optional[Path]:
    """Locate LarpLinux Limine.png wallpaper in live ISO or project directory."""
    candidates = [
        Path("/usr/share/larplinux/Limine.png"),
        Path("/etc/larplinux/Limine.png"),
        Path(__file__).resolve().parents[2] / "Limine.png",
        Path("/mnt/hdd/LarpLinux/Limine.png"),
    ]
    for p in candidates:
        if p.is_file():
            return p
    return None


def find_fastfetch_config() -> Optional[Path]:
    """Locate LarpLinux fastfetch config.jsonc if bundled."""
    candidates = [
        Path("/usr/share/larplinux/config.jsonc"),
        Path("/usr/share/larplinux/fastfetch"),
        Path("/etc/larplinux/config.jsonc"),
        Path(__file__).resolve().parents[2] / "config.jsonc",
        Path("/mnt/hdd/LarpLinux/config.jsonc"),
    ]
    for p in candidates:
        if p.exists():
            return p
    return None


_ANSI_RE = re.compile(r"\x1b\[[0-9;]*[A-Za-z]")


def run_cmd(
    cmd: list[str],
    log: Optional[LogCallback] = None,
    input_text: Optional[str] = None,
    check: bool = True,
) -> subprocess.CompletedProcess:
    """Execute a shell command and stream output line-by-line in real time."""
    if log:
        log(f"$ {' '.join(cmd)}")

    if input_text is not None or log is None:
        proc = subprocess.run(
            cmd,
            input=input_text,
            text=True,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            check=False,
        )
        if proc.stdout and log:
            for line in proc.stdout.splitlines():
                clean = _ANSI_RE.sub("", line).strip()
                if clean:
                    log(f"  {clean}")
        if check and proc.returncode != 0:
            raise RuntimeError(f"Команда завершилась с ошибкой ({proc.returncode}): {' '.join(cmd)}")
        return proc

    # Stream stdout/stderr live so long commands (pacstrap, mkinitcpio, paru) never look frozen
    collected: list[str] = []
    proc = subprocess.Popen(
        cmd,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
        encoding="utf-8",
        errors="replace",
        bufsize=1,
    )
    assert proc.stdout is not None
    for raw_line in proc.stdout:
        # Handle carriage-return progress updates cleanly
        parts = raw_line.replace("\r\n", "\n").split("\r")
        text_line = _ANSI_RE.sub("", parts[-1]).strip()
        if text_line:
            collected.append(text_line)
            log(f"  {text_line}")

    rc = proc.wait()
    if check and rc != 0:
        raise RuntimeError(f"Команда завершилась с ошибкой ({rc}): {' '.join(cmd)}")

    return subprocess.CompletedProcess(cmd, rc, "\n".join(collected), "")


def run_chroot(
    target_mount: str,
    cmd: list[str],
    log: Optional[LogCallback] = None,
    input_text: Optional[str] = None,
    check: bool = True,
) -> subprocess.CompletedProcess:
    """Run a command inside the newly installed system via arch-chroot."""
    return run_cmd(
        ["arch-chroot", target_mount, *cmd],
        log=log,
        input_text=input_text,
        check=check,
    )
