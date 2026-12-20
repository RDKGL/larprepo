#!/usr/bin/env bash
# Larp Linux X11 Alt+Tab Window Switcher (bspwm / AwesomeWM)
exec rofi -show window -kb-accept-entry '!Alt-Tab,Return' -kb-row-down 'Alt+Tab,Down' -kb-row-up 'Alt+ISO_Left_Tab,Up'
