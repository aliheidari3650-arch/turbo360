"""Shared keep-alive HTTP/HTTPS transport and parallel speedtest workers."""

from __future__ import annotations

import http.client
import os
import re
import ssl
import threading
import time
import urllib.parse
from dataclasses import dataclass
from typing import Callable

from ..metrics import compute_bufferbloat_grade, compute_latency_stats, compute_sustained_mbps
from ..models import LatencyStats, ServerMeta, SpeedSample, TestConfig, TestResult

USER_AGENT = "turbo360/1.0.0"
CHUNK_SIZE = 65_536
UPLOAD_SLICE_SIZE = 65_536
PREALLOCATED_UPLOAD_SLICE = os.urandom(UPLOAD_SLICE_SIZE)
_SERVER_TIMING_RE = re.compile(
    r"\b(?:cfSpeedEdge|cfSpeedWorker|cfRequestDuration)\s*;\s*dur\s*=\s*([0-9]+(?:\.[0-9]+)?)"
)


def _extract_server_timing_ms(headers) -> float:
    """Sum server-side processing durations (excluding cfL4 network telemetry)."""
    if headers is None:
        return 0.0
    if hasattr(headers, "get_all"):
        vals = headers.get_all("Server-Timing") or []
    else:
        raw = headers.get("Server-Timing")
        vals = [raw] if raw else []
    total = 0.0
    for header_val in vals:
        for match in _SERVER_TIMING_RE.finditer(str(header_val)):
            total += float(match.group(1))
    return total


@dataclass
class ParsedEndpoint:
    scheme: str
    host: str
    port: int
    path_prefix: str
    query: str = ""


def parse_url(url: str) -> ParsedEndpoint:
    """Parse an HTTP or HTTPS URL into host, port, path, and query parts."""
    p = urllib.parse.urlsplit(url)
    scheme = (p.scheme or "https").lower()
    host = p.hostname or ""
    if p.port is not None:
        port = p.port
    else:
        port = 443 if scheme == "https" else 80
    path = p.path or "/"
    return ParsedEndpoint(scheme=scheme, host=host, port=port, path_prefix=path, query=p.query)


def open_connection(endpoint: ParsedEndpoint, timeout: float = 8.0) -> http.client.HTTPConnection:
    """Create an HTTP or HTTPS connection for the given endpoint."""
    if endpoint.scheme == "https":
        ctx = ssl.create_default_context()
        return http.client.HTTPSConnection(endpoint.host, endpoint.port, timeout=timeout, context=ctx)
    return http.client.HTTPConnection(endpoint.host, endpoint.port, timeout=timeout)


class SafeCounter:
    """Thread-safe cumulative byte counter."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._total = 0

    def add(self, n: int) -> None:
        with self._lock:
            self._total += n

    def get(self) -> int:
        with self._lock:
            return self._total


class SpeedProvider:
    """Base speedtest backend using multi-stream keep-alive transfers."""

    name: str = "Base"

    def extra_headers(self) -> dict[str, str]:
        return {}

    def fetch_meta(self, cancel_event: threading.Event) -> ServerMeta:
        raise NotImplementedError

    def ping_endpoint(self) -> ParsedEndpoint:
        raise NotImplementedError

    def download_endpoint(self, chunk_bytes: int = 10_000_000) -> ParsedEndpoint:
        raise NotImplementedError

    def upload_endpoint(self) -> ParsedEndpoint:
        raise NotImplementedError

    def probe_once(
        self, conn: http.client.HTTPConnection | None, ep: ParsedEndpoint
    ) -> tuple[http.client.HTTPConnection | None, float]:
        """Execute a single zero-byte HTTP RTT probe, returning (conn, rtt_ms)."""
        target = ep.path_prefix + (f"?{ep.query}" if ep.query else "")
        headers = {
            "User-Agent": USER_AGENT,
            "Connection": "keep-alive",
            "Cache-Control": "no-store",
            **self.extra_headers(),
        }
        for attempt in range(2):
            try:
                if conn is None:
                    conn = open_connection(ep, timeout=5.0)
                    conn.connect()
                t0 = time.perf_counter()
                conn.request("GET", target, headers=headers)
                resp = conn.getresponse()
                t1 = time.perf_counter()
                resp.read()
                if 200 <= resp.status < 400:
                    raw_ms = (t1 - t0) * 1000.0
                    server_ms = _extract_server_timing_ms(resp.headers)
                    rtt_ms = (raw_ms - server_ms) if 0.0 < server_ms < raw_ms else raw_ms
                    return conn, rtt_ms
                conn.close()
                conn = None
            except Exception:
                if conn is not None:
                    try:
                        conn.close()
                    except Exception:
                        pass
                    conn = None
                if attempt == 1:
                    raise
        raise RuntimeError("Ping probe failed")

    def measure_idle_latency(
        self,
        count: int,
        cancel_event: threading.Event,
        on_sample: Callable[[float, int, int], None] | None = None,
    ) -> LatencyStats:
        """Run sequential warm + measured keep-alive RTT probes."""
        ep = self.ping_endpoint()
        conn: http.client.HTTPConnection | None = None
        rtts: list[float] = []
        total_sent = 0
        try:
            for _ in range(2):
                if cancel_event.is_set():
                    break
                try:
                    conn, _ = self.probe_once(conn, ep)
                except Exception:
                    pass

            for idx in range(count):
                if cancel_event.is_set():
                    break
                total_sent += 1
                try:
                    conn, ms = self.probe_once(conn, ep)
                    rtts.append(ms)
                    if on_sample is not None:
                        on_sample(ms, idx + 1, count)
                except Exception:
                    pass
                time.sleep(0.05)
        finally:
            if conn is not None:
                try:
                    conn.close()
                except Exception:
                    pass
        return compute_latency_stats(rtts, total_probes=total_sent)

    def _run_loaded_prober(
        self,
        stop_event: threading.Event,
        cancel_event: threading.Event,
        rtts_out: list[float],
        probe_count_out: list[int],
    ) -> None:
        ep = self.ping_endpoint()
        conn: http.client.HTTPConnection | None = None
        try:
            if not stop_event.is_set() and not cancel_event.is_set():
                try:
                    conn, _ = self.probe_once(conn, ep)
                except Exception:
                    pass
            while not stop_event.is_set() and not cancel_event.is_set():
                probe_count_out[0] += 1
                try:
                    conn, ms = self.probe_once(conn, ep)
                    rtts_out.append(ms)
                except Exception:
                    pass
                stop_event.wait(0.25)
        finally:
            if conn is not None:
                try:
                    conn.close()
                except Exception:
                    pass

    def measure_download(
        self,
        streams: int,
        duration_s: float,
        cancel_event: threading.Event,
        on_progress: Callable[[SpeedSample, list[float]], None] | None = None,
    ) -> tuple[list[SpeedSample], LatencyStats]:
        """Measure multi-stream download throughput and concurrent loaded latency."""
        ep = self.download_endpoint(10_000_000)
        target = ep.path_prefix + (f"?{ep.query}" if ep.query else "")
        counter = SafeCounter()
        stop_phase = threading.Event()

        loaded_rtts: list[float] = []
        loaded_count = [0]
        prober = threading.Thread(
            target=self._run_loaded_prober,
            args=(stop_phase, cancel_event, loaded_rtts, loaded_count),
            daemon=True,
        )

        def worker() -> None:
            conn: http.client.HTTPConnection | None = None
            headers = {
                "User-Agent": USER_AGENT,
                "Connection": "keep-alive",
                "Accept-Encoding": "identity",
                **self.extra_headers(),
            }
            try:
                while not stop_phase.is_set() and not cancel_event.is_set():
                    try:
                        if conn is None:
                            conn = open_connection(ep, timeout=8.0)
                            conn.connect()
                        conn.request("GET", target, headers=headers)
                        resp = conn.getresponse()
                        if resp.status >= 400:
                            resp.read()
                            conn.close()
                            conn = None
                            time.sleep(0.05)
                            continue
                        while not stop_phase.is_set() and not cancel_event.is_set():
                            chunk = resp.read(CHUNK_SIZE)
                            if not chunk:
                                break
                            counter.add(len(chunk))
                    except Exception:
                        if conn is not None:
                            try:
                                conn.close()
                            except Exception:
                                pass
                            conn = None
                        time.sleep(0.05)
            finally:
                if conn is not None:
                    try:
                        conn.close()
                    except Exception:
                        pass

        threads = [threading.Thread(target=worker, daemon=True) for _ in range(streams)]
        t_start = time.perf_counter()
        for th in threads:
            th.start()
        prober.start()

        samples, _ = self._collect_samples(
            phase="download",
            duration_s=duration_s,
            t_start=t_start,
            counter=counter,
            loaded_rtts=loaded_rtts,
            stop_phase=stop_phase,
            cancel_event=cancel_event,
            on_progress=on_progress,
        )

        stop_phase.set()
        for th in threads:
            th.join(timeout=1.5)
        prober.join(timeout=1.5)
        return samples, compute_latency_stats(loaded_rtts, total_probes=loaded_count[0])

    def measure_upload(
        self,
        streams: int,
        duration_s: float,
        cancel_event: threading.Event,
        on_progress: Callable[[SpeedSample, list[float]], None] | None = None,
    ) -> tuple[list[SpeedSample], LatencyStats]:
        """Measure multi-stream upload throughput with streamed 64KB chunks."""
        ep = self.upload_endpoint()
        target = ep.path_prefix + (f"?{ep.query}" if ep.query else "")
        counter = SafeCounter()
        stop_phase = threading.Event()
        payload_bytes = 2 * 1024 * 1024

        loaded_rtts: list[float] = []
        loaded_count = [0]
        prober = threading.Thread(
            target=self._run_loaded_prober,
            args=(stop_phase, cancel_event, loaded_rtts, loaded_count),
            daemon=True,
        )

        def worker() -> None:
            conn: http.client.HTTPConnection | None = None
            try:
                while not stop_phase.is_set() and not cancel_event.is_set():
                    try:
                        if conn is None:
                            conn = open_connection(ep, timeout=8.0)
                            conn.connect()
                        conn.putrequest("POST", target)
                        conn.putheader("User-Agent", USER_AGENT)
                        conn.putheader("Content-Type", "application/octet-stream")
                        conn.putheader("Content-Length", str(payload_bytes))
                        conn.putheader("Connection", "keep-alive")
                        for hk, hv in self.extra_headers().items():
                            conn.putheader(hk, hv)
                        conn.endheaders()

                        sent = 0
                        aborted = False
                        while sent < payload_bytes:
                            if stop_phase.is_set() or cancel_event.is_set():
                                aborted = True
                                break
                            remaining = payload_bytes - sent
                            if remaining >= UPLOAD_SLICE_SIZE:
                                conn.send(PREALLOCATED_UPLOAD_SLICE)
                                n = UPLOAD_SLICE_SIZE
                            else:
                                conn.send(PREALLOCATED_UPLOAD_SLICE[:remaining])
                                n = remaining
                            sent += n
                            counter.add(n)

                        if aborted:
                            conn.close()
                            conn = None
                            break

                        resp = conn.getresponse()
                        resp.read()
                        if resp.status >= 400:
                            conn.close()
                            conn = None
                            time.sleep(0.05)
                    except Exception:
                        if conn is not None:
                            try:
                                conn.close()
                            except Exception:
                                pass
                            conn = None
                        time.sleep(0.05)
            finally:
                if conn is not None:
                    try:
                        conn.close()
                    except Exception:
                        pass

        threads = [threading.Thread(target=worker, daemon=True) for _ in range(streams)]
        t_start = time.perf_counter()
        for th in threads:
            th.start()
        prober.start()

        samples, _ = self._collect_samples(
            phase="upload",
            duration_s=duration_s,
            t_start=t_start,
            counter=counter,
            loaded_rtts=loaded_rtts,
            stop_phase=stop_phase,
            cancel_event=cancel_event,
            on_progress=on_progress,
        )

        stop_phase.set()
        for th in threads:
            th.join(timeout=1.5)
        prober.join(timeout=1.5)
        return samples, compute_latency_stats(loaded_rtts, total_probes=loaded_count[0])

    def _collect_samples(
        self,
        phase: str,
        duration_s: float,
        t_start: float,
        counter: SafeCounter,
        loaded_rtts: list[float],
        stop_phase: threading.Event,
        cancel_event: threading.Event,
        on_progress: Callable[[SpeedSample, list[float]], None] | None,
    ) -> tuple[list[SpeedSample], int]:
        samples: list[SpeedSample] = []
        prev_t = t_start
        prev_bytes = 0
        ema_mbps: float | None = None

        while not cancel_event.is_set():
            time.sleep(0.1)
            now = time.perf_counter()
            elapsed = now - t_start
            cur_bytes = counter.get()
            dt = max(1e-4, now - prev_t)
            db = max(0, cur_bytes - prev_bytes)
            inst_mbps = (db * 8.0) / (dt * 1_000_000.0)
            ema_mbps = inst_mbps if ema_mbps is None else (0.55 * inst_mbps + 0.45 * ema_mbps)

            sample = SpeedSample(
                phase=phase,
                elapsed_s=elapsed,
                mbps=ema_mbps,
                total_bytes=cur_bytes,
            )
            samples.append(sample)
            if on_progress is not None:
                on_progress(sample, list(loaded_rtts))

            prev_t = now
            prev_bytes = cur_bytes
            if elapsed >= duration_s:
                break

        stop_phase.set()
        return samples, counter.get()

    def run_full_test(
        self,
        config: TestConfig,
        cancel_event: threading.Event | None = None,
        on_stage: Callable[[str, TestResult], None] | None = None,
    ) -> TestResult:
        """Execute meta -> idle ping -> download -> upload and return TestResult."""
        if cancel_event is None:
            cancel_event = threading.Event()

        streams = config.effective_streams()
        duration_s = config.effective_duration()
        ping_count = config.effective_ping_count()

        result = TestResult(
            timestamp=time.strftime("%Y-%m-%dT%H:%M:%S"),
            mode=config.mode,
            streams=streams,
        )

        if on_stage is not None:
            on_stage("meta", result)
        try:
            result.meta = self.fetch_meta(cancel_event)
        except Exception:
            result.meta = ServerMeta(provider=self.name)

        if cancel_event.is_set():
            return result

        if on_stage is not None:
            on_stage("ping", result)

        def on_ping(ms: float, idx: int, total: int) -> None:
            result.idle_latency = compute_latency_stats(
                result.idle_latency.samples_ms + [ms], total_probes=idx
            )
            if on_stage is not None:
                on_stage("ping", result)

        result.idle_latency = self.measure_idle_latency(ping_count, cancel_event, on_sample=on_ping)
        if cancel_event.is_set():
            return result

        dl_series: list[float] = []

        def on_dl(sample: SpeedSample, loaded_rtts: list[float]) -> None:
            dl_series.append(sample.mbps)
            result.download_series = dl_series
            result.download_bytes = sample.total_bytes
            result.download_duration_s = sample.elapsed_s
            result.download_peak_mbps = max(result.download_peak_mbps, sample.mbps)
            result.download_mbps = sample.mbps
            if loaded_rtts:
                result.down_loaded_latency = compute_latency_stats(loaded_rtts)
            if on_stage is not None:
                on_stage("download", result)

        dl_samples, dl_loaded = self.measure_download(streams, duration_s, cancel_event, on_progress=on_dl)
        dl_sustained, dl_peak = compute_sustained_mbps(dl_samples)
        result.download_mbps = dl_sustained
        result.download_peak_mbps = dl_peak
        result.down_loaded_latency = dl_loaded
        result.download_series = [s.mbps for s in dl_samples]
        if dl_samples:
            result.download_bytes = dl_samples[-1].total_bytes
            result.download_duration_s = dl_samples[-1].elapsed_s

        if cancel_event.is_set():
            return result

        if not config.no_upload:
            ul_series: list[float] = []

            def on_ul(sample: SpeedSample, loaded_rtts: list[float]) -> None:
                ul_series.append(sample.mbps)
                result.upload_series = ul_series
                result.upload_bytes = sample.total_bytes
                result.upload_duration_s = sample.elapsed_s
                result.upload_peak_mbps = max(result.upload_peak_mbps, sample.mbps)
                result.upload_mbps = sample.mbps
                if loaded_rtts:
                    result.up_loaded_latency = compute_latency_stats(loaded_rtts)
                if on_stage is not None:
                    on_stage("upload", result)

            ul_samples, ul_loaded = self.measure_upload(streams, duration_s, cancel_event, on_progress=on_ul)
            ul_sustained, ul_peak = compute_sustained_mbps(ul_samples)
            result.upload_mbps = ul_sustained
            result.upload_peak_mbps = ul_peak
            result.up_loaded_latency = ul_loaded
            result.upload_series = [s.mbps for s in ul_samples]
            if ul_samples:
                result.upload_bytes = ul_samples[-1].total_bytes
                result.upload_duration_s = ul_samples[-1].elapsed_s

        down_med = result.down_loaded_latency.median_ms if result.down_loaded_latency.samples_ms else None
        up_med = result.up_loaded_latency.median_ms if result.up_loaded_latency.samples_ms else None
        grade, delta = compute_bufferbloat_grade(result.idle_latency.median_ms, down_med, up_med)
        result.grade = grade
        result.bufferbloat_delta_ms = delta

        if on_stage is not None:
            on_stage("done", result)

        return result
