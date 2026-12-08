"""Unit tests for embedded speedtest metrics, storage, and offline HTTP mock."""

import http.server
import json
import os
import tempfile
import threading
import unittest
from pathlib import Path

from turbo360.speedtest.metrics import (
    compute_bufferbloat_grade,
    compute_latency_stats,
    compute_quality_badges,
    compute_sustained_mbps,
    mask_ip,
)
from turbo360.speedtest.models import LatencyStats, ServerMeta, SpeedSample, TestConfig, TestResult
from turbo360.speedtest.providers import CustomHttpProvider
from turbo360.speedtest.storage import (
    append_history,
    compute_deltas,
    export_combined_report,
    load_history,
)
from turbo360.sysmon.models import SystemSnapshot


class _MockSpeedHandler(http.server.BaseHTTPRequestHandler):
    payload = b"x" * (256 * 1024)

    def do_GET(self) -> None:
        if self.path.startswith("/meta"):
            body = json.dumps(
                {
                    "asOrganization": "MockNet",
                    "asn": 64500,
                    "clientIp": "198.51.100.42",
                    "city": "Berlin",
                    "country": "DE",
                    "colo": "BER",
                }
            ).encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
        elif self.path.startswith("/__down?bytes=0"):
            self.send_response(200)
            self.send_header("Server-Timing", "cfSpeedEdge;dur=1.5")
            self.send_header("Content-Length", "0")
            self.end_headers()
        elif self.path.startswith("/__down"):
            self.send_response(200)
            self.send_header("Content-Length", str(len(self.payload)))
            self.end_headers()
            self.wfile.write(self.payload)
        else:
            self.send_response(404)
            self.end_headers()

    def do_POST(self) -> None:
        try:
            length = int(self.headers.get("Content-Length", "0"))
            if length > 0:
                self.rfile.read(length)
            self.send_response(200)
            self.send_header("Content-Length", "2")
            self.end_headers()
            self.wfile.write(b"ok")
        except (BrokenPipeError, ConnectionResetError):
            pass

    def log_message(self, format, *args) -> None:
        return


class TestSpeedtestEngine(unittest.TestCase):
    def test_metrics_and_mask(self) -> None:
        lat = compute_latency_stats([20.0, 22.0, 24.0, 26.0], total_probes=5)
        self.assertAlmostEqual(lat.median_ms, 23.0)
        self.assertAlmostEqual(lat.loss_pct, 20.0)

        samples = [
            SpeedSample("download", 0.2, 50.0, 1_250_000),
            SpeedSample("download", 0.6, 200.0, 11_250_000),
            SpeedSample("download", 1.0, 200.0, 21_250_000),
            SpeedSample("download", 1.4, 200.0, 31_250_000),
        ]
        sustained, peak = compute_sustained_mbps(samples)
        self.assertGreater(sustained, 150.0)
        self.assertAlmostEqual(peak, 200.0)

        grade, delta = compute_bufferbloat_grade(20.0, 23.0, 24.0)
        self.assertEqual(grade, "A+")
        self.assertAlmostEqual(delta, 4.0)

        badges = dict(compute_quality_badges(100.0, 20.0, 20.0, 3.0))
        self.assertTrue(all(badges.values()))
        self.assertEqual(mask_ip("198.51.100.42"), "198.51.100.•••")

    def test_storage_and_combined_export(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            old_xdg = os.environ.get("XDG_DATA_HOME")
            os.environ["XDG_DATA_HOME"] = tmp
            try:
                r1 = TestResult("2026-12-08T10:00:00", "quick", 4, download_mbps=200.0, upload_mbps=50.0)
                r2 = TestResult(
                    "2026-12-08T10:05:00",
                    "quick",
                    4,
                    meta=ServerMeta(ip="198.51.100.42"),
                    idle_latency=LatencyStats(samples_ms=[20.0], median_ms=20.0),
                    download_mbps=220.0,
                    upload_mbps=60.0,
                    grade="A",
                )
                hist = append_history(r1, show_ip=False)
                self.assertEqual(len(hist), 1)
                loaded = load_history()
                self.assertEqual(len(loaded), 1)
                dl_d, ul_d = compute_deltas(r2, loaded)
                self.assertAlmostEqual(dl_d, 10.0)
                self.assertAlmostEqual(ul_d, 20.0)

                snap = SystemSnapshot(timestamp="2026-12-08T10:05:00", hostname="pulse-host")
                json_out = export_combined_report(snap, r2, Path(tmp) / "out.json", show_ip=False)
                data = json.loads(json_out.read_text(encoding="utf-8"))
                self.assertEqual(data["system"]["hostname"], "pulse-host")
                self.assertEqual(data["speedtest"]["meta"]["ip"], "198.51.100.•••")

                md_out = export_combined_report(snap, r2, Path(tmp) / "out.md", show_ip=False)
                self.assertIn("TURBO360 System & Speedtest Report", md_out.read_text(encoding="utf-8"))
            finally:
                if old_xdg is None:
                    os.environ.pop("XDG_DATA_HOME", None)
                else:
                    os.environ["XDG_DATA_HOME"] = old_xdg

    def test_offline_http_mock_run(self) -> None:
        server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), _MockSpeedHandler)
        th = threading.Thread(target=server.serve_forever, daemon=True)
        th.start()
        try:
            port = server.server_address[1]
            provider = CustomHttpProvider(server_url=f"http://127.0.0.1:{port}")
            cfg = TestConfig(mode="quick", duration_s=0.5, streams=2, ping_count=4, save_history=False)
            res = provider.run_full_test(cfg)
            self.assertEqual(res.meta.colo, "BER")
            self.assertGreater(res.download_mbps, 0.0)
            self.assertGreater(res.upload_mbps, 0.0)
            self.assertGreater(len(res.idle_latency.samples_ms), 0)
        finally:
            server.shutdown()
            server.server_close()


if __name__ == "__main__":
    unittest.main()
