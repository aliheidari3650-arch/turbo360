"""Command-line entrypoint for Turbo360."""

from __future__ import annotations

import argparse
import json
import sys
import time
from typing import Sequence

from . import __version__
from .speedtest.metrics import mask_ip
from .speedtest.models import MODE_ORDER, TestConfig, TestResult
from .speedtest.providers import CloudflareProvider, CustomHttpProvider
from .speedtest.storage import append_history, compute_deltas, export_combined_report, load_history
from .sysmon.collector import LinuxSysCollector
from .tui.app import VIEW_ORDER, run_tui
from .tui.renderer import render_simple_summary
from .tui.theme import THEME_ORDER


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="turbo360",
        description="Turbo360: Real-time Linux telemetry + TURBO network speedtest in a frameless Ryoku TUI.",
    )
    parser.add_argument(
        "--view",
        choices=VIEW_ORDER,
        default="all",
        help="Initial TUI view: all (combined), speed (speedtest focus), sys (deep telemetry).",
    )
    parser.add_argument(
        "--interval",
        type=float,
        default=1.0,
        help="Telemetry refresh interval in seconds (default: 1.0).",
    )
    parser.add_argument(
        "-s",
        "--speedtest",
        action="store_true",
        help="Automatically start a speedtest on TUI launch, or include a speedtest in --simple / --json.",
    )
    parser.add_argument(
        "--mode",
        choices=MODE_ORDER,
        default="standard",
        help="Speedtest duration/stream preset (quick=4s, standard=8s, full=12s).",
    )
    parser.add_argument(
        "--theme",
        choices=THEME_ORDER,
        default="ryoku",
        help="24-bit TrueColor theme palette (default: ryoku).",
    )
    parser.add_argument(
        "--provider",
        choices=("cloudflare", "custom"),
        default="cloudflare",
        help="Speedtest provider backend.",
    )
    parser.add_argument("--server-url", default=None, help="Custom server base URL.")
    parser.add_argument("--download-url", default=None, help="Custom download endpoint URL.")
    parser.add_argument("--upload-url", default=None, help="Custom upload endpoint URL.")
    parser.add_argument("--ping-url", default=None, help="Custom ping endpoint URL.")
    parser.add_argument("--no-upload", action="store_true", help="Skip upload phase in speedtest.")
    parser.add_argument("--single", action="store_true", help="Force single-stream TCP/HTTPS transfer.")
    parser.add_argument("--simple", action="store_true", help="Print a clean one-shot summary and exit.")
    parser.add_argument("--json", action="store_true", help="Output structured JSON telemetry (+ speedtest with -s).")
    parser.add_argument("--export", default=None, help="Write JSON or Markdown report to PATH.")
    parser.add_argument("--show-ip", action="store_true", help="Show unmasked public IP address.")
    parser.add_argument("--no-save", action="store_true", help="Do not save completed speedtest runs to history.")
    parser.add_argument("--version", action="version", version=f"turbo360 {__version__}")
    return parser


def _make_provider(config: TestConfig):
    if config.provider == "custom" or config.server_url or config.download_url or config.upload_url:
        return CustomHttpProvider(
            server_url=config.server_url,
            download_url=config.download_url,
            upload_url=config.upload_url,
            ping_url=config.ping_url,
        )
    return CloudflareProvider()


def main(argv: Sequence[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    config = TestConfig(
        mode=args.mode,
        provider=args.provider,
        server_url=args.server_url,
        download_url=args.download_url,
        upload_url=args.upload_url,
        ping_url=args.ping_url,
        no_upload=args.no_upload,
        single=args.single,
        theme=args.theme,
        show_ip=args.show_ip,
        save_history=not args.no_save,
    )

    if args.simple or args.json or args.export:
        collector = LinuxSysCollector(history_len=60)
        collector.sample(proc_sort="cpu")
        time.sleep(0.25)
        sys_snap = collector.sample(proc_sort="cpu")

        speed_res: TestResult | None = None
        deltas: tuple[float | None, float | None] = (None, None)
        if args.speedtest:
            provider = _make_provider(config)
            if args.simple and sys.stdout.isatty():
                sys.stdout.write("Running speedtest...\r")
                sys.stdout.flush()
            history = load_history()
            speed_res = provider.run_full_test(config)
            deltas = compute_deltas(speed_res, history)
            if config.save_history:
                append_history(speed_res, show_ip=config.show_ip)

        if args.export:
            export_combined_report(sys_snap, speed_res, args.export, show_ip=config.show_ip)

        if args.json:
            ip_fn = None if config.show_ip else mask_ip
            payload = {
                "system": sys_snap.to_dict(),
                "speedtest": speed_res.to_dict(mask_ip_fn=ip_fn) if speed_res is not None else None,
            }
            print(json.dumps(payload, indent=2))
            return 0

        print(render_simple_summary(sys_snap, speed_res=speed_res, config=config, deltas=deltas))
        return 0

    return run_tui(
        provider_factory=_make_provider,
        config=config,
        interval=max(0.25, float(args.interval)),
        initial_view=args.view,
        auto_speedtest=args.speedtest,
    )
