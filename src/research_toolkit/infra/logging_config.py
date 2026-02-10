from __future__ import annotations

import logging

from research_toolkit.infra.redaction import RedactingFilter


def configure_logging(*, verbose: bool) -> None:
    # Default to warnings+errors to keep CLI output clean; use --verbose for debug.
    level = logging.DEBUG if verbose else logging.WARNING
    logging.basicConfig(level=level, format="%(levelname)s %(message)s")
    root = logging.getLogger()
    for h in root.handlers:
        h.addFilter(RedactingFilter())

    if not verbose:
        for noisy in ["httpx", "ddgs", "urllib3", "requests"]:
            logging.getLogger(noisy).setLevel(logging.WARNING)
