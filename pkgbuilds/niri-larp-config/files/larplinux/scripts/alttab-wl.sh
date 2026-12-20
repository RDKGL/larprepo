#!/usr/bin/env bash
# Larp Linux Universal Wayland Alt+Tab Window Switcher (Hyprland / Sway / Niri)
set -euo pipefail

if [[ -n "${HYPRLAND_INSTANCE_SIGNATURE:-}" ]]; then
    LIST="$(hyprctl -j clients | python3 -c '
import json, sys
for c in json.load(sys.stdin):
    if c.get("mapped"):
        ws = c.get("workspace", {}).get("name", "?")
        cls = c.get("class", "")
        title = c.get("title", "")[:60]
        print(f"{c[\"address\"]}\t[{ws}] {cls} - {title}")
')"
    [[ -n "$LIST" ]] || exit 0
    SEL="$(printf '%s\n' "$LIST" | cut -f2- | fuzzel --dmenu --prompt='Window ▶ ' --index)"
    [[ -n "$SEL" ]] || exit 0
    ADDR="$(printf '%s\n' "$LIST" | sed -n "$((SEL + 1))p" | cut -f1)"
    hyprctl dispatch "hl.dsp.focus({ window = 'address:$ADDR' })" 2>/dev/null || hyprctl dispatch focuswindow "address:$ADDR"

elif [[ -n "${SWAYSOCK:-}" ]]; then
    LIST="$(swaymsg -t get_tree | python3 -c '
import json, sys
def walk(n, ws="?"):
    if n.get("type") == "workspace":
        ws = n.get("name", ws)
    if n.get("pid") and n.get("name"):
        app = n.get("app_id") or (n.get("window_properties") or {}).get("class", "")
        print(f"{n[\"id\"]}\t[{ws}] {app} - {n[\"name\"][:60]}")
    for c in n.get("nodes", []) + n.get("floating_nodes", []):
        walk(c, ws)
walk(json.load(sys.stdin))
')"
    [[ -n "$LIST" ]] || exit 0
    SEL="$(printf '%s\n' "$LIST" | cut -f2- | fuzzel --dmenu --prompt='Window ▶ ' --index)"
    [[ -n "$SEL" ]] || exit 0
    WID="$(printf '%s\n' "$LIST" | sed -n "$((SEL + 1))p" | cut -f1)"
    swaymsg "[con_id=$WID] focus"

elif [[ -n "${NIRI_SOCKET:-}" ]]; then
    LIST="$(niri msg -j windows | python3 -c '
import json, sys
for w in json.load(sys.stdin):
    wid = w.get("id")
    app = w.get("app_id") or ""
    title = (w.get("title") or "")[:60]
    print(f"{wid}\t{app} - {title}")
')"
    [[ -n "$LIST" ]] || exit 0
    SEL="$(printf '%s\n' "$LIST" | cut -f2- | fuzzel --dmenu --prompt='Window ▶ ' --index)"
    [[ -n "$SEL" ]] || exit 0
    WID="$(printf '%s\n' "$LIST" | sed -n "$((SEL + 1))p" | cut -f1)"
    niri msg action focus-window --id "$WID"
fi
