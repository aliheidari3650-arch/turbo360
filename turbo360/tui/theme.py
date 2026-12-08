"""24-bit TrueColor themes matching Ryoku Dark and ANSI-aware width utilities."""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass

ANSI_RE = re.compile(r"\x1b\[[0-9;?]*[A-Za-z]")
RESET = "\x1b[0m"
BOLD = "\x1b[1m"
DIM = "\x1b[2m"


def fg_rgb(r: int, g: int, b: int) -> str:
    return f"\x1b[38;2;{r};{g};{b}m"


def bg_rgb(r: int, g: int, b: int) -> str:
    return f"\x1b[48;2;{r};{g};{b}m"


def hex_to_rgb(code: str) -> tuple[int, int, int]:
    s = code.lstrip("#")
    return int(s[0:2], 16), int(s[2:4], 16), int(s[4:6], 16)


def fg_hex(code: str) -> str:
    return fg_rgb(*hex_to_rgb(code))


def bg_hex(code: str) -> str:
    return bg_rgb(*hex_to_rgb(code))


@dataclass(frozen=True)
class Theme:
    name: str
    bg: str
    card_bg: str
    fg: str
    fg_hi: str
    accent: str
    download: str
    upload: str
    warn: str
    muted: str
    rule: str
    pill_bg: str
    cyan: str

    def c(self, hex_color: str, bold: bool = False) -> str:
        prefix = BOLD if bold else ""
        return prefix + fg_hex(hex_color)


THEMES: dict[str, Theme] = {
    "ryoku": Theme(
        name="ryoku",
        bg="#141212",
        card_bg="#1b1817",
        fg="#e6dccb",
        fg_hi="#f3ede1",
        accent="#e2342a",
        download="#88A57D",
        upload="#73C1CF",
        warn="#d9a441",
        muted="#8f8770",
        rule="#3a2e24",
        pill_bg="#23252E",
        cyan="#93D4E0",
    ),
    "jade": Theme(
        name="jade",
        bg="#101514",
        card_bg="#161d1b",
        fg="#dce8e2",
        fg_hi="#eff7f3",
        accent="#4fbf94",
        download="#7fd89b",
        upload="#66c7d6",
        warn="#e0b653",
        muted="#7b928a",
        rule="#263832",
        pill_bg="#1c2a27",
        cyan="#88e0ec",
    ),
    "amber": Theme(
        name="amber",
        bg="#15120f",
        card_bg="#1d1814",
        fg="#ede0cc",
        fg_hi="#faf2e6",
        accent="#e89a3c",
        download="#9cc476",
        upload="#7cb3d4",
        warn="#f0c056",
        muted="#968572",
        rule="#3d3023",
        pill_bg="#29211a",
        cyan="#97cde8",
    ),
    "ice": Theme(
        name="ice",
        bg="#11141a",
        card_bg="#171c24",
        fg="#dde6f2",
        fg_hi="#f0f5fc",
        accent="#6e9ee6",
        download="#7ec9a2",
        upload="#77cff0",
        warn="#e3b664",
        muted="#7f8fa6",
        rule="#283344",
        pill_bg="#1f2735",
        cyan="#9de0fa",
    ),
}

THEME_ORDER = ["ryoku", "jade", "amber", "ice"]


def get_theme(name: str) -> Theme:
    return THEMES.get((name or "ryoku").lower(), THEMES["ryoku"])


def char_width(ch: str) -> int:
    """Return monospace terminal cell width for a single Unicode character."""
    if not ch:
        return 0
    cat = unicodedata.category(ch)
    if cat in ("Mn", "Mc", "Me", "Cf"):
        return 0
    if unicodedata.east_asian_width(ch) in ("W", "F"):
        return 2
    return 1


def strip_ansi(text: str) -> str:
    return ANSI_RE.sub("", text)


def display_width(text: str) -> int:
    """Compute visible terminal column width ignoring ANSI escape sequences."""
    clean = strip_ansi(text)
    return sum(char_width(ch) for ch in clean)


def truncate_visible(text: str, max_width: int, suffix: str = "…") -> str:
    """Truncate text cleanly by visible columns without leaving broken escapes."""
    if max_width <= 0:
        return ""
    if display_width(text) <= max_width:
        return text

    suffix_w = display_width(suffix)
    target = max_width - suffix_w if max_width > suffix_w else max_width
    out: list[str] = []
    width = 0
    i = 0
    has_ansi = False
    while i < len(text):
        m = ANSI_RE.match(text, i)
        if m:
            out.append(m.group(0))
            has_ansi = True
            i = m.end()
            continue
        ch = text[i]
        cw = char_width(ch)
        if width + cw > target:
            break
        out.append(ch)
        width += cw
        i += 1

    if max_width > suffix_w:
        out.append(suffix)
    if has_ansi:
        out.append(RESET)
    return "".join(out)


def pad_visible(text: str, target_width: int, align: str = "left") -> str:
    """Pad or truncate ANSI text to exact visible width."""
    w = display_width(text)
    if w > target_width:
        text = truncate_visible(text, target_width)
        w = display_width(text)
    pad = max(0, target_width - w)
    if align == "right":
        return (" " * pad) + text
    if align == "center":
        left = pad // 2
        right = pad - left
        return (" " * left) + text + (" " * right)
    return text + (" " * pad)
