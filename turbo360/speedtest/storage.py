"""XDG speedtest history persistence and combined telemetry + speedtest export."""

from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any

from .metrics import format_bytes, format_rate_bytes, mask_ip
from .models import TestResult

MAX_HISTORY_ENTRIES = 200


def history_file_path() -> Path:
    """Return the XDG-compliant history file path for Turbo360."""
    data_home = os.environ.get("XDG_DATA_HOME") or os.path.join(Path.home(), ".local", "share")
    return Path(data_home) / "turbo360" / "history.json"


def load_history(limit: int | None = None) -> list[TestResult]:
    """Load saved runs ordered from oldest to newest."""
    path = history_file_path()
    if not path.exists():
        return []
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(raw, list):
            return []
        items = [TestResult.from_dict(item) for item in raw if isinstance(item, dict)]
        if limit is not None and limit > 0:
            return items[-limit:]
        return items
    except Exception:
        return []


def append_history(result: TestResult, show_ip: bool = False) -> list[TestResult]:
    """Append a completed run to history (capped at MAX_HISTORY_ENTRIES)."""
    path = history_file_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    existing: list[dict[str, Any]] = []
    if path.exists():
        try:
            loaded = json.loads(path.read_text(encoding="utf-8"))
            if isinstance(loaded, list):
                existing = [x for x in loaded if isinstance(x, dict)]
        except Exception:
            existing = []

    ip_fn = None if show_ip else mask_ip
    existing.append(result.to_dict(mask_ip_fn=ip_fn))
    if len(existing) > MAX_HISTORY_ENTRIES:
        existing = existing[-MAX_HISTORY_ENTRIES:]

    tmp_path = path.with_suffix(".json.tmp")
    tmp_path.write_text(json.dumps(existing, indent=2) + "\n", encoding="utf-8")
    os.replace(tmp_path, path)
    return [TestResult.from_dict(x) for x in existing]


def compute_deltas(current: TestResult, history: list[TestResult]) -> tuple[float | None, float | None]:
    """Return percentage delta vs. recent average for download and upload."""
    prior = [r for r in history if r.timestamp != current.timestamp and r.download_mbps > 0]
    if not prior:
        return None, None
    recent = prior[-5:]
    avg_dl = sum(r.download_mbps for r in recent) / len(recent)
    dl_delta = ((current.download_mbps - avg_dl) / avg_dl) * 100.0 if avg_dl > 0 else None

    ul_prior = [r.upload_mbps for r in recent if r.upload_mbps > 0]
    if ul_prior and current.upload_mbps > 0:
        avg_ul = sum(ul_prior) / len(ul_prior)
        ul_delta = ((current.upload_mbps - avg_ul) / avg_ul) * 100.0 if avg_ul > 0 else None
    else:
        ul_delta = None
    return dl_delta, ul_delta


def export_combined_report(
    sys_snap: Any,
    speed_result: TestResult | None,
    out_path: str | Path,
    show_ip: bool = False,
) -> Path:
    """Export combined live system telemetry and speedtest metrics as JSON or Markdown."""
    target = Path(out_path).expanduser()
    target.parent.mkdir(parents=True, exist_ok=True)
    ip_fn = None if show_ip else mask_ip

    if target.suffix.lower() in {".md", ".markdown"}:
        lines = [
            "# TURBO360 System & Speedtest Report",
            "",
            f"- **Timestamp:** `{sys_snap.timestamp}`",
            f"- **Host:** `{sys_snap.hostname}` (`{sys_snap.kernel}`)",
            "",
            "## System Telemetry",
            "",
            f"- **CPU:** **{sys_snap.cpu.total_pct:.1f}%** ({sys_snap.cpu.core_count} cores @ {sys_snap.cpu.freq_mhz:.0f} MHz, load `{sys_snap.cpu.load_1m:.2f} {sys_snap.cpu.load_5m:.2f} {sys_snap.cpu.load_15m:.2f}`)",
            f"- **Memory:** **{sys_snap.mem.pct:.1f}%** ({format_bytes(sys_snap.mem.used_bytes)} / {format_bytes(sys_snap.mem.total_bytes)})",
            f"- **Primary Temp:** `{f'{sys_snap.primary_temp_c:.1f} C' if sys_snap.primary_temp_c is not None else '—'}`",
            f"- **Network (`{sys_snap.primary_iface}`):** RX `{format_rate_bytes(sys_snap.net_rx_bps)}` · TX `{format_rate_bytes(sys_snap.net_tx_bps)}`",
            f"- **Disk I/O:** Read `{format_rate_bytes(sys_snap.disk_read_bps)}` · Write `{format_rate_bytes(sys_snap.disk_write_bps)}`",
            "",
        ]
        if speed_result is not None and (speed_result.download_mbps > 0 or speed_result.idle_latency.samples_ms):
            ip_display = speed_result.meta.ip if show_ip else mask_ip(speed_result.meta.ip)
            lines.extend(
                [
                    "## Speedtest",
                    "",
                    f"- **Provider:** `{speed_result.meta.provider}` (`{speed_result.meta.endpoint}`)",
                    f"- **Download:** **{speed_result.download_mbps:.2f} Mbps** (peak {speed_result.download_peak_mbps:.2f} Mbps · {format_bytes(speed_result.download_bytes)})",
                    f"- **Upload:** **{speed_result.upload_mbps:.2f} Mbps** (peak {speed_result.upload_peak_mbps:.2f} Mbps · {format_bytes(speed_result.upload_bytes)})",
                    f"- **Latency:** Idle `{speed_result.idle_latency.median_ms:.1f} ms` · Jitter `{speed_result.idle_latency.jitter_ms:.1f} ms` · Loss `{speed_result.idle_latency.loss_pct:.1f}%` · Grade **`{speed_result.grade}`** (`+{speed_result.bufferbloat_delta_ms:.1f} ms`)",
                    f"- **Route:** `{ip_display}` · {speed_result.meta.isp} ({speed_result.meta.asn}) · Colo `{speed_result.meta.colo}`",
                    "",
                ]
            )
        target.write_text("\n".join(lines), encoding="utf-8")
    else:
        payload: dict[str, Any] = {
            "system": sys_snap.to_dict(),
            "speedtest": speed_result.to_dict(mask_ip_fn=ip_fn) if speed_result is not None else None,
        }
        target.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")

    return target
