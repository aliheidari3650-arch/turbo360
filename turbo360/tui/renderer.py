"""Frameless, ultra-minimal, resize-responsive Ryoku TrueColor renderer for Turbo360."""

from __future__ import annotations

import os

from ..speedtest.metrics import compute_quality_badges, format_bytes, format_rate_bytes, mask_ip
from ..speedtest.models import LatencyStats, TestConfig, TestResult
from ..sysmon.collector import sort_processes
from ..sysmon.models import SystemSnapshot
from .braille import (
    render_braille_chart,
    render_core_sparkline,
    render_meter,
    render_sparkline,
    threshold_color,
)
from .digits import format_speed_value, render_big_number
from .theme import RESET, Theme, display_width, get_theme, pad_visible, truncate_visible

PHASE_LABELS = {
    "idle": ("IDLE", "muted"),
    "meta": ("CONNECTING", "warn"),
    "ping": ("LATENCY", "warn"),
    "download": ("DOWNLOAD", "download"),
    "upload": ("UPLOAD", "upload"),
    "done": ("COMPLETE", "download"),
    "error": ("ERROR", "accent"),
}


def _responsive_width(cols: int, max_w: int = 120) -> int:
    if cols < 56:
        return max(24, cols - 2)
    if cols <= max_w + 4:
        return cols - 4
    return min(cols - 4, max_w)


def _fmt_uptime(seconds: float) -> str:
    sec = max(0, int(seconds))
    days, rem = divmod(sec, 86400)
    hours, rem = divmod(rem, 3600)
    mins, _ = divmod(rem, 60)
    if days > 0:
        return f"{days}d {hours}h"
    if hours > 0:
        return f"{hours}h {mins}m"
    return f"{mins}m"


def _fmt_temp(temp_c: float | None, t: Theme) -> str:
    if temp_c is None:
        return f"{t.c(t.muted)}—{RESET}"
    col = t.accent if temp_c >= 85.0 else (t.warn if temp_c >= 70.0 else t.download)
    return f"{t.c(col)}{temp_c:.0f}°C{RESET}"


def _has_latency(lat: LatencyStats) -> bool:
    return bool(lat.samples_ms) or lat.median_ms > 0.0 or lat.min_ms > 0.0


def _grade_color(grade: str, t: Theme) -> str:
    if grade in ("A+", "A"):
        return t.download
    if grade in ("B", "C"):
        return t.warn
    if grade in ("D", "F"):
        return t.accent
    return t.muted


def _compact_cmd(cmd: str) -> str:
    """Keep executable name readable without --long-flag noise."""
    parts = (cmd or "").split()
    if not parts:
        return "—"
    cleaned = [os.path.basename(parts[0]) or parts[0]]
    for tok in parts[1:]:
        if tok.startswith("--"):
            continue
        cleaned.append(os.path.basename(tok) if tok.startswith("/") else tok)
        if len(cleaned) >= 2:
            break
    return " ".join(cleaned)


def _section_rule(title: str, w: int, t: Theme, suffix_ansi: str = "") -> str:
    prefix = f"{t.c(t.accent, bold=True)}──{RESET} {t.c(t.fg_hi, bold=True)}{title}{RESET}"
    suffix = f" {suffix_ansi}" if suffix_ansi else ""
    rule_len = max(1, w - display_width(prefix) - display_width(suffix) - 1)
    return truncate_visible(f"{prefix} {t.c(t.rule)}{'─' * rule_len}{RESET}{suffix}", w)


def _progress_rule(result: TestResult, config: TestConfig, phase: str, w: int, t: Theme) -> str:
    frac = 0.0
    col = t.rule
    if phase == "meta":
        frac = 0.10
        col = t.warn
    elif phase == "ping":
        target = max(1, config.effective_ping_count())
        frac = min(1.0, len(result.idle_latency.samples_ms) / target)
        col = t.warn
    elif phase == "download":
        target_dur = max(0.5, config.effective_duration())
        frac = min(1.0, result.download_duration_s / target_dur)
        col = t.download
    elif phase == "upload":
        target_dur = max(0.5, config.effective_duration())
        frac = min(1.0, result.upload_duration_s / target_dur)
        col = t.upload
    else:
        return f"{t.c(t.rule)}{'─' * w}{RESET}"

    fill = max(0, min(w, int(round(w * frac))))
    if fill == 0:
        return f"{t.c(t.rule)}{'─' * w}{RESET}"
    return f"{t.c(col)}{'━' * fill}{RESET}{t.c(t.rule)}{'─' * (w - fill)}{RESET}"


def _pick_chart_series(
    sys_snap: SystemSnapshot,
    speed_res: TestResult,
    phase: str,
    graph_mode: str,
    t: Theme,
) -> tuple[str, list[float], list[float], float | None, float, str, str, str]:
    mode = graph_mode
    if mode == "auto":
        has_wave = bool(speed_res.download_series or speed_res.upload_series)
        if phase in ("download", "upload") or has_wave:
            mode = "speed"
        else:
            mode = "sys"

    if mode == "speed":
        peak_all = max(speed_res.download_peak_mbps, speed_res.upload_peak_mbps, 10.0)
        legend = (
            f"{t.c(t.download)}● down{RESET}  "
            f"{t.c(t.upload)}● up{RESET}  "
            f"{t.c(t.muted)}{peak_all:.0f}M{RESET}"
        )
        return (
            "LIVE",
            speed_res.download_series,
            speed_res.upload_series,
            None,
            peak_all,
            "download",
            "upload",
            legend,
        )

    if mode == "net":
        peak_net = max(sys_snap.net_rx_history + sys_snap.net_tx_history + [1.0])
        legend = (
            f"{t.c(t.download)}● rx {format_rate_bytes(sys_snap.net_rx_bps)}{RESET}  "
            f"{t.c(t.upload)}● tx {format_rate_bytes(sys_snap.net_tx_bps)}{RESET}  "
            f"{t.c(t.muted)}{peak_net:.1f}M{RESET}"
        )
        return (
            f"NET ({sys_snap.primary_iface})",
            sys_snap.net_rx_history,
            sys_snap.net_tx_history,
            None,
            peak_net,
            "download",
            "upload",
            legend,
        )

    legend = (
        f"{t.c(t.download)}● cpu {sys_snap.cpu.total_pct:.0f}%{RESET}  "
        f"{t.c(t.upload)}● mem {sys_snap.mem.pct:.0f}%{RESET}  "
        f"{t.c(t.muted)}100%{RESET}"
    )
    return (
        "LIVE",
        sys_snap.cpu_history,
        sys_snap.mem_history,
        100.0,
        100.0,
        "download",
        "upload",
        legend,
    )


def _render_process_rows(
    sys_snap: SystemSnapshot,
    proc_sort: str,
    w: int,
    max_rows: int,
    t: Theme,
) -> list[str]:
    if max_rows <= 0:
        return []
    procs = sort_processes(sys_snap.processes, sort_by=proc_sort)[:max_rows]
    if w < 54:
        out = [pad_visible(f"{t.c(t.muted)}{'PID':>6}  {'CPU%':>5}  {'MEM%':>5}  {'COMMAND'}{RESET}", w)]
        cmd_w = max(8, w - 21)
        for p in procs:
            line = (
                f"{t.c(t.muted)}{p.pid:>6}{RESET}  "
                f"{t.c(threshold_color(p.cpu_pct, t))}{p.cpu_pct:>5.1f}{RESET}  "
                f"{t.c(threshold_color(p.mem_pct, t))}{p.mem_pct:>5.1f}{RESET}  "
                f"{t.c(t.fg_hi)}{truncate_visible(_compact_cmd(p.command), cmd_w)}{RESET}"
            )
            out.append(pad_visible(line, w))
        return out

    out = [
        pad_visible(
            f"{t.c(t.muted)}{'PID':>6}  {'USER':<8}  {'CPU%':>5}  {'MEM%':>5}  {'RSS':>8}  {'COMMAND'}{RESET}",
            w,
        )
    ]
    cmd_w = max(8, w - 38)
    for p in procs:
        cpu_col = threshold_color(p.cpu_pct, t)
        mem_col = threshold_color(p.mem_pct, t)
        cmd_trunc = truncate_visible(_compact_cmd(p.command), cmd_w)
        line = (
            f"{t.c(t.muted)}{p.pid:>6}{RESET}  "
            f"{t.c(t.fg)}{truncate_visible(p.user, 8):<8}{RESET}  "
            f"{t.c(cpu_col, bold=(p.cpu_pct >= 50.0))}{p.cpu_pct:>5.1f}{RESET}  "
            f"{t.c(mem_col)}{p.mem_pct:>5.1f}{RESET}  "
            f"{t.c(t.fg)}{format_bytes(p.rss_bytes):>8}{RESET}  "
            f"{t.c(t.fg_hi)}{cmd_trunc}{RESET}"
        )
        out.append(pad_visible(line, w))
    return out


def _render_footer(
    view: str,
    graph_mode: str,
    proc_sort: str,
    config: TestConfig,
    w: int,
    t: Theme,
    toast_msg: str,
    error_msg: str,
) -> str:
    if error_msg:
        return truncate_visible(f"{t.c(t.accent, bold=True)}error{RESET} {t.c(t.fg)}{error_msg}{RESET}", w)
    if toast_msg:
        return truncate_visible(f"{t.c(t.download, bold=True)}✓{RESET} {t.c(t.fg)}{toast_msg}{RESET}", w)
    footer = (
        f"{t.c(t.fg_hi)}s{RESET} {t.c(t.muted)}run{RESET}   "
        f"{t.c(t.fg_hi)}v{RESET} {t.c(t.muted)}{view}{RESET}   "
        f"{t.c(t.fg_hi)}g{RESET} {t.c(t.muted)}{graph_mode}{RESET}   "
        f"{t.c(t.fg_hi)}o{RESET} {t.c(t.muted)}{proc_sort}{RESET}   "
        f"{t.c(t.fg_hi)}m{RESET} {t.c(t.muted)}{config.mode}{RESET}   "
        f"{t.c(t.fg_hi)}h{RESET} {t.c(t.muted)}history{RESET}   "
        f"{t.c(t.fg_hi)}t{RESET} {t.c(t.muted)}{config.theme}{RESET}   "
        f"{t.c(t.fg_hi)}e{RESET} {t.c(t.muted)}export{RESET}   "
        f"{t.c(t.fg_hi)}q{RESET} {t.c(t.muted)}quit{RESET}"
    )
    return truncate_visible(footer, w)


def render_dashboard(
    sys_snap: SystemSnapshot,
    speed_res: TestResult,
    config: TestConfig,
    phase: str,
    cols: int,
    rows: int,
    view: str = "all",
    graph_mode: str = "auto",
    proc_sort: str = "cpu",
    interval_s: float = 1.0,
    history: list[TestResult] | None = None,
    deltas: tuple[float | None, float | None] = (None, None),
    show_history: bool = False,
    toast_msg: str = "",
    error_msg: str = "",
    clear_screen: bool = False,
) -> str:
    """Compose a frameless, resize-responsive synchronized 24-bit ANSI frame bounded to (cols, rows)."""
    t = get_theme(config.theme)
    cols = max(30, int(cols))
    rows = max(10, int(rows))
    w = _responsive_width(cols, max_w=120)
    side_pad = " " * max(0, (cols - w) // 2)

    lines: list[str] = []

    # 1. Header bar + hairline progress rule
    ghz = sys_snap.cpu.freq_mhz / 1000.0 if sys_snap.cpu.freq_mhz > 0 else 0.0
    left_hdr = (
        f"{t.c(t.accent, bold=True)}■{RESET} "
        f"{t.c(t.fg_hi, bold=True)}TURBO360{RESET} "
        f"{t.c(t.muted)}·{RESET} "
        f"{t.c(t.accent, bold=True)}力{RESET} "
        f"{t.c(t.muted)}· {sys_snap.hostname} · up {_fmt_uptime(sys_snap.uptime_s)} "
        f"· load {sys_snap.cpu.load_1m:.2f}{RESET}"
    )
    if phase in ("meta", "ping", "download", "upload"):
        phase_text, phase_attr = PHASE_LABELS.get(phase, ("RUNNING", "warn"))
        phase_col = getattr(t, phase_attr, t.warn)
        right_hdr = f"{t.c(phase_col, bold=True)}● {phase_text}{RESET}"
    else:
        right_hdr = f"{t.c(t.download, bold=True)}● LIVE {interval_s:g}s{RESET}"

    max_left_w = max(8, w - display_width(right_hdr) - 2)
    left_trimmed = truncate_visible(left_hdr, max_left_w)
    gap_hdr = max(1, w - display_width(left_trimmed) - display_width(right_hdr))
    lines.append(pad_visible(left_trimmed + (" " * gap_hdr) + right_hdr, w))
    lines.append(_progress_rule(speed_res, config, phase, w, t))

    if show_history:
        if rows >= 28:
            lines.append("")
        hist = list(reversed(history or []))[: max(2, rows - 8)]
        lines.append(_section_rule("HISTORY", w, t, f"{t.c(t.muted)}last {len(hist)} runs{RESET}"))
        lines.append(
            pad_visible(
                f"{t.c(t.muted)}{'TIME':<16}  {'MODE':<8}  {'DOWN':>9}  {'PEAK':>7}  {'UP':>9}  {'PING':>7}  {'GRADE':<5}  {'WAVE'}{RESET}",
                w,
            )
        )
        if not hist:
            lines.append(pad_visible(f"{t.c(t.muted)}No saved runs yet. Press s to run a test.{RESET}", w))
        else:
            dl_vals = [r.download_mbps for r in reversed(hist)]
            spark_full = render_sparkline(dl_vals, max_width=len(hist))
            for idx, r in enumerate(hist):
                ts = (r.timestamp or "")[:16].replace("T", " ")
                gc = _grade_color(r.grade, t)
                sp = spark_full[len(hist) - 1 - idx] if idx < len(spark_full) else " "
                lines.append(
                    pad_visible(
                        f"{t.c(t.fg)}{ts:<16}{RESET}  "
                        f"{t.c(t.muted)}{r.mode:<8}{RESET}  "
                        f"{t.c(t.download)}{r.download_mbps:>6.1f} Mb{RESET}  "
                        f"{t.c(t.muted)}{r.download_peak_mbps:>5.1f}  {RESET}"
                        f"{t.c(t.upload)}{r.upload_mbps:>6.1f} Mb{RESET}  "
                        f"{t.c(t.warn)}{r.idle_latency.median_ms:>4.1f} ms{RESET}  "
                        f"{t.c(gc, bold=True)}{r.grade:<5}{RESET}  "
                        f"{t.c(t.download)}{sp}{RESET}",
                        w,
                    )
                )
        lines.append(f"{t.c(t.rule)}{'─' * w}{RESET}")
        footer = f"{t.c(t.fg_hi)}h{RESET} {t.c(t.muted)}close{RESET}   {t.c(t.fg_hi)}s{RESET} {t.c(t.muted)}run{RESET}   {t.c(t.fg_hi)}q{RESET} {t.c(t.muted)}quit{RESET}"
        lines.append(truncate_visible(footer, w))

    elif view == "speed":
        temp_s = _fmt_temp(sys_snap.primary_temp_c, t)
        sys_bar = (
            f"{t.c(t.muted)}CPU{RESET} {t.c(threshold_color(sys_snap.cpu.total_pct, t), bold=True)}{sys_snap.cpu.total_pct:.1f}%{RESET} "
            f"{t.c(t.muted)}({ghz:.2f} GHz ·{RESET} {temp_s}{t.c(t.muted)}){RESET}   "
            f"{t.c(t.muted)}MEM{RESET} {t.c(threshold_color(sys_snap.mem.pct, t), bold=True)}{sys_snap.mem.pct:.1f}%{RESET}   "
            f"{t.c(t.muted)}NET {sys_snap.primary_iface}{RESET} {t.c(t.download)}↓{format_rate_bytes(sys_snap.net_rx_bps)}{RESET} {t.c(t.upload)}↑{format_rate_bytes(sys_snap.net_tx_bps)}{RESET}"
        )
        lines.append(pad_visible(sys_bar, w))
        if rows >= 28:
            lines.append("")

        dl_active = speed_res.download_mbps > 0 or phase in ("download", "upload", "done")
        ul_active = speed_res.upload_mbps > 0 or phase in ("upload", "done")
        dl_lbl_col = t.download if dl_active else t.muted
        ul_lbl_col = t.upload if (ul_active and not config.no_upload) else t.muted
        dl_loaded = f"{speed_res.down_loaded_latency.median_ms:.0f} ms" if _has_latency(speed_res.down_loaded_latency) else "—"
        ul_loaded = (
            f"{speed_res.up_loaded_latency.median_ms:.0f} ms"
            if _has_latency(speed_res.up_loaded_latency)
            else ("skipped" if config.no_upload else "—")
        )
        dl_delta, ul_delta = deltas
        dl_delta_txt = ""
        if dl_delta is not None and (phase == "done" or (phase == "idle" and speed_res.download_mbps > 0)):
            dl_delta_txt = f"  {t.c(t.download if dl_delta >= 0 else t.accent)}{'▲' if dl_delta >= 0 else '▼'} {dl_delta:+.1f}%{RESET}"
        ul_delta_txt = ""
        if ul_delta is not None and (phase == "done" or (phase == "idle" and speed_res.upload_mbps > 0)):
            ul_delta_txt = f"  {t.c(t.upload if ul_delta >= 0 else t.accent)}{'▲' if ul_delta >= 0 else '▼'} {ul_delta:+.1f}%{RESET}"

        if w < 64 or rows < 20:
            dl_v = f"{speed_res.download_mbps:.1f}" if dl_active else "--.-"
            ul_v = f"{speed_res.upload_mbps:.1f}" if ul_active else "--.-"
            lines.append(
                pad_visible(
                    f"{t.c(dl_lbl_col, bold=True)}↓ DOWNLOAD {dl_v} Mbps{RESET}  {t.c(t.fg_hi, bold=True)}peak {speed_res.download_peak_mbps:.1f}{RESET}  {t.c(t.muted)}{format_bytes(speed_res.download_bytes)} · load {dl_loaded}{RESET}{dl_delta_txt}",
                    w,
                )
            )
            lines.append(
                pad_visible(
                    f"{t.c(ul_lbl_col, bold=True)}↑ UPLOAD   {ul_v} Mbps{RESET}  {t.c(t.fg_hi, bold=True)}peak {speed_res.upload_peak_mbps:.1f}{RESET}  {t.c(t.muted)}{format_bytes(speed_res.upload_bytes)} · load {ul_loaded}{RESET}{ul_delta_txt}",
                    w,
                )
            )
        else:
            col_gap = 4
            col_w = (w - col_gap) // 2
            right_col_w = w - col_w - col_gap
            dl_val_str = format_speed_value(speed_res.download_mbps) if dl_active else "--.-"
            ul_val_str = format_speed_value(speed_res.upload_mbps) if ul_active else "--.-"
            d0, d1, d2 = render_big_number(dl_val_str)
            u0, u1, u2 = render_big_number(ul_val_str)
            gap_sp = " " * col_gap
            lines.append(
                pad_visible(f"{t.c(dl_lbl_col, bold=True)}↓ DOWNLOAD{RESET}", col_w)
                + gap_sp
                + pad_visible(f"{t.c(ul_lbl_col, bold=True)}↑ UPLOAD{RESET}", right_col_w)
            )
            lines.append(
                pad_visible(f"{t.c(dl_lbl_col, bold=True)}{d0}{RESET}", col_w)
                + gap_sp
                + pad_visible(f"{t.c(ul_lbl_col, bold=True)}{u0}{RESET}", right_col_w)
            )
            lines.append(
                pad_visible(f"{t.c(dl_lbl_col, bold=True)}{d1}{RESET}  {t.c(t.fg_hi, bold=True)}Mbps{RESET}", col_w)
                + gap_sp
                + pad_visible(f"{t.c(ul_lbl_col, bold=True)}{u1}{RESET}  {t.c(t.fg_hi, bold=True)}Mbps{RESET}", right_col_w)
            )
            lines.append(
                pad_visible(f"{t.c(dl_lbl_col, bold=True)}{d2}{RESET}{dl_delta_txt}", col_w)
                + gap_sp
                + pad_visible(f"{t.c(ul_lbl_col, bold=True)}{u2}{RESET}{ul_delta_txt}", right_col_w)
            )
            lines.append(
                pad_visible(
                    f"{t.c(t.fg_hi, bold=True)}peak {speed_res.download_peak_mbps:.1f} Mbps{RESET} {t.c(t.muted)}· {format_bytes(speed_res.download_bytes)} · load {dl_loaded}{RESET}",
                    col_w,
                )
                + gap_sp
                + pad_visible(
                    f"{t.c(t.fg_hi, bold=True)}peak {speed_res.upload_peak_mbps:.1f} Mbps{RESET} {t.c(t.muted)}· {format_bytes(speed_res.upload_bytes)} · load {ul_loaded}{RESET}",
                    right_col_w,
                )
            )

        has_idle = _has_latency(speed_res.idle_latency)
        idle_med = f"{speed_res.idle_latency.median_ms:.1f} ms" if has_idle else "—"
        jitter_s = f"{speed_res.idle_latency.jitter_ms:.1f} ms" if has_idle else "—"
        loss_s = f"{speed_res.idle_latency.loss_pct:.0f}%" if speed_res.idle_latency.total_probes > 0 else "—"
        bloat_s = f"+{speed_res.bufferbloat_delta_ms:.0f} ms" if speed_res.grade != "—" else "—"
        gcol = _grade_color(speed_res.grade, t)
        lines.append(f"{t.c(t.rule)}{'─' * w}{RESET}")
        lines.append(
            pad_visible(
                f"{t.c(t.muted)}PING{RESET} {t.c(t.fg_hi, bold=True)}{idle_med}{RESET}   "
                f"{t.c(t.muted)}JITTER{RESET} {t.c(t.fg)}{jitter_s}{RESET}   "
                f"{t.c(t.muted)}LOSS{RESET} {t.c(t.fg)}{loss_s}{RESET}   "
                f"{t.c(t.muted)}BLOAT{RESET} {t.c(t.fg)}{bloat_s}{RESET}   "
                f"{t.c(t.muted)}GRADE{RESET} {t.c(gcol, bold=True)}{speed_res.grade}{RESET}",
                w,
            )
        )
        badges = compute_quality_badges(
            speed_res.download_mbps,
            speed_res.upload_mbps,
            speed_res.idle_latency.median_ms,
            speed_res.idle_latency.jitter_ms,
        )
        if phase == "done" or (phase == "idle" and speed_res.download_mbps > 0):
            ready_items = [
                f"{t.c(t.download if ok else t.accent, bold=True)}{'✓' if ok else '✕'}{RESET} {t.c(t.fg if ok else t.muted)}{lbl}{RESET}"
                for lbl, ok in badges
            ]
        else:
            ready_items = [f"{t.c(t.muted)}· {lbl}{RESET}" for lbl, _ in badges]
        lines.append(pad_visible("   ".join(ready_items), w))
        lines.append(f"{t.c(t.rule)}{'─' * w}{RESET}")

        show_route = rows >= 17
        route_rows = 3 if show_route else 0
        avail_chart = rows - len(lines) - route_rows - 2
        if avail_chart >= 3:
            peak_all = max(speed_res.download_peak_mbps, speed_res.upload_peak_mbps, 10.0)
            wave_legend = f"{t.c(t.download)}● down{RESET}  {t.c(t.upload)}● up{RESET}  {t.c(t.muted)}{peak_all:.0f}M{RESET}"
            lines.append(_section_rule("LIVE", w, t, wave_legend))
            chart_h = max(3, min(12, avail_chart))
            lines.extend(
                render_braille_chart(
                    speed_res.download_series,
                    speed_res.upload_series,
                    width_cols=w,
                    height_rows=chart_h,
                    theme=t,
                    peak_hint=peak_all,
                )
            )

        if show_route and rows - len(lines) >= 4:
            lines.append(_section_rule("ROUTE", w, t))
            ip_val = speed_res.meta.ip if config.show_ip else mask_ip(speed_res.meta.ip)
            colo_lbl = f"{speed_res.meta.colo} · {speed_res.meta.colo_city}" if speed_res.meta.colo_city else speed_res.meta.colo
            loc_lbl = f"{speed_res.meta.city}, {speed_res.meta.country}" if speed_res.meta.country != "—" else speed_res.meta.city
            server_lbl = colo_lbl if speed_res.meta.colo_city else f"{colo_lbl} · {speed_res.meta.endpoint}"
            if w < 64:
                lines.append(pad_visible(f"{t.c(t.accent)}ISP{RESET} {speed_res.meta.isp} · {server_lbl}", w))
                lines.append(pad_visible(f"{t.c(t.accent)}IP {RESET} {ip_val} · {speed_res.meta.mode if hasattr(speed_res.meta, 'mode') else speed_res.mode}", w))
            else:
                half_w = (w - 4) // 2

                def kv(k: str, v: str, width_lim: int) -> str:
                    return pad_visible(f"{t.c(t.accent)}{k:<7}{RESET} {t.c(t.fg)}{v}{RESET}", width_lim)

                lines.append(
                    kv("ISP", f"{speed_res.meta.isp} ({speed_res.meta.asn})", half_w)
                    + "    "
                    + kv("SERVER", server_lbl, w - half_w - 4)
                )
                lines.append(
                    kv("IP", f"{ip_val} {t.c(t.muted)}· {loc_lbl}{RESET}", half_w)
                    + "    "
                    + kv("MODE", f"{speed_res.meta.protocol} · {speed_res.mode} · {speed_res.streams}s", w - half_w - 4)
                )
        lines.append(_render_footer(view, graph_mode, proc_sort, config, w, t, toast_msg, error_msg))

    elif view == "sys":
        bar_w = max(6, min(16, w // 6))
        lines.append(_section_rule("CPU & CORES", w, t, f"{t.c(t.muted)}{sys_snap.cpu.core_count} cores · {ghz:.2f} GHz{RESET}"))
        cpu_summary = (
            f"{t.c(t.accent)}TOTAL{RESET} {render_meter(sys_snap.cpu.total_pct, bar_w, t)} "
            f"{t.c(t.fg_hi, bold=True)}{sys_snap.cpu.total_pct:>5.1f}%{RESET}   "
            f"{t.c(t.muted)}usr{RESET} {sys_snap.cpu.user_pct:.1f}%  "
            f"{t.c(t.muted)}sys{RESET} {sys_snap.cpu.sys_pct:.1f}%  "
            f"{t.c(t.muted)}io{RESET} {sys_snap.cpu.iowait_pct:.1f}%   "
            f"{t.c(t.muted)}tasks{RESET} {sys_snap.tasks_running}/{sys_snap.tasks_total}"
        )
        lines.append(pad_visible(cpu_summary, w))

        cores = sys_snap.cpu.per_core_pct[:16]
        cols_n = 4 if w >= 92 else (2 if w >= 52 else 1)
        cell_w = (w - (cols_n - 1) * 2) // cols_n
        c_bar_w = max(4, cell_w - 11)
        for i in range(0, len(cores), cols_n):
            row_cells: list[str] = []
            for j in range(cols_n):
                if i + j < len(cores):
                    idx = i + j
                    pct = cores[idx]
                    cell = f"{t.c(t.muted)}C{idx:<2}{RESET} {render_meter(pct, c_bar_w, t)} {t.c(t.fg)}{pct:>4.0f}%{RESET}"
                    row_cells.append(pad_visible(cell, cell_w))
            if row_cells:
                lines.append("  ".join(row_cells))

        lines.append(_section_rule("MEMORY & SENSORS", w, t))
        mem_row = (
            f"{t.c(t.accent)}MEM {RESET} {render_meter(sys_snap.mem.pct, bar_w, t)} "
            f"{t.c(t.fg_hi, bold=True)}{sys_snap.mem.pct:>5.1f}%{RESET} "
            f"{t.c(t.muted)}({format_bytes(sys_snap.mem.used_bytes)}/{format_bytes(sys_snap.mem.total_bytes)}){RESET}"
        )
        swap_row = (
            f"{t.c(t.accent)}SWAP{RESET} {render_meter(sys_snap.mem.swap_pct, bar_w, t)} "
            f"{t.c(t.fg_hi, bold=True)}{sys_snap.mem.swap_pct:>5.1f}%{RESET} "
            f"{t.c(t.muted)}({format_bytes(sys_snap.mem.swap_used_bytes)}/{format_bytes(sys_snap.mem.swap_total_bytes)}){RESET}"
        )
        if w < 64:
            lines.append(pad_visible(mem_row, w))
            lines.append(pad_visible(swap_row, w))
        else:
            half_w = (w - 4) // 2
            lines.append(pad_visible(mem_row, half_w) + "    " + pad_visible(swap_row, w - half_w - 4))

        if sys_snap.temps and rows >= 18:
            temp_chips = [
                f"{t.c(t.muted)}{truncate_visible(s.label, 12)}{RESET} {_fmt_temp(s.temp_c, t)}"
                for s in sys_snap.temps[:5]
            ]
            lines.append(pad_visible("   ".join(temp_chips), w))

        if rows >= 20:
            lines.append(_section_rule("NETWORK & STORAGE", w, t))
            if_parts = [
                f"{t.c(t.fg_hi)}{n.name}{RESET} {t.c(t.download)}↓{format_rate_bytes(n.rx_bps)}{RESET} {t.c(t.upload)}↑{format_rate_bytes(n.tx_bps)}{RESET}"
                for n in sys_snap.net_ifaces[:3]
            ] or [f"{t.c(t.muted)}no interfaces{RESET}"]
            disk_parts = [
                f"{t.c(t.fg_hi)}{d.name}{RESET} R:{format_rate_bytes(d.read_bps)} W:{format_rate_bytes(d.write_bps)}"
                for d in sys_snap.disks[:2]
            ] or [f"{t.c(t.muted)}no block disks{RESET}"]
            if w < 64:
                lines.append(pad_visible("  ".join(if_parts), w))
                lines.append(pad_visible("  ".join(disk_parts), w))
            else:
                half_w = (w - 4) // 2
                lines.append(pad_visible("  ".join(if_parts), half_w) + "    " + pad_visible("  ".join(disk_parts), w - half_w - 4))

            mount_parts = [
                f"{t.c(t.accent)}{truncate_visible(m.mountpoint, 12)}{RESET} {render_meter(m.pct, 8, t)} {t.c(t.fg)}{m.pct:.0f}%{RESET} {t.c(t.muted)}({format_bytes(m.used_bytes)}/{format_bytes(m.total_bytes)}){RESET}"
                for m in sys_snap.mounts[:2]
            ]
            if mount_parts and rows >= 22:
                lines.append(pad_visible("   ".join(mount_parts), w))

        proc_header = _section_rule("TOP", w, t, f"{t.c(t.muted)}{sys_snap.tasks_running}/{sys_snap.tasks_total} tasks ({proc_sort}){RESET}")
        rem_rows = max(0, rows - len(lines) - 3)
        if rem_rows >= 1:
            lines.append(proc_header)
            lines.extend(_render_process_rows(sys_snap, proc_sort, w, rem_rows, t))

        lines.append(_render_footer(view, graph_mode, proc_sort, config, w, t, toast_msg, error_msg))

    else:
        # Ultra-minimal Responsive Combined View ("all")
        if rows >= 28:
            lines.append("")

        dl_active = speed_res.download_mbps > 0 or phase in ("download", "upload", "done")
        ul_active = speed_res.upload_mbps > 0 or phase in ("upload", "done")
        dl_col = t.download if dl_active else t.muted
        ul_col = t.upload if (ul_active and not config.no_upload) else t.muted
        dl_val = f"{speed_res.download_mbps:.1f}" if speed_res.download_mbps > 0 else "--.-"
        ul_val = f"{speed_res.upload_mbps:.1f}" if speed_res.upload_mbps > 0 else "--.-"
        dl_pk = f"{speed_res.download_peak_mbps:.1f}" if speed_res.download_peak_mbps > 0 else "--.-"
        ul_pk = f"{speed_res.upload_peak_mbps:.1f}" if speed_res.upload_peak_mbps > 0 else "--.-"

        dl_delta, ul_delta = deltas
        show_deltas = dl_delta is not None and (phase == "done" or (phase == "idle" and speed_res.download_mbps > 0))
        dl_dt = f" · {t.c(t.download if dl_delta >= 0 else t.accent)}{'▲' if dl_delta >= 0 else '▼'} {dl_delta:+.1f}%{RESET}" if (show_deltas and dl_delta is not None) else ""
        ul_dt = f" · {t.c(t.upload if ul_delta >= 0 else t.accent)}{'▲' if ul_delta >= 0 else '▼'} {ul_delta:+.1f}%{RESET}" if (show_deltas and ul_delta is not None) else ""

        dl_loaded = f"{speed_res.down_loaded_latency.median_ms:.0f} ms" if _has_latency(speed_res.down_loaded_latency) else "—"
        ul_loaded = (
            f"{speed_res.up_loaded_latency.median_ms:.0f} ms"
            if _has_latency(speed_res.up_loaded_latency)
            else ("skipped" if config.no_upload else "—")
        )

        # 1. Speedtest Hero (2-col on w >= 64, stacked 2 lines with peak on narrow w < 64)
        if w < 64:
            lines.append(
                pad_visible(
                    f"{t.c(dl_col, bold=True)}↓ DOWN {dl_val} Mbps{RESET}  {t.c(t.fg_hi, bold=True)}peak {dl_pk}{RESET}  {t.c(t.muted)}{format_bytes(speed_res.download_bytes)}{RESET}",
                    w,
                )
            )
            lines.append(
                pad_visible(
                    f"{t.c(ul_col, bold=True)}↑ UP   {ul_val} Mbps{RESET}  {t.c(t.fg_hi, bold=True)}peak {ul_pk}{RESET}  {t.c(t.muted)}{format_bytes(speed_res.upload_bytes)}{RESET}",
                    w,
                )
            )
        else:
            col_gap = 4
            col_w = (w - col_gap) // 2
            right_w = w - col_w - col_gap
            gap_sp = " " * col_gap
            lines.append(
                pad_visible(f"{t.c(dl_col, bold=True)}↓ DOWNLOAD{RESET}", col_w)
                + gap_sp
                + pad_visible(
                    f"{t.c(ul_col, bold=True)}↑ UPLOAD{RESET}"
                    + (
                        f"   {t.c(t.muted)}press s to test{RESET}"
                        if (not dl_active and phase == "idle")
                        else ""
                    ),
                    right_w,
                )
            )
            dl_hero = f"{t.c(dl_col, bold=True)}{dl_val} Mbps{RESET}   {t.c(t.fg_hi, bold=True)}peak {dl_pk}{RESET}"
            ul_hero = f"{t.c(ul_col, bold=True)}{ul_val} Mbps{RESET}   {t.c(t.fg_hi, bold=True)}peak {ul_pk}{RESET}"
            lines.append(pad_visible(dl_hero, col_w) + gap_sp + pad_visible(ul_hero, right_w))
            dl_sub = f"{t.c(t.muted)}{format_bytes(speed_res.download_bytes)} · load {dl_loaded}{RESET}{dl_dt}"
            ul_sub = f"{t.c(t.muted)}{format_bytes(speed_res.upload_bytes)} · load {ul_loaded}{RESET}{ul_dt}"
            lines.append(pad_visible(dl_sub, col_w) + gap_sp + pad_visible(ul_sub, right_w))

        # 2. Minimal Latency & Readiness Strip
        if rows >= 30:
            lines.append("")
        has_idle = _has_latency(speed_res.idle_latency)
        idle_s = f"{speed_res.idle_latency.median_ms:.1f} ms" if has_idle else "—"
        jit_s = f"{speed_res.idle_latency.jitter_ms:.1f} ms" if has_idle else "—"
        loss_s = f"{speed_res.idle_latency.loss_pct:.0f}%" if speed_res.idle_latency.total_probes > 0 else "—"
        bloat_s = f"+{speed_res.bufferbloat_delta_ms:.0f} ms" if speed_res.grade != "—" else "—"
        gcol = _grade_color(speed_res.grade, t)
        lat_line = (
            f"{t.c(t.muted)}PING{RESET} {t.c(t.fg_hi, bold=True)}{idle_s}{RESET}   "
            f"{t.c(t.muted)}JITTER{RESET} {t.c(t.fg)}{jit_s}{RESET}   "
            f"{t.c(t.muted)}LOSS{RESET} {t.c(t.fg)}{loss_s}{RESET}   "
            f"{t.c(t.muted)}BLOAT{RESET} {t.c(t.fg)}{bloat_s}{RESET}   "
            f"{t.c(t.muted)}GRADE{RESET} {t.c(gcol, bold=True)}{speed_res.grade}{RESET}"
        )
        lines.append(pad_visible(lat_line, w))

        if rows >= 15:
            badges = compute_quality_badges(
                speed_res.download_mbps,
                speed_res.upload_mbps,
                speed_res.idle_latency.median_ms,
                speed_res.idle_latency.jitter_ms,
            )
            ready_active = phase == "done" or (phase == "idle" and speed_res.download_mbps > 0)
            if ready_active:
                r_items = [
                    f"{t.c(t.download if ok else t.accent, bold=True)}{'✓' if ok else '✕'}{RESET} {t.c(t.fg if ok else t.muted)}{lbl}{RESET}"
                    for lbl, ok in badges
                ]
            else:
                r_items = [f"{t.c(t.muted)}· {lbl}{RESET}" for lbl, _ in badges]
            colo_s = f"{speed_res.meta.colo} · {speed_res.meta.colo_city}" if speed_res.meta.colo_city else speed_res.meta.colo
            route_tail = f"   {t.c(t.muted)}· {colo_s}{RESET}"
            if w >= 82 and speed_res.meta.isp and speed_res.meta.isp != "Unknown ISP":
                route_tail += f" {t.c(t.muted)}· {truncate_visible(speed_res.meta.isp, 20)}{RESET}"
            lines.append(pad_visible("   ".join(r_items) + route_tail, w))
        lines.append(f"{t.c(t.rule)}{'─' * w}{RESET}")

        # 3. Minimal 3-line Vitals Block
        if rows >= 31:
            lines.append("")
        bar_w = max(4, min(14, w // 7))
        core_sp = render_core_sparkline(sys_snap.cpu.per_core_pct, t, max_width=12) if w >= 52 else ""
        cpu_detail = f" {t.c(t.muted)}· usr {sys_snap.cpu.user_pct:.0f}% sys {sys_snap.cpu.sys_pct:.0f}%{RESET}" if w >= 80 else ""
        lines.append(
            pad_visible(
                f"{t.c(t.accent)}CPU {RESET}  {render_meter(sys_snap.cpu.total_pct, bar_w, t)}  "
                f"{t.c(t.fg_hi, bold=True)}{sys_snap.cpu.total_pct:>5.1f}%{RESET}  "
                + (f"{core_sp}  " if core_sp else "")
                + f"{t.c(t.muted)}{ghz:.2f} GHz ·{RESET} {_fmt_temp(sys_snap.primary_temp_c, t)}"
                + cpu_detail,
                w,
            )
        )

        root_mnt = next((m for m in sys_snap.mounts if m.mountpoint == "/"), sys_snap.mounts[0] if sys_snap.mounts else None)
        mnt_part = (
            f"   {t.c(t.muted)}{root_mnt.mountpoint} {root_mnt.pct:.0f}% ({format_bytes(root_mnt.used_bytes)}/{format_bytes(root_mnt.total_bytes)}){RESET}"
            if root_mnt
            else ""
        )
        lines.append(
            pad_visible(
                f"{t.c(t.accent)}MEM {RESET}  {render_meter(sys_snap.mem.pct, bar_w, t)}  "
                f"{t.c(t.fg_hi, bold=True)}{sys_snap.mem.pct:>5.1f}%{RESET}  "
                f"{t.c(t.muted)}{format_bytes(sys_snap.mem.used_bytes)}/{format_bytes(sys_snap.mem.total_bytes)} · SWAP {sys_snap.mem.swap_pct:.0f}%{RESET}"
                f"{mnt_part}",
                w,
            )
        )

        extra_dev = ""
        if sys_snap.gpu:
            g_busy = f"{sys_snap.gpu.busy_pct:.0f}%" if sys_snap.gpu.busy_pct is not None else "—"
            extra_dev += f"   {t.c(t.muted)}GPU {g_busy}{RESET}"
        if sys_snap.battery:
            extra_dev += f"   {t.c(t.muted)}BAT {sys_snap.battery.pct:.0f}%{RESET}"
        lines.append(
            pad_visible(
                f"{t.c(t.accent)}NET {RESET}  {t.c(t.fg)}{sys_snap.primary_iface:<10}{RESET} "
                f"{t.c(t.download)}↓ {format_rate_bytes(sys_snap.net_rx_bps):<9}{RESET} "
                f"{t.c(t.upload)}↑ {format_rate_bytes(sys_snap.net_tx_bps):<9}{RESET}   "
                f"{t.c(t.accent)}DISK{RESET}  "
                f"{t.c(t.fg)}R {format_rate_bytes(sys_snap.disk_read_bps):<9} W {format_rate_bytes(sys_snap.disk_write_bps)}{RESET}"
                f"{extra_dev}",
                w,
            )
        )

        # 4. Responsive Braille Chart (skipped cleanly on ultra-short < 16 row panes)
        if rows >= 16:
            if rows >= 30:
                lines.append("")
            sec_title, sa, sb, y_fixed, peak_h, ca, cb, legend = _pick_chart_series(
                sys_snap, speed_res, phase, graph_mode, t
            )
            lines.append(_section_rule(sec_title, w, t, legend))
            if rows <= 19:
                chart_h = 2
            elif rows <= 27:
                chart_h = 3
            elif rows <= 34:
                chart_h = 4
            else:
                chart_h = min(9, max(5, rows - 28))
            lines.extend(
                render_braille_chart(
                    sa,
                    sb,
                    width_cols=w,
                    height_rows=chart_h,
                    theme=t,
                    peak_hint=peak_h,
                    y_max_fixed=y_fixed,
                    color_a_attr=ca,
                    color_b_attr=cb,
                )
            )

        # 5. Responsive Top Processes List
        if rows < 26:
            cap_procs = 4
        elif rows < 34:
            cap_procs = 6
        else:
            cap_procs = min(14, max(6, rows - 26))

        rem_proc_rows = min(cap_procs, rows - len(lines) - (4 if rows >= 32 else 3))
        if rem_proc_rows >= 1:
            if rows >= 32:
                lines.append("")
            lines.append(
                _section_rule(
                    "TOP",
                    w,
                    t,
                    f"{t.c(t.muted)}{sys_snap.tasks_running}/{sys_snap.tasks_total} tasks ({proc_sort}){RESET}",
                )
            )
            lines.extend(_render_process_rows(sys_snap, proc_sort, w, rem_proc_rows, t))

        # 6. Whisper-quiet Footer
        lines.append(_render_footer(view, graph_mode, proc_sort, config, w, t, toast_msg, error_msg))

    # Strict bounding guarantees: never exceed rows vertically or cols horizontally
    if len(lines) > rows:
        lines = lines[: max(1, rows - 1)] + [lines[-1]]
    bounded_lines = [truncate_visible(ln, w) for ln in lines[:rows]]

    top_pad_n = max(0, min(1, (rows - len(bounded_lines)) // 2))
    top_pad = "\n" * top_pad_n
    body = "\n".join(side_pad + ln + "\x1b[K" for ln in bounded_lines)
    prefix = "\x1b[?2026h\x1b[2J\x1b[H" if clear_screen else "\x1b[?2026h\x1b[H"
    return prefix + top_pad + body + "\x1b[J\x1b[?2026l"


def render_simple_summary(
    sys_snap: SystemSnapshot,
    speed_res: TestResult | None = None,
    config: TestConfig | None = None,
    deltas: tuple[float | None, float | None] = (None, None),
) -> str:
    """Render minimal Ryoku summary combining system vitals and speedtest metrics."""
    cfg = config or TestConfig()
    t = get_theme(cfg.theme)
    w = 68
    ghz = sys_snap.cpu.freq_mhz / 1000.0 if sys_snap.cpu.freq_mhz > 0 else 0.0
    core_sp = render_core_sparkline(sys_snap.cpu.per_core_pct, t, max_width=12)
    root_mnt = next((m for m in sys_snap.mounts if m.mountpoint == "/"), sys_snap.mounts[0] if sys_snap.mounts else None)
    mnt_part = f" · {root_mnt.mountpoint} {root_mnt.pct:.0f}% ({format_bytes(root_mnt.used_bytes)}/{format_bytes(root_mnt.total_bytes)})" if root_mnt else ""

    out = [
        "",
        f"  {t.c(t.accent, bold=True)}■{RESET} {t.c(t.fg_hi, bold=True)}TURBO360{RESET} {t.c(t.muted)}·{RESET} {t.c(t.accent, bold=True)}力{RESET} {t.c(t.muted)}· {sys_snap.hostname} · up {_fmt_uptime(sys_snap.uptime_s)} · load {sys_snap.cpu.load_1m:.2f}{RESET}",
        f"  {t.c(t.rule)}{'─' * w}{RESET}",
        f"  {t.c(t.accent)}CPU{RESET}       {render_meter(sys_snap.cpu.total_pct, 10, t)} {t.c(threshold_color(sys_snap.cpu.total_pct, t), bold=True)}{sys_snap.cpu.total_pct:>5.1f}%{RESET}  {core_sp}  {t.c(t.muted)}{sys_snap.cpu.core_count}c @ {ghz:.2f} GHz ·{RESET} {_fmt_temp(sys_snap.primary_temp_c, t)}",
        f"  {t.c(t.accent)}MEM{RESET}       {render_meter(sys_snap.mem.pct, 10, t)} {t.c(threshold_color(sys_snap.mem.pct, t), bold=True)}{sys_snap.mem.pct:>5.1f}%{RESET}  {t.c(t.muted)}{format_bytes(sys_snap.mem.used_bytes)}/{format_bytes(sys_snap.mem.total_bytes)} · swap {sys_snap.mem.swap_pct:.0f}%{mnt_part}{RESET}",
        f"  {t.c(t.accent)}NET{RESET}       {t.c(t.fg)}{sys_snap.primary_iface:<10}{RESET} {t.c(t.download)}↓ {format_rate_bytes(sys_snap.net_rx_bps):<9}{RESET} {t.c(t.upload)}↑ {format_rate_bytes(sys_snap.net_tx_bps):<9}{RESET}  {t.c(t.accent)}DISK{RESET} {t.c(t.fg)}R {format_rate_bytes(sys_snap.disk_read_bps)} W {format_rate_bytes(sys_snap.disk_write_bps)}{RESET}",
    ]

    if sys_snap.processes:
        out.append(f"  {t.c(t.rule)}{'─' * w}{RESET}")
        out.append(f"  {t.c(t.muted)}{'PID':>6}  {'USER':<8}  {'CPU%':>5}  {'MEM%':>5}  {'RSS':>8}  {'COMMAND'}{RESET}")
        for p in sys_snap.processes[:4]:
            out.append(
                f"  {t.c(t.muted)}{p.pid:>6}{RESET}  {t.c(t.fg)}{p.user[:8]:<8}{RESET}  "
                f"{t.c(threshold_color(p.cpu_pct, t))}{p.cpu_pct:>5.1f}{RESET}  "
                f"{t.c(threshold_color(p.mem_pct, t))}{p.mem_pct:>5.1f}{RESET}  "
                f"{t.c(t.fg)}{format_bytes(p.rss_bytes):>8}{RESET}  "
                f"{t.c(t.fg_hi)}{_compact_cmd(p.command)[:30]}{RESET}"
            )

    if speed_res is not None and (speed_res.download_mbps > 0 or _has_latency(speed_res.idle_latency)):
        ip_val = speed_res.meta.ip if cfg.show_ip else mask_ip(speed_res.meta.ip)
        dl_delta, ul_delta = deltas
        dl_dt = f" ({dl_delta:+.1f}%)" if dl_delta is not None else ""
        ul_dt = f" ({ul_delta:+.1f}%)" if ul_delta is not None else ""
        gcol = _grade_color(speed_res.grade, t)
        colo_lbl = f"{speed_res.meta.colo} · {speed_res.meta.colo_city}" if speed_res.meta.colo_city else speed_res.meta.colo
        badges = compute_quality_badges(
            speed_res.download_mbps,
            speed_res.upload_mbps,
            speed_res.idle_latency.median_ms,
            speed_res.idle_latency.jitter_ms,
        )
        ready_str = "   ".join(
            f"{t.c(t.download if ok else t.accent, bold=True)}{'✓' if ok else '✕'}{RESET} {t.c(t.fg if ok else t.muted)}{lbl}{RESET}"
            for lbl, ok in badges
        )
        out.extend(
            [
                f"  {t.c(t.rule)}{'─' * w}{RESET}",
                f"  {t.c(t.accent)}↓ DOWN{RESET}    {t.c(t.download, bold=True)}{speed_res.download_mbps:>7.2f} Mbps{RESET}{t.c(t.muted)}{dl_dt:<10}{RESET} {t.c(t.fg_hi, bold=True)}peak {speed_res.download_peak_mbps:.2f} Mbps{RESET}  {t.c(t.download)}{render_sparkline(speed_res.download_series, 12)}{RESET}",
                f"  {t.c(t.accent)}↑ UP{RESET}      {t.c(t.upload, bold=True)}{speed_res.upload_mbps:>7.2f} Mbps{RESET}{t.c(t.muted)}{ul_dt:<10}{RESET} {t.c(t.fg_hi, bold=True)}peak {speed_res.upload_peak_mbps:.2f} Mbps{RESET}  {t.c(t.upload)}{render_sparkline(speed_res.upload_series, 12)}{RESET}",
                f"  {t.c(t.accent)}PING{RESET}      {t.c(t.warn, bold=True)}{speed_res.idle_latency.median_ms:>7.1f} ms{RESET}   {t.c(t.muted)}jitter {speed_res.idle_latency.jitter_ms:.1f} ms · bloat +{speed_res.bufferbloat_delta_ms:.0f} ms · {RESET}{t.c(gcol, bold=True)}{speed_res.grade}{RESET}",
                f"  {t.c(t.accent)}READY{RESET}     {ready_str}",
                f"  {t.c(t.accent)}ROUTE{RESET}     {t.c(t.fg)}{speed_res.meta.isp} ({speed_res.meta.asn}) · {ip_val} → {colo_lbl}{RESET}",
            ]
        )

    out.append("")
    return "\n".join(out)
