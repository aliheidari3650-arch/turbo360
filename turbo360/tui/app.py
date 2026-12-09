"""Interactive raw-mode TUI controller with lock-free SIGWINCH resize for Turbo360."""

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

    # Lock-free self-pipe wakeup: SIGWINCH must never acquire threading locks.
    winch_r, winch_w = os.pipe()
    os.set_blocking(winch_r, False)
    os.set_blocking(winch_w, False)
    resize_flag = [False]

    def on_sigwinch(_signum, _frame) -> None:
        resize_flag[0] = True
        try:
            os.write(winch_w, b"w")
        except OSError:
            pass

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
            got_winch = resize_flag[0]
            if got_winch or cur_size != last_size:
                resize_flag[0] = False
                last_size = cur_size
                size_changed = True
            else:
                size_changed = False

            snap = None
            with state_lock:
                if size_changed:
                    state["dirty"] = True
                    state["resized"] = True
                if state["dirty"]:
                    snap = (
                        state["sys_snap"],
                        state["result"],
                        state["phase"],
                        state["view"],
                        state["graph_mode"],
                        state["proc_sort"],
                        state["history"],
                        state["deltas"],
                        state["show_history"],
                        state["toast"],
                        state["error"],
                        state["resized"],
                    )
                    state["dirty"] = False
                    state["resized"] = False

            if snap is not None:
                (
                    sys_snap,
                    res,
                    phase,
                    view,
                    gmode,
                    psort,
                    hist,
                    deltas,
                    show_hist,
                    toast,
                    err,
                    clr,
                ) = snap
                frame = render_dashboard(
                    sys_snap=sys_snap,
                    speed_res=res,
                    config=config,
                    phase=phase,
                    cols=cur_size[0],
                    rows=cur_size[1],
                    view=view,
                    graph_mode=gmode,
                    proc_sort=psort,
                    interval_s=interval,
                    history=hist,
                    deltas=deltas,
                    show_history=show_hist,
                    toast_msg=toast,
                    error_msg=err,
                    clear_screen=clr,
                )
                sys.stdout.write(frame)
                sys.stdout.flush()

            try:
                ready, _, _ = select.select([fd, winch_r], [], [], 0.05)
            except InterruptedError:
                continue
            if not ready:
                continue

            if winch_r in ready:
                while True:
                    try:
                        if not os.read(winch_r, 4096):
                            break
                    except (BlockingIOError, InterruptedError, OSError):
                        break

            if fd not in ready:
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
                    snap_sys = state["sys_snap"]
                    res = state["result"]
                stamp = time.strftime("%Y%m%d-%H%M%S")
                out = export_combined_report(
                    snap_sys,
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
        for pfd in (winch_r, winch_w):
            try:
                os.close(pfd)
            except OSError:
                pass
        sys.stdout.write("\x1b[?25h\x1b[?1049l")
        sys.stdout.flush()

    return 0
