"""Data models for real-time Linux system telemetry."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any


@dataclass
class CpuStats:
    total_pct: float = 0.0
    user_pct: float = 0.0
    sys_pct: float = 0.0
    iowait_pct: float = 0.0
    per_core_pct: list[float] = field(default_factory=list)
    freq_mhz: float = 0.0
    core_count: int = 1
    load_1m: float = 0.0
    load_5m: float = 0.0
    load_15m: float = 0.0

    def to_dict(self) -> dict[str, Any]:
        return {
            "total_pct": round(self.total_pct, 2),
            "user_pct": round(self.user_pct, 2),
            "sys_pct": round(self.sys_pct, 2),
            "iowait_pct": round(self.iowait_pct, 2),
            "per_core_pct": [round(x, 2) for x in self.per_core_pct],
            "freq_mhz": round(self.freq_mhz, 1),
            "core_count": self.core_count,
            "load_1m": round(self.load_1m, 2),
            "load_5m": round(self.load_5m, 2),
            "load_15m": round(self.load_15m, 2),
        }


@dataclass
class MemStats:
    total_bytes: int = 0
    used_bytes: int = 0
    available_bytes: int = 0
    cached_bytes: int = 0
    pct: float = 0.0
    swap_total_bytes: int = 0
    swap_used_bytes: int = 0
    swap_pct: float = 0.0

    def to_dict(self) -> dict[str, Any]:
        return {
            "total_bytes": self.total_bytes,
            "used_bytes": self.used_bytes,
            "available_bytes": self.available_bytes,
            "cached_bytes": self.cached_bytes,
            "pct": round(self.pct, 2),
            "swap_total_bytes": self.swap_total_bytes,
            "swap_used_bytes": self.swap_used_bytes,
            "swap_pct": round(self.swap_pct, 2),
        }


@dataclass
class TempSensor:
    chip: str
    label: str
    temp_c: float
    crit_c: float | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "chip": self.chip,
            "label": self.label,
            "temp_c": round(self.temp_c, 1),
            "crit_c": round(self.crit_c, 1) if self.crit_c is not None else None,
        }


@dataclass
class NetIfaceStats:
    name: str
    rx_bps: float = 0.0
    tx_bps: float = 0.0
    rx_total: int = 0
    tx_total: int = 0
    speed_mbps: int | None = None
    is_up: bool = True

    def to_dict(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "rx_bps": round(self.rx_bps, 1),
            "tx_bps": round(self.tx_bps, 1),
            "rx_total": self.rx_total,
            "tx_total": self.tx_total,
            "speed_mbps": self.speed_mbps,
            "is_up": self.is_up,
        }


@dataclass
class DiskIOStats:
    name: str
    read_bps: float = 0.0
    write_bps: float = 0.0

    def to_dict(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "read_bps": round(self.read_bps, 1),
            "write_bps": round(self.write_bps, 1),
        }


@dataclass
class MountStats:
    mountpoint: str
    device: str
    fstype: str
    total_bytes: int
    used_bytes: int
    pct: float

    def to_dict(self) -> dict[str, Any]:
        return {
            "mountpoint": self.mountpoint,
            "device": self.device,
            "fstype": self.fstype,
            "total_bytes": self.total_bytes,
            "used_bytes": self.used_bytes,
            "pct": round(self.pct, 2),
        }


@dataclass
class ProcessInfo:
    pid: int
    user: str
    cpu_pct: float
    mem_pct: float
    rss_bytes: int
    state: str
    command: str

    def to_dict(self) -> dict[str, Any]:
        return {
            "pid": self.pid,
            "user": self.user,
            "cpu_pct": round(self.cpu_pct, 2),
            "mem_pct": round(self.mem_pct, 2),
            "rss_bytes": self.rss_bytes,
            "state": self.state,
            "command": self.command,
        }


@dataclass
class GpuStats:
    name: str
    busy_pct: float | None = None
    temp_c: float | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "busy_pct": round(self.busy_pct, 1) if self.busy_pct is not None else None,
            "temp_c": round(self.temp_c, 1) if self.temp_c is not None else None,
        }


@dataclass
class BatteryStats:
    pct: float
    status: str

    def to_dict(self) -> dict[str, Any]:
        return {
            "pct": round(self.pct, 1),
            "status": self.status,
        }


@dataclass
class SystemSnapshot:
    timestamp: str
    hostname: str = "localhost"
    kernel: str = "linux"
    uptime_s: float = 0.0
    tasks_total: int = 0
    tasks_running: int = 0
    cpu: CpuStats = field(default_factory=CpuStats)
    mem: MemStats = field(default_factory=MemStats)
    temps: list[TempSensor] = field(default_factory=list)
    primary_temp_c: float | None = None
    net_ifaces: list[NetIfaceStats] = field(default_factory=list)
    primary_iface: str = "lo"
    net_rx_bps: float = 0.0
    net_tx_bps: float = 0.0
    disks: list[DiskIOStats] = field(default_factory=list)
    disk_read_bps: float = 0.0
    disk_write_bps: float = 0.0
    mounts: list[MountStats] = field(default_factory=list)
    processes: list[ProcessInfo] = field(default_factory=list)
    gpu: GpuStats | None = None
    battery: BatteryStats | None = None
    cpu_history: list[float] = field(default_factory=list)
    mem_history: list[float] = field(default_factory=list)
    net_rx_history: list[float] = field(default_factory=list)
    net_tx_history: list[float] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return {
            "timestamp": self.timestamp,
            "hostname": self.hostname,
            "kernel": self.kernel,
            "uptime_s": round(self.uptime_s, 1),
            "tasks_total": self.tasks_total,
            "tasks_running": self.tasks_running,
            "cpu": self.cpu.to_dict(),
            "mem": self.mem.to_dict(),
            "primary_temp_c": round(self.primary_temp_c, 1) if self.primary_temp_c is not None else None,
            "temps": [t.to_dict() for t in self.temps],
            "primary_iface": self.primary_iface,
            "net_rx_bps": round(self.net_rx_bps, 1),
            "net_tx_bps": round(self.net_tx_bps, 1),
            "net_ifaces": [n.to_dict() for n in self.net_ifaces],
            "disk_read_bps": round(self.disk_read_bps, 1),
            "disk_write_bps": round(self.disk_write_bps, 1),
            "disks": [d.to_dict() for d in self.disks],
            "mounts": [m.to_dict() for m in self.mounts],
            "processes": [p.to_dict() for p in self.processes[:20]],
            "gpu": self.gpu.to_dict() if self.gpu is not None else None,
            "battery": self.battery.to_dict() if self.battery is not None else None,
            "history": {
                "cpu_pct": [round(x, 2) for x in self.cpu_history],
                "mem_pct": [round(x, 2) for x in self.mem_history],
                "net_rx_mbps": [round(x, 3) for x in self.net_rx_history],
                "net_tx_mbps": [round(x, 3) for x in self.net_tx_history],
            },
        }
