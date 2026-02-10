from __future__ import annotations

import hashlib
from datetime import datetime

import requests
from bs4 import BeautifulSoup
from tenacity import retry, retry_if_exception_type, stop_after_attempt, wait_exponential

from research_toolkit.core.interfaces import PageContent


def _hash_bytes(data: bytes) -> str:
    return hashlib.sha256(data, usedforsecurity=False).hexdigest()


class RequestsFetcher:
    def __init__(self, *, user_agent: str = "agentic-research-toolkit/0.1") -> None:
        self._session = requests.Session()
        self._session.headers.update({"User-Agent": user_agent})

    @retry(
        retry=retry_if_exception_type((requests.RequestException, TimeoutError)),
        wait=wait_exponential(multiplier=0.5, min=0.5, max=8),
        stop=stop_after_attempt(3),
        reraise=True,
    )
    def fetch(self, url: str, *, timeout_s: float, max_bytes: int) -> PageContent:
        resp = self._session.get(url, timeout=timeout_s, stream=True, allow_redirects=True)
        resp.raise_for_status()

        content = b""
        for chunk in resp.iter_content(chunk_size=16_384):
            if not chunk:
                continue
            content += chunk
            if len(content) > max_bytes:
                break

        content_type = resp.headers.get("content-type")
        html = None
        text = ""
        title = None
        if content_type and "text/html" in content_type:
            html = content.decode(resp.encoding or "utf-8", errors="replace")
            soup = BeautifulSoup(html, "html.parser")
            title_tag = soup.find("title")
            title = title_tag.get_text(strip=True) if title_tag else None
            # basic text extraction
            for s in soup(["script", "style", "noscript"]):
                s.extract()
            text = "\n".join(
                line.strip() for line in soup.get_text("\n").splitlines() if line.strip()
            )
        else:
            text = content.decode(resp.encoding or "utf-8", errors="replace")

        fetched_at = datetime.utcnow()
        return PageContent(
            url=url,
            final_url=str(resp.url) if resp.url else None,
            fetched_at=fetched_at,
            title=title,
            text=text,
            content_type=content_type,
            status_code=resp.status_code,
            content_hash=_hash_bytes(content),
            raw_html=html,
        )
