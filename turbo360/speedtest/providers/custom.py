"""Custom HTTP / LibreSpeed-compatible speedtest provider."""

from __future__ import annotations

import json
import threading
import urllib.parse

from ..models import ServerMeta
from .base import ParsedEndpoint, SpeedProvider, USER_AGENT, open_connection, parse_url


class CustomHttpProvider(SpeedProvider):
    """Flexible HTTP/HTTPS speedtest backend for custom servers or LibreSpeed nodes."""

    name = "Custom"

    def __init__(
        self,
        server_url: str | None = None,
        download_url: str | None = None,
        upload_url: str | None = None,
        ping_url: str | None = None,
    ) -> None:
        base = (server_url or "").rstrip("/")
        if base and "://" not in base:
            base = "https://" + base
        self.base_url = base
        self._download_url = download_url
        self._upload_url = upload_url
        self._ping_url = ping_url
        self._style = "cloudflare-compat"

    def _probe_style(self) -> None:
        if not self.base_url or (self._download_url and self._upload_url):
            return
        test_ep = parse_url(f"{self.base_url}/__down?bytes=0")
        conn = None
        try:
            conn = open_connection(test_ep, timeout=3.0)
            conn.request("GET", "/__down?bytes=0", headers={"User-Agent": USER_AGENT})
            resp = conn.getresponse()
            resp.read()
            if 200 <= resp.status < 400:
                self._style = "cloudflare-compat"
                return
        except Exception:
            pass
        finally:
            if conn is not None:
                try:
                    conn.close()
                except Exception:
                    pass

        libre_ep = parse_url(f"{self.base_url}/empty.php")
        conn = None
        try:
            conn = open_connection(libre_ep, timeout=3.0)
            conn.request("GET", "/empty.php", headers={"User-Agent": USER_AGENT})
            resp = conn.getresponse()
            resp.read()
            if 200 <= resp.status < 400:
                self._style = "librespeed"
        except Exception:
            pass
        finally:
            if conn is not None:
                try:
                    conn.close()
                except Exception:
                    pass

    def fetch_meta(self, cancel_event: threading.Event) -> ServerMeta:
        if cancel_event.is_set():
            return ServerMeta(provider="Custom")

        self._probe_style()

        ref_url = self._download_url or self.base_url or self._ping_url or "http://localhost"
        parsed = urllib.parse.urlsplit(ref_url)
        host_label = parsed.netloc or parsed.hostname or "custom"
        protocol = (parsed.scheme or "http").upper()

        if self.base_url and self._style == "cloudflare-compat":
            meta_ep = parse_url(f"{self.base_url}/meta")
            conn = None
            try:
                conn = open_connection(meta_ep, timeout=3.0)
                conn.request("GET", "/meta", headers={"User-Agent": USER_AGENT, "Accept": "application/json"})
                resp = conn.getresponse()
                raw = resp.read().decode("utf-8", errors="replace")
                if 200 <= resp.status < 300:
                    data = json.loads(raw)
                    asn_val = data.get("asn")
                    colo = str(data.get("colo") or host_label).upper()
                    return ServerMeta(
                        provider="Custom",
                        isp=str(data.get("asOrganization") or "Custom Endpoint"),
                        asn=f"AS{asn_val}" if asn_val else "—",
                        ip=str(data.get("clientIp") or "—"),
                        city=str(data.get("city") or "—"),
                        country=str(data.get("country") or "—"),
                        colo=colo,
                        protocol=protocol,
                        endpoint=host_label,
                    )
            except Exception:
                pass
            finally:
                if conn is not None:
                    try:
                        conn.close()
                    except Exception:
                        pass

        return ServerMeta(
            provider="Custom",
            isp="Custom HTTP Server",
            asn="—",
            ip="—",
            city="Direct",
            country="—",
            colo=host_label,
            protocol=protocol,
            endpoint=host_label,
        )

    def ping_endpoint(self) -> ParsedEndpoint:
        if self._ping_url:
            return parse_url(self._ping_url)
        if self._style == "librespeed" and self.base_url:
            return parse_url(f"{self.base_url}/empty.php")
        if self.base_url:
            return parse_url(f"{self.base_url}/__down?bytes=0")
        if self._download_url:
            return parse_url(self._download_url)
        raise ValueError("Custom provider requires --server-url or --download-url/--ping-url")

    def download_endpoint(self, chunk_bytes: int = 10_000_000) -> ParsedEndpoint:
        if self._download_url:
            return parse_url(self._download_url)
        if self._style == "librespeed" and self.base_url:
            ck = max(1, chunk_bytes // (1024 * 1024))
            return parse_url(f"{self.base_url}/garbage.php?ckSize={ck}")
        if self.base_url:
            return parse_url(f"{self.base_url}/__down?bytes={int(chunk_bytes)}")
        raise ValueError("Custom provider requires --server-url or --download-url")

    def upload_endpoint(self) -> ParsedEndpoint:
        if self._upload_url:
            return parse_url(self._upload_url)
        if self._style == "librespeed" and self.base_url:
            return parse_url(f"{self.base_url}/empty.php")
        if self.base_url:
            return parse_url(f"{self.base_url}/__up")
        raise ValueError("Custom provider requires --server-url or --upload-url")
