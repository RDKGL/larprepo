# larprepo — Official Package & Dotfiles Repository for Larp Linux

Pacman repository for **Larp Linux** installer, desktop environments, window manager configs, gaming setup, system updater, and prebuilt AUR helpers.

## Add to `/etc/pacman.conf`

```ini
[larprepo]
SigLevel = Optional TrustAll
Server = https://raw.githubusercontent.com/RDKGL/larprepo/main/$arch
```

## Available Packages

- **`larpinstaller`** — Step-by-step TUI installer for Larp Linux (auto/manual disk layout, automatic Limine UEFI/BIOS with `Limine.png`, auto GPU drivers for NVIDIA/AMD/Intel/PRIME, mirror benchmark, `larp-live-menu`).
- **`i3-larp-config`** — Complete Larp Linux Dark Noir i3wm desktop (`i3-wm`, `polybar`, `rofi`, `picom`, `dunst`, `kitty`, `feh`, `i3lock`, `fastfetch`, `wallpaperi3.png`) with automatic user config application.
- **`larp-gaming`** — One-shot Gaming Setup installer (CachyOS/Bazzite style: Steam, MangoHud, GOverlay, GameMode, Gamescope, Wine-Staging, Lutris, Heroic, ProtonUp-Qt, 32-bit libs & kernel gaming tweaks).
- **`larp-update`** — System health checker, `pacman`/`paru` updater (`larp-update`), and once-per-day update checker with lightweight tray icon (`larp-update-check.timer` + `larp-update-tray`).
- **`paru-bin`** — Prebuilt `paru` AUR helper ready for instant installation on Larp Linux Live ISO and target systems.

```bash
sudo pacman -Sy larpinstaller i3-larp-config larp-gaming larp-update paru-bin
```
