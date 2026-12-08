"""Pure metric calculations, bufferbloat grading, and IP masking helpers."""

import ipaddress
import math
import statistics
from .models import LatencyStats, SpeedSample


def compute_latency_stats(rtts_ms: list[float], total_probes: int | None = None) -> LatencyStats:
    """Compute min, median, mean, p95, consecutive-delta jitter, and probe loss %."""
    clean = [float(x) for x in rtts_ms if x >= 0 and math.isfinite(x)]
    probes = max(int(total_probes) if total_probes is not None else len(clean), len(clean))
    if not clean:
        loss = 100.0 if probes > 0 else 0.0
        return LatencyStats(samples_ms=[], total_probes=probes, loss_pct=loss)

    sorted_vals = sorted(clean)
    n = len(sorted_vals)
    p95_idx = min(n - 1, max(0, math.ceil(0.95 * n) - 1))

    diffs = [abs(clean[i] - clean[i - 1]) for i in range(1, len(clean))]
    jitter = statistics.fmean(diffs) if diffs else 0.0
    loss_pct = ((probes - len(clean)) / probes) * 100.0 if probes > 0 else 0.0

    return LatencyStats(
        samples_ms=clean,
        total_probes=probes,
        min_ms=sorted_vals[0],
        median_ms=statistics.median(sorted_vals),
        mean_ms=statistics.fmean(sorted_vals),
        p95_ms=sorted_vals[p95_idx],
        jitter_ms=jitter,
        loss_pct=max(0.0, min(100.0, loss_pct)),
    )


def compute_sustained_mbps(
    samples: list[SpeedSample], warmup_ratio: float = 0.15
) -> tuple[float, float]:
    """Compute warmup-trimmed sustained Mbps and peak instantaneous Mbps."""
    if not samples:
        return 0.0, 0.0

    peak = max((s.mbps for s in samples), default=0.0)
    if len(samples) < 4:
        avg = statistics.fmean(s.mbps for s in samples)
        return avg, peak

    max_t = max(s.elapsed_s for s in samples)
    cutoff_t = max_t * max(0.0, min(0.5, warmup_ratio))
    trimmed = [s for s in samples if s.elapsed_s >= cutoff_t]
    if len(trimmed) < 2:
        start_idx = min(len(samples) - 2, max(1, int(len(samples) * warmup_ratio)))
        trimmed = samples[start_idx:]

    first = trimmed[0]
    last = trimmed[-1]
    dt = last.elapsed_s - first.elapsed_s
    db = last.total_bytes - first.total_bytes
    if dt > 0.2 and db >= 0:
        sustained = (db * 8.0) / (dt * 1_000_000.0)
    else:
        sustained = statistics.fmean(s.mbps for s in trimmed)

    return max(0.0, sustained), max(0.0, peak)


def compute_bufferbloat_grade(
    idle_ms: float, loaded_down_ms: float | None = None, loaded_up_ms: float | None = None
) -> tuple[str, float]:
    """Grade network responsiveness under load (A+ through F) from latency delta."""
    loaded_candidates = [
        x for x in (loaded_down_ms, loaded_up_ms) if x is not None and x > 0.0
    ]
    if idle_ms <= 0.0 and not loaded_candidates:
        return "—", 0.0

    worst_loaded = max(loaded_candidates) if loaded_candidates else idle_ms
    delta = max(0.0, worst_loaded - idle_ms)

    if delta < 5.0:
        grade = "A+"
    elif delta < 15.0:
        grade = "A"
    elif delta < 30.0:
        grade = "B"
    elif delta < 60.0:
        grade = "C"
    elif delta < 120.0:
        grade = "D"
    else:
        grade = "F"

    return grade, delta


def compute_quality_badges(
    download_mbps: float, upload_mbps: float, idle_ms: float, jitter_ms: float
) -> list[tuple[str, bool]]:
    """Return suitability checks for 4K streaming, live broadcasting, gaming, and video calls."""
    streaming_4k = download_mbps >= 25.0
    live_stream = upload_mbps >= 10.0 and (jitter_ms <= 25.0 or idle_ms == 0.0)
    gaming = (
        download_mbps >= 10.0
        and upload_mbps >= 3.0
        and (idle_ms <= 65.0 or idle_ms == 0.0)
        and jitter_ms <= 20.0
    )
    video_calls = (
        download_mbps >= 5.0
        and upload_mbps >= 3.0
        and (idle_ms <= 100.0 or idle_ms == 0.0)
    )
    return [
        ("4K Stream", streaming_4k),
        ("Live Stream", live_stream),
        ("Gaming", gaming),
        ("Video Calls", video_calls),
    ]


def mask_ip(ip: str) -> str:
    """Partially mask IPv4/IPv6 addresses so screenshots stay privacy-safe."""
    raw = (ip or "").strip()
    if not raw or raw == "—":
        return "—"
    try:
        addr = ipaddress.ip_address(raw)
        if isinstance(addr, ipaddress.IPv4Address):
            parts = raw.split(".")
            return f"{parts[0]}.{parts[1]}.{parts[2]}.•••"
        exploded = addr.exploded.split(":")
        return ":".join(exploded[:2]) + ":••••:••••"
    except ValueError:
        if "." in raw:
            parts = raw.split(".")
            return ".".join(parts[:-1]) + ".•••"
        return raw


def format_bytes(num_bytes: int | float) -> str:
    """Format byte counts concisely (B / KB / MB / GB / TB)."""
    val = float(max(0.0, num_bytes))
    for unit in ("B", "KB", "MB", "GB", "TB"):
        if val < 1024.0 or unit == "TB":
            if unit == "B":
                return f"{int(val)} B"
            if unit in ("GB", "TB"):
                return f"{val:.2f} {unit}"
            return f"{val:.1f} {unit}"
        val /= 1024.0
    return f"{val:.2f} TB"


def format_rate_bytes(bytes_per_sec: float) -> str:
    """Format byte/s rates concisely (B/s, KB/s, MB/s, GB/s)."""
    val = float(max(0.0, bytes_per_sec))
    for unit in ("B/s", "KB/s", "MB/s", "GB/s"):
        if val < 1024.0 or unit == "GB/s":
            if unit == "B/s":
                return f"{int(val)} B/s"
            return f"{val:.1f} {unit}"
        val /= 1024.0
    return f"{val:.1f} GB/s"
