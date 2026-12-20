"""Arch Linux mirror countries list, auto-benchmarking, and reflector configuration."""

from concurrent.futures import ThreadPoolExecutor, as_completed
import shutil
import socket
import time
from typing import Optional
import urllib.request

from .sys_utils import LogCallback, run_cmd

# Official Arch Linux mirrorlist countries (matches reflector --list-countries)
ARCH_MIRROR_COUNTRIES: list[tuple[str, str]] = [
    ("Worldwide", "All / GeoIP"),
    ("Argentina", "AR"),
    ("Armenia", "AM"),
    ("Australia", "AU"),
    ("Austria", "AT"),
    ("Azerbaijan", "AZ"),
    ("Bangladesh", "BD"),
    ("Belarus", "BY"),
    ("Belgium", "BE"),
    ("Bosnia and Herzegovina", "BA"),
    ("Brazil", "BR"),
    ("Bulgaria", "BG"),
    ("Cambodia", "KH"),
    ("Canada", "CA"),
    ("Chile", "CL"),
    ("China", "CN"),
    ("Colombia", "CO"),
    ("Croatia", "HR"),
    ("Czechia", "CZ"),
    ("Denmark", "DK"),
    ("Ecuador", "EC"),
    ("Estonia", "EE"),
    ("Finland", "FI"),
    ("France", "FR"),
    ("Georgia", "GE"),
    ("Germany", "DE"),
    ("Greece", "GR"),
    ("Hong Kong", "HK"),
    ("Hungary", "HU"),
    ("Iceland", "IS"),
    ("India", "IN"),
    ("Indonesia", "ID"),
    ("Iran", "IR"),
    ("Ireland", "IE"),
    ("Israel", "IL"),
    ("Italy", "IT"),
    ("Japan", "JP"),
    ("Kazakhstan", "KZ"),
    ("Kenya", "KE"),
    ("Latvia", "LV"),
    ("Lithuania", "LT"),
    ("Luxembourg", "LU"),
    ("Malaysia", "MY"),
    ("Mauritius", "MU"),
    ("Mexico", "MX"),
    ("Moldova", "MD"),
    ("Morocco", "MA"),
    ("Netherlands", "NL"),
    ("New Caledonia", "NC"),
    ("New Zealand", "NZ"),
    ("North Macedonia", "MK"),
    ("Norway", "NO"),
    ("Paraguay", "PY"),
    ("Poland", "PL"),
    ("Portugal", "PT"),
    ("Reunion", "RE"),
    ("Romania", "RO"),
    ("Russia", "RU"),
    ("Saudi Arabia", "SA"),
    ("Serbia", "RS"),
    ("Singapore", "SG"),
    ("Slovakia", "SK"),
    ("Slovenia", "SI"),
    ("South Africa", "ZA"),
    ("South Korea", "KR"),
    ("Spain", "ES"),
    ("Sweden", "SE"),
    ("Switzerland", "CH"),
    ("Taiwan", "TW"),
    ("Thailand", "TH"),
    ("Turkey", "TR"),
    ("Ukraine", "UA"),
    ("United Arab Emirates", "AE"),
    ("United Kingdom", "GB"),
    ("United States", "US"),
    ("Uzbekistan", "UZ"),
    ("Vietnam", "VN"),
]


# Representative official Arch Linux HTTPS mirror endpoints per region for fast RTT probing
ARCH_MIRROR_PROBES: list[tuple[str, str]] = [
    ("Russia", "mirror.yandex.ru"),
    ("Russia", "mirror.truenetwork.ru"),
    ("Kazakhstan", "mirror.ps.kz"),
    ("Belarus", "mirror.datacenter.by"),
    ("Finland", "mirror.5i.fi"),
    ("Germany", "ftp.fau.de"),
    ("Germany", "mirror.f4st.host"),
    ("Netherlands", "mirror.ams1.nl.leaseweb.net"),
    ("Poland", "mirror.juniorjpdj.pl"),
    ("France", "mirror.cyberbits.eu"),
    ("Sweden", "ftp.lysator.liu.se"),
    ("United Kingdom", "mirror.bytemark.co.uk"),
    ("Turkey", "ftp.linux.org.tr"),
    ("United States", "mirrors.kernel.org"),
    ("Japan", "ftp.jaist.ac.jp"),
    ("Singapore", "mirror.aktkn.sg"),
]

_ISO_TO_COUNTRY: dict[str, str] = {
    code.upper(): name
    for name, code in ARCH_MIRROR_COUNTRIES
    if len(code) == 2
}


def _tcp_rtt_ms(host: str, port: int = 443, timeout: float = 1.5) -> Optional[float]:
    """Measure TCP handshake latency in milliseconds to an Arch mirror host."""
    start = time.monotonic()
    try:
        with socket.create_connection((host, port), timeout=timeout):
            return (time.monotonic() - start) * 1000.0
    except OSError:
        return None


def _detect_geoip_country(timeout: float = 1.8) -> Optional[str]:
    """Fast GeoIP lookup to find the user's Arch mirror country name."""
    for url in ("https://ipinfo.io/country", "https://ifconfig.co/country-iso"):
        try:
            req = urllib.request.Request(url, headers={"User-Agent": "larpinstaller/1.0"})
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                iso = resp.read().decode("utf-8", errors="ignore").strip().upper()
                if iso in _ISO_TO_COUNTRY:
                    return _ISO_TO_COUNTRY[iso]
        except Exception:
            continue
    return None


def detect_best_mirror(timeout: float = 1.8) -> tuple[list[str], str]:
    """
    Automatically find the fastest Arch Linux mirror country via parallel TCP RTT probes
    and GeoIP country detection. Never blocks if offline.

    Returns:
        (countries_list, human_readable_status)
    """
    best_by_country: dict[str, float] = {}
    geo_country: Optional[str] = None

    with ThreadPoolExecutor(max_workers=len(ARCH_MIRROR_PROBES) + 1) as pool:
        geo_future = pool.submit(_detect_geoip_country, timeout)
        probe_futures = {
            pool.submit(_tcp_rtt_ms, host, 443, timeout): country
            for country, host in ARCH_MIRROR_PROBES
        }

        for fut in as_completed(probe_futures):
            country = probe_futures[fut]
            rtt = fut.result()
            if rtt is not None:
                if country not in best_by_country or rtt < best_by_country[country]:
                    best_by_country[country] = rtt

        try:
            geo_country = geo_future.result(timeout=0.5)
        except Exception:
            geo_country = None

    if best_by_country:
        ranked = sorted(best_by_country.items(), key=lambda kv: kv[1])
        top_country, top_rtt = ranked[0]

        # Build list: fastest country first, plus 2nd fastest (and GeoIP country if valid)
        chosen: list[str] = [top_country]
        if geo_country and geo_country not in chosen:
            chosen.append(geo_country)
        for c, _ in ranked[1:3]:
            if c not in chosen and len(chosen) < 3:
                chosen.append(c)

        label = f"{top_country} ({int(round(top_rtt))} ms)"
        if len(chosen) > 1:
            label += f" + {', '.join(chosen[1:])}"
        return chosen, label

    if geo_country:
        return [geo_country], f"{geo_country} (GeoIP)"

    return ["Worldwide"], "Offline -> Worldwide"


def configure_mirrors(
    countries: list[str],
    log: Optional[LogCallback] = None,
) -> None:
    """Update /etc/pacman.d/mirrorlist using reflector for selected Arch countries."""
    if not shutil.which("reflector"):
        if log:
            log("[mirrors] reflector не найден - используем текущий /etc/pacman.d/mirrorlist")
        return

    cmd = [
        "reflector",
        "--protocol", "https",
        "--latest", "15",
        "--sort", "rate",
        "--save", "/etc/pacman.d/mirrorlist",
    ]
    if countries and "Worldwide" not in countries:
        cmd.extend(["--country", ",".join(countries)])

    if log:
        log(f"[mirrors] Обновление зеркал Arch Linux: {', '.join(countries)}...")
    run_cmd(cmd, log=log, check=False)
