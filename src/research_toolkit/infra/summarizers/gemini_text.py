from __future__ import annotations

import os
from datetime import datetime, timezone

from google import genai
from google.genai import types

from research_toolkit.core.entities import Source
from research_toolkit.core.interfaces import PageContent, SummaryResult


class GeminiTextSummarizer:
    name = "gemini"

    def __init__(self, *, model: str = "gemini-3-flash-preview") -> None:
        self._model = model

        api_key = os.getenv("GEMINI_API_KEY") or os.getenv("GOOGLE_API_KEY")
        if not api_key:
            raise RuntimeError("Missing GEMINI_API_KEY (or GOOGLE_API_KEY) for Gemini summarizer")
        self._client = genai.Client(api_key=api_key)

    def summarize(
        self, *, query: str, pages: list[PageContent], sources: list[Source]
    ) -> SummaryResult:
        now = datetime.now(timezone.utc).replace(microsecond=0).isoformat()
        source_lines: list[str] = []
        for i, s in enumerate(sources, start=1):
            quality = s.quality_score if s.quality_score is not None else "n/a"
            source_lines.append(f"[{i}] {s.title or s.url} — {s.url} (quality={quality})")
        numbered_sources = "\n".join(
            source_lines
        )

        excerpts = []
        for i, p in enumerate(pages[:12], start=1):
            text = (p.text or "").strip()
            if not text:
                continue
            excerpts.append(f"--- SOURCE_EXCERPT {i}: {p.final_url or p.url} ---\n{text[:4000]}")

        evidence_text = (
            "\n".join(excerpts)
            if excerpts
            else "(no page text fetched; use sources list only and note gaps)"
        )

        prompt = f"""
You are a meticulous research agent. Produce a deep, long-form report.

Constraints:
- Today (UTC) is: {now}
- Query: {query}
- Use ONLY the provided sources list for citations.
- Every major claim MUST include at least one citation marker like [1] or [2].
- Prefer high-quality sources; if low quality, label it.
- If evidence is weak or missing, say so explicitly.

Deliverable: Markdown with these sections:
1) Executive summary (5-10 bullets)
2) Key findings (detailed)
3) Tradeoffs / competing viewpoints
4) Implementation notes (if applicable)
5) Pitfalls / common misconceptions
6) What changed recently / what to re-check later
7) Source quality notes (why some sources are more trustworthy)
8) Confidence & gaps
9) Citations (a numbered list matching sources)

Sources:
{numbered_sources}

Evidence excerpts (may be partial):
{evidence_text}
""".strip()

        resp = self._client.models.generate_content(
            model=self._model,
            contents=[prompt],
            config=types.GenerateContentConfig(
                temperature=0.2,
                max_output_tokens=2400,
            ),
        )
        text = (resp.text or "").strip()

        confidence = (
            "Generated via Gemini text summarizer. Verify critical details "
            "against the cited sources; "
            "some pages may not have been fully fetched or may have changed since retrieval."
        )

        plan = (
            "# Research Plan\n\n"
            "## What was tried\n"
            "- Decomposed query into sub-queries\n"
            "- Searched multiple variants\n"
            "- Ranked sources by credibility/relevance\n"
            "- Fetched top pages and synthesized a deep report\n\n"
            "## What to do next if results are weak\n"
            "- Increase --max-sources and --depth\n"
            "- Adjust --recency-days\n"
            "- Use --include-official-only for stricter credibility\n"
        )

        # Keep citations as provided, with quality scores
        return SummaryResult(
            summary_markdown=text + ("\n" if not text.endswith("\n") else ""),
            confidence_notes=confidence,
            citations=sources[:],
            plan_markdown=plan,
        )
