"""Step-by-Step Guided Wizard TUI for Larp Linux Installer (real & --demo mode)."""

import curses
import subprocess
import sys
import textwrap
import threading
import time

from .. import __version__
from ..config import (
    ALL_LOCALES,
    ALL_TIMEZONES,
    AVAILABLE_KERNELS,
    KEYBOARD_LAYOUTS,
    KEYBOARD_TOGGLE_OPTIONS,
    InstallConfig,
    format_toggle_label,
)
from ..lib.disk import list_block_devices, list_partitions
from ..lib.gpu import GpuPlan, build_gpu_plan
from ..lib.installer import LarpInstaller
from ..lib.mirrors import ARCH_MIRROR_COUNTRIES, detect_best_mirror
from ..lib.sys_utils import detect_hardware_steps, is_root, is_uefi
from .anim import draw_spinning_larp
from .art import (
    ART_CLOCK,
    ART_DESKTOP,
    ART_DISK,
    ART_GLOBE,
    ART_GPU,
    ART_KERNEL,
    ART_KEYBOARD,
    ART_MIRROR,
    ART_NETWORK,
    ART_SUMMARY,
    ART_USER,
)
from .i18n import tr
from .widgets import (
    C_ACCENT,
    C_ACCENT_INV,
    C_CYAN,
    C_DIM,
    C_ERR,
    C_HEADER,
    C_NORMAL,
    C_OK,
    C_WARN,
    GLASSES_ART,
    LOGO_SMALL,
    draw_box,
    init_colors,
    mask_pw,
    modal_info,
    modal_input,
    modal_password,
    modal_select_single,
    safe_addstr,
)

TOTAL_STEPS = 11  # Steps 1..10 config + Step 11 review & install


# ---------------------------------------------------------------------------
# Step 0: Installer UI Language + Step 0.5: Hardware Probe + Mirror Benchmark
# ---------------------------------------------------------------------------

def select_installer_language(stdscr) -> str:
    """First screen on startup: choose installer UI language (English / Русский)."""
    options = [
        ("en", "English"),
        ("ru", "Русский"),
    ]
    idx = 0

    while True:
        stdscr.erase()
        h, w = stdscr.getmaxyx()

        box_w = min(50, w - 6)
        box_h = 9
        total_h = len(GLASSES_ART) + 3 + box_h
        start_y = max(1, (h - total_h) // 2)

        for i, line in enumerate(GLASSES_ART):
            cx = max(2, (w - len(line)) // 2)
            safe_addstr(stdscr, start_y + i, cx, line, curses.color_pair(C_HEADER) | curses.A_BOLD)

        brand = "LARP LINUX INSTALLER"
        safe_addstr(stdscr, start_y + len(GLASSES_ART) + 1, max(2, (w - len(brand)) // 2), brand, curses.color_pair(C_ACCENT) | curses.A_BOLD)

        top = start_y + len(GLASSES_ART) + 3
        left = max(2, (w - box_w) // 2)
        draw_box(
            stdscr, top, left, box_h, box_w,
            title="Language / Язык",
            border_attr=curses.color_pair(C_ACCENT),
            title_attr=curses.color_pair(C_ACCENT) | curses.A_BOLD,
        )

        safe_addstr(stdscr, top + 2, left + 3, "Select language / Выберите язык:", curses.color_pair(C_DIM))

        for i, (_, label) in enumerate(options):
            row = top + 4 + i
            line = f"  ▶ {label}".ljust(box_w - 5)[: box_w - 5]
            if i == idx:
                safe_addstr(stdscr, row, left + 2, line, curses.color_pair(C_ACCENT_INV) | curses.A_BOLD)
            else:
                safe_addstr(stdscr, row, left + 2, line, curses.color_pair(C_NORMAL))

        safe_addstr(stdscr, top + box_h - 2, left + 3, "↑/↓  •  Enter", curses.color_pair(C_DIM))
        stdscr.refresh()

        key = stdscr.getch()
        if key in (curses.KEY_UP, ord("k")):
            idx = (idx - 1) % len(options)
        elif key in (curses.KEY_DOWN, ord("j")):
            idx = (idx + 1) % len(options)
        elif key in (10, 13, curses.KEY_ENTER):
            return options[idx][0]
        elif key in (27, ord("q")):
            sys.exit(0)


def run_hardware_probe_screen(stdscr, lang: str, demo_mode: bool, demo_nvidia: str = "") -> tuple[list[str], GpuPlan]:
    """Spins 3D pixel 'LARP!' while detecting hardware, GPU driver plan, and fastest Arch mirror."""
    hw_items = detect_hardware_steps()
    if demo_nvidia:
        replaced = False
        new_items = []
        for k, v in hw_items:
            if k.startswith("GPU") and not replaced:
                new_items.append((k, demo_nvidia))
                replaced = True
            else:
                new_items.append((k, v))
        hw_items = new_items

    gpu_plan = build_gpu_plan(override_gpu=demo_nvidia)
    hw_items.append(("GPU Drv", gpu_plan.summary(lang)))

    disks = list_block_devices(demo_mode=demo_mode)
    disk_summary = f"{len(disks)} ({disks[0].path})" if disks else "0"
    hw_items.append(("Disks", disk_summary))

    mirror_result: dict[str, object] = {
        "done": False,
        "countries": ["Worldwide"],
        "label": tr(lang, "probe_mirror_wait"),
    }

    def _probe_mirrors() -> None:
        countries, label = detect_best_mirror(timeout=1.8)
        if label.startswith("Offline"):
            label = tr(lang, "probe_mirror_off")
        mirror_result["countries"] = countries
        mirror_result["label"] = label
        mirror_result["done"] = True

    threading.Thread(target=_probe_mirrors, daemon=True).start()

    stdscr.nodelay(True)
    angle = 0.0
    total_hw = len(hw_items)
    start_time = time.monotonic()
    step_interval = 0.36
    min_duration = total_hw * step_interval + 0.8
    max_duration = min_duration + 2.5

    try:
        while True:
            elapsed = time.monotonic() - start_time
            mirror_done = bool(mirror_result["done"])
            if (elapsed >= min_duration and mirror_done) or elapsed >= max_duration:
                break

            if stdscr.getch() != -1:
                break

            revealed = min(total_hw, int(elapsed / step_interval) + 1)

            stdscr.erase()
            h, w = stdscr.getmaxyx()

            draw_box(
                stdscr, 1, 2, h - 2, w - 4,
                title=tr(lang, "probe_title"),
                border_attr=curses.color_pair(C_ACCENT),
                title_attr=curses.color_pair(C_ACCENT) | curses.A_BOLD,
            )

            yes_cy = max(7, h // 2 - 5)
            draw_spinning_larp(stdscr, yes_cy, w // 2, angle)

            all_ready = revealed >= total_hw and mirror_done
            status = tr(lang, "probe_done") if all_ready else tr(lang, "probe_checking")
            status_y = yes_cy + 5
            safe_addstr(stdscr, status_y, max(4, (w - len(status)) // 2), status, curses.color_pair(C_CYAN) | curses.A_BOLD)

            list_top = status_y + 2
            box_w = min(74, w - 10)
            box_x = max(4, (w - box_w) // 2)
            row = list_top
            for i in range(revealed):
                if row >= h - 4:
                    break
                k, v = hw_items[i]
                attr = curses.color_pair(C_CYAN) | curses.A_BOLD if k == "GPU Drv" else curses.color_pair(C_OK)
                safe_addstr(stdscr, row, box_x, f"  + {k:<7}: {v}"[:box_w], attr)
                row += 1

            if row < h - 3:
                m_icon = "+" if mirror_done else "~"
                m_attr = curses.color_pair(C_OK) if mirror_done else curses.color_pair(C_WARN)
                safe_addstr(stdscr, row, box_x, f"  {m_icon} {'Mirror':<7}: {mirror_result['label']}"[:box_w], m_attr)

            safe_addstr(stdscr, h - 3, max(4, (w - len(tr(lang, "probe_skip"))) // 2), tr(lang, "probe_skip"), curses.color_pair(C_DIM))
            stdscr.refresh()

            angle += 0.14
            time.sleep(0.05)
    finally:
        stdscr.nodelay(False)

    return list(mirror_result["countries"]), gpu_plan


# ---------------------------------------------------------------------------
# Persistent Step-by-Step Wizard Chrome (Header + Left Icon Panel + Right Content Box)
# ---------------------------------------------------------------------------

def draw_wizard_chrome(
    stdscr,
    cfg: InstallConfig,
    step_num: int,
    step_title: str,
    step_desc: str,
    art_lines: list[str],
    footer_hint: str,
    art_color: int = C_ACCENT,
) -> tuple[int, int, int, int]:
    """
    Draw the persistent wizard layout and return (content_y, content_x, content_h, content_w)
    for the active right-hand interactive panel.
    """
    lang = cfg.ui_lang
    stdscr.erase()
    h, w = stdscr.getmaxyx()

    if h < 18 or w < 64:
        safe_addstr(stdscr, 1, 2, tr(lang, "term_small"), curses.color_pair(C_WARN))
        stdscr.refresh()
        return (2, 2, max(1, h - 4), max(10, w - 4))

    # Top Header (height 5)
    header_h = 5
    mode_tag = "DEMO" if cfg.demo_mode else ("UEFI" if is_uefi() else "BIOS")
    draw_box(
        stdscr, 0, 1, header_h, w - 2,
        title=f"larpinstaller v{__version__} [{mode_tag}]",
        border_attr=curses.color_pair(C_ACCENT),
        title_attr=curses.color_pair(C_ACCENT) | curses.A_BOLD,
    )

    for i, line in enumerate(LOGO_SMALL):
        safe_addstr(stdscr, 1 + i, 4, line, curses.color_pair(C_ACCENT) | curses.A_BOLD)
    safe_addstr(stdscr, 3, 4, tr(lang, "subtitle"), curses.color_pair(C_DIM))

    # Step progress indicator on top-right
    step_label = f"{tr(lang, 'w_step')} {step_num} {tr(lang, 'w_of')} {TOTAL_STEPS}"
    dots = " ".join("■" if i <= step_num else "·" for i in range(1, TOTAL_STEPS + 1))
    if w >= 80:
        safe_addstr(stdscr, 1, w - len(step_label) - 4, step_label, curses.color_pair(C_HEADER) | curses.A_BOLD)
        safe_addstr(stdscr, 2, w - len(dots) - 4, dots, curses.color_pair(C_ACCENT))

    body_top = header_h
    body_h = h - header_h - 2
    wide_mode = w >= 88

    if wide_mode:
        left_w = max(34, min(42, int((w - 3) * 0.38)))
        right_w = (w - 3) - left_w
        right_x = 1 + left_w + 1

        # Left Showcase Panel: Big Pixel/Dot Icon + Description
        draw_box(
            stdscr, body_top, 1, body_h, left_w,
            title=f"{step_num:02d} • {step_title}",
            border_attr=curses.color_pair(C_DIM),
            title_attr=curses.color_pair(C_ACCENT) | curses.A_BOLD,
        )

        inner_left_w = left_w - 4
        art_h = len(art_lines)
        wrapped_desc = textwrap.wrap(step_desc, width=max(12, inner_left_w - 2))
        block_h = art_h + 2 + len(wrapped_desc)
        art_top = body_top + max(2, (body_h - block_h) // 2 - 1)

        for i, line in enumerate(art_lines):
            if art_top + i >= body_top + body_h - 2:
                break
            ax = 2 + max(0, (inner_left_w - len(line)) // 2)
            safe_addstr(stdscr, art_top + i, ax, line[:inner_left_w], curses.color_pair(art_color) | curses.A_BOLD)

        desc_y = art_top + art_h + 2
        for i, dline in enumerate(wrapped_desc):
            if desc_y + i >= body_top + body_h - 2:
                break
            dx = 2 + max(0, (inner_left_w - len(dline)) // 2)
            safe_addstr(stdscr, desc_y + i, dx, dline, curses.color_pair(C_DIM))

        # Right Interactive Panel
        draw_box(
            stdscr, body_top, right_x, body_h, right_w,
            title=step_title,
            border_attr=curses.color_pair(C_ACCENT),
            title_attr=curses.color_pair(C_HEADER) | curses.A_BOLD,
        )
        content_rect = (body_top + 1, right_x + 2, body_h - 2, right_w - 4)
    else:
        draw_box(
            stdscr, body_top, 1, body_h, w - 2,
            title=f"[{step_num}/{TOTAL_STEPS}] {step_title}",
            border_attr=curses.color_pair(C_ACCENT),
            title_attr=curses.color_pair(C_HEADER) | curses.A_BOLD,
        )
        content_rect = (body_top + 1, 3, body_h - 2, w - 6)

    # Bottom footer
    full_footer = f" {footer_hint}" + ("  •  [DEMO]" if cfg.demo_mode else "")
    safe_addstr(stdscr, h - 1, 2, full_footer[: w - 4], curses.color_pair(C_DIM))
    return content_rect


# ---------------------------------------------------------------------------
# Embedded Wizard Step Widgets (rendered right inside the right-hand pane!)
# ---------------------------------------------------------------------------

def step_searchable_single(
    stdscr,
    cfg: InstallConfig,
    step_num: int,
    title: str,
    desc: str,
    art: list[str],
    items: list[str],
    current_value: str,
    art_color: int = C_CYAN,
) -> tuple[str, str]:
    """Returns ('next' | 'back', selected_value)."""
    lang = cfg.ui_lang
    query = ""
    idx = items.index(current_value) if current_value in items else 0

    while True:
        q_low = query.lower()
        filtered = [it for it in items if q_low in it.lower()] if query else items
        idx = max(0, min(idx, len(filtered) - 1)) if filtered else 0

        cy, cx, ch, cw = draw_wizard_chrome(
            stdscr, cfg, step_num, title, desc, art, tr(lang, "w_search_hint"), art_color=art_color,
        )

        safe_addstr(
            stdscr, cy + 1, cx,
            f"{tr(lang, 'search_lbl')} {query}_".ljust(cw)[:cw],
            curses.color_pair(C_CYAN) | curses.A_BOLD,
        )
        safe_addstr(stdscr, cy + 2, cx, "─" * cw, curses.color_pair(C_DIM))

        list_top = cy + 3
        visible = max(1, ch - 4)
        if not filtered:
            safe_addstr(stdscr, list_top + 1, cx + 1, tr(lang, "nothing_found"), curses.color_pair(C_WARN))
        else:
            start = max(0, min(idx - visible // 2, len(filtered) - visible))
            for draw_i, item_i in enumerate(range(start, min(len(filtered), start + visible))):
                val = filtered[item_i]
                marker = "■" if val == current_value else "·"
                line = f" {marker} {val}"[:cw].ljust(cw)
                if item_i == idx:
                    safe_addstr(stdscr, list_top + draw_i, cx, line, curses.color_pair(C_ACCENT_INV) | curses.A_BOLD)
                elif val == current_value:
                    safe_addstr(stdscr, list_top + draw_i, cx, line, curses.color_pair(C_OK))
                else:
                    safe_addstr(stdscr, list_top + draw_i, cx, line, curses.color_pair(C_NORMAL))

        stdscr.refresh()
        key = stdscr.getch()
        if key == curses.KEY_UP and filtered:
            idx = (idx - 1) % len(filtered)
        elif key == curses.KEY_DOWN and filtered:
            idx = (idx + 1) % len(filtered)
        elif key == curses.KEY_PPAGE and filtered:
            idx = max(0, idx - visible)
        elif key == curses.KEY_NPAGE and filtered:
            idx = min(len(filtered) - 1, idx + visible)
        elif key in (10, 13, curses.KEY_ENTER) and filtered:
            return "next", filtered[idx]
        elif key == 27:
            return "back", current_value
        elif key in (curses.KEY_BACKSPACE, 127, 8):
            if query:
                query = query[:-1]
                idx = 0
        elif 32 <= key <= 126:
            query += chr(key)
            idx = 0


def step_searchable_multi(
    stdscr,
    cfg: InstallConfig,
    step_num: int,
    title: str,
    desc: str,
    art: list[str],
    options: list[tuple[str, str]],
    selected_list: list[str],
    min_one: bool = True,
    art_color: int = C_ACCENT,
) -> tuple[str, list[str]]:
    """Returns ('next' | 'back', selected_values)."""
    lang = cfg.ui_lang
    selected = list(selected_list)
    query = ""
    idx = 0

    while True:
        q_low = query.lower()
        filtered = [opt for opt in options if not query or q_low in opt[0].lower() or q_low in opt[1].lower()]
        idx = max(0, min(idx, len(filtered) - 1)) if filtered else 0

        cy, cx, ch, cw = draw_wizard_chrome(
            stdscr, cfg, step_num, title, desc, art, tr(lang, "w_multi_hint"), art_color=art_color,
        )

        safe_addstr(
            stdscr, cy + 1, cx,
            f"{tr(lang, 'search_lbl')} {query}_".ljust(cw)[:cw],
            curses.color_pair(C_CYAN) | curses.A_BOLD,
        )
        sel_preview = f"{tr(lang, 'selected_lbl')} " + (", ".join(selected) if selected else "-")
        safe_addstr(stdscr, cy + 2, cx, sel_preview[:cw], curses.color_pair(C_OK) if selected else curses.color_pair(C_WARN))
        safe_addstr(stdscr, cy + 3, cx, "─" * cw, curses.color_pair(C_DIM))

        list_top = cy + 4
        visible = max(1, ch - 5)
        if not filtered:
            safe_addstr(stdscr, list_top + 1, cx + 1, tr(lang, "nothing_found"), curses.color_pair(C_WARN))
        else:
            start = max(0, min(idx - visible // 2, len(filtered) - visible))
            for draw_i, item_i in enumerate(range(start, min(len(filtered), start + visible))):
                code, label = filtered[item_i]
                is_sel = code in selected
                box_c = "[+]" if is_sel else "[ ]"
                line = f" {box_c} {code:<18} {label}"[:cw].ljust(cw)
                if item_i == idx:
                    safe_addstr(stdscr, list_top + draw_i, cx, line, curses.color_pair(C_ACCENT_INV) | curses.A_BOLD)
                elif is_sel:
                    safe_addstr(stdscr, list_top + draw_i, cx, line, curses.color_pair(C_OK))
                else:
                    safe_addstr(stdscr, list_top + draw_i, cx, line, curses.color_pair(C_NORMAL))

        stdscr.refresh()
        key = stdscr.getch()
        if key == curses.KEY_UP and filtered:
            idx = (idx - 1) % len(filtered)
        elif key == curses.KEY_DOWN and filtered:
            idx = (idx + 1) % len(filtered)
        elif key == curses.KEY_PPAGE and filtered:
            idx = max(0, idx - visible)
        elif key == curses.KEY_NPAGE and filtered:
            idx = min(len(filtered) - 1, idx + visible)
        elif key == ord(" ") and filtered:
            code = filtered[idx][0]
            if code in selected:
                if not (min_one and len(selected) <= 1):
                    selected.remove(code)
            else:
                selected.append(code)
        elif key in (10, 13, curses.KEY_ENTER):
            if min_one and not selected:
                continue
            return "next", selected
        elif key == 27:
            return "back", selected_list
        elif key in (curses.KEY_BACKSPACE, 127, 8):
            if query:
                query = query[:-1]
                idx = 0
        elif 33 <= key <= 126:
            query += chr(key)
            idx = 0


def step_single_choice(
    stdscr,
    cfg: InstallConfig,
    step_num: int,
    title: str,
    desc: str,
    art: list[str],
    options: list[tuple[str, str, str]],
    current_value: str,
    info_lines: list[str] | None = None,
    art_color: int = C_ACCENT,
) -> tuple[str, str]:
    """Single-choice step inside right pane. options = [(id, title, subtitle), ...]."""
    lang = cfg.ui_lang
    idx = 0
    for i, (oid, _, _) in enumerate(options):
        if oid == current_value:
            idx = i
            break

    while True:
        cy, cx, ch, cw = draw_wizard_chrome(
            stdscr, cfg, step_num, title, desc, art, tr(lang, "w_select_hint"), art_color=art_color,
        )

        row = cy + 1
        if info_lines:
            for ln in info_lines:
                if row >= cy + ch - 4:
                    break
                attr = curses.color_pair(C_CYAN) if ln.startswith("•") else curses.color_pair(C_DIM)
                safe_addstr(stdscr, row, cx, ln[:cw], attr)
                row += 1
            row += 1

        option_heights = [3 if sub else 2 for _, _, sub in options]
        available_rows = max(1, cy + ch - 1 - row)
        start = idx
        used_rows = option_heights[idx]
        while start > 0 and used_rows + option_heights[start - 1] <= available_rows:
            start -= 1
            used_rows += option_heights[start]

        for i in range(start, len(options)):
            oid, label, sub = options[i]
            if row >= cy + ch - 1:
                break
            marker = "■" if oid == current_value else "·"
            line = f" {marker} {label}"[:cw].ljust(cw)
            if i == idx:
                safe_addstr(stdscr, row, cx, line, curses.color_pair(C_ACCENT_INV) | curses.A_BOLD)
                if sub and row + 1 < cy + ch:
                    safe_addstr(stdscr, row + 1, cx + 4, sub[: cw - 4], curses.color_pair(C_CYAN))
            else:
                attr = curses.color_pair(C_OK) if oid == current_value else curses.color_pair(C_NORMAL)
                safe_addstr(stdscr, row, cx, line, attr)
                if sub and row + 1 < cy + ch:
                    safe_addstr(stdscr, row + 1, cx + 4, sub[: cw - 4], curses.color_pair(C_DIM))
            row += option_heights[i]

        stdscr.refresh()
        key = stdscr.getch()
        if key in (curses.KEY_UP, ord("k")):
            idx = (idx - 1) % len(options)
        elif key in (curses.KEY_DOWN, ord("j")):
            idx = (idx + 1) % len(options)
        elif key in (10, 13, curses.KEY_ENTER):
            return "next", options[idx][0]
        elif key == 27:
            return "back", current_value


# ---------------------------------------------------------------------------
# Composite Wizard Steps (Disk, Kernel, GPU, Network+Host, Root+User, Summary)
# ---------------------------------------------------------------------------

def step_keyboard(stdscr, cfg: InstallConfig) -> str:
    lang = cfg.ui_lang
    nav, layouts = step_searchable_multi(
        stdscr, cfg, 2,
        tr(lang, "m_keyboard"), tr(lang, "w_s2_desc"),
        ART_KEYBOARD, KEYBOARD_LAYOUTS, cfg.keyboard_layouts,
        min_one=True, art_color=C_CYAN,
    )
    if nav == "back":
        return "back"
    cfg.keyboard_layouts = layouts

    if len(cfg.keyboard_layouts) > 1:
        toggle_opts = [
            (code, ("Нет" if lang == "ru" else "None") if code == "" else label, "")
            for code, label in KEYBOARD_TOGGLE_OPTIONS
        ]
        nav2, tog = step_single_choice(
            stdscr, cfg, 2,
            tr(lang, "t_kbd_toggle"), tr(lang, "kbd_toggle_sub"),
            ART_KEYBOARD, toggle_opts, cfg.keyboard_toggle or "grp:alt_shift_toggle",
            art_color=C_CYAN,
        )
        if nav2 == "back":
            return step_keyboard(stdscr, cfg)
        cfg.keyboard_toggle = tog
    else:
        cfg.keyboard_toggle = ""
    return "next"


def step_disk(stdscr, cfg: InstallConfig) -> str:
    lang = cfg.ui_lang
    idx = 0
    while True:
        disks = list_block_devices(demo_mode=cfg.demo_mode)
        mode_disp = tr(lang, "opt_manual") if cfg.partition_mode == "manual" else tr(lang, "opt_auto")
        disk_disp = cfg.disk or tr(lang, "not_selected")

        if cfg.partition_mode == "manual":
            rows = [
                ("mode",     tr(lang, "t_disk_mode"),     mode_disp),
                ("disk",     tr(lang, "t_disk_select"),   disk_disp),
                ("cfdisk",   tr(lang, "w_disk_cfdisk"),   tr(lang, "w_disk_cfdisk_val")),
                ("boot",     tr(lang, "w_disk_boot"),     cfg.manual_boot_part or tr(lang, "not_selected")),
                ("root",     tr(lang, "w_disk_root"),     cfg.manual_root_part or tr(lang, "not_selected")),
                ("fmt_boot", tr(lang, "w_disk_fmt_boot"), tr(lang, "w_disk_fmt_yes") if cfg.manual_format_boot else tr(lang, "w_disk_fmt_no")),
                ("fs",       tr(lang, "t_fs"),            cfg.filesystem),
                ("zram",     tr(lang, "t_zram"),          tr(lang, "enabled") if cfg.swap_zram else tr(lang, "disabled")),
                ("next",     tr(lang, "w_disk_next"),     ""),
            ]
        else:
            rows = [
                ("mode", tr(lang, "t_disk_mode"),   mode_disp),
                ("disk", tr(lang, "t_disk_select"), disk_disp),
                ("fs",   tr(lang, "t_fs"),          cfg.filesystem),
                ("zram", tr(lang, "t_zram"),        tr(lang, "enabled") if cfg.swap_zram else tr(lang, "disabled")),
                ("next", tr(lang, "w_disk_next"),   ""),
            ]

        idx = max(0, min(idx, len(rows) - 1))

        cy, cx, ch, cw = draw_wizard_chrome(
            stdscr, cfg, 5, tr(lang, "m_disk"), tr(lang, "w_s5_desc"),
            ART_DISK, tr(lang, "w_user_hint"), art_color=C_ACCENT,
        )

        # Live scheme preview banner at top of right pane
        if cfg.partition_mode == "auto":
            preview = tr(lang, "w_disk_preview_uefi") if is_uefi() else tr(lang, "w_disk_preview_bios")
            safe_addstr(stdscr, cy + 1, cx, f"• {preview} ({cfg.filesystem})"[:cw], curses.color_pair(C_CYAN))
        else:
            parts_now = list_partitions(cfg.disk, demo_mode=cfg.demo_mode) if cfg.disk else []
            p_summary = ", ".join(f"{p[0]} ({p[1].split(' ')[0]})" for p in parts_now[:4]) if parts_now else "-"
            safe_addstr(stdscr, cy + 1, cx, f"• Разделы: {p_summary}"[:cw] if lang == "ru" else f"• Partitions: {p_summary}"[:cw], curses.color_pair(C_CYAN))

        r = cy + 3
        step_gap = 1 if len(rows) > 6 else 2
        for i, (k, label, val) in enumerate(rows):
            if r >= cy + ch:
                break
            if k == "next":
                if r + 1 < cy + ch:
                    r += 1
                line = f"  {label}"[:cw].ljust(cw)
                if i == idx:
                    safe_addstr(stdscr, r, cx, line, curses.color_pair(C_ACCENT_INV) | curses.A_BOLD)
                else:
                    safe_addstr(stdscr, r, cx, line, curses.color_pair(C_OK) | curses.A_BOLD)
                continue

            col1 = 27
            val_w = max(8, cw - col1 - 4)
            v_trunc = val if len(val) <= val_w else val[: val_w - 1] + "..."
            line = f" ▶ {label:<{col1}} {v_trunc}"[:cw].ljust(cw)
            if i == idx:
                safe_addstr(stdscr, r, cx, line, curses.color_pair(C_ACCENT_INV) | curses.A_BOLD)
            else:
                safe_addstr(stdscr, r, cx, f" ▶ {label:<{col1}} ", curses.color_pair(C_NORMAL))
                is_missing = (
                    (k == "disk" and not cfg.disk)
                    or (k == "boot" and not cfg.manual_boot_part)
                    or (k == "root" and not cfg.manual_root_part)
                )
                vc = curses.color_pair(C_WARN) if is_missing else (curses.color_pair(C_CYAN) if k == "cfdisk" else curses.color_pair(C_ACCENT))
                safe_addstr(stdscr, r, cx + col1 + 4, v_trunc, vc)
            r += step_gap

        stdscr.refresh()
        key = stdscr.getch()
        if key in (curses.KEY_UP, ord("k")):
            idx = (idx - 1) % len(rows)
        elif key in (curses.KEY_DOWN, ord("j")):
            idx = (idx + 1) % len(rows)
        elif key == 27:
            return "back"
        elif key in (10, 13, curses.KEY_ENTER):
            act = rows[idx][0]
            if act == "mode":
                cfg.partition_mode = modal_select_single(
                    stdscr, tr(lang, "t_disk_mode"),
                    [
                        ("auto", f"{tr(lang, 'opt_auto')} - {tr(lang, 'opt_auto_desc')}"),
                        ("manual", f"{tr(lang, 'opt_manual')} - {tr(lang, 'opt_manual_desc')}"),
                    ],
                    cfg.partition_mode, lang=lang,
                )
            elif act == "disk":
                if not disks:
                    modal_info(stdscr, tr(lang, "no_disks_title"), [tr(lang, "no_disks_msg")], danger=True, lang=lang)
                else:
                    disk_opts = [(d.path, f"{d.size} - {d.model} [{d.tran or 'disk'}]") for d in disks]
                    sel = modal_select_single(
                        stdscr, tr(lang, "t_disk_select") + (" (DEMO)" if cfg.demo_mode else ""),
                        disk_opts, cfg.disk,
                        subtitle=tr(lang, "disk_sub_demo") if cfg.demo_mode else tr(lang, "disk_sub_real"),
                        lang=lang,
                    )
                    if sel and sel != cfg.disk:
                        cfg.disk = sel
                        cfg.manual_boot_part = ""
                        cfg.manual_root_part = ""
                        for d in disks:
                            if d.path == sel:
                                cfg.disk_label = d.label
            elif act == "cfdisk":
                if not cfg.disk:
                    modal_info(stdscr, tr(lang, "err_missing_title"), [tr(lang, "not_selected")], danger=True, lang=lang)
                elif cfg.demo_mode:
                    modal_info(
                        stdscr, tr(lang, "manual_demo_title"),
                        [
                            tr(lang, "manual_demo_1"),
                            "",
                            f"• Диск: {cfg.disk}",
                            f"• Разделы DEMO: {cfg.disk}p1 (1G FAT32 EFI), {cfg.disk}p2 (200G Root), {cfg.disk}p3 (300G Data)"
                            if cfg.disk[-1].isdigit()
                            else f"• Разделы DEMO: {cfg.disk}1 (1G FAT32 EFI), {cfg.disk}2 (200G Root), {cfg.disk}3 (300G Data)",
                            "",
                            tr(lang, "manual_demo_2"),
                        ],
                        lang=lang,
                    )
                else:
                    curses.def_prog_mode()
                    curses.endwin()
                    try:
                        subprocess.run(["cfdisk", cfg.disk], check=False)
                        subprocess.run(["partprobe", cfg.disk], check=False)
                    finally:
                        curses.reset_prog_mode()
                        stdscr.refresh()
            elif act == "boot":
                parts = list_partitions(cfg.disk, demo_mode=cfg.demo_mode) if cfg.disk else []
                if not parts:
                    modal_info(stdscr, tr(lang, "no_parts_title"), [tr(lang, "no_parts_msg")], danger=True, lang=lang)
                else:
                    cfg.manual_boot_part = modal_select_single(
                        stdscr, tr(lang, "t_boot_part"), parts, cfg.manual_boot_part or parts[0][0], lang=lang,
                    )
            elif act == "root":
                parts = list_partitions(cfg.disk, demo_mode=cfg.demo_mode) if cfg.disk else []
                root_cands = [p for p in parts if p[0] != cfg.manual_boot_part] or parts
                if not root_cands:
                    modal_info(stdscr, tr(lang, "no_parts_title"), [tr(lang, "no_parts_msg")], danger=True, lang=lang)
                else:
                    cfg.manual_root_part = modal_select_single(
                        stdscr, tr(lang, "t_root_part"), root_cands, cfg.manual_root_part or root_cands[0][0], lang=lang,
                    )
            elif act == "fmt_boot":
                cfg.manual_format_boot = not cfg.manual_format_boot
            elif act == "fs":
                cfg.filesystem = modal_select_single(
                    stdscr, tr(lang, "t_fs"),
                    [("btrfs", tr(lang, "fs_btrfs")), ("ext4", tr(lang, "fs_ext4")), ("xfs", tr(lang, "fs_xfs"))],
                    cfg.filesystem, lang=lang,
                )
            elif act == "zram":
                cfg.swap_zram = not cfg.swap_zram
            elif act == "next":
                if not cfg.disk:
                    modal_info(stdscr, tr(lang, "err_missing_title"), [tr(lang, "not_selected")], danger=True, lang=lang)
                elif cfg.partition_mode == "manual" and (not cfg.manual_boot_part or not cfg.manual_root_part or cfg.manual_boot_part == cfg.manual_root_part):
                    modal_info(stdscr, tr(lang, "no_parts_title"), [tr(lang, "no_parts_msg")], danger=True, lang=lang)
                else:
                    return "next"


def step_kernels(stdscr, cfg: InstallConfig, gpu_plan: GpuPlan) -> str:
    lang = cfg.ui_lang
    selected = list(cfg.kernels)
    idx = 0
    legacy_nv = bool(gpu_plan.nvidia_spec and gpu_plan.nvidia_spec.via_aur)

    while True:
        cy, cx, ch, cw = draw_wizard_chrome(
            stdscr, cfg, 6, tr(lang, "m_kernels"), tr(lang, "w_s6_desc"),
            ART_KERNEL, tr(lang, "h_multi"), art_color=C_CYAN,
        )

        row = cy + 2
        if legacy_nv:
            safe_addstr(stdscr, row, cx, f"* {tr(lang, 'w_s6_lts_tip')}"[:cw], curses.color_pair(C_WARN) | curses.A_BOLD)
            row += 2

        for i, (kname, kdesc) in enumerate(AVAILABLE_KERNELS):
            is_sel = kname in selected
            box_c = "[+]" if is_sel else "[ ]"
            line = f" {box_c} {kname:<12} - {kdesc}"[:cw].ljust(cw)
            if i == idx:
                safe_addstr(stdscr, row, cx, line, curses.color_pair(C_ACCENT_INV) | curses.A_BOLD)
            elif is_sel:
                safe_addstr(stdscr, row, cx, line, curses.color_pair(C_OK))
            else:
                safe_addstr(stdscr, row, cx, line, curses.color_pair(C_NORMAL))
            row += 2

        stdscr.refresh()
        key = stdscr.getch()
        if key in (curses.KEY_UP, ord("k")):
            idx = (idx - 1) % len(AVAILABLE_KERNELS)
        elif key in (curses.KEY_DOWN, ord("j")):
            idx = (idx + 1) % len(AVAILABLE_KERNELS)
        elif key == ord(" "):
            kname = AVAILABLE_KERNELS[idx][0]
            if kname in selected:
                if len(selected) > 1:
                    selected.remove(kname)
            else:
                selected.append(kname)
        elif key in (10, 13, curses.KEY_ENTER):
            cfg.kernels = selected
            return "next"
        elif key == 27:
            return "back"


def step_gpu(stdscr, cfg: InstallConfig, gpu_plan: GpuPlan) -> str:
    lang = cfg.ui_lang
    info = [
        f"• GPU: {', '.join(gpu_plan.gpus) if gpu_plan.gpus else 'Generic VGA'}",
        f"• Plan: {gpu_plan.summary(lang)}",
        f"• pacman: {', '.join(gpu_plan.pacman_packages[:6]) + ('...' if len(gpu_plan.pacman_packages) > 6 else '') if gpu_plan.pacman_packages else 'mesa'}",
        f"• paru (AUR): {', '.join(gpu_plan.aur_packages) if gpu_plan.aur_packages else '-'}",
        f"• Early KMS: {' '.join(gpu_plan.early_kms_modules) if gpu_plan.early_kms_modules else '-'}",
    ]
    nav, choice = step_single_choice(
        stdscr, cfg, 8,
        tr(lang, "m_gpu"), tr(lang, "w_s8_desc"),
        ART_GPU,
        [
            ("auto", tr(lang, "gpu_auto"), gpu_plan.summary(lang)),
            ("skip", tr(lang, "gpu_skip"), ""),
        ],
        cfg.gpu_drivers,
        info_lines=info,
        art_color=C_OK,
    )
    if nav == "back":
        return "back"
    cfg.gpu_drivers = choice
    return "next"


def step_network_and_host(stdscr, cfg: InstallConfig) -> str:
    lang = cfg.ui_lang
    idx = 0
    while True:
        rows = [
            ("hostname", tr(lang, "m_hostname"), cfg.hostname),
            ("network",  tr(lang, "m_network"), cfg.network),
            ("next",     tr(lang, "w_net_next"), ""),
        ]
        cy, cx, ch, cw = draw_wizard_chrome(
            stdscr, cfg, 9, f"{tr(lang, 'm_network')} & {tr(lang, 'm_hostname')}", tr(lang, "w_s9_desc"),
            ART_NETWORK, tr(lang, "w_user_hint"), art_color=C_CYAN,
        )

        r = cy + 2
        for i, (k, label, val) in enumerate(rows):
            if k == "next":
                r += 1
                line = f"  {label}"[:cw].ljust(cw)
                if i == idx:
                    safe_addstr(stdscr, r, cx, line, curses.color_pair(C_ACCENT_INV) | curses.A_BOLD)
                else:
                    safe_addstr(stdscr, r, cx, line, curses.color_pair(C_OK) | curses.A_BOLD)
                continue
            line = f" ▶ {label:<22} {val}"[:cw].ljust(cw)
            if i == idx:
                safe_addstr(stdscr, r, cx, line, curses.color_pair(C_ACCENT_INV) | curses.A_BOLD)
            else:
                safe_addstr(stdscr, r, cx, f" ▶ {label:<22} ", curses.color_pair(C_NORMAL))
                safe_addstr(stdscr, r, cx + 26, val[: cw - 26], curses.color_pair(C_ACCENT))
            r += 2

        stdscr.refresh()
        key = stdscr.getch()
        if key in (curses.KEY_UP, ord("k")):
            idx = (idx - 1) % len(rows)
        elif key in (curses.KEY_DOWN, ord("j")):
            idx = (idx + 1) % len(rows)
        elif key == 27:
            return "back"
        elif key in (10, 13, curses.KEY_ENTER):
            act = rows[idx][0]
            if act == "hostname":
                cfg.hostname = modal_input(stdscr, tr(lang, "t_hostname"), tr(lang, "p_hostname"), cfg.hostname, lang=lang)
            elif act == "network":
                cfg.network = modal_select_single(
                    stdscr, tr(lang, "t_network"),
                    [("NetworkManager", "Wi-Fi + Ethernet (nmtui / nmcli)"), ("iwd", "Minimal stack (iwd + systemd-networkd)")],
                    cfg.network, lang=lang,
                )
            elif act == "next":
                return "next"


def step_root_and_user(stdscr, cfg: InstallConfig) -> str:
    """Step 10: Mandatory Root Password + Sudo User Creation with big pixel USER art!"""
    lang = cfg.ui_lang
    idx = 0
    warn_msg = ""

    while True:
        rows = [
            ("root_pw",  tr(lang, "m_root_pw"),  mask_pw(cfg.root_password, lang)),
            ("username", tr(lang, "u_name"),     cfg.username or tr(lang, "not_created")),
            ("user_pw",  tr(lang, "u_pw"),       mask_pw(cfg.user_password, lang)),
            ("role",     tr(lang, "u_role"),     tr(lang, "u_role_val")),
            ("next",     tr(lang, "w_user_next"), ""),
        ]

        cy, cx, ch, cw = draw_wizard_chrome(
            stdscr, cfg, 10, f"Root & {tr(lang, 'm_user')}", tr(lang, "w_s10_desc"),
            ART_USER, tr(lang, "w_user_hint"), art_color=C_ACCENT,
        )

        r = cy + 2
        for i, (k, label, val) in enumerate(rows):
            if k == "next":
                r += 1
                ready = bool(cfg.root_password and cfg.username.strip() and cfg.user_password)
                line = f"  {label}"[:cw].ljust(cw)
                if i == idx:
                    safe_addstr(stdscr, r, cx, line, curses.color_pair(C_ACCENT_INV) | curses.A_BOLD)
                else:
                    attr = (curses.color_pair(C_OK) | curses.A_BOLD) if ready else curses.color_pair(C_DIM)
                    safe_addstr(stdscr, r, cx, line, attr)
                continue

            prefix = "[#] " if k == "role" else " ▶ "
            col1 = 20
            line = f"{prefix}{label:<{col1}} {val}"[:cw].ljust(cw)
            if i == idx:
                safe_addstr(stdscr, r, cx, line, curses.color_pair(C_ACCENT_INV) | curses.A_BOLD)
            elif k == "role":
                safe_addstr(stdscr, r, cx, line, curses.color_pair(C_CYAN))
            else:
                safe_addstr(stdscr, r, cx, f"{prefix}{label:<{col1}} ", curses.color_pair(C_NORMAL))
                missing = (
                    (k == "root_pw" and not cfg.root_password)
                    or (k == "username" and not cfg.username.strip())
                    or (k == "user_pw" and not cfg.user_password)
                )
                vc = curses.color_pair(C_WARN) if missing else curses.color_pair(C_OK)
                safe_addstr(stdscr, r, cx + col1 + 4, val[: cw - col1 - 4], vc)
            r += 2

        if warn_msg:
            safe_addstr(stdscr, min(cy + ch - 1, r + 1), cx, warn_msg[:cw], curses.color_pair(C_ERR) | curses.A_BOLD)

        stdscr.refresh()
        key = stdscr.getch()
        if key in (curses.KEY_UP, ord("k")):
            idx = (idx - 1) % len(rows)
        elif key in (curses.KEY_DOWN, ord("j")):
            idx = (idx + 1) % len(rows)
        elif key == 27:
            return "back"
        elif key in (10, 13, curses.KEY_ENTER):
            act = rows[idx][0]
            warn_msg = ""
            if act == "root_pw":
                cfg.root_password = modal_password(stdscr, tr(lang, "t_root_pw"), tr(lang, "p_root_acc"), cfg.root_password, lang=lang)
            elif act == "username":
                cfg.username = modal_input(stdscr, tr(lang, "u_name"), tr(lang, "p_username"), cfg.username, lang=lang)
            elif act == "user_pw":
                acct = cfg.username if cfg.username else "user"
                cfg.user_password = modal_password(stdscr, tr(lang, "t_user_pw"), f"'{acct}'", cfg.user_password, lang=lang)
            elif act == "role":
                cfg.sudo = True
            elif act == "next":
                if not cfg.root_password or not cfg.username.strip() or not cfg.user_password:
                    warn_msg = tr(lang, "w_user_incomplete")
                else:
                    cfg.sudo = True
                    return "next"


def step_summary_and_confirm(stdscr, cfg: InstallConfig, gpu_plan: GpuPlan) -> tuple[str, int]:
    """Step 11: Full summary & install trigger, or jump back to edit any step."""
    lang = cfg.ui_lang
    actions = [
        ("install", tr(lang, "m_install"), tr(lang, "m_install_desc_demo") if cfg.demo_mode else tr(lang, "m_install_desc_real")),
        ("edit",    tr(lang, "w_review_edit"), ""),
        ("quit",    tr(lang, "m_quit"), tr(lang, "m_quit_desc")),
    ]
    idx = 0

    while True:
        cy, cx, ch, cw = draw_wizard_chrome(
            stdscr, cfg, 11, tr(lang, "w_s11_title"), tr(lang, "w_s11_desc"),
            ART_SUMMARY, tr(lang, "w_select_hint"), art_color=C_OK,
        )

        kbd_str = ",".join(cfg.keyboard_layouts)
        if len(cfg.keyboard_layouts) > 1 and cfg.keyboard_toggle:
            kbd_str += f" ({format_toggle_label(cfg.keyboard_toggle, lang)})"

        wm_labels = {
            "i3": tr(lang, "s_desktop_i3"),
            "bspwm": "bspwm (X11) • bspwm-larp-config + SDDM",
            "awesome": "AwesomeWM (X11) • awesome-larp-config + SDDM",
            "hyprland": "Hyprland (Wayland) • hyprland-larp-config + SDDM",
            "sway": "Sway (Wayland) • sway-larp-config + SDDM",
            "niri": "Niri (Wayland) • niri-larp-config + SDDM",
        }
        desktop_s = wm_labels.get(cfg.desktop, tr(lang, "s_profile_val"))
        gpu_s = gpu_plan.summary(lang) if cfg.gpu_drivers == "auto" else tr(lang, "s_gpu_skip")
        disk_s = (
            f"{cfg.disk} (manual: {cfg.manual_boot_part}/{cfg.manual_root_part}, {cfg.filesystem})"
            if cfg.partition_mode == "manual"
            else f"{cfg.disk} (auto GPT, {cfg.filesystem}" + (" + ZRAM)" if cfg.swap_zram else ")")
        )

        summary_rows = [
            (tr(lang, "s_locale"),   cfg.locale),
            (tr(lang, "s_keyboard"), kbd_str),
            (tr(lang, "s_tz"),       cfg.timezone),
            (tr(lang, "s_mirrors"),  ", ".join(cfg.mirrors)),
            (tr(lang, "s_disk"),     disk_s),
            (tr(lang, "s_kernels"),  ", ".join(cfg.kernels)),
            (tr(lang, "s_profile"),  desktop_s),
            (tr(lang, "s_gpu"),      gpu_s),
            (tr(lang, "s_net"),      f"{cfg.network}  •  {cfg.hostname}"),
            (tr(lang, "s_user"),     f"{cfg.username} (sudo +)  •  Root +"),
        ]

        r = cy + 1
        max_sum_row = cy + ch - 6
        for k, v in summary_rows:
            if r >= max_sum_row:
                break
            safe_addstr(stdscr, r, cx, f"  {k:<11}: ", curses.color_pair(C_DIM))
            safe_addstr(stdscr, r, cx + 15, v[: cw - 15], curses.color_pair(C_NORMAL))
            r += 1

        safe_addstr(stdscr, max_sum_row, cx, "─" * cw, curses.color_pair(C_DIM))
        act_row = max_sum_row + 1
        for i, (aid, label, sub) in enumerate(actions):
            if act_row + i >= cy + ch:
                break
            line = f"  {label:<26} {sub}"[:cw].ljust(cw)
            if i == idx:
                safe_addstr(stdscr, act_row + i, cx, line, curses.color_pair(C_ACCENT_INV) | curses.A_BOLD)
            else:
                attr = (curses.color_pair(C_OK) | curses.A_BOLD) if aid == "install" else curses.color_pair(C_NORMAL)
                safe_addstr(stdscr, act_row + i, cx, line, attr)

        stdscr.refresh()
        key = stdscr.getch()
        if key in (curses.KEY_UP, ord("k")):
            idx = (idx - 1) % len(actions)
        elif key in (curses.KEY_DOWN, ord("j")):
            idx = (idx + 1) % len(actions)
        elif key == 27:
            return "back", 10
        elif key in (10, 13, curses.KEY_ENTER):
            act = actions[idx][0]
            if act == "install":
                return "install", 11
            elif act == "quit":
                return "quit", 11
            elif act == "edit":
                step_choices = [
                    ("1",  f"01 • {tr(lang, 'm_locale')}"),
                    ("2",  f"02 • {tr(lang, 'm_keyboard')}"),
                    ("3",  f"03 • {tr(lang, 'm_timezone')}"),
                    ("4",  f"04 • {tr(lang, 'm_mirrors')}"),
                    ("5",  f"05 • {tr(lang, 'm_disk')}"),
                    ("6",  f"06 • {tr(lang, 'm_kernels')}"),
                    ("7",  f"07 • {tr(lang, 'm_desktop')}"),
                    ("8",  f"08 • {tr(lang, 'm_gpu')}"),
                    ("9",  f"09 • {tr(lang, 'm_network')} & {tr(lang, 'm_hostname')}"),
                    ("10", f"10 • Root & {tr(lang, 'm_user')}"),
                ]
                chosen = modal_select_single(stdscr, tr(lang, "w_jump_title"), step_choices, "1", lang=lang)
                return "jump", int(chosen)


# ---------------------------------------------------------------------------
# Installation Progress Dashboard & 15-Second Spinning LARP! Reboot Screen
# ---------------------------------------------------------------------------

_INSTALL_STAGES_RU = [
    (5,  "Зеркала и репозитории"),
    (15, "Разметка диска"),
    (26, "Установка пакетов"),
    (54, "Система, локаль и звук"),
    (72, "Root и пользователь"),
    (78, "Настройка paru и репо"),
    (84, "Драйверы видеокарты"),
    (90, "Ядро, ZRAM и Limine"),
]

_INSTALL_STAGES_EN = [
    (5,  "Mirrors & repositories"),
    (15, "Disk partitioning"),
    (26, "Installing packages"),
    (54, "System, locale & audio"),
    (72, "Root & sudo user"),
    (78, "Configuring paru & repo"),
    (84, "GPU drivers"),
    (90, "Kernel, ZRAM & Limine"),
]

_SPINNER_FRAMES = ("|", "/", "-", "\\")


def _extract_clean_activity(log_lines: list[str], stage_msg: str, lang: str) -> str:
    """Turn the latest raw log line into a short, clean single-line status."""
    for raw in reversed(log_lines[-15:]):
        s = raw.strip()
        if not s or s.startswith("$ "):
            continue
        if s.startswith("[") and "]" in s:
            return s.split("]", 1)[1].strip()
        low = s.lower()
        if any(k in low for k in ("installing ", "downloading ", "upgrading ", "creating ", "generating ", "enabling ", "building ")):
            return s
    if stage_msg and "]" in stage_msg:
        return stage_msg.split("]", 1)[1].strip()
    return stage_msg or ("Выполняется установка..." if lang == "ru" else "Installing...")


def _draw_install_progress(
    stdscr,
    pct: int,
    stage_msg: str,
    log_lines: list[str],
    cfg: InstallConfig,
    elapsed_sec: float,
    tick: int,
    angle: float,
    show_logs: bool = False,
) -> None:
    lang = cfg.ui_lang
    stdscr.erase()
    h, w = stdscr.getmaxyx()
    title = tr(lang, "inst_title_demo") if cfg.demo_mode else tr(lang, "inst_title_real")

    draw_box(
        stdscr, 0, 1, h - 1, w - 2, title=title,
        border_attr=curses.color_pair(C_ACCENT),
        title_attr=curses.color_pair(C_ACCENT) | curses.A_BOLD,
    )

    spin = _SPINNER_FRAMES[tick % len(_SPINNER_FRAMES)]
    mins, secs = divmod(int(elapsed_sec), 60)
    timer_str = f"[{spin}] {mins:02d}:{secs:02d}"
    pct_clamped = max(0, min(100, pct))

    if show_logs:
        # Optional raw-log view toggled by pressing 'L'
        safe_addstr(stdscr, 2, 4, (stage_msg or tr(lang, "inst_banner_real"))[: max(10, w - len(timer_str) - 10)], curses.color_pair(C_CYAN) | curses.A_BOLD)
        safe_addstr(stdscr, 2, max(4, w - len(timer_str) - 4), timer_str, curses.color_pair(C_ACCENT) | curses.A_BOLD)

        bar_w = max(12, w - 18)
        filled = int(bar_w * pct_clamped / 100)
        bar = "█" * filled + "░" * (bar_w - filled)
        safe_addstr(stdscr, 4, 4, f"[{bar}] {pct_clamped:3d}%", curses.color_pair(C_ACCENT) | curses.A_BOLD)

        log_top = 6
        log_h = max(5, h - log_top - 3)
        draw_box(
            stdscr, log_top, 4, log_h, w - 8, title=tr(lang, "inst_log"),
            border_attr=curses.color_pair(C_DIM),
            title_attr=curses.color_pair(C_DIM),
        )
        max_rows = max(1, log_h - 2)
        for i, line in enumerate(log_lines[-max_rows:]):
            low = line.lower()
            if line.startswith("[done]"):
                attr = curses.color_pair(C_OK) | curses.A_BOLD
            elif line.startswith("$ ") or line.startswith("["):
                attr = curses.color_pair(C_CYAN)
            elif "warning" in low or "внимание" in low or "error" in low or "ошибка" in low:
                attr = curses.color_pair(C_WARN)
            else:
                attr = curses.color_pair(C_NORMAL)
            safe_addstr(stdscr, log_top + 1 + i, 6, line[: w - 12], attr)

        hint = "L - скрыть лог" if lang == "ru" else "L - hide log"
        if cfg.demo_mode:
            hint += "  •  " + tr(lang, "inst_abort_hint")
        safe_addstr(stdscr, h - 2, max(4, (w - len(hint)) // 2), hint, curses.color_pair(C_DIM))
        stdscr.refresh()
        return

    # --- Clean Minimalist Installation View (default) ---
    safe_addstr(stdscr, 2, max(4, w - len(timer_str) - 4), timer_str, curses.color_pair(C_ACCENT) | curses.A_BOLD)
    if cfg.demo_mode:
        safe_addstr(stdscr, 2, 4, "DEMO", curses.color_pair(C_WARN) | curses.A_BOLD)

    stages = _INSTALL_STAGES_RU if lang == "ru" else _INSTALL_STAGES_EN
    active_idx = 0
    for idx, (thresh, _) in enumerate(stages):
        if pct_clamped >= thresh:
            active_idx = idx
    if pct_clamped >= 100:
        active_idx = len(stages)

    # Vertical centering for the minimalist block (spinning LARP! + status + bar + 2-col checklist)
    block_h = 17
    top_y = max(3, (h - block_h) // 2)

    # 1. Centered 3D spinning LARP!
    draw_spinning_larp(stdscr, top_y + 3, w // 2, angle)

    # 2. Active stage headline + clean 1-line live activity
    if active_idx < len(stages):
        stage_title = stages[active_idx][1]
    else:
        stage_title = "Установка завершена!" if lang == "ru" else "Installation complete!"
    headline = f"{stage_title}..." if pct_clamped < 100 else stage_title
    safe_addstr(stdscr, top_y + 8, max(4, (w - len(headline)) // 2), headline[: w - 8], curses.color_pair(C_HEADER) | curses.A_BOLD)

    activity = _extract_clean_activity(log_lines, stage_msg, lang)
    act_max = min(68, w - 10)
    if len(activity) > act_max:
        activity = activity[: act_max - 3] + "..."
    safe_addstr(stdscr, top_y + 9, max(4, (w - len(activity)) // 2), activity, curses.color_pair(C_DIM))

    # 3. Centered sleek progress bar with subtle active pulse
    bar_w = min(56, max(20, w - 22))
    filled = int(bar_w * pct_clamped / 100)
    rem = bar_w - filled
    if rem > 0 and pct_clamped < 100:
        pulse_pos = tick % max(1, min(rem, 8))
        tail = "░" * pulse_pos + "█" + "░" * (rem - pulse_pos - 1)
    else:
        tail = "░" * rem
    bar_str = f"[{'█' * filled}{tail}] {pct_clamped:3d}%"
    safe_addstr(stdscr, top_y + 11, max(4, (w - len(bar_str)) // 2), bar_str, curses.color_pair(C_ACCENT) | curses.A_BOLD)

    # 4. Clean 2-column compact 8-stage checklist (4 left, 4 right)
    grid_y = top_y + 13
    if grid_y + 4 < h - 2:
        col_w = min(30, max(22, (w - 14) // 2))
        total_grid_w = col_w * 2 + 4
        gx = max(4, (w - total_grid_w) // 2)
        for i in range(4):
            for col in range(2):
                idx = col * 4 + i
                if idx >= len(stages):
                    continue
                _, label = stages[idx]
                if idx < active_idx:
                    icon, attr = "[+]", curses.color_pair(C_OK) | curses.A_BOLD
                elif idx == active_idx:
                    icon, attr = f"[{spin}]", curses.color_pair(C_ACCENT) | curses.A_BOLD
                else:
                    icon, attr = "[ ]", curses.color_pair(C_DIM)
                px = gx + col * (col_w + 4)
                safe_addstr(stdscr, grid_y + i, px, f"{icon} {label}"[:col_w], attr)

    # 5. Subtle footer hint
    hint = "L - показать лог установки" if lang == "ru" else "L - show install log"
    if cfg.demo_mode:
        hint += "  •  " + tr(lang, "inst_abort_hint")
    safe_addstr(stdscr, h - 2, max(4, (w - len(hint)) // 2), hint, curses.color_pair(C_DIM))
    stdscr.refresh()


def _show_completion_screen(stdscr, cfg: InstallConfig) -> None:
    """Spin 3D pixel 'LARP!' for 15 seconds with live reboot countdown."""
    lang = cfg.ui_lang
    countdown_total = 15
    start_time = time.monotonic()
    angle = 0.0
    stdscr.nodelay(True)

    try:
        while True:
            elapsed = time.monotonic() - start_time
            remaining = max(0, countdown_total - int(elapsed))

            key = stdscr.getch()
            if key in (27, ord("q")):
                return
            elif key in (10, 13, curses.KEY_ENTER):
                remaining = 0

            stdscr.erase()
            h, w = stdscr.getmaxyx()
            draw_box(
                stdscr, 1, 2, h - 2, w - 4, title=tr(lang, "done_title"),
                border_attr=curses.color_pair(C_OK),
                title_attr=curses.color_pair(C_OK) | curses.A_BOLD,
            )

            cy = max(7, h // 2 - 4)
            draw_spinning_larp(stdscr, cy, w // 2, angle)

            msg_tpl = tr(lang, "done_msg_demo") if cfg.demo_mode else tr(lang, "done_msg_real")
            msg1 = msg_tpl.format(sec=f"{remaining:02d}")
            msg2 = f"{cfg.username}@{cfg.hostname} (sudo)  •  {', '.join(cfg.kernels)}"

            bar_w = min(44, w - 16)
            filled = int(bar_w * min(1.0, elapsed / countdown_total))
            bar = "█" * filled + "░" * (bar_w - filled)

            safe_addstr(stdscr, cy + 6, max(4, (w - len(msg1)) // 2), msg1, curses.color_pair(C_ACCENT) | curses.A_BOLD)
            safe_addstr(stdscr, cy + 8, max(4, (w - len(bar) - 2) // 2), f"[{bar}]", curses.color_pair(C_OK))
            safe_addstr(stdscr, cy + 10, max(4, (w - len(msg2)) // 2), msg2, curses.color_pair(C_CYAN))

            if cfg.demo_mode:
                note = tr(lang, "done_demo_note")
                safe_addstr(stdscr, cy + 11, max(4, (w - len(note)) // 2), note, curses.color_pair(C_WARN))

            hint = tr(lang, "done_hint")
            safe_addstr(stdscr, h - 3, max(4, (w - len(hint)) // 2), hint, curses.color_pair(C_DIM))
            stdscr.refresh()

            if remaining <= 0:
                if not cfg.demo_mode:
                    curses.endwin()
                    subprocess.run(["reboot"], check=False)
                    sys.exit(0)
                return

            angle += 0.14
            time.sleep(0.05)
    finally:
        stdscr.nodelay(False)


def run_install_flow(stdscr, cfg: InstallConfig, gpu_plan: GpuPlan) -> None:
    lang = cfg.ui_lang
    cfg.sudo = True

    errors = cfg.validate(lang)
    if errors:
        modal_info(
            stdscr, tr(lang, "err_missing_title"),
            [tr(lang, "err_missing_hdr"), "", *[f"• {e}" for e in errors]],
            danger=True, lang=lang,
        )
        return

    if cfg.demo_mode:
        kernels_str = " ".join(cfg.kernels)
        mirrors_str = ", ".join(cfg.mirrors[:4]) + ("..." if len(cfg.mirrors) > 4 else "")
        disk_msg = (
            f"[disk]     Manual layout: {cfg.manual_boot_part} (boot) + {cfg.manual_root_part} ({cfg.filesystem})..."
            if cfg.partition_mode == "manual"
            else f"[disk]     Auto GPT layout on {cfg.disk} ({cfg.filesystem})..."
        )
        gpu_msg = (
            f"[gpu]      Auto-installing GPU drivers: {gpu_plan.summary('en')}..."
            if cfg.gpu_drivers == "auto"
            else "[gpu]      Skipping vendor GPU drivers (base mesa only)..."
        )
        steps = [
            (8,   f"[mirrors]  reflector: Arch mirrors ({mirrors_str}) + core/extra/multilib/larprepo..."),
            (18,  disk_msg),
            (28,  "[disk]     Mounting partitions to /mnt (DEMO)..."),
            (42,  f"[pacstrap] Installing base, PipeWire, fonts, kernels ({kernels_str})" + (f" + {cfg.desktop}-larp-config..." if cfg.desktop != "console" else "...")),
            (54,  "[fstab]    Generating /etc/fstab" + (" + ZRAM..." if cfg.swap_zram else "...")),
            (64,  f"[locale]   Locale {cfg.locale}, keyboard {','.join(cfg.keyboard_layouts)} [{format_toggle_label(cfg.keyboard_toggle, lang)}]..."),
            (72,  "[audio]    Enabling PipeWire, WirePlumber, Bluetooth" + (", sddm (Wuthering Waves)" if cfg.desktop != "console" else "") + " & network..."),
            (80,  f"[users]    Setting root password, sudo user '{cfg.username}' & paru (AUR)..."),
            (88,  gpu_msg),
            (94,  "[limine]   Installing Limine (UEFI/BIOS) + Limine.png + Early KMS + zstd initramfs..."),
            (100, "[done]     Larp Linux installation finished! (DEMO VISUAL)"),
        ]
        log_lines: list[str] = []
        start_ts = time.monotonic()
        tick = 0
        angle = 0.0
        show_logs = False
        stdscr.nodelay(True)
        try:
            for pct, msg in steps:
                log_lines.append(msg)
                for _ in range(8):
                    key = stdscr.getch()
                    if key in (27, ord("q")):
                        return
                    if key in (ord("l"), ord("L")):
                        show_logs = not show_logs
                    _draw_install_progress(
                        stdscr, pct, msg, log_lines, cfg,
                        time.monotonic() - start_ts, tick, angle,
                        show_logs=show_logs,
                    )
                    tick += 1
                    angle += 0.14
                    time.sleep(0.08)
        finally:
            stdscr.nodelay(False)
        _show_completion_screen(stdscr, cfg)
        return

    if not is_root():
        modal_info(stdscr, tr(lang, "err_root_title"), [tr(lang, "err_root_msg"), "", "• sudo larpinstaller"], danger=True, lang=lang)
        return

    confirm = modal_info(
        stdscr, tr(lang, "warn_wipe_title"),
        [
            tr(lang, "warn_wipe_1"),
            "",
            f"• {tr(lang, 's_disk')}: {cfg.disk} ({cfg.partition_mode} / {cfg.filesystem})",
            f"• {tr(lang, 's_kernels')}: {', '.join(cfg.kernels)}",
            f"• {tr(lang, 's_gpu')}: {gpu_plan.summary(lang) if cfg.gpu_drivers == 'auto' else tr(lang, 's_gpu_skip')}",
            f"• {tr(lang, 's_user')}: {cfg.username}@{cfg.hostname} (sudo)",
            "",
            tr(lang, "warn_wipe_confirm"),
        ],
        confirm_mode=True, danger=True, lang=lang,
    )
    if not confirm:
        return

    # Silence kernel console logs (e.g. EXT4-fs mount notices) so they never corrupt curses TUI
    subprocess.run(["dmesg", "-n", "1"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, check=False)

    lock = threading.Lock()
    state = {
        "pct": 0,
        "msg": tr(lang, "inst_banner_real"),
        "logs": [],
        "done": False,
        "error": None,
    }

    def on_log(line: str) -> None:
        with lock:
            state["logs"].append(line)
            if len(state["logs"]) > 400:
                state["logs"] = state["logs"][-300:]

    def on_progress(pct: int, msg: str) -> None:
        with lock:
            state["pct"] = pct
            state["msg"] = msg

    def _worker() -> None:
        try:
            installer = LarpInstaller(cfg, log=on_log, progress=on_progress)
            installer.run()
        except Exception as exc:
            with lock:
                state["error"] = exc
        finally:
            with lock:
                state["done"] = True

    worker = threading.Thread(target=_worker, daemon=True)
    worker.start()

    start_ts = time.monotonic()
    tick = 0
    angle = 0.0
    show_logs = False
    stdscr.nodelay(True)
    try:
        while True:
            key = stdscr.getch()
            if key in (ord("l"), ord("L")):
                show_logs = not show_logs
            with lock:
                pct = state["pct"]
                msg = state["msg"]
                logs_snap = list(state["logs"])
                done = state["done"]
                err = state["error"]

            if tick % 25 == 0:
                stdscr.touchwin()

            _draw_install_progress(
                stdscr, pct, msg, logs_snap, cfg,
                time.monotonic() - start_ts, tick, angle,
                show_logs=show_logs,
            )

            if done:
                break

            tick += 1
            angle += 0.14
            time.sleep(0.08)
    finally:
        stdscr.nodelay(False)
        subprocess.run(["dmesg", "-n", "4"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, check=False)

    if err is not None:
        modal_info(stdscr, tr(lang, "err_inst_title"), [tr(lang, "err_inst_hdr"), "", str(err)], danger=True, lang=lang)
    else:
        _show_completion_screen(stdscr, cfg)


# ---------------------------------------------------------------------------
# Main Step-by-Step Wizard Orchestrator
# ---------------------------------------------------------------------------

def run_tui(demo_mode: bool = False, demo_nvidia: str = "") -> None:
    def _loop(stdscr) -> None:
        curses.curs_set(0)
        stdscr.keypad(True)
        init_colors()

        # Step 0: Installer UI language
        ui_lang = select_installer_language(stdscr)

        # Step 0.5: Hardware probe + auto Arch mirror benchmark + GPU plan
        auto_mirrors, gpu_plan = run_hardware_probe_screen(stdscr, ui_lang, demo_mode=demo_mode, demo_nvidia=demo_nvidia)

        cfg = InstallConfig(ui_lang=ui_lang, demo_mode=demo_mode)
        if ui_lang == "ru":
            cfg.locale = "ru_RU.UTF-8" if "ru_RU.UTF-8" in ALL_LOCALES else ALL_LOCALES[0]
            cfg.keyboard_layouts = ["us", "ru"]
            cfg.keyboard_toggle = "grp:alt_shift_toggle"
            cfg.timezone = "UTC"
        else:
            cfg.locale = "en_US.UTF-8" if "en_US.UTF-8" in ALL_LOCALES else ALL_LOCALES[0]
            cfg.keyboard_layouts = ["us"]
            cfg.keyboard_toggle = ""
            cfg.timezone = "UTC"

        cfg.mirrors = auto_mirrors or ["Worldwide"]

        disks = list_block_devices(demo_mode=demo_mode)
        if demo_mode and disks:
            cfg.disk = disks[0].path
            cfg.disk_label = disks[0].label

        step = 1
        while True:
            lang = cfg.ui_lang

            if step == 1:
                nav, val = step_searchable_single(
                    stdscr, cfg, 1, tr(lang, "m_locale"), tr(lang, "w_s1_desc"),
                    ART_GLOBE, ALL_LOCALES, cfg.locale, art_color=C_CYAN,
                )
                if nav == "back":
                    ui_lang = select_installer_language(stdscr)
                    cfg.ui_lang = ui_lang
                    continue
                cfg.locale = val
                step = 2

            elif step == 2:
                nav = step_keyboard(stdscr, cfg)
                step = 1 if nav == "back" else 3

            elif step == 3:
                nav, val = step_searchable_single(
                    stdscr, cfg, 3, tr(lang, "m_timezone"), tr(lang, "w_s3_desc"),
                    ART_CLOCK, ALL_TIMEZONES, cfg.timezone, art_color=C_CYAN,
                )
                if nav == "back":
                    step = 2
                else:
                    cfg.timezone = val
                    step = 4

            elif step == 4:
                nav, vals = step_searchable_multi(
                    stdscr, cfg, 4, tr(lang, "m_mirrors"), tr(lang, "w_s4_desc"),
                    ART_MIRROR, ARCH_MIRROR_COUNTRIES, cfg.mirrors, min_one=True, art_color=C_ACCENT,
                )
                if nav == "back":
                    step = 3
                else:
                    cfg.mirrors = vals
                    step = 5

            elif step == 5:
                nav = step_disk(stdscr, cfg)
                step = 4 if nav == "back" else 6

            elif step == 6:
                nav = step_kernels(stdscr, cfg, gpu_plan)
                step = 5 if nav == "back" else 7

            elif step == 7:
                nav, val = step_single_choice(
                    stdscr, cfg, 7, tr(lang, "m_desktop"), tr(lang, "w_s7_desc"),
                    ART_DESKTOP,
                    [
                        ("console", tr(lang, "s_profile_val"), tr(lang, "desk_console")),
                        ("i3", "i3wm · X11", ""),
                        ("bspwm", "bspwm · X11", ""),
                        ("awesome", "AwesomeWM · X11", ""),
                        ("hyprland", "Hyprland · Wayland", ""),
                        ("sway", "Sway · Wayland", ""),
                        ("niri", "Niri · Wayland", ""),
                    ],
                    cfg.desktop, art_color=C_ACCENT,
                )
                if nav == "back":
                    step = 6
                else:
                    cfg.desktop = val
                    step = 8

            elif step == 8:
                nav = step_gpu(stdscr, cfg, gpu_plan)
                step = 7 if nav == "back" else 9

            elif step == 9:
                nav = step_network_and_host(stdscr, cfg)
                step = 8 if nav == "back" else 10

            elif step == 10:
                nav = step_root_and_user(stdscr, cfg)
                step = 9 if nav == "back" else 11

            elif step == 11:
                act, target_step = step_summary_and_confirm(stdscr, cfg, gpu_plan)
                if act == "back":
                    step = 10
                elif act == "jump":
                    step = target_step
                elif act == "quit":
                    break
                elif act == "install":
                    run_install_flow(stdscr, cfg, gpu_plan)

    curses.wrapper(_loop)
