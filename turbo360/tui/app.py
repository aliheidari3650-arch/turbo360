"""Interactive raw-mode TUI controller with fluid resize for Turbo360."""

from __future__ import annotations

import os
import select
import shutil
import signal
import sys
import termios
import threading
import time
import tty
from typing import Callable

from ..speedtest.models import MODE_ORDER, TestConfig, TestResult
from ..speedtest.storage import append_history, compute_deltas, export_combined_report, load_history
from ..sysmon.collector import LinuxSysCollector
from .renderer import render_dashboard
from .theme import THEME_ORDER

VIEW_ORDER = ["all", "speed", "sys"]
GRAPH_ORDER = ["auto", "sys", "net", "speed"]
SORT_ORDER = ["cpu", "mem", "pid", "name"]


def _get_term_size() -> tuple[int, int]:
    try:
        ts = os.get_terminal_size(sys.stdout.fileno())
        return ts.columns, ts.lines
    except OSError:
        ts = shutil.get_terminal_size((100, 32))
        return ts.columns, ts.lines


def run_tui(
    provider_factory: Callable[[TestConfig], object],
    config: TestConfig,
    interval: float = 1.0,
    initial_view: str = "all",
    auto_speedtest: bool = False,
) -> int:
    """Launch fullscreen alternate-screen Turbo360 real-time TUI."""
    if not sys.stdin.isatty() or not sys.stdout.isatty():
        print("Interactive TUI requires a TTY. Use --simple or --json for non-interactive runs.", file=sys.stderr)
        return 2

    collector = LinuxSysCollector(history_len=60)
    collector.sample(proc_sort="cpu")
    time.sleep(0.15)
    initial_snap = collector.sample(proc_sort="cpu")

    history = load_history()
    last_result = (
        history[-1]
        if history
        else TestResult(
            timestamp=time.strftime("%Y-%m-%dT%H:%M:%S"),
            mode=config.mode,
            streams=config.effective_streams(),
        )
    )
    initial_deltas = compute_deltas(last_result, history) if history else (None, None)

    state_lock = threading.Lock()
    state = {
        "sys_snap": initial_snap,
        "phase": "idle",
        "result": last_result,
        "history": history,
        "deltas": initial_deltas,
        "view": initial_view if initial_view in VIEW_ORDER else "all",
        "graph_mode": "auto",
        "proc_sort": "cpu",
        "show_history": False,
        "toast": "",
        "error": "",
        "dirty": True,
        "resized": True,
        "running_speedtest": False,
    }

    quit_event = threading.Event()
    cancel_speed = threading.Event()
    speed_thread: threading.Thread | None = None

    def on_sigwinch(_signum, _frame) -> None:
        with state_lock:
            state["dirty"] = True
            state["resized"] = True

    old_winch = signal.signal(signal.SIGWINCH, on_sigwinch)

    def telemetry_loop() -> None:
        step = max(0.25, float(interval))
        while not quit_event.is_set():
            quit_event.wait(step)
            if quit_event.is_set():
                break
            with state_lock:
                psort = state["proc_sort"]
            snap = collector.sample(proc_sort=psort)
            with state_lock:
                state["sys_snap"] = snap
                state["dirty"] = True

    def start_speedtest() -> None:
        nonlocal speed_thread
        if speed_thread is not None and speed_thread.is_alive():
            cancel_speed.set()
            speed_thread.join(timeout=1.5)
        cancel_speed.clear()

        with state_lock:
            state["phase"] = "meta"
            state["result"] = TestResult(
                timestamp=time.strftime("%Y-%m-%dT%H:%M:%S"),
                mode=config.mode,
                streams=config.effective_streams(),
            )
            state["error"] = ""
            state["toast"] = ""
            state["running_speedtest"] = True
            state["dirty"] = True

        def worker() -> None:
            try:
                provider = provider_factory(config)

                def on_stage(stage: str, snapshot: TestResult) -> None:
                    with state_lock:
                        state["phase"] = stage
                        state["result"] = snapshot
                        state["dirty"] = True

                final_res = provider.run_full_test(config, cancel_event=cancel_speed, on_stage=on_stage)
                if cancel_speed.is_set() or quit_event.is_set():
                    with state_lock:
                        state["phase"] = "idle"
                        state["running_speedtest"] = False
                        state["dirty"] = True
                    return

                with state_lock:
                    hist = state["history"]
                    deltas = compute_deltas(final_res, hist)
                    if config.save_history:
                        hist = append_history(final_res, show_ip=config.show_ip)
                    state["history"] = hist
                    state["deltas"] = deltas
                    state["result"] = final_res
                    state["phase"] = "done"
                    state["running_speedtest"] = False
                    state["dirty"] = True
            except Exception as exc:
                with state_lock:
                    state["phase"] = "error"
                    state["error"] = str(exc)
                    state["running_speedtest"] = False
                    state["dirty"] = True

        speed_thread = threading.Thread(target=worker, daemon=True)
        speed_thread.start()

    fd = sys.stdin.fileno()
    old_tty = termios.tcgetattr(fd)

    sys.stdout.write("\x1b[?1049h\x1b[?25l\x1b[2J")
    sys.stdout.flush()

    telemetry_thread = threading.Thread(target=telemetry_loop, daemon=True)
    telemetry_thread.start()

    last_size = (0, 0)
    try:
        tty.setcbreak(fd)
        if auto_speedtest:
            start_speedtest()

        while not quit_event.is_set():
            cur_size = _get_term_size()
            with state_lock:
                if cur_size != last_size:
                    state["dirty"] = True
                    state["resized"] = True
                    last_size = cur_size
                should_draw = state["dirty"]
                if should_draw:
                    frame = render_dashboard(
                        sys_snap=state["sys_snap"],
                        speed_res=state["result"],
                        config=config,
                        phase=state["phase"],
                        cols=cur_size[0],
                        rows=cur_size[1],
                        view=state["view"],
                        graph_mode=state["graph_mode"],
                        proc_sort=state["proc_sort"],
                        interval_s=interval,
                        history=state["history"],
                        deltas=state["deltas"],
                        show_history=state["show_history"],
                        toast_msg=state["toast"],
                        error_msg=state["error"],
                        clear_screen=state["resized"],
                    )
                    state["dirty"] = False
                    state["resized"] = False
                else:
                    frame = ""

            if frame:
                sys.stdout.write(frame)
                sys.stdout.flush()

            try:
                ready, _, _ = select.select([fd], [], [], 0.05)
            except InterruptedError:
                continue
            if not ready:
                continue

            try:
                raw = os.read(fd, 8)
            except InterruptedError:
                continue
            if not raw:
                continue
            ch = raw.decode("utf-8", errors="ignore").lower()

            if "q" in ch or "\x03" in raw.decode("latin1"):
                quit_event.set()
                cancel_speed.set()
                break
            elif ch in ("s", "r"):
                with state_lock:
                    already = state["running_speedtest"]
                    state["show_history"] = False
                if already:
                    cancel_speed.set()
                    with state_lock:
                        state["toast"] = "Speedtest cancelled"
                        state["dirty"] = True
                else:
                    start_speedtest()
            elif ch == "v":
                with state_lock:
                    cur = VIEW_ORDER.index(state["view"]) if state["view"] in VIEW_ORDER else 0
                    state["view"] = VIEW_ORDER[(cur + 1) % len(VIEW_ORDER)]
                    state["show_history"] = False
                    state["resized"] = True
                    state["toast"] = ""
                    state["dirty"] = True
            elif ch in ("1", "2", "3"):
                target_v = VIEW_ORDER[int(ch) - 1]
                with state_lock:
                    state["view"] = target_v
                    state["show_history"] = False
                    state["resized"] = True
                    state["toast"] = ""
                    state["dirty"] = True
            elif ch == "g":
                with state_lock:
                    cur = GRAPH_ORDER.index(state["graph_mode"]) if state["graph_mode"] in GRAPH_ORDER else 0
                    state["graph_mode"] = GRAPH_ORDER[(cur + 1) % len(GRAPH_ORDER)]
                    state["toast"] = f"Graph: {state['graph_mode']}"
                    state["dirty"] = True
            elif ch == "o":
                with state_lock:
                    cur = SORT_ORDER.index(state["proc_sort"]) if state["proc_sort"] in SORT_ORDER else 0
                    state["proc_sort"] = SORT_ORDER[(cur + 1) % len(SORT_ORDER)]
                    state["toast"] = f"Processes sorted by {state['proc_sort']}"
                    state["dirty"] = True
            elif ch == "m":
                cur_idx = MODE_ORDER.index(config.mode) if config.mode in MODE_ORDER else 1
                config.mode = MODE_ORDER[(cur_idx + 1) % len(MODE_ORDER)]
                with state_lock:
                    state["toast"] = f"Speedtest mode: {config.mode}"
                    state["dirty"] = True
            elif ch == "t":
                cur_idx = THEME_ORDER.index(config.theme) if config.theme in THEME_ORDER else 0
                config.theme = THEME_ORDER[(cur_idx + 1) % len(THEME_ORDER)]
                with state_lock:
                    state["toast"] = f"Theme: {config.theme}"
                    state["dirty"] = True
            elif ch == "i":
                config.show_ip = not config.show_ip
                with state_lock:
                    state["toast"] = "Full IP visible" if config.show_ip else "IP masked"
                    state["dirty"] = True
            elif ch == "h":
                with state_lock:
                    state["show_history"] = not state["show_history"]
                    state["resized"] = True
                    state["toast"] = ""
                    state["dirty"] = True
            elif ch == "e":
                with state_lock:
                    snap = state["sys_snap"]
                    res = state["result"]
                stamp = time.strftime("%Y%m%d-%H%M%S")
                out = export_combined_report(
                    snap,
                    res,
                    os.path.join(os.path.expanduser("~"), f"turbo360-{stamp}.json"),
                    show_ip=config.show_ip,
                )
                with state_lock:
                    state["toast"] = f"Exported -> {out}"
                    state["dirty"] = True
            elif raw == b"\x1b":
                with state_lock:
                    if state["show_history"]:
                        state["show_history"] = False
                        state["resized"] = True
                        state["dirty"] = True
                    else:
                        quit_event.set()
                        cancel_speed.set()
                        break
    except KeyboardInterrupt:
        quit_event.set()
        cancel_speed.set()
    finally:
        quit_event.set()
        cancel_speed.set()
        if speed_thread is not None and speed_thread.is_alive():
            speed_thread.join(timeout=1.0)
        telemetry_thread.join(timeout=0.8)
        termios.tcsetattr(fd, termios.TCSADRAIN, old_tty)
        signal.signal(signal.SIGWINCH, old_winch)
        sys.stdout.write("\x1b[?25h\x1b[?1049l")
        sys.stdout.flush()

    return 0
