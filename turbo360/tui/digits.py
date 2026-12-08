"""Medium-weight heavy box-drawing 3-row digits for crisp Mbps readouts in Ghostty."""

from __future__ import annotations

_GLYPHS: dict[str, tuple[str, str, str]] = {
    "0": ("┏━┓", "┃ ┃", "┗━┛"),
    "1": (" ┓ ", " ┃ ", " ┻ "),
    "2": ("╺━┓", "┏━┛", "┗━╸"),
    "3": ("╺━┓", " ━┫", "╺━┛"),
    "4": ("╻ ╻", "┗━┫", "  ╹"),
    "5": ("┏━╸", "┗━┓", "╺━┛"),
    "6": ("┏━╸", "┣━┓", "┗━┛"),
    "7": ("╺━┓", "  ┃", "  ╹"),
    "8": ("┏━┓", "┣━┫", "┗━┛"),
    "9": ("┏━┓", "┗━┫", "╺━┛"),
    ".": ("   ", "   ", " ▪ "),
    "-": ("   ", "╺━╸", "   "),
    " ": ("  ", "  ", "  "),
}

_DOT_COMPACT = (" ", " ", "▪")


def format_speed_value(mbps: float) -> str:
    """Format Mbps cleanly into <=5 characters."""
    if mbps <= 0:
        return "0.0"
    if mbps >= 1000.0:
        return f"{mbps:.0f}"
    return f"{mbps:.1f}"


def render_big_number(text: str) -> tuple[str, str, str]:
    """Render a speed string into 3 crisp medium-weight rows."""
    rows = ["", "", ""]
    for idx, ch in enumerate(text):
        glyph = _DOT_COMPACT if ch == "." else _GLYPHS.get(ch, _GLYPHS["-"])
        sep = " " if idx > 0 else ""
        for r in range(3):
            rows[r] += sep + glyph[r]
    return rows[0], rows[1], rows[2]
