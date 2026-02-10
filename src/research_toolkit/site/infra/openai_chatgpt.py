from __future__ import annotations

import base64
import json
import os
from pathlib import Path
from typing import Any

import requests

from research_toolkit.site.core.entities import CritiqueOutput, SiteSession


def _read_image_b64(path: Path) -> str:
    data = path.read_bytes()
    return base64.b64encode(data).decode("ascii")


def _pick_images(session_dir: Path) -> list[Path]:
    # Prefer above-the-fold images; fall back to any png/webp in snapshots.
    preferred = list(session_dir.glob("snapshots/**/above-fold.*"))
    if preferred:
        return preferred[:6]
    any_imgs = list(session_dir.glob("snapshots/**/*.*"))
    any_imgs = [p for p in any_imgs if p.suffix.lower() in {".png", ".webp", ".jpg", ".jpeg"}]
    return any_imgs[:6]


class OpenAIChatGPTCritiqueEngine:
    name = "chatgpt"

    def __init__(
        self,
        *,
        api_key_env: str = "OPENAI_API_KEY",
        base_url: str = "https://api.openai.com/v1",
    ) -> None:
        api_key = os.getenv(api_key_env)
        if not api_key:
            raise RuntimeError("Missing OPENAI_API_KEY for ChatGPT critique")
        self._api_key = api_key
        self._base_url = base_url.rstrip("/")

    def critique(
        self,
        *,
        session: SiteSession,
        snapshot_dir: str,
        rubric: str,
        model: str,
        output_format: str,
    ) -> CritiqueOutput:
        session_path = Path(snapshot_dir)
        images = _pick_images(session_path)

        rubric_text = {
            "ux": "UX clarity, information architecture, messaging, conversion, visual hierarchy.",
            "a11y": (
                "Accessibility quick wins and major risks (high-level, do not claim compliance)."
            ),
            "implementation": (
                "Implementation hints: layout approach, spacing, typography, components."
            ),
        }.get(rubric, rubric)

        fmt = "md" if output_format in {"md", "markdown"} else "json"

        system = (
            "You are a senior UI/UX and frontend implementation reviewer. "
            "Provide actionable feedback. Do not request secrets/credentials. "
            "Do not copy copyrighted assets; focus on structure and guidance."
        )

        instructions = (
            "Return a structured critique with these sections:\n"
            "1) Overview (what the homepage is trying to do)\n"
            "2) What works (5–10 bullets)\n"
            "3) Issues (prioritized P0/P1/P2)\n"
            "4) Accessibility (quick wins + major risks)\n"
            "5) Component breakdown (nav/hero/sections/CTA/footer)\n"
            "6) Implementation notes (grid/flex, spacing, typography, reusable components)\n"
            "7) Viewport-specific notes (desktop vs mobile)\n"
            "8) Section-specific notes (hero vs footer, etc.)\n"
            "9) Checklist (step-by-step build plan to recreate)\n"
        )

        if fmt == "json":
            instructions += "\nReturn ONLY valid JSON with keys matching the section names."

        content: list[dict] = [
            {"type": "text", "text": f"Rubric focus: {rubric_text}\n\n{instructions}"}
        ]

        # Attach images as data URLs (keep count small)
        for img in images:
            mime = "image/png" if img.suffix.lower() == ".png" else "image/webp"
            b64 = _read_image_b64(img)
            content.append(
                {
                    "type": "image_url",
                    "image_url": {"url": f"data:{mime};base64,{b64}"},
                }
            )

        payload = {
            "model": model if model and model != "chatgpt" else "gpt-4o-mini",
            "messages": [
                {"role": "system", "content": system},
                {"role": "user", "content": content},
            ],
            "temperature": 0.2,
        }

        r = requests.post(
            f"{self._base_url}/chat/completions",
            headers={
                "Authorization": f"Bearer {self._api_key}",
                "Content-Type": "application/json",
            },
            data=json.dumps(payload),
            timeout=60,
        )
        r.raise_for_status()
        data = r.json()
        text = (
            data.get("choices", [{}])[0]
            .get("message", {})
            .get("content", "")
        )

        return CritiqueOutput(
            rubric=rubric,
            output_format="json" if fmt == "json" else "md",
            model=payload["model"],
            text=text.strip() + "\n",
        )


def _extract_first_json_object(text: str) -> dict[str, Any] | None:
    """Best-effort JSON object extraction from model output."""
    s = (text or "").strip()
    if not s:
        return None

    # Common fenced formats
    for fence in ("```json", "```"):
        if s.startswith(fence):
            s = s[len(fence) :]
            if s.endswith("```"):
                s = s[: -3]
            s = s.strip()
            break

    try:
        obj = json.loads(s)
        return obj if isinstance(obj, dict) else None
    except Exception:
        pass

    # Fallback: find first {...} span
    start = s.find("{")
    end = s.rfind("}")
    if start >= 0 and end > start:
        chunk = s[start : end + 1]
        try:
            obj = json.loads(chunk)
            return obj if isinstance(obj, dict) else None
        except Exception:
            return None
    return None


class OpenAIVisionJsonEngine:
    """Small helper for OpenAI chat-completions with optional image inputs.

    Uses the existing requests-based integration used by critique.
    """

    def __init__(
        self,
        *,
        api_key_env: str = "OPENAI_API_KEY",
        base_url: str = "https://api.openai.com/v1",
        default_model: str = "gpt-4o-mini",
    ) -> None:
        api_key = os.getenv(api_key_env)
        if not api_key:
            raise RuntimeError("Missing OPENAI_API_KEY")
        self._api_key = api_key
        self._base_url = base_url.rstrip("/")
        self._default_model = default_model

    def _call(
        self,
        *,
        system: str,
        user_text: str,
        image_paths: list[Path] | None = None,
        model: str | None = None,
        temperature: float = 0.2,
        max_tokens: int = 2500,
    ) -> dict[str, Any]:
        chosen_model = (model or "").strip() or self._default_model

        content: list[dict[str, Any]] = [{"type": "text", "text": user_text}]
        for p in image_paths or []:
            if not p.exists() or not p.is_file():
                continue
            suf = p.suffix.lower()
            mime = "image/png" if suf == ".png" else "image/jpeg"
            if suf == ".webp":
                mime = "image/webp"
            b64 = _read_image_b64(p)
            content.append(
                {
                    "type": "image_url",
                    "image_url": {"url": f"data:{mime};base64,{b64}"},
                }
            )

        payload: dict[str, Any] = {
            "model": chosen_model,
            "messages": [
                {"role": "system", "content": system},
                {"role": "user", "content": content},
            ],
            "temperature": temperature,
            "max_tokens": max_tokens,
        }

        # Best-effort JSON mode (not supported by all models/endpoints).
        payload_json_mode = {**payload, "response_format": {"type": "json_object"}}
        headers = {
            "Authorization": f"Bearer {self._api_key}",
            "Content-Type": "application/json",
        }

        def do_post(body: dict[str, Any]) -> requests.Response:
            return requests.post(
                f"{self._base_url}/chat/completions",
                headers=headers,
                data=json.dumps(body),
                timeout=120,
            )

        r = do_post(payload_json_mode)
        if r.status_code >= 400:
            # Fallback: retry without JSON-mode.
            r = do_post(payload)

        if r.status_code >= 400:
            raise RuntimeError(f"OpenAI request failed: {r.status_code} {r.text[:500]}")

        data = r.json()
        text = data.get("choices", [{}])[0].get("message", {}).get("content", "")
        obj = _extract_first_json_object(text)
        if obj is None:
            raise RuntimeError("OpenAI did not return valid JSON")
        obj.setdefault("_raw_text", text)
        obj.setdefault("_model", chosen_model)
        return obj


class OpenAISnapshotSpecEngine:
    """Extract layout/design spec from snapshot images (OpenAI vision)."""

    def __init__(self) -> None:
        self._engine = OpenAIVisionJsonEngine()

    def extract_spec(
        self,
        *,
        url: str,
        device: str,
        image_paths: list[Path],
        context_json: dict[str, Any] | None = None,
        model: str | None = None,
    ) -> dict[str, Any]:
        system = (
            "You are a senior front-end engineer and UI reverse-engineer. "
            "You produce clean-room specs. Do not copy third-party text/assets. "
            "Output STRICT JSON only."
        )

        user = (
            "Analyze the provided screenshots as ground truth. "
            "Return a machine-readable JSON spec describing layout, tokens, sections, "
            "and media slots.\n\n"
            f"Target URL: {url}\n"
            f"Device: {device}\n\n"
            "Contract (JSON object):\n"
            "{\n"
            '  "page_summary": string,\n'
            '  "tokens": {\n'
            '    "colors": {"background": string, "foreground": string, "muted": string, '
            '"primary": string, "accent": string, "border": string},\n'
            '    "typography": {"font_family": string, "base_px": number, "scale": {"h1": number, '
            '"h2": number, "h3": number, "body": number, "small": number}},\n'
            '    "spacing": {"xs": number, "sm": number, "md": number, "lg": number, '
            '"xl": number}\n'
            "  },\n"
            '  "sections": [\n'
            "    {\n"
            '      "name": string,\n'
            '      "type": string,\n'
            '      "layout": {"mode": "grid"|"flex"|"stack", "columns": number, '
            '"alignment": string, "notes": string},\n'
            '      "approx_dimensions": {"min_height_px": number, "density": '
            '"tight"|"normal"|"spacious"},\n'
            '      "typography": {"headline": "h1"|"h2"|"h3"|"none", "body": "body"|"small"},\n'
            '      "components": [string],\n'
            '      "media_slots": [\n'
            "        {\n"
            '          "kind": "image"|"video"|"audio",\n'
            '          "position": string,\n'
            '          "aspect_ratio": string,\n'
            '          "notes": string\n'
            "        }\n"
            "      ],\n"
            '      "notes": string,\n'
            '      "responsive_notes": {"desktop": string, "mobile": string}\n'
            "    }\n"
            "  ]\n"
            "}\n\n"
            "Context JSON (may be empty):\n"
            f"{json.dumps(context_json or {}, indent=2)}\n"
        )

        return self._engine._call(
            system=system,
            user_text=user,
            image_paths=image_paths,
            model=model,
            temperature=0.2,
            max_tokens=3000,
        )


class OpenAICloneCodegenEngine:
    """Generate and refine runnable HTML/CSS from snapshot-driven specs."""

    def __init__(self) -> None:
        self._engine = OpenAIVisionJsonEngine()

    def generate(
        self,
        *,
        url: str,
        specs_by_device: dict[str, Any],
        media_manifest: dict[str, Any] | None,
        reference_images: list[Path] | None,
        model: str | None = None,
    ) -> dict[str, Any]:
        system = (
            "You are a senior front-end engineer. "
            "Build a clean-room, locally runnable HTML+CSS clone "
            "that matches the provided snapshot-driven specs. "
            "Do NOT copy third-party text, branding, fonts, or assets. "
            "Do NOT mention the reference site's brand name. "
            "Write original marketing copy that matches intent only. "
            "Media must be represented with placeholders (or <video>/<audio> tags). "
            "Use your own semantic structure and class names (do not replicate any exact DOM). "
            "Return STRICT JSON only."
        )

        user = (
            "Generate a runnable static site with exactly two files: index.html and styles.css.\n\n"
            "Hard requirements:\n"
            "- Must create one <section class=\"rtk-section\"> per spec.sections (top-to-bottom).\n"
            "- Must include media placeholders where spec.media_slots indicate, "
            "preserving aspect ratio.\n"
            "- Use only generic placeholders; do not copy any third-party branding, text, or assets.\n"
            "- Use an original placeholder product name (e.g., 'Orbit') consistently.\n"
            "- Use responsive CSS so mobile matches the mobile spec (breakpoint around 768px).\n"
            "- Use CSS variables for tokens when possible.\n\n"
            f"Target URL (for reference only): {url}\n\n"
            "Specs by device (JSON):\n"
            f"{json.dumps(specs_by_device, indent=2)[:12000]}\n\n"
            "Media manifest (captured URLs; do not download/copy without rights):\n"
            f"{json.dumps(media_manifest or {}, indent=2)[:8000]}\n\n"
            "Return JSON with keys:\n"
            '{"index_html": string, "styles_css": string, "components": [string], '
            '"notes_md": string}'
        )

        return self._engine._call(
            system=system,
            user_text=user,
            image_paths=reference_images or [],
            model=model,
            temperature=0.2,
            max_tokens=3500,
        )

    def refine(
        self,
        *,
        url: str,
        specs_by_device: dict[str, Any],
        mismatch_report: dict[str, Any],
        similarity_scores: dict[str, Any] | None = None,
        current_index_html: str,
        current_styles_css: str,
        reference_images: list[Path] | None,
        model: str | None = None,
    ) -> dict[str, Any]:
        system = (
            "You are a senior front-end engineer fixing a clean-room HTML/CSS clone. "
            "Apply targeted fixes to match the snapshot-driven specs and the mismatch report. "
            "Do NOT add third-party branding, fonts, assets, or text. "
            "Keep copy original and generic. Return STRICT JSON only."
        )

        user = (
            "Refine the clone to improve visual similarity.\n\n"
            f"URL: {url}\n\n"
            "Specs by device (JSON):\n"
            f"{json.dumps(specs_by_device, indent=2)[:12000]}\n\n"
            "Similarity scores from the validator (JSON):\n"
            f"{json.dumps(similarity_scores or {}, indent=2)[:6000]}\n\n"
            "Mismatch report (JSON):\n"
            f"{json.dumps(mismatch_report, indent=2)[:8000]}\n\n"
            "Current index.html:\n"
            f"```html\n{current_index_html[:14000]}\n```\n\n"
            "Current styles.css:\n"
            f"```css\n{current_styles_css[:14000]}\n```\n\n"
            "Constraints:\n"
            "- Prioritize fixing the lowest-scoring viewport/sections first.\n"
            "- Keep one .rtk-section per spec section, ordered top-to-bottom.\n"
            "- Do not add third-party text/assets; use placeholders and original copy.\n\n"
            "Return JSON with keys:\n"
            '{"index_html": string, "styles_css": string, "change_summary": [string]}'
        )

        return self._engine._call(
            system=system,
            user_text=user,
            image_paths=reference_images or [],
            model=model,
            temperature=0.2,
            max_tokens=3500,
        )


class OpenAICloneMismatchEngine:
    """Generate a structured mismatch report given original vs clone screenshots."""

    def __init__(self) -> None:
        self._engine = OpenAIVisionJsonEngine()

    def report(
        self,
        *,
        url: str,
        device: str,
        label: str | None = None,
        original_image: Path,
        clone_image: Path,
        model: str | None = None,
    ) -> dict[str, Any]:
        system = (
            "You are a strict UI diff assistant. Compare the two screenshots. "
            "Return JSON only describing likely mismatches and actionable CSS/structure fixes."
        )

        user = (
            f"Target URL: {url}\nDevice: {device}\nLabel: {label or ''}\n\n"
            "First image is ORIGINAL snapshot. Second image is CLONE render.\n"
            "Return JSON with keys:\n"
            '{"missing_sections": [string], "layout": [string], "spacing": [string], '
            '"typography": [string], "media": [string], "responsive": [string], '
            '"suggested_changes": [string]}\n'
        )

        return self._engine._call(
            system=system,
            user_text=user,
            image_paths=[original_image, clone_image],
            model=model,
            temperature=0.2,
            max_tokens=1200,
        )
