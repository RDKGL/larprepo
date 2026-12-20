#!/usr/bin/env bash
# Larp Linux Universal X11 Power Menu (bspwm / AwesomeWM) — Super+Shift+X
set -euo pipefail

WALL="$HOME/.config/larplinux/wallpaperi3.png"
[[ -f "$WALL" ]] || WALL="/usr/share/larplinux/wallpapers/wallpaperi3.png"

LOCK="Lock"
LOGOUT="Logout"
REBOOT="Reboot"
SHUTDOWN="Poweroff"

CHOICE="$(printf '%s\n%s\n%s\n%s\n' "$LOCK" "$LOGOUT" "$REBOOT" "$SHUTDOWN" | rofi -dmenu -p 'Power' -lines 4)"

case "$CHOICE" in
    "$LOCK")
        i3lock -f -t -i "$WALL"
        ;;
    "$LOGOUT")
        if pgrep -x bspwm >/dev/null 2>&1; then
            bspc quit
        elif pgrep -x awesome >/dev/null 2>&1; then
            awesome-client 'awesome.quit()'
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
