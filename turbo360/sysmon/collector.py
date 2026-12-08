"""Pure-stdlib Linux /proc and /sys real-time system telemetry collector."""

from __future__ import annotations

import os
import pwd
import re
import time
from collections import deque
from pathlib import Path

from .models import (
    BatteryStats,
    CpuStats,
    DiskIOStats,
    GpuStats,
    MemStats,
    MountStats,
    NetIfaceStats,
    ProcessInfo,
    SystemSnapshot,
    TempSensor,
)

_DISK_DEV_RE = re.compile(r"^(sd[a-z]+|nvme\d+n\d+|vd[a-z]+|hd[a-z]+|mmcblk\d+)$")
_IGNORED_FSTYPES = {
    "proc",
    "sysfs",
    "tmpfs",
    "devtmpfs",
    "devpts",
    "cgroup",
    "cgroup2",
    "pstore",
    "securityfs",
    "debugfs",
    "tracefs",
    "fusectl",
    "configfs",
    "hugetlbfs",
    "mqueue",
    "autofs",
    "bpf",
    "efivarfs",
    "binfmt_misc",
    "rpc_pipefs",
    "squashfs",
    "overlay",
    "nsfs",
    "ramfs",
}
_PREFERRED_TEMP_CHIPS = ("coretemp", "k10temp", "zenpower", "thinkpad", "acpitz")


def _read_text(path: str | Path) -> str | None:
    try:
        return Path(path).read_text(encoding="utf-8", errors="replace").strip()
    except OSError:
        return None


def parse_proc_stat(raw: str) -> dict[str, tuple[int, int, int, int, int]]:
    """Parse /proc/stat lines into {label: (user_nice, sys_irq, iowait, idle, total)}."""
    out: dict[str, tuple[int, int, int, int, int]] = {}
    for line in raw.splitlines():
        if not line.startswith("cpu"):
            continue
        parts = line.split()
        label = parts[0]
        if label != "cpu" and not label[3:].isdigit():
            continue
        vals = [int(x) for x in parts[1:9]]
        while len(vals) < 8:
            vals.append(0)
        user, nice, system, idle, iowait, irq, softirq, steal = vals[:8]
        user_t = user + nice
        sys_t = system + irq + softirq + steal
        total_t = user_t + sys_t + idle + iowait
        out[label] = (user_t, sys_t, iowait, idle, total_t)
    return out


def compute_cpu_percentages(
    prev: tuple[int, int, int, int, int] | None,
    cur: tuple[int, int, int, int, int],
) -> tuple[float, float, float, float]:
    """Compute (total_pct, user_pct, sys_pct, iowait_pct) between two /proc/stat ticks."""
    if prev is None:
        return 0.0, 0.0, 0.0, 0.0
    du = max(0, cur[0] - prev[0])
    ds = max(0, cur[1] - prev[1])
    dio = max(0, cur[2] - prev[2])
    dt = cur[4] - prev[4]
    if dt <= 0:
        return 0.0, 0.0, 0.0, 0.0
    user_p = min(100.0, (du / dt) * 100.0)
    sys_p = min(100.0, (ds / dt) * 100.0)
    iowait_p = min(100.0, (dio / dt) * 100.0)
    busy_d = max(0, dt - max(0, cur[3] - prev[3]) - dio)
    total_p = min(100.0, max(0.0, (busy_d / dt) * 100.0))
    return total_p, user_p, sys_p, iowait_p


def parse_proc_meminfo(raw: str) -> MemStats:
    """Parse /proc/meminfo text into MemStats (byte-exact)."""
    kv: dict[str, int] = {}
    for line in raw.splitlines():
        if ":" not in line:
            continue
        key, rest = line.split(":", 1)
        fields = rest.strip().split()
        if fields:
            try:
                kv[key.strip()] = int(fields[0]) * 1024
            except ValueError:
                pass

    total = kv.get("MemTotal", 0)
    avail = kv.get("MemAvailable")
    free = kv.get("MemFree", 0)
    buffers = kv.get("Buffers", 0)
    cached = kv.get("Cached", 0)
    reclaimable = kv.get("SReclaimable", 0)

    if avail is None:
        avail = free + buffers + cached
    avail = max(0, min(total, avail))
    used = max(0, total - avail)
    cached_all = cached + buffers + reclaimable
    pct = (used / total) * 100.0 if total > 0 else 0.0

    swap_total = kv.get("SwapTotal", 0)
    swap_free = kv.get("SwapFree", 0)
    swap_used = max(0, swap_total - swap_free)
    swap_pct = (swap_used / swap_total) * 100.0 if swap_total > 0 else 0.0

    return MemStats(
        total_bytes=total,
        used_bytes=used,
        available_bytes=avail,
        cached_bytes=cached_all,
        pct=pct,
        swap_total_bytes=swap_total,
        swap_used_bytes=swap_used,
        swap_pct=swap_pct,
    )


def parse_proc_net_dev(raw: str) -> dict[str, tuple[int, int]]:
    """Parse /proc/net/dev into {iface: (rx_bytes, tx_bytes)}."""
    out: dict[str, tuple[int, int]] = {}
    lines = raw.splitlines()
    for line in lines[2:]:
        if ":" not in line:
            continue
        iface, rest = line.split(":", 1)
        iface = iface.strip()
        fields = rest.split()
        if len(fields) >= 9:
            try:
                out[iface] = (int(fields[0]), int(fields[8]))
            except ValueError:
                continue
    return out


def parse_proc_diskstats(raw: str) -> dict[str, tuple[int, int]]:
    """Parse /proc/diskstats whole block devices into {dev: (read_bytes, write_bytes)}."""
    out: dict[str, tuple[int, int]] = {}
    for line in raw.splitlines():
        fields = line.split()
        if len(fields) < 10:
            continue
        dev = fields[2]
        if not _DISK_DEV_RE.match(dev):
            continue
        try:
            read_sectors = int(fields[5])
            write_sectors = int(fields[9])
            out[dev] = (read_sectors * 512, write_sectors * 512)
        except ValueError:
            continue
    return out


def parse_proc_pid_stat(raw: str) -> tuple[int, str, str, int, int] | None:
    """Parse /proc/<pid>/stat safely via rfind(')') -> (pid, comm, state, cpu_ticks, rss_pages)."""
    lparen = raw.find("(")
    rparen = raw.rfind(")")
    if lparen < 0 or rparen <= lparen:
        return None
    try:
        pid = int(raw[:lparen].strip())
        comm = raw[lparen + 1 : rparen]
        after = raw[rparen + 2 :].split()
        if len(after) < 22:
            return None
        state = after[0]
        utime = int(after[11])
        stime = int(after[12])
        rss_pages = int(after[21])
        return pid, comm, state, utime + stime, rss_pages
    except (ValueError, IndexError):
        return None


def sort_processes(procs: list[ProcessInfo], sort_by: str = "cpu") -> list[ProcessInfo]:
    """Return processes sorted by 'cpu', 'mem', 'pid', or 'name'."""
    key = (sort_by or "cpu").lower()
    if key == "mem":
        return sorted(procs, key=lambda p: (-p.mem_pct, -p.rss_bytes, -p.cpu_pct, p.pid))
    if key == "pid":
        return sorted(procs, key=lambda p: p.pid)
    if key == "name":
        return sorted(procs, key=lambda p: (p.command.lower(), -p.cpu_pct, p.pid))
    return sorted(procs, key=lambda p: (-p.cpu_pct, -p.mem_pct, -p.rss_bytes, p.pid))


class LinuxSysCollector:
    """Incremental zero-dependency Linux telemetry collector using /proc and /sys."""

    def __init__(self, history_len: int = 60) -> None:
        self._history_len = max(10, history_len)
        self._cpu_hist: deque[float] = deque(maxlen=self._history_len)
        self._mem_hist: deque[float] = deque(maxlen=self._history_len)
        self._net_rx_hist: deque[float] = deque(maxlen=self._history_len)
        self._net_tx_hist: deque[float] = deque(maxlen=self._history_len)

        self._prev_time: float | None = None
        self._prev_cpu: dict[str, tuple[int, int, int, int, int]] | None = None
        self._prev_net: dict[str, tuple[int, int]] | None = None
        self._prev_disk: dict[str, tuple[int, int]] | None = None
        self._prev_proc_ticks: dict[int, int] = {}
        self._uid_cache: dict[int, str] = {}

        try:
            self._clk_tck = int(os.sysconf("SC_CLK_TCK")) or 100
        except (OSError, ValueError):
            self._clk_tck = 100
        try:
            self._page_size = int(os.sysconf("SC_PAGESIZE")) or 4096
        except (OSError, ValueError):
            self._page_size = 4096

        uname = os.uname()
        self._hostname = uname.nodename or "localhost"
        self._kernel = uname.release or "linux"

    def _username_for_uid(self, uid: int) -> str:
        cached = self._uid_cache.get(uid)
        if cached is not None:
            return cached
        try:
            name = pwd.getpwuid(uid).pw_name
        except KeyError:
            name = str(uid)
        self._uid_cache[uid] = name
        return name

    def _read_cpu_freq_mhz(self) -> float:
        freq_paths = sorted(Path("/sys/devices/system/cpu").glob("cpu[0-9]*/cpufreq/scaling_cur_freq"))
        vals: list[float] = []
        for p in freq_paths[:16]:
            raw = _read_text(p)
            if raw and raw.isdigit():
                vals.append(int(raw) / 1000.0)
        if vals:
            return sum(vals) / len(vals)

        raw_info = _read_text("/proc/cpuinfo") or ""
        mhz_vals: list[float] = []
        for line in raw_info.splitlines():
            if line.lower().startswith("cpu mhz"):
                _, _, rhs = line.partition(":")
                try:
                    mhz_vals.append(float(rhs.strip()))
                except ValueError:
                    pass
        return (sum(mhz_vals) / len(mhz_vals)) if mhz_vals else 0.0

    def _read_temps(self) -> tuple[list[TempSensor], float | None]:
        sensors: list[TempSensor] = []
        hwmon_root = Path("/sys/class/hwmon")
        if hwmon_root.exists():
            for hdir in sorted(hwmon_root.iterdir()):
                chip = _read_text(hdir / "name") or hdir.name
                for inp in sorted(hdir.glob("temp*_input")):
                    raw_val = _read_text(inp)
                    if raw_val is None:
                        continue
                    try:
                        temp_c = int(raw_val) / 1000.0
                    except ValueError:
                        continue
                    if temp_c <= 0.0 or temp_c > 150.0:
                        continue
                    prefix = inp.name[:-len("_input")]
                    label = _read_text(hdir / f"{prefix}_label") or prefix
                    crit_raw = _read_text(hdir / f"{prefix}_crit")
                    crit_c: float | None = None
                    if crit_raw:
                        try:
                            crit_c = int(crit_raw) / 1000.0
                        except ValueError:
                            crit_c = None
                    sensors.append(TempSensor(chip=chip, label=label, temp_c=temp_c, crit_c=crit_c))

        if not sensors:
            tz_root = Path("/sys/class/thermal")
            if tz_root.exists():
                for zdir in sorted(tz_root.glob("thermal_zone*")):
                    raw_val = _read_text(zdir / "temp")
                    if raw_val is None:
                        continue
                    try:
                        temp_c = int(raw_val) / 1000.0
                    except ValueError:
                        continue
                    if temp_c <= 0.0 or temp_c > 150.0:
                        continue
                    ztype = _read_text(zdir / "type") or zdir.name
                    sensors.append(TempSensor(chip=ztype, label=zdir.name, temp_c=temp_c))

        def _sensor_rank(s: TempSensor) -> tuple[int, int, str]:
            chip_l = s.chip.lower()
            chip_idx = len(_PREFERRED_TEMP_CHIPS)
            for idx, pref in enumerate(_PREFERRED_TEMP_CHIPS):
                if pref in chip_l:
                    chip_idx = idx
                    break
            lbl_l = s.label.lower()
            is_pkg = 0 if any(k in lbl_l for k in ("package", "tctl", "tdie")) else 1
            return (chip_idx, is_pkg, lbl_l)

        sensors.sort(key=_sensor_rank)
        primary: float | None = sensors[0].temp_c if sensors else None
        return sensors, primary

    def _read_mounts(self) -> list[MountStats]:
        raw = _read_text("/proc/mounts") or ""
        best_by_key: dict[tuple[str, int], MountStats] = {}
        for line in raw.splitlines():
            parts = line.split()
            if len(parts) < 3:
                continue
            dev, mnt, fstype = parts[0], parts[1], parts[2]
            if fstype in _IGNORED_FSTYPES or not dev.startswith("/dev/"):
                continue
            mnt_dec = mnt.replace("\\040", " ")
            try:
                st = os.statvfs(mnt_dec)
            except OSError:
                continue
            total = st.f_blocks * st.f_frsize
            if total <= 0:
                continue
            avail = st.f_bavail * st.f_frsize
            used = max(0, total - (st.f_bfree * st.f_frsize))
            denom = used + avail
            pct = (used / denom) * 100.0 if denom > 0 else (used / total) * 100.0
            key = (dev, total)
            cand = MountStats(
                mountpoint=mnt_dec,
                device=dev,
                fstype=fstype,
                total_bytes=total,
                used_bytes=used,
                pct=min(100.0, max(0.0, pct)),
            )
            prev = best_by_key.get(key)
            if prev is None or len(cand.mountpoint) < len(prev.mountpoint):
                best_by_key[key] = cand

        mounts = list(best_by_key.values())
        mounts.sort(key=lambda m: (0 if m.mountpoint == "/" else 1, len(m.mountpoint), m.mountpoint))
        return mounts

    def _read_gpu(self, temps: list[TempSensor]) -> GpuStats | None:
        for card in sorted(Path("/sys/class/drm").glob("card[0-9]*")):
            dev_dir = card / "device"
            busy_raw = _read_text(dev_dir / "gpu_busy_percent")
            if busy_raw is not None:
                try:
                    busy = float(busy_raw)
                    gpu_temps = [s.temp_c for s in temps if "amdgpu" in s.chip.lower() or "gpu" in s.chip.lower() or "edge" in s.label.lower()]
                    return GpuStats(name=card.name, busy_pct=busy, temp_c=gpu_temps[0] if gpu_temps else None)
                except ValueError:
                    pass
        return None

    def _read_battery(self) -> BatteryStats | None:
        ps_root = Path("/sys/class/power_supply")
        if not ps_root.exists():
            return None
        for bat in sorted(ps_root.glob("BAT*")):
            cap = _read_text(bat / "capacity")
            if cap is not None:
                try:
                    pct = float(cap)
                    status = _read_text(bat / "status") or "Unknown"
                    return BatteryStats(pct=pct, status=status)
                except ValueError:
                    pass
        return None

    def _collect_processes(
        self, dt: float, mem_total_bytes: int, sort_by: str
    ) -> tuple[list[ProcessInfo], dict[int, int], int, int]:
        proc_dir = Path("/proc")
        raw_list: list[tuple[int, int, str, str, int, float, int]] = []
        new_ticks: dict[int, int] = {}
        total_tasks = 0
        running_tasks = 0

        try:
            entries = os.listdir(proc_dir)
        except OSError:
            return [], {}, 0, 0

        for name in entries:
            if not name.isdigit():
                continue
            pid = int(name)
            pdir = proc_dir / name
            raw_stat = _read_text(pdir / "stat")
            if not raw_stat:
                continue
            parsed = parse_proc_pid_stat(raw_stat)
            if parsed is None:
                continue
            _, comm, state, ticks, rss_pages = parsed
            total_tasks += 1
            if state == "R":
                running_tasks += 1
            new_ticks[pid] = ticks

            prev_t = self._prev_proc_ticks.get(pid)
            if prev_t is not None and dt > 0:
                cpu_pct = max(0.0, ((ticks - prev_t) / (dt * self._clk_tck)) * 100.0)
            else:
                cpu_pct = 0.0

            rss_bytes = max(0, rss_pages * self._page_size)
            try:
                uid = os.stat(pdir).st_uid
            except OSError:
                uid = -1
            raw_list.append((pid, uid, comm, state, rss_bytes, cpu_pct, ticks))

        mem_denom = max(1, mem_total_bytes)
        interim: list[tuple[int, int, str, str, int, float, float]] = [
            (pid, uid, comm, state, rss_b, cpu_p, (rss_b / mem_denom) * 100.0)
            for pid, uid, comm, state, rss_b, cpu_p, _ in raw_list
        ]

        # Pre-sort before reading /proc/<pid>/cmdline so we only inspect top entries
        key_l = (sort_by or "cpu").lower()
        if key_l == "mem":
            interim.sort(key=lambda x: (-x[6], -x[4], -x[5], x[0]))
        elif key_l == "pid":
            interim.sort(key=lambda x: x[0])
        elif key_l == "name":
            interim.sort(key=lambda x: (x[2].lower(), -x[5], x[0]))
        else:
            interim.sort(key=lambda x: (-x[5], -x[6], -x[4], x[0]))

        procs: list[ProcessInfo] = []
        for pid, uid, comm, state, rss_b, cpu_p, mem_p in interim[:30]:
            cmd = comm
            try:
                raw_cmd = Path(f"/proc/{pid}/cmdline").read_bytes()
                if raw_cmd:
                    parts = [p.decode("utf-8", errors="replace") for p in raw_cmd.split(b"\x00") if p]
                    if parts:
                        # Shorten basename of binary while preserving args
                        exe = os.path.basename(parts[0]) or parts[0]
                        cmd = " ".join([exe, *parts[1:]]) if len(parts) > 1 else exe
            except OSError:
                pass
            procs.append(
                ProcessInfo(
                    pid=pid,
                    user=self._username_for_uid(uid) if uid >= 0 else "?",
                    cpu_pct=cpu_p,
                    mem_pct=mem_p,
                    rss_bytes=rss_b,
                    state=state,
                    command=cmd,
                )
            )

        return sort_processes(procs, sort_by=sort_by), new_ticks, total_tasks, running_tasks

    def sample(self, proc_sort: str = "cpu") -> SystemSnapshot:
        """Collect one incremental system snapshot across CPU, memory, temps, net, disk, and processes."""
        now = time.monotonic()
        dt = max(0.0, now - self._prev_time) if self._prev_time is not None else 0.0

        # 1. CPU & load
        cur_cpu = parse_proc_stat(_read_text("/proc/stat") or "")
        agg_cur = cur_cpu.get("cpu", (0, 0, 0, 0, 0))
        agg_prev = self._prev_cpu.get("cpu") if self._prev_cpu else None
        total_pct, user_pct, sys_pct, iowait_pct = compute_cpu_percentages(agg_prev, agg_cur)

        per_core: list[float] = []
        core_keys = sorted((k for k in cur_cpu if k != "cpu"), key=lambda k: int(k[3:]))
        for ck in core_keys:
            cp, _, _, _ = compute_cpu_percentages(
                self._prev_cpu.get(ck) if self._prev_cpu else None, cur_cpu[ck]
            )
            per_core.append(cp)

        try:
            l1, l5, l15 = os.getloadavg()
        except OSError:
            l1 = l5 = l15 = 0.0

        cpu_stats = CpuStats(
            total_pct=total_pct,
            user_pct=user_pct,
            sys_pct=sys_pct,
            iowait_pct=iowait_pct,
            per_core_pct=per_core,
            freq_mhz=self._read_cpu_freq_mhz(),
            core_count=max(1, len(core_keys)),
            load_1m=l1,
            load_5m=l5,
            load_15m=l15,
        )

        # 2. Memory
        mem_stats = parse_proc_meminfo(_read_text("/proc/meminfo") or "")

        # 3. Uptime & temperatures
        uptime_raw = (_read_text("/proc/uptime") or "0 0").split()
        try:
            uptime_s = float(uptime_raw[0])
        except (ValueError, IndexError):
            uptime_s = 0.0
        temps, primary_temp = self._read_temps()

        # 4. Network interfaces
        cur_net = parse_proc_net_dev(_read_text("/proc/net/dev") or "")
        net_ifaces: list[NetIfaceStats] = []
        non_lo = [k for k in cur_net if k != "lo"]
        iface_names = non_lo if non_lo else list(cur_net.keys())
        for ifname in sorted(iface_names):
            rx_tot, tx_tot = cur_net[ifname]
            rx_bps = tx_bps = 0.0
            if self._prev_net and ifname in self._prev_net and dt > 0:
                prx, ptx = self._prev_net[ifname]
                rx_bps = max(0.0, (rx_tot - prx) / dt)
                tx_bps = max(0.0, (tx_tot - ptx) / dt)
            oper = (_read_text(f"/sys/class/net/{ifname}/operstate") or "unknown").lower()
            spd_raw = _read_text(f"/sys/class/net/{ifname}/speed")
            spd_mbps: int | None = None
            if spd_raw:
                try:
                    val = int(spd_raw)
                    if val > 0:
                        spd_mbps = val
                except ValueError:
                    pass
            net_ifaces.append(
                NetIfaceStats(
                    name=ifname,
                    rx_bps=rx_bps,
                    tx_bps=tx_bps,
                    rx_total=rx_tot,
                    tx_total=tx_tot,
                    speed_mbps=spd_mbps,
                    is_up=(oper == "up" or ifname == "lo"),
                )
            )

        up_ifaces = [n for n in net_ifaces if n.is_up]
        pool = up_ifaces if up_ifaces else net_ifaces
        if pool:
            primary_net = max(pool, key=lambda n: (n.rx_bps + n.tx_bps, n.rx_total + n.tx_total))
            primary_iface = primary_net.name
        else:
            primary_iface = "lo"
        total_rx_bps = sum(n.rx_bps for n in net_ifaces)
        total_tx_bps = sum(n.tx_bps for n in net_ifaces)

        # 5. Disk I/O & mounts
        cur_disk = parse_proc_diskstats(_read_text("/proc/diskstats") or "")
        disks: list[DiskIOStats] = []
        for dev in sorted(cur_disk.keys()):
            rb, wb = cur_disk[dev]
            rbps = wbps = 0.0
            if self._prev_disk and dev in self._prev_disk and dt > 0:
                pr, pw = self._prev_disk[dev]
                rbps = max(0.0, (rb - pr) / dt)
                wbps = max(0.0, (wb - pw) / dt)
            disks.append(DiskIOStats(name=dev, read_bps=rbps, write_bps=wbps))
        disk_read_bps = sum(d.read_bps for d in disks)
        disk_write_bps = sum(d.write_bps for d in disks)
        mounts = self._read_mounts()

        # 6. Processes
        procs, new_ticks, tasks_total, tasks_running = self._collect_processes(
            dt=dt, mem_total_bytes=mem_stats.total_bytes, sort_by=proc_sort
        )

        # Update incremental state & histories (record after priming sample when dt > 0)
        if self._prev_time is not None:
            self._cpu_hist.append(total_pct)
            self._mem_hist.append(mem_stats.pct)
            self._net_rx_hist.append((total_rx_bps * 8.0) / 1_000_000.0)
            self._net_tx_hist.append((total_tx_bps * 8.0) / 1_000_000.0)

        self._prev_time = now
        self._prev_cpu = cur_cpu
        self._prev_net = cur_net
        self._prev_disk = cur_disk
        self._prev_proc_ticks = new_ticks

        return SystemSnapshot(
            timestamp=time.strftime("%Y-%m-%dT%H:%M:%S"),
            hostname=self._hostname,
            kernel=self._kernel,
            uptime_s=uptime_s,
            tasks_total=tasks_total,
            tasks_running=tasks_running,
            cpu=cpu_stats,
            mem=mem_stats,
            temps=temps,
            primary_temp_c=primary_temp,
            net_ifaces=net_ifaces,
            primary_iface=primary_iface,
            net_rx_bps=total_rx_bps,
            net_tx_bps=total_tx_bps,
            disks=disks,
            disk_read_bps=disk_read_bps,
            disk_write_bps=disk_write_bps,
            mounts=mounts,
            processes=procs,
            gpu=self._read_gpu(temps),
            battery=self._read_battery(),
            cpu_history=list(self._cpu_hist),
            mem_history=list(self._mem_hist),
            net_rx_history=list(self._net_rx_hist),
            net_tx_history=list(self._net_tx_hist),
        )
