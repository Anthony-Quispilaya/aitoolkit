from __future__ import annotations

from research_toolkit.core.entities import Source
from research_toolkit.core.interfaces import PageContent, SummaryResult


def _score_source(url: str, title: str | None) -> float:
    u = (url or "").lower()
    t = (title or "").lower()
    if any(x in u for x in ["docs.", "/docs", "developer", "api"]):
        return 0.9
    if any(x in u for x in ["wikipedia.org", "ietf.org", "w3.org", "who.int", "nist.gov"]):
        return 0.85
    if any(x in u for x in ["github.com", "gitlab.com"]):
        return 0.75
    if any(x in u for x in ["medium.com", "substack.com"]):
        return 0.55
    if "blog" in u or "blog" in t:
        return 0.6
    return 0.65


class HeuristicSummarizer:
    name = "heuristic"

    def summarize(
        self, *, query: str, pages: list[PageContent], sources: list[Source]
    ) -> SummaryResult:
        # Attach quality scores
        scored_sources: list[Source] = []
        for s in sources:
            scored_sources.append(
                Source(
                    url=s.url,
                    title=s.title,
                    snippet=s.snippet,
                    provider=s.provider,
                    quality_score=_score_source(s.url, s.title),
                    retrieved_at=s.retrieved_at,
                    content_hash=s.content_hash,
                )
            )

        # Build a simple extractive-ish summary
        key_points: list[str] = []
        for p in pages[:5]:
            if not p.text:
                continue
            excerpt = p.text[:400].replace("\n", " ").strip()
            if excerpt:
                key_points.append(excerpt)

        citations_md = "\n".join(
            [
                f"- [{i}] {s.title or s.url} — {s.url} (quality={s.quality_score:.2f})"
                for i, s in enumerate(scored_sources[:10], start=1)
            ]
        )

        summary_lines = [
            "# Research Summary\n",
            f"**Query:** {query}\n",
            "## Summary\n",
        ]

        if key_points:
            summary_lines.append("- " + "\n- ".join(key_points[:8]) + "\n")
        else:
            summary_lines.append(
                "No pages were successfully fetched. The source list may still be useful, "
                "but the summary is incomplete.\n"
            )

        summary_lines.append("## Citations\n")
        summary_lines.append(citations_md or "(none)\n")

        confidence = (
            "This is a heuristic summary. It may miss context or nuances. "
            "If results look weak, re-run with more sources or plug in an LLM summarizer adapter."
        )

        plan = (
            "# Research Plan\n\n"
            "## What was tried\n"
            "- Web search via provider adapter\n"
            "- Fetch top sources and extract text\n"
            "- Produce heuristic summary and citations\n\n"
            "## What was avoided\n"
            "- No credential scraping or gated content\n"
            "- No secret/env dumping\n\n"
            "## If results are weak\n"
            "- Increase `--max-sources`\n"
            "- Add a different search provider\n"
            "- Add an LLM summarizer provider\n"
        )

        return SummaryResult(
            summary_markdown="\n".join(summary_lines).strip() + "\n",
            confidence_notes=confidence,
            citations=scored_sources[:10],
            plan_markdown=plan,
        )
