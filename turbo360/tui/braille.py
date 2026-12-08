"""2x4 Unicode Braille charts, sleek hairline meters, and compact sparklines."""

from __future__ import annotations

from .theme import RESET, Theme

_DOT_BITS = (
    (0x01, 0x08),
    (0x02, 0x10),
    (0x04, 0x20),
    (0x40, 0x80),
)
_SPARK_BLOCKS = "▁▂▃▄▅▆▇█"


def threshold_color(pct: float, t: Theme) -> str:
    """Return green/amber/red hex color by load percentage threshold."""
    if pct >= 85.0:
        return t.accent
    if pct >= 60.0:
        return t.warn
    return t.download


def render_meter(pct: float, width: int, theme: Theme, fill_hex: str | None = None) -> str:
    """Render a crisp frameless horizontal meter (━ track)."""
    w = max(4, int(width))
    clamped = max(0.0, min(100.0, pct))
    filled = int(round((clamped / 100.0) * w))
    col = fill_hex or threshold_color(clamped, theme)
    bar_fill = "━" * filled
    bar_empty = "─" * max(0, w - filled)
    return f"{theme.c(col)}{bar_fill}{RESET}{theme.c(theme.rule)}{bar_empty}{RESET}"


def render_core_sparkline(core_pcts: list[float], theme: Theme, max_width: int = 16) -> str:
    """Render per-core CPU load as colored block meters."""
    if not core_pcts:
        return f"{theme.c(theme.muted)}—{RESET}"
    pts = core_pcts[:max_width]
    out: list[str] = []
    for pct in pts:
        clamped = max(0.0, min(100.0, pct))
        idx = min(len(_SPARK_BLOCKS) - 1, max(0, int((clamped / 100.0) * (len(_SPARK_BLOCKS) - 1))))
        col = threshold_color(clamped, theme)
        out.append(f"{theme.c(col)}{_SPARK_BLOCKS[idx]}{RESET}")
    return "".join(out)


def _resample(values: list[float], target_len: int) -> list[float]:
    if not values or target_len <= 0:
        return []
    if len(values) == 1:
        return [values[0]] * target_len
    if len(values) == target_len:
        return list(values)
    out: list[float] = []
    n = len(values)
    for i in range(target_len):
        pos = (i * (n - 1)) / max(1, target_len - 1)
        lo = int(pos)
        hi = min(n - 1, lo + 1)
        frac = pos - lo
        out.append(values[lo] * (1.0 - frac) + values[hi] * frac)
    return out


def render_braille_chart(
    series_a: list[float],
    series_b: list[float],
    width_cols: int,
    height_rows: int,
    theme: Theme,
    peak_hint: float = 0.0,
    y_max_fixed: float | None = None,
    color_a_attr: str = "download",
    color_b_attr: str = "upload",
) -> list[str]:
    """Render dual-series curves into `height_rows` ANSI Unicode Braille lines."""
    cols = max(12, width_cols)
    rows = max(3, height_rows)
    px_w = cols * 2
    px_h = rows * 4

    if y_max_fixed is not None and y_max_fixed > 0:
        y_max = float(y_max_fixed)
    else:
        all_vals = [v for v in (series_a + series_b) if v > 0]
        y_max = max(all_vals + [peak_hint, 10.0])
        if y_max <= 25:
            y_max = float(((int(y_max) // 5) + 1) * 5)
        elif y_max <= 100:
            y_max = float(((int(y_max) // 20) + 1) * 20)
        elif y_max <= 500:
            y_max = float(((int(y_max) // 50) + 1) * 50)
        else:
            y_max = float(((int(y_max) // 100) + 1) * 100)

    a_bits = [[0] * cols for _ in range(rows)]
    b_bits = [[0] * cols for _ in range(rows)]
    guide_bits = [[0] * cols for _ in range(rows)]

    for gx in range(0, px_w, 4):
        cell_x, dx = divmod(gx, 2)
        guide_bits[rows - 1][cell_x] |= _DOT_BITS[3][dx]

    def plot_series(series: list[float], grid: list[list[int]]) -> None:
        if not series:
            return
        span = px_w if len(series) >= 10 else max(2, int(px_w * (len(series) / 10.0)))
        resampled = _resample(series, min(px_w, span))
        prev_y: int | None = None
        for x, val in enumerate(resampled):
            if x >= px_w:
                break
            ratio = max(0.0, min(1.0, val / y_max))
            py = int(round((1.0 - ratio) * (px_h - 1)))
            y_start = py if prev_y is None else min(prev_y, py)
            y_end = py if prev_y is None else max(prev_y, py)
            for yy in range(max(0, y_start), min(px_h, y_end + 1)):
                grid[yy // 4][x // 2] |= _DOT_BITS[yy % 4][x % 2]
            prev_y = py

    plot_series(series_a, a_bits)
    plot_series(series_b, b_bits)

    a_color = theme.c(getattr(theme, color_a_attr, theme.download))
    b_color = theme.c(getattr(theme, color_b_attr, theme.upload), bold=True)
    both_color = theme.c(theme.fg_hi, bold=True)
    guide_color = theme.c(theme.rule)

    lines: list[str] = []
    for r in range(rows):
        buf: list[str] = []
        active_color = ""
        for c in range(cols):
            a = a_bits[r][c]
            b = b_bits[r][c]
            g = guide_bits[r][c]
            mask = a | b | g
            ch = chr(0x2800 + mask) if mask else " "
            if a and b:
                col = both_color
            elif b:
                col = b_color
            elif a:
                col = a_color
            elif g:
                col = guide_color
            else:
                col = ""
            if col != active_color:
                if active_color:
                    buf.append(RESET)
                if col:
                    buf.append(col)
                active_color = col
            buf.append(ch)
        if active_color:
            buf.append(RESET)
        lines.append("".join(buf))
    return lines


def render_sparkline(values: list[float], max_width: int = 16) -> str:
    """Render compact 1-line Unicode block sparkline for history rows."""
    if not values:
        return ""
    pts = values[-max_width:] if len(values) > max_width else values
    hi = max(pts)
    if hi <= 0:
        return _SPARK_BLOCKS[0] * len(pts)
    out = []
    for v in pts:
        idx = min(len(_SPARK_BLOCKS) - 1, max(0, int((v / hi) * (len(_SPARK_BLOCKS) - 1))))
        out.append(_SPARK_BLOCKS[idx])
    return "".join(out)
