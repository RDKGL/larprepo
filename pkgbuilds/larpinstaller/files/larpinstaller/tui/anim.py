"""3D rotating pixel-art 'LARP!' animation renderer (exact logo from fastfetch config.jsonc)."""

import curses
import math

from .widgets import C_DIM, C_ERR, C_HEADER, safe_addstr

# Exact 7-row half-block "LARP!" logo from /mnt/hdd/LarpLinux/config.jsonc
LARP_HALFBLOCK_LOGO = [
    "███        ██████    ███████▄   ███████▄   ███",
    "███       ███▀▀███   ███  ▀███  ███  ▀███  ███",
    "███      ███▀  ▀███  ███   ███  ███   ███  ███",
    "███      ███    ███  ███████▀   ███████▀   ███",
    "███      ██████████  ███▀███▄   ███        ▀▀▀",
    "███      ███    ███  ███  ▀███  ███        ▄▄▄",
    "███████  ███    ███  ███   ███  ███        ███",
]


def _unpack_halfblocks(lines: list[str]) -> list[list[bool]]:
    """Convert half-block art (█, ▀, ▄) into a 2x-vertical-resolution pixel bitmap."""
    width = max(len(ln) for ln in lines)
    pixels: list[list[bool]] = []
    for ln in lines:
        padded = ln.ljust(width)
        top_row: list[bool] = []
        bot_row: list[bool] = []
        for ch in padded:
            if ch == "█":
                top_row.append(True)
                bot_row.append(True)
            elif ch == "▀":
                top_row.append(True)
                bot_row.append(False)
            elif ch == "▄":
                top_row.append(False)
                bot_row.append(True)
            else:
                top_row.append(False)
                bot_row.append(False)
        pixels.append(top_row)
        pixels.append(bot_row)
    return pixels


_LARP_PIXELS = _unpack_halfblocks(LARP_HALFBLOCK_LOGO)
_LARP_POINTS = [
    (r, c)
    for r, row in enumerate(_LARP_PIXELS)
    for c, on in enumerate(row)
    if on
]


def draw_spinning_larp(win, center_y: int, center_x: int, angle: float) -> None:
    """
    Render the exact fastfetch 'LARP!' logo rotating in 3D around the Y-axis
    using TTY-safe Unicode half-blocks (█, ▀, ▄).
    """
    rows = len(_LARP_PIXELS)       # 14 pixels
    cols = len(_LARP_PIXELS[0])    # 46 pixels

    pix_w = cols + 10
    pix_h = rows + 2               # 16 pixels -> 8 terminal rows

    zbuf = [[-1e9] * pix_w for _ in range(pix_h)]
    pbuf = [[0] * pix_w for _ in range(pix_h)]

    cos_a = math.cos(angle)
    sin_a = math.sin(angle)
    half_c = (cols - 1) / 2.0
    half_r = (rows - 1) / 2.0

    # Extrusion layers along Z for 3D block thickness
    depth_layers = (-1.8, -0.9, 0.0, 0.9, 1.8)
    y_bob = math.sin(angle * 2.0) * 0.5

    for r, c in _LARP_POINTS:
        lx = c - half_c
        ly = r - half_r + y_bob

        for idx, lz in enumerate(depth_layers):
            rx = lx * cos_a + lz * sin_a
            rz = -lx * sin_a + lz * cos_a

            persp = 64.0 / (64.0 - rz * 0.65)
            px = int(round(rx * persp + pix_w / 2.0))
            py = int(round(ly * persp + pix_h / 2.0))

            if 0 <= px < pix_w and 0 <= py < pix_h:
                if rz > zbuf[py][px]:
                    zbuf[py][px] = rz
                    is_face = idx in (0, len(depth_layers) - 1)
                    pbuf[py][px] = 2 if is_face else 1

    out_rows = pix_h // 2
    start_y = center_y - out_rows // 2
    start_x = center_x - pix_w // 2

    # Red face matching fastfetch config ("1": "red") + white/dim 3D extrusion
    face_attr = curses.color_pair(C_ERR) | curses.A_BOLD
    side_attr = curses.color_pair(C_HEADER)
    edge_attr = curses.color_pair(C_DIM)

    for row_idx in range(out_rows):
        y_top = row_idx * 2
        y_bot = y_top + 1
        for x in range(pix_w):
            t = pbuf[y_top][x]
            b = pbuf[y_bot][x]
            if t == 0 and b == 0:
                continue

            if t > 0 and b > 0:
                ch = "█"
            elif t > 0:
                ch = "▀"
            else:
                ch = "▄"

            if t == 2 or b == 2:
                attr = face_attr
            elif abs(cos_a) < 0.25:
                attr = side_attr
            else:
                attr = edge_attr

            safe_addstr(win, start_y + row_idx, start_x + x, ch, attr)


# Backward-compatible alias
draw_spinning_yes = draw_spinning_larp
