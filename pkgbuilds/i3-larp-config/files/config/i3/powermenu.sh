#!/usr/bin/env bash

WALLPAPER="/usr/share/larplinux/wallpapers/wallpaperi3.png"
options="  Выключить\n  Перезагрузить\n  Заблокировать\n  Выйти из i3"

chosen=$(echo -e "$options" | rofi -dmenu -i -p "❯ Larp Linux" \
  -theme-str '
    window {
      width: 300px;
      background-color: #08080a;
      border: 2px;
      border-color: #ffffff;
      border-radius: 10px;
      padding: 14px;
    }
    mainbox { background-color: transparent; children: [inputbar, listview]; spacing: 10px; }
    inputbar { background-color: #121216; border: 1px; border-color: #282830; border-radius: 7px; padding: 8px 12px; children: [prompt]; }
    prompt { background-color: transparent; text-color: #ffffff; font: "JetBrainsMono Nerd Font Bold 10"; }
    listview { background-color: transparent; lines: 4; spacing: 4px; }
    element { background-color: transparent; text-color: #dcdce4; padding: 8px 12px; border-radius: 7px; }
    element selected { background-color: #ffffff; text-color: #08080a; }
    element-text { background-color: transparent; text-color: inherit; }
  ')

case "$chosen" in
  *"Выключить"*)
    if command -v systemctl >/dev/null 2>&1; then
      systemctl poweroff
    elif command -v loginctl >/dev/null 2>&1; then
      loginctl poweroff
    else
      poweroff
    fi
    ;;
  *"Перезагрузить"*)
    if command -v systemctl >/dev/null 2>&1; then
      systemctl reboot
    elif command -v loginctl >/dev/null 2>&1; then
      loginctl reboot
    else
      reboot
    fi
    ;;
  *"Заблокировать"*)
    if [[ -f "$WALLPAPER" ]]; then
      i3lock -f -t -i "$WALLPAPER"
    else
      i3lock -c 000000
    fi
    ;;
  *"Выйти"*) i3-msg exit ;;
esac
