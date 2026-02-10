from __future__ import annotations

from urllib.parse import urlparse


def domain_from_url(url: str) -> str:
    p = urlparse(url.strip())
    host = (p.netloc or "").strip().lower()
    if host.startswith("www."):
        host = host[4:]
    return host or "unknown"
