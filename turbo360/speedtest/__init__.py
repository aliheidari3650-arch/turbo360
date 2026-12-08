"""Embedded multi-stream speedtest engine."""

from .metrics import (
    compute_bufferbloat_grade,
    compute_latency_stats,
    compute_quality_badges,
    compute_sustained_mbps,
    format_bytes,
    mask_ip,
)
from .models import MODE_ORDER, MODE_PRESETS, LatencyStats, ServerMeta, SpeedSample, TestConfig, TestResult

__all__ = [
    "MODE_ORDER",
    "MODE_PRESETS",
    "LatencyStats",
    "ServerMeta",
    "SpeedSample",
    "TestConfig",
    "TestResult",
    "compute_bufferbloat_grade",
    "compute_latency_stats",
    "compute_quality_badges",
    "compute_sustained_mbps",
    "format_bytes",
    "mask_ip",
]
