"""Configuration model for Larp Linux Installer (supports JSON save/load like archinstall)."""

from dataclasses import dataclass, field, asdict
import json
from pathlib import Path
import re
import zoneinfo

from .sddm import QYLOCK_THEMES


def get_all_timezones() -> list[str]:
    try:
        tzs = sorted(zoneinfo.available_timezones())
        if tzs:
            return tzs
    except Exception:
        pass
    return ["UTC", "Europe/Moscow", "Asia/Yekaterinburg", "Europe/Berlin", "America/New_York"]


def get_all_locales() -> list[str]:
    """Load all UTF-8 locales from /etc/locale.gen (just like archinstall)."""
    locales: list[str] = []
    locale_gen = Path("/etc/locale.gen")
    if locale_gen.is_file():
        try:
            for line in locale_gen.read_text(encoding="utf-8", errors="ignore").splitlines():
                m = re.match(r"^#?([a-zA-Z_]+(?:@[a-zA-Z]+)?\.UTF-8)\s+UTF-8", line.strip())
                if m:
                    locales.append(m.group(1))
        except OSError:
            pass

    if locales:
        return sorted(set(locales))

    return [
        "en_US.UTF-8",
        "ru_RU.UTF-8",
        "de_DE.UTF-8",
        "fr_FR.UTF-8",
        "es_ES.UTF-8",
        "uk_UA.UTF-8",
        "pl_PL.UTF-8",
        "it_IT.UTF-8",
        "pt_BR.UTF-8",
        "ja_JP.UTF-8",
        "zh_CN.UTF-8",
        "ko_KR.UTF-8",
        "tr_TR.UTF-8",
        "kk_KZ.UTF-8",
        "be_BY.UTF-8",
    ]


ALL_TIMEZONES = get_all_timezones()
ALL_LOCALES = get_all_locales()

# Multi-selectable keyboard layouts (XKB / Wayland / TTY)
KEYBOARD_LAYOUTS: list[tuple[str, str]] = [
    ("us", "English (US)"),
    ("ru", "Русский (Russian)"),
    ("ua", "Українська (Ukrainian)"),
    ("by", "Беларуская (Belarusian)"),
    ("kz", "Қазақша (Kazakh)"),
    ("gb", "English (UK)"),
    ("de", "Deutsch (German)"),
    ("fr", "Français (French)"),
    ("es", "Español (Spanish)"),
    ("it", "Italiano (Italian)"),
    ("pl", "Polski (Polish)"),
    ("pt", "Português (Portuguese)"),
    ("br", "Português (Brazil)"),
    ("tr", "Türkçe (Turkish)"),
    ("jp", "日本語 (Japanese)"),
    ("kr", "한국어 (Korean)"),
    ("se", "Svenska (Swedish)"),
    ("fi", "Suomi (Finnish)"),
    ("no", "Norsk (Norwegian)"),
    ("dk", "Dansk (Danish)"),
    ("cz", "Čeština (Czech)"),
    ("sk", "Slovenčina (Slovak)"),
    ("hu", "Magyar (Hungarian)"),
    ("ro", "Română (Romanian)"),
    ("bg", "Български (Bulgarian)"),
    ("gr", "Ελληνικά (Greek)"),
    ("il", "עברית (Hebrew)"),
    ("nl", "Nederlands (Dutch)"),
    ("ch", "Deutsch/Français (Swiss)"),
    ("ee", "Eesti (Estonian)"),
    ("lv", "Latviešu (Latvian)"),
    ("lt", "Lietuvių (Lithuanian)"),
    ("ge", "ქართული (Georgian)"),
    ("am", "Հայերեն (Armenian)"),
    ("az", "Azərbaycan (Azerbaijani)"),
    ("uz", "Oʻzbek (Uzbek)"),
]

# Layout switch shortcut options (XKB grp option -> human label)
KEYBOARD_TOGGLE_OPTIONS: list[tuple[str, str]] = [
    ("grp:alt_shift_toggle", "Alt + Shift"),
    ("grp:ctrl_shift_toggle", "Ctrl + Shift"),
    ("grp:caps_toggle", "Caps Lock"),
    ("grp:win_space_toggle", "Super + Space"),
    ("grp:shifts_toggle", "Left Shift + Right Shift"),
    ("grp:ralt_toggle", "Right Alt"),
    ("", "None (single layout)"),
]

LARPREPO_URL = "https://raw.githubusercontent.com/RDKGL/larprepo/main/$arch"
LARPREPO_RELEASE_URL = "https://github.com/RDKGL/larprepo/releases/latest/download"

AVAILABLE_KERNELS = [
    ("linux", "Vanilla Arch Linux kernel (default)"),
    ("linux-lts", "Long-Term Support kernel (maximum stability)"),
    ("linux-zen", "Desktop / gaming / low-latency kernel"),
]

# Shared packages for both console and graphical installations
BASE_PACKAGES = [
    "base",
    "base-devel",
    "paru-bin",
    "linux-firmware",
    "sof-firmware",
    "sudo",
    "limine",
    "efibootmgr",
    "pipewire",
    "pipewire-alsa",
    "pipewire-pulse",
    "wireplumber",
    "alsa-utils",
    "bluez",
    "bluez-utils",
    "mesa",
    "terminus-font",
    "nano",
    "bash-completion",
    "man-db",
    "pciutils",
    "usbutils",
    "dosfstools",
    "ntfs-3g",
    "exfatprogs",
]

def resolve_vconsole_keymap(layouts: list[str], toggle: str) -> str:
    """
    Map selected keyboard layouts + switch shortcut to the best native Linux TTY keymap.
    Supports switching English <-> Russian directly in bare TTY!
    """
    if "ru" in layouts:
        mapping = {
            "grp:alt_shift_toggle": "ruwin_alt_sh-UTF-8",
            "grp:ctrl_shift_toggle": "ruwin_ct_sh-UTF-8",
            "grp:caps_toggle": "ruwin_cplk-UTF-8",
            "grp:ralt_toggle": "ruwin_alt-UTF-8",
        }
        return mapping.get(toggle, "ru")

    if "ua" in layouts:
        return "ua-utf"
    if "by" in layouts:
        return "by"
    if "kz" in layouts:
        return "kz"
    if "bg" in layouts:
        return "bg_bds-utf8"

    primary = layouts[0] if layouts else "us"
    simple_map = {
        "us": "us",
        "gb": "uk",
        "de": "de-latin1",
        "fr": "fr-latin1",
        "es": "es",
        "it": "it",
        "pl": "pl",
        "pt": "pt-latin1",
        "br": "br-abnt2",
        "tr": "trq",
        "jp": "jp106",
        "se": "sv-latin1",
        "fi": "fi",
        "no": "no-latin1",
        "dk": "dk-latin1",
        "cz": "cz-lat2",
        "hu": "hu",
        "ro": "ro",
        "nl": "nl",
    }
    return simple_map.get(primary, "us")


def format_toggle_label(toggle: str, lang: str = "en") -> str:
    for code, label in KEYBOARD_TOGGLE_OPTIONS:
        if code == toggle:
            if code == "":
                return "Нет" if lang == "ru" else "None"
            return label
    return toggle or ("Нет" if lang == "ru" else "None")


@dataclass
class InstallConfig:
    ui_lang: str = "en"                               # "en" | "ru"
    locale: str = ""
    secondary_locale: str = ""
    keyboard_layouts: list[str] = field(default_factory=list)
    keyboard_toggle: str | None = None
    mirrors: list[str] = field(default_factory=lambda: ["Worldwide"])
    disk: str = ""                                    # e.g. /dev/nvme0n1
    disk_label: str = ""
    partition_mode: str = ""                          # "auto" | "manual"
    manual_boot_part: str = ""                        # e.g. /dev/nvme0n1p1
    manual_root_part: str = ""                        # e.g. /dev/nvme0n1p2
    manual_format_boot: bool | None = None            # False preserves existing EFI
    filesystem: str = ""                              # btrfs | ext4 | xfs
    swap_zram: bool | None = None
    kernels: list[str] = field(default_factory=list)
    gpu_drivers: str = ""                            # "auto" | "skip"
    hostname: str = "larplinux"
    root_password: str = ""
    username: str = ""                                # Must be explicitly created
    user_password: str = ""                           # Must be explicitly set
    sudo: bool = True                                 # User is always sudo (wheel)
    network: str = "NetworkManager"                   # NetworkManager | iwd
    timezone: str = ""
    sddm_theme: str = ""                              # "none" | "standard" | Qylock theme
    demo_mode: bool = False

    @property
    def vconsole_keymap(self) -> str:
        return resolve_vconsole_keymap(self.keyboard_layouts, self.keyboard_toggle or "")

    def validate(self, lang: str = "ru") -> list[str]:
        ru = lang == "ru"
        errors: list[str] = []
        if self.locale not in ALL_LOCALES:
            errors.append("Выберите локаль системы" if ru else "Select a system locale")
        if self.timezone not in ALL_TIMEZONES:
            errors.append("Выберите часовой пояс" if ru else "Select a timezone")
        if self.partition_mode not in ("auto", "manual"):
            errors.append("Выберите способ разметки" if ru else "Select a partitioning mode")
        if self.filesystem not in ("btrfs", "ext4", "xfs"):
            errors.append("Выберите файловую систему" if ru else "Select a filesystem")
        if self.swap_zram is None:
            errors.append("Выберите, использовать ли ZRAM" if ru else "Choose whether to use ZRAM")
        if not self.disk:
            errors.append("Не выбран диск для установки" if ru else "No installation disk selected")
        if self.partition_mode == "manual":
            if self.manual_format_boot is None:
                errors.append("Укажите, форматировать ли EFI" if ru else "Choose whether to format EFI")
            if not self.manual_boot_part:
                errors.append("Не выбран Boot/EFI раздел (ручная разметка)" if ru else "No Boot/EFI partition selected (manual mode)")
            if not self.manual_root_part:
                errors.append("Не выбран Root раздел (ручная разметка)" if ru else "No Root partition selected (manual mode)")
            if self.manual_boot_part and self.manual_boot_part == self.manual_root_part:
                errors.append("Boot и Root разделы не могут совпадать" if ru else "Boot and Root partitions must be different")
        if not self.kernels:
            errors.append("Нужно выбрать хотя бы одно ядро Linux" if ru else "Select at least one Linux kernel")
        if not self.keyboard_layouts:
            errors.append("Выберите хотя бы один язык клавиатуры" if ru else "Select at least one keyboard layout")
        elif len(self.keyboard_layouts) > 1 and self.keyboard_toggle is None:
            errors.append("Укажите сочетание для смены раскладки" if ru else "Choose a keyboard layout shortcut")
        if self.gpu_drivers not in ("auto", "skip"):
            errors.append("Выберите режим драйверов видеокарты" if ru else "Select a graphics driver mode")
        if self.network not in ("NetworkManager", "iwd"):
            errors.append("Выберите сетевой менеджер" if ru else "Select a network manager")
        if self.sddm_theme not in ("none", "standard") and self.sddm_theme not in QYLOCK_THEMES:
            errors.append("Выберите тему SDDM или пропустите SDDM" if ru else "Select an SDDM theme or skip SDDM")
        if not self.hostname.strip():
            errors.append("Имя хоста не может быть пустым" if ru else "Hostname cannot be empty")
        if not self.root_password:
            errors.append("Не задан пароль Root" if ru else "Root password is required")
        if not self.username.strip():
            errors.append("Не создан пользователь" if ru else "User account is required")
        if not self.user_password:
            errors.append("Не задан пароль пользователя" if ru else "User password is required")
        if not self.mirrors:
            errors.append("Не выбраны зеркала Arch Linux" if ru else "Select at least one Arch mirror region")
        return errors

    def to_safe_dict(self) -> dict:
        data = asdict(self)
        data["root_password"] = "***" if self.root_password else ""
        data["user_password"] = "***" if self.user_password else ""
        return data

    def save_json(self, path: str | Path) -> None:
        Path(path).write_text(
            json.dumps(self.to_safe_dict(), indent=2, ensure_ascii=False),
            encoding="utf-8",
        )
