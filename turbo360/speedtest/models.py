"""Data models and mode presets for Turbo360 speedtests."""

from dataclasses import dataclass, field
from typing import Any


MODE_PRESETS: dict[str, dict[str, Any]] = {
    "quick": {
        "label": "Quick",
        "duration_s": 4.0,
        "streams": 4,
        "ping_count": 10,
    },
    "standard": {
        "label": "Standard",
        "duration_s": 8.0,
        "streams": 6,
        "ping_count": 16,
    },
    "full": {
        "label": "Full",
        "duration_s": 12.0,
        "streams": 8,
        "ping_count": 20,
    },
}

MODE_ORDER = ["quick", "standard", "full"]


@dataclass
class TestConfig:
    """Configuration controlling how a speedtest run executes and renders."""

    mode: str = "standard"
    streams: int | None = None
    duration_s: float | None = None
    ping_count: int | None = None
    provider: str = "cloudflare"
    server_url: str | None = None
    download_url: str | None = None
    upload_url: str | None = None
    ping_url: str | None = None
    no_upload: bool = False
    single: bool = False
    theme: str = "ryoku"
    show_ip: bool = False
    save_history: bool = True

    def effective_streams(self) -> int:
        if self.single:
            return 1
        if self.streams is not None and self.streams > 0:
            return self.streams
        return int(MODE_PRESETS.get(self.mode, MODE_PRESETS["standard"])["streams"])

    def effective_duration(self) -> float:
        if self.duration_s is not None and self.duration_s > 0:
            return float(self.duration_s)
        return float(MODE_PRESETS.get(self.mode, MODE_PRESETS["standard"])["duration_s"])

    def effective_ping_count(self) -> int:
        if self.ping_count is not None and self.ping_count > 0:
            return int(self.ping_count)
        return int(MODE_PRESETS.get(self.mode, MODE_PRESETS["standard"])["ping_count"])


@dataclass
class ServerMeta:
    """Metadata describing the client connection and selected speedtest endpoint."""

    provider: str = "Cloudflare"
    isp: str = "Unknown ISP"
    asn: str = "—"
    ip: str = "—"
    city: str = "—"
    country: str = "—"
    colo: str = "—"
    colo_city: str = ""
    protocol: str = "HTTPS"
    endpoint: str = "speed.cloudflare.com"

    def to_dict(self) -> dict[str, Any]:
        return {
            "provider": self.provider,
            "isp": self.isp,
            "asn": self.asn,
            "ip": self.ip,
            "city": self.city,
            "country": self.country,
            "colo": self.colo,
            "colo_city": self.colo_city,
            "protocol": self.protocol,
            "endpoint": self.endpoint,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "ServerMeta":
        return cls(**{k: data.get(k, getattr(cls, k, "")) for k in cls.__dataclass_fields__})


@dataclass
class SpeedSample:
    """A single time-series throughput observation during download or upload."""

    phase: str
    elapsed_s: float
    mbps: float
    total_bytes: int

    def to_dict(self) -> dict[str, Any]:
        return {
            "phase": self.phase,
            "elapsed_s": round(self.elapsed_s, 3),
            "mbps": round(self.mbps, 2),
            "total_bytes": self.total_bytes,
        }


@dataclass
class LatencyStats:
    """Latency distribution and stability statistics."""

    samples_ms: list[float] = field(default_factory=list)
    total_probes: int = 0
    min_ms: float = 0.0
    median_ms: float = 0.0
    mean_ms: float = 0.0
    p95_ms: float = 0.0
    jitter_ms: float = 0.0
    loss_pct: float = 0.0

    def to_dict(self) -> dict[str, Any]:
        return {
            "total_probes": self.total_probes,
            "ok_probes": len(self.samples_ms),
            "min_ms": round(self.min_ms, 2),
            "median_ms": round(self.median_ms, 2),
            "mean_ms": round(self.mean_ms, 2),
            "p95_ms": round(self.p95_ms, 2),
            "jitter_ms": round(self.jitter_ms, 2),
            "loss_pct": round(self.loss_pct, 2),
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "LatencyStats":
        return cls(
            samples_ms=[],
            total_probes=int(data.get("total_probes", 0)),
            min_ms=float(data.get("min_ms", 0.0)),
            median_ms=float(data.get("median_ms", 0.0)),
            mean_ms=float(data.get("mean_ms", 0.0)),
            p95_ms=float(data.get("p95_ms", 0.0)),
            jitter_ms=float(data.get("jitter_ms", 0.0)),
            loss_pct=float(data.get("loss_pct", 0.0)),
        )


@dataclass
class TestResult:
    """Complete snapshot of a finished or active speedtest run."""

    timestamp: str
    mode: str
    streams: int
    meta: ServerMeta = field(default_factory=ServerMeta)
    idle_latency: LatencyStats = field(default_factory=LatencyStats)
    down_loaded_latency: LatencyStats = field(default_factory=LatencyStats)
    up_loaded_latency: LatencyStats = field(default_factory=LatencyStats)
    download_mbps: float = 0.0
    download_peak_mbps: float = 0.0
    download_bytes: int = 0
    download_duration_s: float = 0.0
    upload_mbps: float = 0.0
    upload_peak_mbps: float = 0.0
    upload_bytes: int = 0
    upload_duration_s: float = 0.0
    grade: str = "—"
    bufferbloat_delta_ms: float = 0.0
    download_series: list[float] = field(default_factory=list)
    upload_series: list[float] = field(default_factory=list)

    def to_dict(self, mask_ip_fn=None) -> dict[str, Any]:
        meta_dict = self.meta.to_dict()
        if mask_ip_fn is not None:
            meta_dict["ip"] = mask_ip_fn(meta_dict.get("ip", "—"))
        return {
            "timestamp": self.timestamp,
            "mode": self.mode,
            "streams": self.streams,
            "meta": meta_dict,
            "idle_latency": self.idle_latency.to_dict(),
            "download": {
                "mbps": round(self.download_mbps, 2),
                "peak_mbps": round(self.download_peak_mbps, 2),
                "bytes": self.download_bytes,
                "duration_s": round(self.download_duration_s, 2),
                "loaded_latency": self.down_loaded_latency.to_dict(),
                "series_mbps": [round(x, 2) for x in self.download_series],
            },
            "upload": {
                "mbps": round(self.upload_mbps, 2),
                "peak_mbps": round(self.upload_peak_mbps, 2),
                "bytes": self.upload_bytes,
                "duration_s": round(self.upload_duration_s, 2),
                "loaded_latency": self.up_loaded_latency.to_dict(),
                "series_mbps": [round(x, 2) for x in self.upload_series],
            },
            "grade": self.grade,
            "bufferbloat_delta_ms": round(self.bufferbloat_delta_ms, 2),
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "TestResult":
        dl = data.get("download", {})
        ul = data.get("upload", {})
        return cls(
            timestamp=str(data.get("timestamp", "")),
            mode=str(data.get("mode", "standard")),
            streams=int(data.get("streams", 6)),
            meta=ServerMeta.from_dict(data.get("meta", {})),
            idle_latency=LatencyStats.from_dict(data.get("idle_latency", {})),
            down_loaded_latency=LatencyStats.from_dict(dl.get("loaded_latency", {})),
            up_loaded_latency=LatencyStats.from_dict(ul.get("loaded_latency", {})),
            download_mbps=float(dl.get("mbps", 0.0)),
            download_peak_mbps=float(dl.get("peak_mbps", 0.0)),
            download_bytes=int(dl.get("bytes", 0)),
            download_duration_s=float(dl.get("duration_s", 0.0)),
            upload_mbps=float(ul.get("mbps", 0.0)),
            upload_peak_mbps=float(ul.get("peak_mbps", 0.0)),
            upload_bytes=int(ul.get("bytes", 0)),
            upload_duration_s=float(ul.get("duration_s", 0.0)),
            grade=str(data.get("grade", "—")),
            bufferbloat_delta_ms=float(data.get("bufferbloat_delta_ms", 0.0)),
            download_series=[float(x) for x in dl.get("series_mbps", [])],
            upload_series=[float(x) for x in ul.get("series_mbps", [])],
        )
