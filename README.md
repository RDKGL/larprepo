# larprepo — Official Package & Dotfiles Repository for Larp Linux

Pacman repository for **Larp Linux** desktop environments, window manager configs, scripts, and extras.

## Add to `/etc/pacman.conf`

```ini
[larprepo]
SigLevel = Optional TrustAll
Server = https://raw.githubusercontent.com/RDKGL/larprepo/main/$arch
```

## Available Packages

- **`i3-larp-config`** — Complete Larp Linux Dark Noir i3wm desktop (`i3-wm`, `polybar`, `rofi`, `picom`, `dunst`, `kitty`, `feh`, `i3lock`, `fastfetch`, `wallpaperi3.png`) with automatic user config application.

```bash
sudo pacman -Sy i3-larp-config
```

## Rebuilding Packages

```bash
./build-repo.sh
git add . && git commit -m "Update packages" && git push
```
