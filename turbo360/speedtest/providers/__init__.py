"""Speedtest provider implementations."""

from .cloudflare import CloudflareProvider
from .custom import CustomHttpProvider

__all__ = ["CloudflareProvider", "CustomHttpProvider"]
