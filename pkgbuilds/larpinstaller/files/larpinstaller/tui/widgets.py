"""Reusable curses TUI widgets styled in the LarpLinux aesthetic."""

import curses
import textwrap

from .i18n import tr

# ---------------------------------------------------------------------------
# Branding & ASCII Art
# ---------------------------------------------------------------------------

GLASSES_ART = [
    "████████████████████████████",
    " ███▀▄██████▀  ▀███▀▄██████ ",
    "  ▀███▀▄███▀    ▀███▀▄███▀  ",
    "    ▀▀▀▀▀▀        ▀▀▀▀▀▀    ",
]

LOGO_SMALL = [
    "█   ▄▀█ █▀█ █▀█   █   █ █▄ █ █ █ ▀▄▀",
    "█▄▄ █▀█ █▀▄ █▀▀   █▄▄ █ █ ▀█ █▄█ █ █",
]

# ---------------------------------------------------------------------------
# Color Pair IDs
# ---------------------------------------------------------------------------
C_NORMAL = 1
C_ACCENT = 2       # LarpLinux Coral Pink (#f27488)
C_ACCENT_INV = 3   # Selected row (Pink bg, dark fg)
C_DIM = 4          # Muted / borders / hints
C_OK = 5           # Green check / success
C_WARN = 6         # Yellow / warning
C_CYAN = 7         # Secondary highlight
C_HEADER = 8       # Bold white
C_ERR = 9          # Red error


def init_colors() -> None:
    curses.start_color()
    curses.use_default_colors()

    bg = -1
    pink = curses.COLOR_MAGENTA
    dim = curses.COLOR_WHITE
    ok = curses.COLOR_GREEN
    warn = curses.COLOR_YELLOW
    cyan = curses.COLOR_CYAN
    err = curses.COLOR_RED
    dark_fg = curses.COLOR_BLACK

    if curses.COLORS >= 256:
        pink = 210
        dim = 244
        ok = 114
        warn = 221
        cyan = 117
        err = 203
        dark_fg = 233

        if curses.can_change_color():
            try:
                curses.init_color(210, 949, 455, 533)  # #f27488 from Limine.png
            except curses.error:
                pass

    curses.init_pair(C_NORMAL, curses.COLOR_WHITE, bg)
    curses.init_pair(C_ACCENT, pink, bg)
    curses.init_pair(C_ACCENT_INV, dark_fg, pink)
    curses.init_pair(C_DIM, dim, bg)
    curses.init_pair(C_OK, ok, bg)
    curses.init_pair(C_WARN, warn, bg)
    curses.init_pair(C_CYAN, cyan, bg)
    curses.init_pair(C_HEADER, curses.COLOR_WHITE, bg)
    curses.init_pair(C_ERR, err, bg)


def safe_addstr(win, y: int, x: int, text: str, attr: int = 0) -> None:
    h, w = win.getmaxyx()
    if y < 0 or y >= h or x >= w:
        return
    if x < 0:
        text = text[-x:]
        x = 0
    max_len = w - x - 1
    if max_len <= 0:
        return
    try:
        win.addstr(y, x, text[:max_len], attr)
    except curses.error:
        pass


def draw_box(win, y: int, x: int, h: int, w: int, title: str = "", border_attr: int = 0, title_attr: int = 0) -> None:
    if h < 2 or w < 2:
        return
    safe_addstr(win, y, x, "┌" + "─" * (w - 2) + "┐", border_attr)
    for row in range(y + 1, y + h - 1):
        safe_addstr(win, row, x, "│", border_attr)
        safe_addstr(win, row, x + w - 1, "│", border_attr)
    safe_addstr(win, y + h - 1, x, "└" + "─" * (w - 2) + "┘", border_attr)

    if title and w > 6:
        t = f" {title} "
        if len(t) > w - 4:
            t = t[: w - 5] + "... "
        safe_addstr(win, y, x + 2, t, title_attr)


def clear_rect(win, y: int, x: int, h: int, w: int) -> None:
    blank = " " * max(0, w)
    for row in range(y, y + h):
        safe_addstr(win, row, x, blank, curses.color_pair(C_NORMAL))


def mask_pw(pw: str, lang: str = "ru") -> str:
    if not pw:
        return tr(lang, "not_set")
    return "•" * min(len(pw), 12) + f" ({len(pw)})"


# ---------------------------------------------------------------------------
# Modals
# ---------------------------------------------------------------------------

def modal_select_single(stdscr, title: str, options: list, current_value: str, subtitle: str = "", lang: str = "en") -> str:
    if not options:
        return current_value
    idx = 0
    for i, opt in enumerate(options):
        val = opt[0] if isinstance(opt, tuple) else opt
        if val == current_value:
            idx = i
            break

    while True:
        h, w = stdscr.getmaxyx()
        box_w = min(72, w - 6)
        box_h = min(len(options) + (7 if subtitle else 6), h - 4)
        top = max(1, (h - box_h) // 2)
        left = max(2, (w - box_w) // 2)

        clear_rect(stdscr, top, left, box_h, box_w)
        draw_box(
            stdscr, top, left, box_h, box_w, title=title,
            border_attr=curses.color_pair(C_ACCENT),
            title_attr=curses.color_pair(C_ACCENT) | curses.A_BOLD,
        )

        row = top + 2
        if subtitle:
            safe_addstr(stdscr, row, left + 3, subtitle[: box_w - 6], curses.color_pair(C_DIM))
            row += 2

        visible = max(1, box_h - (row - top) - 2)
        start = max(0, idx - visible + 1)
        for i in range(start, min(len(options), start + visible)):
            opt = options[i]
            val = opt[0] if isinstance(opt, tuple) else opt
            desc = opt[1] if isinstance(opt, tuple) else ""
            marker = "■" if val == current_value else "·"
            line = f" {marker} {val}" + (f"  -  {desc}" if desc else "")
            line = line[: box_w - 5].ljust(box_w - 5)

            if i == idx:
                safe_addstr(stdscr, row, left + 2, line, curses.color_pair(C_ACCENT_INV) | curses.A_BOLD)
            else:
                attr = curses.color_pair(C_OK) if val == current_value else curses.color_pair(C_NORMAL)
                safe_addstr(stdscr, row, left + 2, line, attr)
            row += 1

        safe_addstr(
            stdscr, top + box_h - 2, left + 3,
            tr(lang, "h_single"),
            curses.color_pair(C_DIM),
        )
        stdscr.refresh()

        key = stdscr.getch()
        if key in (curses.KEY_UP, ord("k")):
            idx = (idx - 1) % len(options)
        elif key in (curses.KEY_DOWN, ord("j")):
            idx = (idx + 1) % len(options)
        elif key in (10, 13, curses.KEY_ENTER):
            opt = options[idx]
            return opt[0] if isinstance(opt, tuple) else opt
        elif key in (27, ord("q")):
            return current_value


def modal_select_multi(stdscr, title: str, options: list, selected_list: list[str], min_one: bool = False, subtitle: str = "", lang: str = "en") -> list[str]:
    selected = list(selected_list)
    idx = 0

    while True:
        h, w = stdscr.getmaxyx()
        box_w = min(72, w - 6)
        box_h = min(len(options) + (8 if subtitle else 7), h - 4)
        top = max(1, (h - box_h) // 2)
        left = max(2, (w - box_w) // 2)

        clear_rect(stdscr, top, left, box_h, box_w)
        draw_box(
            stdscr, top, left, box_h, box_w, title=title,
            border_attr=curses.color_pair(C_ACCENT),
            title_attr=curses.color_pair(C_ACCENT) | curses.A_BOLD,
        )

        row = top + 2
        if subtitle:
            safe_addstr(stdscr, row, left + 3, subtitle[: box_w - 6], curses.color_pair(C_DIM))
            row += 2

        visible = max(1, box_h - (row - top) - 3)
        start = max(0, idx - visible + 1)
        for i in range(start, min(len(options), start + visible)):
            opt = options[i]
            val = opt[0] if isinstance(opt, tuple) else opt
            desc = opt[1] if isinstance(opt, tuple) else ""
            is_sel = val in selected
            box_char = "[+]" if is_sel else "[ ]"
            line = f" {box_char} {val}" + (f"  -  {desc}" if desc else "")
            line = line[: box_w - 5].ljust(box_w - 5)

            if i == idx:
                safe_addstr(stdscr, row, left + 2, line, curses.color_pair(C_ACCENT_INV) | curses.A_BOLD)
            elif is_sel:
                safe_addstr(stdscr, row, left + 2, line, curses.color_pair(C_OK))
            else:
                safe_addstr(stdscr, row, left + 2, line, curses.color_pair(C_NORMAL))
            row += 1

        safe_addstr(
            stdscr, top + box_h - 2, left + 3,
            tr(lang, "h_multi"),
            curses.color_pair(C_DIM),
        )
        stdscr.refresh()

        key = stdscr.getch()
        if key in (curses.KEY_UP, ord("k")):
            idx = (idx - 1) % len(options)
        elif key in (curses.KEY_DOWN, ord("j")):
            idx = (idx + 1) % len(options)
        elif key == ord(" "):
            opt = options[idx]
            val = opt[0] if isinstance(opt, tuple) else opt
            if val in selected:
                if not (min_one and len(selected) <= 1):
                    selected.remove(val)
            else:
                selected.append(val)
        elif key in (10, 13, curses.KEY_ENTER):
            if min_one and not selected:
                continue
            return selected
        elif key in (27, ord("q")):
            return selected_list


def modal_searchable_single(stdscr, title: str, items: list[str], current_value: str, lang: str = "en") -> str:
    query = ""
    idx = items.index(current_value) if current_value in items else 0

    while True:
        q_low = query.lower()
        filtered = [it for it in items if q_low in it.lower()] if query else items
        idx = max(0, min(idx, len(filtered) - 1)) if filtered else 0

        h, w = stdscr.getmaxyx()
        box_w = min(68, w - 6)
        box_h = min(22, h - 4)
        top = max(1, (h - box_h) // 2)
        left = max(2, (w - box_w) // 2)

        clear_rect(stdscr, top, left, box_h, box_w)
        draw_box(
            stdscr, top, left, box_h, box_w,
            title=f"{title} ({len(filtered)}/{len(items)})",
            border_attr=curses.color_pair(C_ACCENT),
            title_attr=curses.color_pair(C_ACCENT) | curses.A_BOLD,
        )

        safe_addstr(
            stdscr, top + 2, left + 2,
            f" {tr(lang, 'search_lbl')} {query}_".ljust(box_w - 5)[: box_w - 5],
            curses.color_pair(C_CYAN) | curses.A_BOLD,
        )
        safe_addstr(stdscr, top + 3, left + 2, "─" * (box_w - 4), curses.color_pair(C_DIM))

        list_top = top + 4
        visible = max(1, box_h - 7)

        if not filtered:
            safe_addstr(stdscr, list_top + 1, left + 4, tr(lang, "nothing_found"), curses.color_pair(C_WARN))
        else:
            start = max(0, min(idx - visible // 2, len(filtered) - visible))
            for draw_i, item_i in enumerate(range(start, min(len(filtered), start + visible))):
                val = filtered[item_i]
                marker = "■" if val == current_value else "·"
                line = f" {marker} {val}"[: box_w - 5].ljust(box_w - 5)
                if item_i == idx:
                    safe_addstr(stdscr, list_top + draw_i, left + 2, line, curses.color_pair(C_ACCENT_INV) | curses.A_BOLD)
                elif val == current_value:
                    safe_addstr(stdscr, list_top + draw_i, left + 2, line, curses.color_pair(C_OK))
                else:
                    safe_addstr(stdscr, list_top + draw_i, left + 2, line, curses.color_pair(C_NORMAL))

        safe_addstr(
            stdscr, top + box_h - 2, left + 3,
            tr(lang, "h_search_single"),
            curses.color_pair(C_DIM),
        )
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
            return filtered[idx]
        elif key == 27:
            return current_value
        elif key in (curses.KEY_BACKSPACE, 127, 8):
            if query:
                query = query[:-1]
                idx = 0
        elif 32 <= key <= 126:
            query += chr(key)
            idx = 0


def modal_searchable_multi(stdscr, title: str, options: list[tuple[str, str]], selected_list: list[str], min_one: bool = True, lang: str = "en") -> list[str]:
    selected = list(selected_list)
    query = ""
    idx = 0

    while True:
        q_low = query.lower()
        filtered = [opt for opt in options if not query or q_low in opt[0].lower() or q_low in opt[1].lower()]
        idx = max(0, min(idx, len(filtered) - 1)) if filtered else 0

        h, w = stdscr.getmaxyx()
        box_w = min(72, w - 6)
        box_h = min(23, h - 4)
        top = max(1, (h - box_h) // 2)
        left = max(2, (w - box_w) // 2)

        clear_rect(stdscr, top, left, box_h, box_w)
        draw_box(
            stdscr, top, left, box_h, box_w,
            title=f"{title} ({len(selected)})",
            border_attr=curses.color_pair(C_ACCENT),
            title_attr=curses.color_pair(C_ACCENT) | curses.A_BOLD,
        )

        safe_addstr(
            stdscr, top + 2, left + 2,
            f" {tr(lang, 'search_lbl')} {query}_".ljust(box_w - 5)[: box_w - 5],
            curses.color_pair(C_CYAN) | curses.A_BOLD,
        )
        sel_preview = f" {tr(lang, 'selected_lbl')} " + (", ".join(selected) if selected else "-")
        safe_addstr(
            stdscr, top + 3, left + 2,
            sel_preview[: box_w - 5],
            curses.color_pair(C_OK) if selected else curses.color_pair(C_WARN),
        )
        safe_addstr(stdscr, top + 4, left + 2, "─" * (box_w - 4), curses.color_pair(C_DIM))

        list_top = top + 5
        visible = max(1, box_h - 8)

        if not filtered:
            safe_addstr(stdscr, list_top + 1, left + 4, tr(lang, "nothing_found"), curses.color_pair(C_WARN))
        else:
            start = max(0, min(idx - visible // 2, len(filtered) - visible))
            for draw_i, item_i in enumerate(range(start, min(len(filtered), start + visible))):
                name, code = filtered[item_i]
                is_sel = name in selected
                box_char = "[+]" if is_sel else "[ ]"
                line = f" {box_char} {name:<28} ({code})"[: box_w - 5].ljust(box_w - 5)

                if item_i == idx:
                    safe_addstr(stdscr, list_top + draw_i, left + 2, line, curses.color_pair(C_ACCENT_INV) | curses.A_BOLD)
                elif is_sel:
                    safe_addstr(stdscr, list_top + draw_i, left + 2, line, curses.color_pair(C_OK))
                else:
                    safe_addstr(stdscr, list_top + draw_i, left + 2, line, curses.color_pair(C_NORMAL))

        safe_addstr(
            stdscr, top + box_h - 2, left + 3,
            tr(lang, "h_search_multi"),
            curses.color_pair(C_DIM),
        )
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
            name = filtered[idx][0]
            if name in selected:
                if not (min_one and len(selected) <= 1):
                    selected.remove(name)
            else:
                selected.append(name)
        elif key in (10, 13, curses.KEY_ENTER):
            if min_one and not selected:
                continue
            return selected
        elif key == 27:
            return selected_list
        elif key in (curses.KEY_BACKSPACE, 127, 8):
            if query:
                query = query[:-1]
                idx = 0
        elif 33 <= key <= 126:
            query += chr(key)
            idx = 0


def modal_input(stdscr, title: str, prompt: str, current_value: str, lang: str = "en") -> str:
    buf = list(current_value)
    curses.curs_set(1)

    while True:
        h, w = stdscr.getmaxyx()
        box_w = min(58, w - 6)
        box_h = 8
        top = max(1, (h - box_h) // 2)
        left = max(2, (w - box_w) // 2)

        clear_rect(stdscr, top, left, box_h, box_w)
        draw_box(
            stdscr, top, left, box_h, box_w, title=title,
            border_attr=curses.color_pair(C_ACCENT),
            title_attr=curses.color_pair(C_ACCENT) | curses.A_BOLD,
        )

        safe_addstr(stdscr, top + 2, left + 3, prompt[: box_w - 6], curses.color_pair(C_DIM))
        field_w = box_w - 6
        text = "".join(buf)
        shown = text[-(field_w - 2) :]
        safe_addstr(
            stdscr, top + 4, left + 3,
            f" {shown.ljust(field_w - 2)} ",
            curses.color_pair(C_ACCENT_INV) | curses.A_BOLD,
        )
        safe_addstr(stdscr, top + 6, left + 3, tr(lang, "h_input"), curses.color_pair(C_DIM))
        try:
            stdscr.move(top + 4, left + 4 + len(shown))
        except curses.error:
            pass
        stdscr.refresh()

        key = stdscr.getch()
        if key in (10, 13, curses.KEY_ENTER):
            curses.curs_set(0)
            res = "".join(buf).strip()
            return res if res else current_value
        elif key == 27:
            curses.curs_set(0)
            return current_value
        elif key in (curses.KEY_BACKSPACE, 127, 8):
            if buf:
                buf.pop()
        elif 32 <= key <= 126 and len(buf) < 40:
            buf.append(chr(key))


def modal_password(stdscr, title: str, account_label: str, current_pw: str, lang: str = "en") -> str:
    step = 0
    pw1: list[str] = []
    pw2: list[str] = []
    error_msg = ""
    curses.curs_set(1)

    while True:
        h, w = stdscr.getmaxyx()
        box_w = min(58, w - 6)
        box_h = 12
        top = max(1, (h - box_h) // 2)
        left = max(2, (w - box_w) // 2)

        clear_rect(stdscr, top, left, box_h, box_w)
        draw_box(
            stdscr, top, left, box_h, box_w, title=title,
            border_attr=curses.color_pair(C_ACCENT),
            title_attr=curses.color_pair(C_ACCENT) | curses.A_BOLD,
        )

        field_w = box_w - 6
        safe_addstr(stdscr, top + 2, left + 3, f"{tr(lang, 'pw_label')} {account_label}:", curses.color_pair(C_NORMAL))
        m1 = ("•" * len(pw1))[-(field_w - 2) :]
        attr1 = (curses.color_pair(C_ACCENT_INV) | curses.A_BOLD) if step == 0 else curses.color_pair(C_DIM)
        safe_addstr(stdscr, top + 3, left + 3, f" {m1.ljust(field_w - 2)} ", attr1)

        safe_addstr(stdscr, top + 5, left + 3, tr(lang, "pw_repeat"), curses.color_pair(C_NORMAL))
        m2 = ("•" * len(pw2))[-(field_w - 2) :]
        attr2 = (curses.color_pair(C_ACCENT_INV) | curses.A_BOLD) if step == 1 else curses.color_pair(C_DIM)
        safe_addstr(stdscr, top + 6, left + 3, f" {m2.ljust(field_w - 2)} ", attr2)

        if error_msg:
            safe_addstr(stdscr, top + 8, left + 3, error_msg[: box_w - 6], curses.color_pair(C_ERR) | curses.A_BOLD)
        else:
            safe_addstr(stdscr, top + 8, left + 3, tr(lang, "pw_note"), curses.color_pair(C_DIM))

        safe_addstr(stdscr, top + 10, left + 3, tr(lang, "h_pw"), curses.color_pair(C_DIM))

        try:
            if step == 0:
                stdscr.move(top + 3, left + 4 + len(m1))
            else:
                stdscr.move(top + 6, left + 4 + len(m2))
        except curses.error:
            pass
        stdscr.refresh()

        key = stdscr.getch()
        cur_buf = pw1 if step == 0 else pw2

        if key == 27:
            curses.curs_set(0)
            return current_pw
        elif key == 9:
            step = 1 - step
            error_msg = ""
        elif key in (10, 13, curses.KEY_ENTER):
            if step == 0:
                if not pw1:
                    error_msg = tr(lang, "pw_empty")
                else:
                    step = 1
                    error_msg = ""
            else:
                s1, s2 = "".join(pw1), "".join(pw2)
                if not s1:
                    error_msg = tr(lang, "pw_empty")
                    step = 0
                elif s1 != s2:
                    error_msg = tr(lang, "pw_mismatch")
                    pw2 = []
                else:
                    curses.curs_set(0)
                    return s1
        elif key in (curses.KEY_BACKSPACE, 127, 8):
            if cur_buf:
                cur_buf.pop()
                error_msg = ""
        elif 32 <= key <= 126 and len(cur_buf) < 48:
            cur_buf.append(chr(key))
            error_msg = ""


def modal_info(stdscr, title: str, lines: list[str], confirm_mode: bool = False, danger: bool = False, lang: str = "en") -> bool:
    while True:
        h, w = stdscr.getmaxyx()
        box_w = min(68, w - 6)
        wrapped: list[str] = []
        for ln in lines:
            wrapped.extend(textwrap.wrap(ln, width=box_w - 6) if ln else [""])
        box_h = min(len(wrapped) + 6, h - 4)
        top = max(1, (h - box_h) // 2)
        left = max(2, (w - box_w) // 2)

        clear_rect(stdscr, top, left, box_h, box_w)
        if danger:
            border_c = curses.color_pair(C_ERR)
        elif confirm_mode:
            border_c = curses.color_pair(C_WARN)
        else:
            border_c = curses.color_pair(C_CYAN)

        draw_box(
            stdscr, top, left, box_h, box_w, title=title,
            border_attr=border_c,
            title_attr=border_c | curses.A_BOLD,
        )

        for i, ln in enumerate(wrapped[: box_h - 5]):
            attr = curses.color_pair(C_ACCENT) | curses.A_BOLD if ln.startswith("•") else curses.color_pair(C_NORMAL)
            safe_addstr(stdscr, top + 2 + i, left + 3, ln, attr)

        hint = tr(lang, "h_confirm") if confirm_mode else tr(lang, "h_info")
        safe_addstr(stdscr, top + box_h - 2, left + 3, hint, curses.color_pair(C_DIM))
        stdscr.refresh()

        key = stdscr.getch()
        if key in (10, 13, curses.KEY_ENTER):
            return True
        elif key in (27, ord("q"), ord(" ")):
            return False
