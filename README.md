# larprepo — Official Package & NVIDIA Driver Repository for Larp Linux

Official pacman repository for **Larp Linux** — installer, curated wallpapers, gaming & update utilities, and prebuilt legacy NVIDIA driver branches (`nvidia580`, `nvidia470`, `nvidia390`) **without requiring Chaotic-AUR or AUR on user systems**.

## Add to `/etc/pacman.conf`

One single `[larprepo]` section with two servers: regular packages are fetched from `main/$arch`, while large prebuilt NVIDIA drivers & libraries (`nvidia580`, `nvidia470`, `nvidia390`) are hosted exclusively in GitHub Releases:

```ini
[larprepo]
SigLevel = Optional TrustAll
Server = https://raw.githubusercontent.com/RDKGL/larprepo/main/$arch
Server = https://github.com/RDKGL/larprepo/releases/latest/download
```

## One-Command NVIDIA Legacy Drivers (No AUR / No Chaotic-AUR)

Make sure headers for your installed kernel(s) are installed (`linux-headers`, `linux-lts-headers`, or `linux-zen-headers`), then run a single command:

| GPU Generation | Branch | Command |
|---|---|---|
| Maxwell / Pascal / Volta (GTX 750 / 900 / 1000 / MX100–300) | `580xx` | `sudo pacman -S nvidia580` |
| Kepler (GeForce 600 / 700 / GTX 670MX / 800M) | `470xx` | `sudo pacman -S nvidia470` |
| Fermi (GeForce 400 / 500 / 600M / GT 820M) | `390xx` | `sudo pacman -S nvidia390` |

Each metapackage installs the matching `dkms`, `utils` (`nvidia-smi`), `opencl`, `lib32` libraries, Vulkan loader, modprobe KMS config, and `mkinitcpio` pacman hook. *(Modern Turing/Ampere/Ada/Blackwell RTX 20–50 / GTX 16 use official Arch `nvidia-open-dkms`; 340xx is intentionally not included.)*

## Available Packages

- **`larp`** — 3D rotating terminal animation (`larp`, `larp --yes`, `larp --333`, `larp --help`).
- **`larpinstaller`** — Step-by-step TUI installer for Larp Linux (auto/manual disk layout, automatic Limine UEFI/BIOS, auto GPU drivers, mirror benchmark, `larp-live-menu`).
- **`larp-drivers`** — Automatic GPU detection & driver manager (`sudo larp-drivers`).
- **`larp-hello`** — Welcome window with shortcuts to wallpapers, documentation and issue reporting.
- **`larp-wallpapers`** — Wallpaper collection available in KDE Plasma’s built-in wallpaper picker. Copies images into `~/LarpWallpapers` for signed-in users and at login. Existing files are kept.
- **`larp-sddm-theme`** — Wuthering Waves animated Qt6 SDDM theme.
- **`larp-sddm-qylock-*`** — Ten individually packaged themes from [Qylock](https://github.com/Darkkal44/qylock) by Abhaydev K A (Darkkal44) and contributors. The installer shows the gallery before the theme menu. When you select a theme, it installs the theme and enables SDDM at boot. Each package includes upstream artwork and font credits. Fonts that Qylock does not ship are outside these packages.
- **`larp-gaming`** — One-shot Gaming Setup installer (Steam, MangoHud, GOverlay, GameMode, Gamescope, Wine-Staging, Lutris, Heroic, ProtonUp-Qt).
- **`larp-update`** — System health checker, updater, and daily tray update notifier.
- **`paru-bin`** — Prebuilt `paru` AUR helper.

Open `larp-hello` from the application menu to browse `~/LarpWallpapers` in your file manager. In KDE Plasma, choose a Larp Linux image directly from the desktop wallpaper settings.
