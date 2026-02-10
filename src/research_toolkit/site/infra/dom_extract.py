from __future__ import annotations

import re


def sanitize_dom_html(html: str) -> str:
    """Best-effort DOM sanitizer.

    Guardrails: do not attempt to preserve executable/script content.
    This is NOT a full HTML sanitizer; it's a pragmatic storage reduction.
    """

    if not html:
        return html

    # Remove scripts and styles
    html = re.sub(r"<script\b[^>]*>.*?</script>", "", html, flags=re.IGNORECASE | re.DOTALL)
    html = re.sub(r"<style\b[^>]*>.*?</style>", "", html, flags=re.IGNORECASE | re.DOTALL)

    # Strip data URIs to avoid embedding large/copyrighted blobs
    html = re.sub(r"data:[^\"']+", "data:[REDACTED]", html, flags=re.IGNORECASE)
    return html
