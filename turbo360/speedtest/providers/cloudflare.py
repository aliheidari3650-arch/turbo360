"""Cloudflare Speed Test provider (speed.cloudflare.com)."""

from __future__ import annotations

import json
import threading

from ..models import ServerMeta
from .base import ParsedEndpoint, SpeedProvider, USER_AGENT, open_connection, parse_url

COLO_CITIES: dict[str, str] = {
    "AMS": "Amsterdam",
    "ARN": "Stockholm",
    "ATL": "Atlanta",
    "BOM": "Mumbai",
    "CDG": "Paris",
    "DFW": "Dallas",
    "DUB": "Dublin",
    "DUS": "Düsseldorf",
    "EWR": "Newark",
    "FRA": "Frankfurt",
    "HAM": "Hamburg",
    "HKG": "Hong Kong",
    "IAD": "Ashburn",
    "IST": "Istanbul",
    "JFK": "New York",
    "LAX": "Los Angeles",
    "LHR": "London",
    "MAD": "Madrid",
    "MIA": "Miami",
    "MUC": "Munich",
    "MXP": "Milan",
    "NRT": "Tokyo",
    "ORD": "Chicago",
    "SEA": "Seattle",
    "SIN": "Singapore",
    "SJC": "San Jose",
    "SYD": "Sydney",
    "VIE": "Vienna",
    "WAW": "Warsaw",
    "YYZ": "Toronto",
    "ZRH": "Zurich",
}


class CloudflareProvider(SpeedProvider):
    """Cloudflare Anycast Speed Test provider (https://speed.cloudflare.com)."""

    name = "Cloudflare"

    def __init__(self, base_url: str = "https://speed.cloudflare.com") -> None:
        self.base_url = base_url.rstrip("/")

    def extra_headers(self) -> dict[str, str]:
        return {
            "Referer": f"{self.base_url}/",
            "Origin": self.base_url,
        }

    def fetch_meta(self, cancel_event: threading.Event) -> ServerMeta:
        if cancel_event.is_set():
            return ServerMeta(provider=self.name)

        ep = parse_url(f"{self.base_url}/meta")
        conn = open_connection(ep, timeout=6.0)
        headers = {
            "User-Agent": USER_AGENT,
            "Accept": "application/json",
            "Referer": f"{self.base_url}/",
            "Origin": self.base_url,
        }
        try:
            conn.request("GET", "/meta", headers=headers)
            resp = conn.getresponse()
            raw = resp.read().decode("utf-8", errors="replace")
            if resp.status >= 400:
                return ServerMeta(provider=self.name, endpoint=ep.host)
            data = json.loads(raw)
        finally:
            try:
                conn.close()
            except Exception:
                pass

        raw_colo = data.get("colo", "—")
        if isinstance(raw_colo, dict):
            colo = str(raw_colo.get("iata") or "—").upper()
            colo_city = str(raw_colo.get("city") or COLO_CITIES.get(colo, ""))
        else:
            colo = str(raw_colo or "—").upper()
            colo_city = COLO_CITIES.get(colo, "")
        asn_val = data.get("asn")
        asn_str = f"AS{asn_val}" if asn_val else "—"
        return ServerMeta(
            provider="Cloudflare",
            isp=str(data.get("asOrganization") or "Unknown ISP"),
            asn=asn_str,
            ip=str(data.get("clientIp") or "—"),
            city=str(data.get("city") or "—"),
            country=str(data.get("country") or "—"),
            colo=colo,
            colo_city=colo_city,
            protocol=str(data.get("httpProtocol") or ep.scheme.upper()),
            endpoint=ep.host or "speed.cloudflare.com",
        )

    def ping_endpoint(self) -> ParsedEndpoint:
        return parse_url(f"{self.base_url}/cdn-cgi/trace")

    def download_endpoint(self, chunk_bytes: int = 10_000_000) -> ParsedEndpoint:
        return parse_url(f"{self.base_url}/__down?bytes={int(chunk_bytes)}")

    def upload_endpoint(self) -> ParsedEndpoint:
        return parse_url(f"{self.base_url}/__up")
