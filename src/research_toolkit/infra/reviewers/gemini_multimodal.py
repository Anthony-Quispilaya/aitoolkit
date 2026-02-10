from __future__ import annotations

import json
import mimetypes
import os
import re
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from google import genai
from google.genai import types

from research_toolkit.core.entities import ReviewInput, ReviewReport


def _safe_read_bytes(path: Path, *, max_bytes: int) -> bytes:
    data = path.read_bytes()
    if len(data) > max_bytes:
        return data[:max_bytes]
    return data


def _guess_mime(path: Path) -> str:
    mime, _enc = mimetypes.guess_type(str(path))
    return mime or "application/octet-stream"


class GeminiArtifactReviewer:
    name = "gemini"

    def __init__(
        self,
        *,
        api_key_env: tuple[str, ...] = ("GEMINI_API_KEY", "GOOGLE_API_KEY"),
        default_model: str = "gemini-3-flash-preview",
        max_file_bytes: int = 8_000_000,
    ) -> None:
        api_key = None
        for k in api_key_env:
            api_key = os.getenv(k) or api_key
        if not api_key:
            raise RuntimeError("Missing GEMINI_API_KEY (or GOOGLE_API_KEY) for Gemini reviewer")

        self._client = genai.Client(api_key=api_key)
        self._default_model = default_model
        self._max_file_bytes = max_file_bytes

    def review(
        self,
        *,
        inputs: list[ReviewInput],
        goal: str,
        rubric: str,
        model: str,
        output_format: str,
        context: dict,
    ) -> ReviewReport:
        review_id = str(context.get("review_id") or "")
        created_at = context.get("created_at")
        if isinstance(created_at, datetime):
            dt = created_at
        else:
            dt = datetime.now(timezone.utc)

        chosen_model = model or self._default_model

        # Build multimodal parts.
        parts: list[types.Part] = []

        header = (
            "You are a senior reviewer. Provide actionable, specific feedback. "
            "Avoid requesting secrets or credentials."
        )
        parts.append(
            types.Part.from_text(
                text=(
                    f"""{header}

Goal:
{goal}

Rubric:
{rubric}

Output format: {output_format}

Return Markdown with:
- Summary
- Major issues (with severity)
- Suggestions (prioritized)
- Checklist
- Any assumptions / missing info
""".strip()
                )
            )
        )

        # Attach artifacts
        artifact_notes: list[str] = []
        for i, inp in enumerate(inputs, start=1):
            p = Path(inp.path)
            mime = inp.mime_type or _guess_mime(p)

            # Text-like: inline text as context (keeps API calls smaller)
            if mime.startswith("text/") or mime in {"application/json", "application/xml"}:
                try:
                    text = p.read_text(encoding="utf-8", errors="replace")
                except Exception:
                    text = "(failed to read as text)"
                artifact_notes.append(f"--- ARTIFACT {i}: {p.name} ({mime}) ---\n{text[:20000]}")
                continue

            # Binary: send as bytes part
            try:
                data = _safe_read_bytes(p, max_bytes=self._max_file_bytes)
            except Exception:
                artifact_notes.append(
                    f"--- ARTIFACT {i}: {p.name} ({mime}) ---\n(failed to read bytes)"
                )
                continue

            if len(data) >= self._max_file_bytes:
                trunc_note = (
                    f"--- ARTIFACT {i}: {p.name} ({mime}) ---\n"
                    f"(truncated to {self._max_file_bytes} bytes)"
                )
                artifact_notes.append(trunc_note)

            parts.append(types.Part.from_bytes(data=data, mime_type=mime))

        if artifact_notes:
            parts.append(types.Part.from_text(text="\n\n".join(artifact_notes)))

        resp = self._client.models.generate_content(
            model=chosen_model,
            contents=[types.Content(role="user", parts=parts)],
            config=types.GenerateContentConfig(
                temperature=0.2,
                max_output_tokens=1600,
            ),
        )

        report = (resp.text or "").strip() + "\n"
        if not review_id:
            review_id = "review"

        return ReviewReport(
            id=review_id,
            created_at=dt,
            goal=goal,
            rubric=rubric,
            model=chosen_model,
            artifacts=inputs,
            report_markdown=report,
            findings=[],
            checklist=[],
            extra={"output_format": output_format},
        )


def _extract_json(text: str) -> dict[str, Any]:
    """Best-effort JSON extraction.

    Gemini is asked to return JSON directly, but this keeps the pipeline robust
    if the model wraps output in markdown fences.
    """
    raw = (text or "").strip()
    if not raw:
        raise ValueError("Empty Gemini response")
    if raw.startswith("```"):
        # Strip markdown code fences.
        raw = raw.strip("`")
        if raw.lower().startswith("json"):
            raw = raw[4:].lstrip()
    start = raw.find("{")
    end = raw.rfind("}")
    if start == -1 or end == -1 or end <= start:
        raise ValueError("No JSON object found in Gemini response")
    obj = json.loads(raw[start : end + 1])
    if not isinstance(obj, dict):
        raise ValueError("Gemini JSON must be an object")
    return obj


def _extract_json_relaxed(text: str) -> dict[str, Any]:
    """More tolerant JSON extraction.

    Attempts to repair common formatting issues (e.g., trailing commas) while
    still parsing as strict JSON.
    """
    raw = (text or "").strip()
    if not raw:
        raise ValueError("Empty Gemini response")
    if raw.startswith("```"):
        raw = raw.strip("`")
        if raw.lower().startswith("json"):
            raw = raw[4:].lstrip()

    start = raw.find("{")
    end = raw.rfind("}")
    if start == -1 or end == -1 or end <= start:
        raise ValueError("No JSON object found in Gemini response")

    candidate = raw[start : end + 1]
    candidate = re.sub(r",\s*([}\]])", r"\1", candidate)
    candidate = re.sub(r"[\x00-\x08\x0b\x0c\x0e-\x1f]", "", candidate)

    obj = json.loads(candidate)
    if not isinstance(obj, dict):
        raise ValueError("Gemini JSON must be an object")
    return obj


class GeminiLayoutAnalyzer:
    """Gemini multimodal analyzer that returns a machine-readable layout spec.

    This is used by `research site clone` to improve visual fidelity without
    copying any third-party HTML/CSS/assets.
    """

    name = "gemini"

    def __init__(
        self,
        *,
        api_key_env: tuple[str, ...] = ("GEMINI_API_KEY", "GOOGLE_API_KEY"),
        default_model: str = "gemini-3-flash-preview",
        max_file_bytes: int = 8_000_000,
    ) -> None:
        api_key = None
        for k in api_key_env:
            api_key = os.getenv(k) or api_key
        if not api_key:
            raise RuntimeError("Missing GEMINI_API_KEY (or GOOGLE_API_KEY) for Gemini analyzer")

        self._client = genai.Client(api_key=api_key)
        self._default_model = default_model
        self._max_file_bytes = max_file_bytes

    def analyze_layout(
        self,
        *,
        image_paths: list[str],
        model: str | None,
        page_url: str,
        context_json: dict[str, Any] | None = None,
        want_markdown: bool = True,
    ) -> tuple[dict[str, Any], str | None]:
        chosen_model = (model or "").strip() or self._default_model

        parts: list[types.Part] = []
        ctx = json.dumps(context_json or {}, indent=2)

        parts.append(
            types.Part.from_text(
                text="\n".join(
                    [
                        "You are a senior front-end engineer and UI reverse-engineer.",
                        "Analyze the provided screenshots as the ground-truth visual reference.",
                        "Do NOT copy any third-party HTML/CSS/assets.",
                        "Output only abstract structure and tokens.",
                        "Return STRICT JSON ONLY that matches the contract below.",
                        "Keep the JSON compact: short strings, no long prose.",
                        "Limit sections to at most 12; group repeated blocks (e.g., 'Feature Block (x3)').",
                        "",
                        f"Target URL: {page_url}",
                        "",
                        "JSON contract:",
                        "{",
                        '  "page_summary": string,',
                        '  "tokens": {',
                        '    "colors": {',
                        '      "background": string,',
                        '      "foreground": string,',
                        '      "muted": string,',
                        '      "primary": string,',
                        '      "accent": string,',
                        '      "border": string',
                        "    },",
                        '    "typography": {"font_family": string, "base_px": number,',
                        '      "scale": {"h1": number, "h2": number, "h3": number,',
                        '        "body": number, "small": number},',
                        '      "line_height": {"tight": number, "normal": number,',
                        '        "relaxed": number}},',
                        '    "spacing": {"xs": number, "sm": number, "md": number,',
                        '      "lg": number, "xl": number},',
                        '    "radius": {"sm": number, "md": number, "lg": number},',
                        '    "shadows": {"sm": string, "md": string, "lg": string}',
                        "  },",
                        '  "sections": [',
                        "    {",
                        '      "name": string,',
                        '      "role": string,',
                        '      "layout": {"mode": "grid"|"flex"|"stack", "columns": number,',
                        '        "alignment": string, "notes": string},',
                        '      "approx_dimensions": {"min_height_px": number,',
                        '        "density": "tight"|"normal"|"spacious"},',
                        '      "components": [string],',
                        '      "media_slots": [',
                        "        {",
                        '          "kind": "image"|"video"|"audio",',
                        '          "position": string,',
                        '          "aspect_ratio": string,',
                        '          "notes": string',
                        "        }",
                        "      ],",
                        '      "notes": string,',
                        '      "responsive_notes": {"desktop": string, "mobile": string},',
                        '      "implementation_hints": {"css": string, "breakpoints": [number]}',
                        "    }",
                        "  ]",
                        "}",
                        "",
                        "Additional constraints:",
                        "- sections must be ordered top-to-bottom.",
                        "- Provide approximate values; avoid hallucinating specific brand names.",
                        "- Keep strings short and implementation-oriented.",
                        "",
                        "Context JSON (may include previous iteration notes):",
                        ctx,
                    ]
                )
            )
        )

        for pth in image_paths:
            p = Path(pth)
            mime = _guess_mime(p)
            data = _safe_read_bytes(p, max_bytes=self._max_file_bytes)
            parts.append(types.Part.from_bytes(data=data, mime_type=mime))

        # Request JSON response (the API may still return text; we parse robustly).
        resp = self._client.models.generate_content(
            model=chosen_model,
            contents=[types.Content(role="user", parts=parts)],
            config=types.GenerateContentConfig(
                temperature=0.2,
                max_output_tokens=4000,
                response_mime_type="application/json",
            ),
        )

        text = (resp.text or "").strip()
        try:
            spec = _extract_json(text)
        except Exception:
            try:
                spec = _extract_json_relaxed(text)
            except Exception:
                # Ask Gemini to repair invalid JSON into strict JSON.
                fix_prompt = "\n".join(
                    [
                        "Your previous response was invalid JSON.",
                        "Return ONLY a valid JSON object that matches the same contract.",
                        "No markdown. No trailing commas. All strings must be quoted.",
                        "Do not add commentary.",
                        "",
                        "INVALID JSON (for repair):",
                        text[:18000],
                    ]
                )
                fix = self._client.models.generate_content(
                    model=chosen_model,
                    contents=[
                        types.Content(
                            role="user",
                            parts=[types.Part.from_text(text=fix_prompt)],
                        )
                    ],
                    config=types.GenerateContentConfig(
                        temperature=0.0,
                        max_output_tokens=4000,
                        response_mime_type="application/json",
                    ),
                )
                spec = _extract_json((fix.text or "").strip())

        md: str | None = None
        if want_markdown:
            md = (
                "# Gemini layout analysis\n\n"
                f"- Model: {chosen_model}\n"
                f"- URL: {page_url}\n\n"
                "This file is a narrative companion to `gemini_layout.json`.\n"
            )
        return spec, md
