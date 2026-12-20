#!/usr/bin/env bash
# Larp Linux Universal Wayland Power Menu (Hyprland / Sway / Niri) — Super+Shift+X
set -euo pipefail

WALL="$HOME/.config/larplinux/wallpaperi3.png"
[[ -f "$WALL" ]] || WALL="/usr/share/larplinux/wallpapers/wallpaperi3.png"

LOCK="Lock"
LOGOUT="Logout"
REBOOT="Reboot"
SHUTDOWN="Poweroff"

CHOICE="$(printf '%s\n%s\n%s\n%s\n' "$LOCK" "$LOGOUT" "$REBOOT" "$SHUTDOWN" | fuzzel --dmenu --prompt='Power ▶ ' --lines=4 --width=22)"

case "$CHOICE" in
    "$LOCK")
        if [[ -n "${HYPRLAND_INSTANCE_SIGNATURE:-}" ]] && command -v hyprlock >/dev/null 2>&1; then
            hyprlock
        elif command -v swaylock >/dev/null 2>&1; then
            swaylock -f -i "$WALL" -s fill
        fi
        ;;
    "$LOGOUT")
        if [[ -n "${HYPRLAND_INSTANCE_SIGNATURE:-}" ]]; then
            hyprctl dispatch 'hl.dsp.exit()' 2>/dev/null || hyprctl dispatch exit
        elif [[ -n "${SWAYSOCK:-}" ]]; then
            swaymsg exit
        elif [[ -n "${NIRI_SOCKET:-}" ]]; then
            niri msg action quit --skip-confirmation
        else
            loginctl terminate-user "$USER"
        fi
        ;;
    "$REBOOT")
        systemctl reboot 2>/dev/null || loginctl reboot
        ;;
    "$SHUTDOWN")
        systemctl poweroff 2>/dev/null || loginctl poweroff
        ;;
esac
