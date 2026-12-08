"""Unit tests for Turbo360 TUI renderer bounds across views/sizes and CLI outputs."""

import contextlib
import io
import json
import unittest

from turbo360.cli import main as cli_main
from turbo360.speedtest.models import LatencyStats, ServerMeta, TestConfig, TestResult
from turbo360.sysmon.models import CpuStats, DiskIOStats, MemStats, MountStats, NetIfaceStats, ProcessInfo, SystemSnapshot, TempSensor
from turbo360.tui.braille import render_braille_chart, render_meter
from turbo360.tui.renderer import render_dashboard, render_simple_summary
from turbo360.tui.theme import display_width, get_theme, strip_ansi


def _sample_snapshot() -> SystemSnapshot:
    return SystemSnapshot(
        timestamp="2026-12-08T16:25:00",
        hostname="ryoku-box",
        kernel="7.3.8",
        uptime_s=12345.0,
        tasks_total=320,
        tasks_running=3,
        cpu=CpuStats(24.5, 18.0, 5.5, 1.0, [20.0, 30.0, 15.0, 40.0], 3800.0, 4, 1.2, 1.1, 0.9),
        mem=MemStats(16 * 1024**3, 7 * 1024**3, 9 * 1024**3, 3 * 1024**3, 43.75, 8 * 1024**3, 512 * 1024**2, 6.25),
        temps=[TempSensor("coretemp", "Package id 0", 68.0)],
        primary_temp_c=68.0,
        net_ifaces=[NetIfaceStats("wlp87s0", 1_500_000.0, 250_000.0, 10**8, 10**7, 866, True)],
        primary_iface="wlp87s0",
        net_rx_bps=1_500_000.0,
        net_tx_bps=250_000.0,
        disks=[DiskIOStats("nvme0n1", 512_000.0, 128_000.0)],
        disk_read_bps=512_000.0,
        disk_write_bps=128_000.0,
        mounts=[MountStats("/", "/dev/nvme0n1p2", "btrfs", 500 * 1024**3, 210 * 1024**3, 42.0)],
        processes=[
            ProcessInfo(101, "turbo", 32.1, 4.5, 700 * 1024**2, "R", "python3 turbo360"),
            ProcessInfo(202, "turbo", 12.0, 2.1, 300 * 1024**2, "S", "ghostty --title pulse"),
        ],
        cpu_history=[15.0, 22.0, 24.5],
        mem_history=[43.0, 43.5, 43.75],
        net_rx_history=[8.0, 12.0, 10.5],
        net_tx_history=[1.2, 2.0, 1.8],
    )


def _sample_speed() -> TestResult:
    return TestResult(
        timestamp="2026-12-08T16:25:00",
        mode="standard",
        streams=6,
        meta=ServerMeta(colo="HAM", colo_city="Hamburg", ip="198.51.100.42", isp="TestISP", asn="AS64500"),
        idle_latency=LatencyStats(
            samples_ms=[19.0, 20.0, 21.0],
            total_probes=3,
            min_ms=19.0,
            median_ms=20.5,
            p95_ms=21.0,
            jitter_ms=1.0,
        ),
        download_mbps=342.6,
        download_peak_mbps=360.8,
        download_bytes=317_000_000,
        upload_mbps=169.8,
        upload_peak_mbps=185.0,
        upload_bytes=162_000_000,
        grade="A",
        bufferbloat_delta_ms=11.0,
        download_series=[120.0, 310.0, 342.6],
        upload_series=[80.0, 150.0, 169.8],
    )


def _visible_lines(frame: str) -> list[str]:
    clean = frame.replace("\x1b[?2026h", "").replace("\x1b[?2026l", "")
    clean = clean.replace("\x1b[H", "").replace("\x1b[J", "").replace("\x1b[K", "")
    return clean.split("\n")


class TestPulseTUI(unittest.TestCase):
    def test_braille_and_meter(self) -> None:
        t = get_theme("ryoku")
        lines = render_braille_chart([10.0, 50.0, 90.0], [20.0, 40.0, 30.0], width_cols=30, height_rows=4, theme=t, y_max_fixed=100.0)
        self.assertEqual(len(lines), 4)
        self.assertEqual(display_width(lines[0]), 30)
        meter = render_meter(50.0, 10, t)
        self.assertEqual(display_width(meter), 10)

    def test_views_and_dimensions_never_overflow(self) -> None:
        snap = _sample_snapshot()
        spd = _sample_speed()
        cfg = TestConfig()
        for cols, rows in ((44, 14), (60, 20), (80, 24), (100, 32), (140, 44), (180, 52)):
            for view in ("all", "speed", "sys"):
                for gmode in ("auto", "sys", "net", "speed"):
                    if view != "all" and gmode != "auto":
                        continue
                    frame = render_dashboard(
                        snap, spd, cfg, "done", cols, rows, view=view, graph_mode=gmode, clear_screen=True
                    )
                    self.assertIn("\x1b[2J", frame)
                    vlines = _visible_lines(frame.replace("\x1b[2J", ""))
                    self.assertLessEqual(len(vlines), rows, f"view={view} g={gmode} overflowed {cols}x{rows}")
                    for ln in vlines:
                        self.assertLessEqual(display_width(ln), cols, f"view={view} g={gmode} wider than {cols}")

            hist_frame = render_dashboard(snap, spd, cfg, "done", cols, rows, history=[spd], show_history=True)
            hlines = _visible_lines(hist_frame)
            self.assertLessEqual(len(hlines), rows)
            for ln in hlines:
                self.assertLessEqual(display_width(ln), cols)

    def test_combined_view_minimal_with_all_details(self) -> None:
        snap = _sample_snapshot()
        spd = _sample_speed()
        cfg = TestConfig()
        plain = strip_ansi(
            render_dashboard(snap, spd, cfg, "done", 120, 38, view="all", graph_mode="auto")
        )
        self.assertNotIn("│", plain)
        for expected in (
            "DOWNLOAD",
            "UPLOAD",
            "342.6",
            "peak 360.8",
            "169.8",
            "peak 185.0",
            "PING",
            "JITTER",
            "BLOAT",
            "GRADE",
            "4K Stream",
            "CPU",
            "MEM",
            "SWAP",
            "NET",
            "DISK",
            "68°C",
            "LIVE",
            "TOP",
        ):
            self.assertIn(expected, plain)

        simple_plain = strip_ansi(render_simple_summary(snap, speed_res=spd, config=cfg))
        self.assertIn("peak 360.80 Mbps", simple_plain)
        self.assertIn("peak 185.00 Mbps", simple_plain)

    def test_cli_simple_and_json(self) -> None:
        buf_simple = io.StringIO()
        with contextlib.redirect_stdout(buf_simple):
            rc = cli_main(["--simple", "--no-save"])
        self.assertEqual(rc, 0)
        self.assertIn("TURBO360", buf_simple.getvalue())
        self.assertIn("CPU", buf_simple.getvalue())

        buf_json = io.StringIO()
        with contextlib.redirect_stdout(buf_json):
            rc2 = cli_main(["--json", "--no-save"])
        self.assertEqual(rc2, 0)
        parsed = json.loads(buf_json.getvalue())
        self.assertIn("system", parsed)
        self.assertGreater(parsed["system"]["mem"]["total_bytes"], 0)


if __name__ == "__main__":
    unittest.main()
