# Turbo360 (`turbo360`)

Frameless 24-bit **Ryoku Dark** Linux terminal monitor combining **Glances-style real-time system telemetry** and **TURBO multi-stream speedtesting** with responsive terminal resizing and zero external pip dependencies.

## Features
- **Zero pip dependencies**: Pure Python 3 standard library reading `/proc`, `/sys`, and `os.statvfs` directly, plus built-in keep-alive HTTPS/HTTP speedtest workers.
- **Responsive Window Resizing**: Automatically adapts column widths, 2-column vs stacked hero layout, Braille chart height, and process row count on every resize event across small tiled panes (`44×14`), `80×24`, and ultrawide monitors.
- **3 Real-Time Views**:
  - `all` *(default)*: Minimal frameless layout showing speedtest speeds + **peak** download/upload, latency & readiness checks, compact CPU/RAM/SWAP/NET/DISK vitals, a clean 2×4 Braille curve (`auto` / `sys` / `net` / `speed`), and quiet `── TOP` processes.
  - `speed`: Full TURBO hero speedtest layout (`↓ DOWNLOAD` / `↑ UPLOAD`, ping/jitter/loss/bloat/grade, 4K/Live/Gaming/Calls checks, live Braille graph, `── ROUTE`) topped by a 1-line live system bar.
  - `sys`: Glances deep system telemetry (`── CPU & CORES` per-core bars, `── MEMORY & SENSORS`, `── NETWORK & STORAGE`, expanded `── TOP` processes).
- **Live Non-Blocking Speedtest**: Press `s` anytime to benchmark Cloudflare Anycast or custom HTTP/LibreSpeed endpoints while CPU/RAM/NIC telemetry keeps ticking smoothly.

## Quick Usage
```bash
git clone https://github.com/aliheidari3650-arch/turbo360.git
cd turbo360
./bin/turbo360              # Launch Turbo360 real-time TUI
./bin/turbo360 -s           # Launch TUI and start speedtest immediately
./bin/turbo360 --view sys   # Deep system telemetry view
./bin/turbo360 --simple -s  # One-shot system + speedtest summary
./bin/turbo360 --json -s    # Structured JSON output
```

Optional global command install:
```bash
sudo ln -sf "$PWD/bin/turbo360" /usr/local/bin/turbo360
```

## TUI Hotkeys
- `s` / `r`: Start or cancel live speedtest
- `v` (`1` / `2` / `3`): Cycle views (`all` / `speed` / `sys`)
- `g`: Switch Braille chart (`auto` / `sys` / `net` / `speed`)
- `o`: Cycle process sort (`cpu` / `mem` / `pid` / `name`)
- `m`: Switch speedtest preset (`quick` 4s / `standard` 8s / `full` 12s)
- `h`: Toggle saved speedtest history overlay
- `i`: Toggle public IP mask/full display
- `t`: Cycle color theme (`ryoku` / `jade` / `amber` / `ice`)
- `e`: Export combined JSON report to `~/turbo360-*.json`
- `q` / `Esc`: Close overlay or quit
