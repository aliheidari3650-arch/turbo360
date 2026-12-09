# Turbo360 (`turbo360`)

**English** | [فارسی](README.fa.md)

**Frameless 24-bit TrueColor Linux monitor combining Glances-style real-time system telemetry and multi-stream network speedtesting in pure Python 3 — with zero external dependencies.**

![Turbo360 Main Combined Dashboard](docs/screenshots/dashboard-all.png)

---

## Visual Tour

### 1. Combined Command Center (`turbo360 -s`)
The default `all` view gives you the entire picture on one calm, borderless screen:
- **Speedtest Hero:** Sustained download & upload speeds alongside **peak download / peak upload**, total bytes transferred, loaded latency, delta vs. recent average, idle ping/jitter/loss/bufferbloat grade (`A+`–`F`), and 4 real-world readiness checks (`4K Stream`, `Live Stream`, `Gaming`, `Video Calls`).
- **System Vitals:** Real-time CPU utilization with per-core sparkline, clock frequency, hardware thermal sensor (`Package` / core temp), memory + swap + `/` mount usage, primary NIC `RX/TX` rates, disk `R/W`, and optional GPU / battery status.
- **Live Braille Curve & Top Processes:** A high-resolution `2×4` Unicode Braille graph (`auto`-switching between live download/upload waves and `CPU% + MEM%`) and a dynamic `── TOP` process table sorted by CPU, memory, PID, or name.

![Turbo360 Combined View](docs/screenshots/dashboard-all.png)

---

### 2. Speedtest Focus (`turbo360 --view speed -s`)
Designed for clean line-quality diagnostics and benchmarks. Displays medium-weight 3-row box-drawing readouts with **peak Mbps**, loaded latency under stress, full-height Braille throughput curves, and the `── ROUTE` dossier (ISP, ASN, privacy-masked IP, edge server & protocol) while keeping a 1-line live `CPU · MEM · NET` strip pinned at the top so you can spot CPU bottlenecks immediately.

![Turbo360 Speedtest Focus View](docs/screenshots/speed-focus.png)

---

### 3. Deep Glances System Telemetry (`turbo360 --view sys`)
A pure-stdlib system monitor without `pip install` bloat: per-core CPU bars (`C0..C15`), user/system/iowait breakdown, running/total tasks, RAM + Swap bars, multi-chip `/sys/class/hwmon` thermal readings, all active network interfaces, whole-disk `nvme`/`sd` throughput, filesystem mounts, and an expanded top process table.

![Turbo360 Glances System View](docs/screenshots/system-glances.png)

---

### 4. Responsive Window Resizing, Run History & 4 Themes
Drag any terminal split or resize Ghostty freely — Turbo360 uses a lock-free `SIGWINCH` self-pipe and `50 ms` dimension polling to reflow instantly between wide dual-column hero layouts and compact stacked `54×21` splits without freezing or clipping. Press `h` for saved speedtest history with sparklines, or `t` to cycle **`ryoku`**, **`jade`**, **`amber`**, and **`ice`** palettes.

![Turbo360 Responsive Split and History Overlay](docs/screenshots/responsive-and-themes.png)

---

## Use Cases & Practical Examples

### 1. Diagnosing Slow Internet vs. Local Machine Contention
Notice a laggy call or slow download? Run the live combined view while benchmarking so you can see in real time whether your **ISP/router is throttling or suffering from bufferbloat**, or whether a local process (`firefox`, `dockerd`, backup sync) is saturating CPU cores or disk I/O during the transfer.
```bash
turbo360 -s
```

### 2. Verifying 4K Streaming, Live Broadcasting & Gaming Readiness
Before starting a stream, ranked session, or cloud gaming session, check latency stability (`PING`, `JITTER`, `LOSS`, `BLOAT` delta under load, and `GRADE`) plus instant `✓`/`✕` pass indicators for `4K Stream`, `Live Stream`, `Gaming`, and `Video Calls`.
```bash
turbo360 --view speed -s --mode standard
```

### 3. Lightweight Headless / SSH Server & Tiling WM Monitor
Because Turbo360 requires zero external Python packages (`psutil` is not needed), it runs out of the box over SSH on servers, containers, or minimalist tiling window setups (`Hyprland`, `Sway`, `i3`, `Ghostty` splits) reading `/proc` and `/sys` directly at custom refresh intervals.
```bash
turbo360 --view sys --interval 0.5
```

### 4. Benchmarking Local LAN, NAS, or Self-Hosted LibreSpeed Nodes
Measure internal Gigabit / 10GbE LAN or VPN throughput cleanly using `--provider custom` against your own LibreSpeed or Cloudflare-compatible HTTP server while watching server/client NIC rates and CPU core load side by side.
```bash
turbo360 --provider custom --server-url http://192.168.1.10:8080 -s
```

### 5. Scripting, Cron Logs & Shareable Privacy-Safe Reports
Use `--simple` for clean terminal printouts, `--json` for structured monitoring pipelines/dashboards, or `--export` to generate JSON/Markdown reports (with public IP automatically masked as `198.51.100.•••` unless `--show-ip` is passed).
```bash
turbo360 --simple -s --mode quick --no-save
turbo360 --json -s --export ~/reports/pulse-check.json
```

---

## Installation & Quick Start

Requires **Linux** + **Python 3.10+** (no `pip` packages needed):

```bash
git clone https://github.com/aliheidari3650-arch/turbo360.git
cd turbo360
./bin/turbo360 -s
```

Install onto your `PATH` (choose user-local or system-wide):
```bash
# User-local
mkdir -p ~/.local/bin
ln -sf "$PWD/bin/turbo360" ~/.local/bin/turbo360

# Or system-wide
sudo ln -sf "$PWD/bin/turbo360" /usr/local/bin/turbo360
```

---

## Interactive TUI Hotkeys

| Key | Action |
| --- | --- |
| `s` / `r` | Start or cancel live speedtest without pausing system telemetry |
| `v` (or `1` / `2` / `3`) | Cycle views (`all` → `speed` → `sys`) or jump directly |
| `g` | Cycle Braille chart mode (`auto` → `sys` → `net` → `speed`) |
| `o` | Cycle process sort (`cpu` → `mem` → `pid` → `name`) |
| `m` | Cycle speedtest preset (`quick` 4s / `standard` 8s / `full` 12s) |
| `h` | Toggle saved speedtest history overlay |
| `i` | Toggle public IP masking (`198.51.100.•••` vs. full IP) |
| `t` | Cycle TrueColor theme (`ryoku` → `jade` → `amber` → `ice`) |
| `e` | Export combined JSON snapshot + speedtest report to `~/turbo360-*.json` |
| `q` / `Esc` | Close overlay or quit cleanly restoring terminal state |

---

## CLI Options

| Flag | Default | Description |
| --- | --- | --- |
| `--view {all,speed,sys}` | `all` | Initial TUI layout |
| `--interval FLOAT` | `1.0` | System telemetry refresh interval in seconds |
| `-s`, `--speedtest` | off | Auto-run speedtest on launch or include in `--simple`/`--json` |
| `--mode {quick,standard,full}` | `standard` | Duration/stream preset (`4s/4s`, `8s/6s`, `12s/8s`) |
| `--theme {ryoku,jade,amber,ice}` | `ryoku` | 24-bit TrueColor palette |
| `--provider {cloudflare,custom}` | `cloudflare` | Speedtest endpoint backend |
| `--server-url URL` | — | Base URL for custom HTTP / LibreSpeed server |
| `--download-url URL` | — | Explicit download test URL |
| `--upload-url URL` | — | Explicit upload test URL |
| `--ping-url URL` | — | Explicit RTT probe URL |
| `--no-upload` | off | Skip upload measurement phase |
| `--single` | off | Force single TCP/HTTPS stream |
| `--simple` | off | Print compact one-shot summary and exit |
| `--json` | off | Output structured JSON telemetry + speedtest |
| `--export PATH` | — | Save JSON or Markdown report to `PATH` |
| `--show-ip` | off | Display unmasked public IP address |
| `--no-save` | off | Do not append completed speedtest to history |
| `--version` | — | Show version and exit |

---

## How It Works
- **System Telemetry (`turbo360/sysmon/`):** Reads `/proc/stat`, `/proc/meminfo`, `/proc/net/dev`, `/proc/diskstats`, `/proc/mounts`, `/proc/<pid>/stat` (via safe `rfind(')')`), `/sys/devices/system/cpu/cpu*/cpufreq`, `/sys/class/hwmon`, and optional DRM GPU / battery sysfs nodes directly in Python. Bogus `<= 0°C` sensors are filtered automatically and Btrfs subvolume mounts are deduplicated cleanly.
- **Speedtest Engine (`turbo360/speedtest/`):** Multi-stream keep-alive HTTPS/HTTP workers with warmup-trimmed sustained Mbps, peak instantaneous Mbps, `Server-Timing`-corrected edge RTT probes, concurrent loaded latency for Bufferbloat grading (`A+`–`F`), and XDG history persisted to `~/.local/share/turbo360/history.json`.
- **Flicker-Free Resizable TUI (`turbo360/tui/`):** Renders synchronized frames (`\x1b[?2026h`) using a lock-free `SIGWINCH` wakeup pipe and dimension polling so dragging terminal corners never deadlocks or leaves artifacts.

## License
MIT — see [LICENSE](LICENSE).
