from __future__ import annotations

import contextlib
import hashlib
import json
import os
import shutil
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

from research_toolkit.infra.clock import UtcClock
from research_toolkit.infra.id_gen import DeterministicIdGenerator
from research_toolkit.infra.reviewers.gemini_multimodal import GeminiLayoutAnalyzer
from research_toolkit.site.core.entities import SnapOptions, Viewport
from research_toolkit.site.core.interfaces import SiteRepository
from research_toolkit.site.infra.openai_chatgpt import (
    OpenAICloneCodegenEngine,
    OpenAICloneMismatchEngine,
    OpenAISnapshotSpecEngine,
)
from research_toolkit.site.infra.selector_file import load_named_selectors
from research_toolkit.site.use_cases.snap import SnapRequest, SnapUseCase


def _safe_domain(url: str) -> str:
    try:
        host = urlparse(url).netloc
    except Exception:
        host = ""
    host = host or "site"
    return host.replace(":", "_")


def _ts_slug(dt: datetime) -> str:
    return dt.replace(microsecond=0).strftime("%Y-%m-%dT%H%M%SZ")


def _read_json(path: Path) -> Any:  # noqa: ANN401
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return None


def _best_effort_tokens(*, css_vars: dict[str, Any]) -> dict[str, Any]:
    colors: dict[str, str] = {}
    for k, v in css_vars.items():
        if not isinstance(k, str):
            continue
        if not isinstance(v, (str, int, float)):
            continue
        lk = k.lower()
        if "color" in lk or lk.startswith("--color"):
            colors[k] = str(v)

    return {
        "css_vars": css_vars,
        "derived": {
            "colors": colors,
            "typography": {
                "font_stack": [
                    "system-ui",
                    "-apple-system",
                    "Segoe UI",
                    "Roboto",
                    "Ubuntu",
                    "Cantarell",
                    "Noto Sans",
                    "Helvetica",
                    "Arial",
                    "sans-serif",
                ],
                "base_px": 16,
                "scale": [12, 14, 16, 18, 20, 24, 30, 36, 48],
            },
            "spacing_px": [0, 4, 8, 12, 16, 24, 32, 48, 64, 96],
            "content_max_width_px": 1200,
        },
        "notes": [
            "Tokens are best-effort hints extracted from a snapshot session.",
            "Do not copy third-party CSS/fonts/assets unless you have explicit rights.",
        ],
    }


def _is_hex_color(value: str) -> bool:
    v = (value or "").strip()
    if len(v) != 7 or not v.startswith("#"):
        return False
    try:
        int(v[1:], 16)
        return True
    except Exception:
        return False


def _nudge_hex_color(value: str, *, seed: str, key: str) -> str:
    """Deterministically nudge a hex color so we avoid byte-for-byte copying."""
    if not _is_hex_color(value):
        return value
    h = hashlib.sha256(f"{seed}:{key}:{value}".encode("utf-8")).digest()
    # Small +/- adjustments per channel (never all zero).
    deltas = [int(h[i] % 11) - 5 for i in range(3)]
    if deltas == [0, 0, 0]:
        deltas[0] = 3
    r = int(value[1:3], 16)
    g = int(value[3:5], 16)
    b = int(value[5:7], 16)
    r2 = max(0, min(255, r + deltas[0]))
    g2 = max(0, min(255, g + deltas[1]))
    b2 = max(0, min(255, b + deltas[2]))
    return f"#{r2:02x}{g2:02x}{b2:02x}"


def _apply_inspired_safety_to_spec(*, spec: dict[str, Any], seed: str) -> dict[str, Any]:
    """Sanitize a snapshot-derived spec so outputs remain legally safe."""
    tokens = spec.get("tokens") if isinstance(spec.get("tokens"), dict) else None
    if isinstance(tokens, dict):
        colors = tokens.get("colors") if isinstance(tokens.get("colors"), dict) else None
        if isinstance(colors, dict):
            for k, v in list(colors.items()):
                if isinstance(v, str) and _is_hex_color(v):
                    colors[str(k)] = _nudge_hex_color(v, seed=seed, key=f"tokens.colors.{k}")

        typography = (
            tokens.get("typography") if isinstance(tokens.get("typography"), dict) else None
        )
        if isinstance(typography, dict):
            typography["font_family"] = (
                "Inter, system-ui, -apple-system, Segoe UI, Roboto, Ubuntu, Cantarell, "
                "Noto Sans, Helvetica, Arial, sans-serif"
            )

    return spec


def _apply_inspired_safety_to_tokens(*, tokens: dict[str, Any], seed: str) -> dict[str, Any]:
    colors = tokens.get("colors") if isinstance(tokens.get("colors"), dict) else None
    if isinstance(colors, dict):
        for k, v in list(colors.items()):
            if isinstance(v, str) and _is_hex_color(v):
                colors[str(k)] = _nudge_hex_color(v, seed=seed, key=f"tokens.colors.{k}")

    typography = tokens.get("typography") if isinstance(tokens.get("typography"), dict) else None
    if isinstance(typography, dict):
        typography["font_family"] = (
            "Inter, system-ui, -apple-system, Segoe UI, Roboto, Ubuntu, Cantarell, "
            "Noto Sans, Helvetica, Arial, sans-serif"
        )
    return tokens


def _copytree_best_effort(src: Path, dst: Path) -> None:
    if not src.exists():
        return
    dst.mkdir(parents=True, exist_ok=True)
    for p in src.rglob("*"):
        rel = p.relative_to(src)
        out = dst / rel
        if p.is_dir():
            out.mkdir(parents=True, exist_ok=True)
        else:
            out.parent.mkdir(parents=True, exist_ok=True)
            with contextlib.suppress(Exception):
                shutil.copy2(p, out)


def _materialize_reference_snapshots(
    *,
    out_dir: Path,
    session_dirs: dict[str, str],
    devices: list[str],
) -> None:
    """Copy reference snapshot images into the clone output for reproducibility."""
    out_dir.mkdir(parents=True, exist_ok=True)
    for dev in devices:
        sess_str = session_dirs.get(dev) or ""
        if not sess_str.strip():
            continue
        sess = Path(sess_str)
        src = sess / "snapshots" / dev
        dst = out_dir / dev
        dst.mkdir(parents=True, exist_ok=True)
        for name in ["above-fold.png", "full.png"]:
            p = src / name
            if p.exists():
                with contextlib.suppress(Exception):
                    shutil.copy2(p, dst / name)
        if (src / "sections").exists():
            _copytree_best_effort(src / "sections", dst / "sections")


def _looks_like_color(value: str) -> bool:
    v = value.strip().lower()
    return (
        v.startswith("#")
        or v.startswith("rgb(")
        or v.startswith("rgba(")
        or v.startswith("hsl(")
        or v.startswith("hsla(")
    )


def _component_map(*, sections: list[dict[str, Any]]) -> list[dict[str, Any]]:
    items: list[dict[str, Any]] = []

    # Stable skeleton first.
    items.append({"name": "header", "selector": "header", "suggested_component": "Header"})
    items.append({"name": "nav", "selector": "nav", "suggested_component": "Nav"})

    for s in sections:
        if not isinstance(s, dict):
            continue
        name = str(s.get("name") or "section")
        selector = s.get("selector")
        bbox = s.get("bbox")
        suggested_component = "".join(
            [
                part.capitalize()
                for part in name.replace("-", "_").split("_")
                if part
            ]
        )
        items.append(
            {
                "name": name,
                "selector": selector,
                "suggested_component": suggested_component or "Section",
                "bbox": bbox,
            }
        )

    items.append({"name": "footer", "selector": "footer", "suggested_component": "Footer"})
    return items


def _library_clone_dir(*, project_root: Path, workspace: str, domain: str, slug: str) -> Path:
    # Store under the standard library folder (consistent with site sessions).
    return (
        project_root
        / "research_library"
        / "sites"
        / "workspaces"
        / workspace
        / "clones"
        / domain
        / slug
    )


def _is_gemini_configured() -> bool:
    import os

    return bool(os.getenv("GEMINI_API_KEY") or os.getenv("GOOGLE_API_KEY"))


def _normalize_devices(devices: list[str] | None) -> list[str]:
    if not devices:
        return ["desktop", "mobile"]
    out: list[str] = []
    for d in devices:
        dd = str(d or "").strip().lower()
        if not dd:
            continue
        if dd not in {"desktop", "mobile", "tablet"}:
            raise ValueError(f"Unsupported device: {d}")
        if dd not in out:
            out.append(dd)
    return out or ["desktop", "mobile"]


def _parse_sections_mode(mode: str | None) -> tuple[str, str | None]:
    m = (mode or "auto").strip()
    if m in {"auto", "none"}:
        return m, None
    if m.startswith("file:"):
        return "file", m[len("file:") :].strip()
    raise ValueError("--sections must be auto|none|file:<path>")


def _iter_image_paths_for_sessions(session_dirs: dict[str, str]) -> list[str]:
    out: list[str] = []
    for device, d in session_dirs.items():
        base = Path(d) / "snapshots" / device
        for rel in ["above-fold.png", "full.png"]:
            p = base / rel
            if p.exists():
                out.append(str(p))
        sec_dir = base / "sections"
        if sec_dir.exists():
            for p in sorted(sec_dir.glob("*.png")):
                out.append(str(p))
    return out


def _device_snapshot_images(session_dir: Path, *, device: str) -> dict[str, list[Path]]:
    """Return important snapshot image paths for a device."""
    base = session_dir / "snapshots" / device
    out: dict[str, list[Path]] = {"full": [], "above_fold": [], "sections": []}
    if (base / "full.png").exists():
        out["full"].append(base / "full.png")
    if (base / "above-fold.png").exists():
        out["above_fold"].append(base / "above-fold.png")
    sec_dir = base / "sections"
    if sec_dir.exists():
        out["sections"].extend(sorted(sec_dir.glob("*.png"))[:12])
    return out


def _read_text(path: Path) -> str:
    try:
        return path.read_text(encoding="utf-8")
    except Exception:
        return ""


def _media_placeholders_html(media_slots: Any) -> list[str]:  # noqa: ANN401
    out: list[str] = []
    slots = media_slots if isinstance(media_slots, list) else []
    for slot in slots[:6]:
        if not isinstance(slot, dict):
            continue
        kind = str(slot.get("kind") or "image").strip().lower()
        aspect = str(slot.get("aspect_ratio") or "16/9")
        pos = str(slot.get("position") or "")
        note = str(slot.get("notes") or "")

        out.append(
            f"          <div class=\"rtk-media\" data-kind=\"{kind}\" data-position=\"{pos}\" "
            f"style=\"aspect-ratio:{aspect};\">"
        )
        if kind == "video":
            out.append("            <video controls muted playsinline preload=\"none\"></video>")
        elif kind == "audio":
            out.append("            <audio controls preload=\"none\"></audio>")
        else:
            out.append("            <img alt=\"Placeholder image\" />")
        if note:
            out.append(f"            <p class=\"rtk-media-note\">{note}</p>")
        out.append("          </div>")
    return out


def _render_clone_screenshots(
    *,
    clone_dir: Path,
    out_dir: Path,
    devices: list[str],
    timeout_ms: int = 30_000,
) -> dict[str, str]:
    """Render a static clone directory via Playwright and save screenshots."""
    import functools
    import http.server
    import socketserver

    from playwright.sync_api import sync_playwright  # type: ignore

    out_dir.mkdir(parents=True, exist_ok=True)

    class _QuietHTTPRequestHandler(http.server.SimpleHTTPRequestHandler):
        def log_message(self, format: str, *args: object) -> None:  # noqa: A002, ARG002
            return

    handler = functools.partial(
        _QuietHTTPRequestHandler,
        directory=str(clone_dir),
    )

    # Bind an ephemeral port.
    with socketserver.TCPServer(("127.0.0.1", 0), handler) as httpd:
        httpd.allow_reuse_address = True
        host, port = httpd.server_address
        url = f"http://{host}:{port}/"

        import threading

        t = threading.Thread(target=httpd.serve_forever, daemon=True)
        t.start()

        shots: dict[str, str] = {}
        with sync_playwright() as p:
            browser = p.chromium.launch(headless=True)
            try:
                for device in devices:
                    if device == "mobile":
                        viewport = {"width": 390, "height": 844}
                    elif device == "tablet":
                        viewport = {"width": 834, "height": 1112}
                    else:
                        viewport = {"width": 1440, "height": 900}

                    context = browser.new_context(viewport=viewport)
                    page = context.new_page()
                    try:
                        page.goto(url, wait_until="load", timeout=timeout_ms)
                        page.wait_for_timeout(250)

                        above_path = out_dir / f"{device}_above-fold.png"
                        page.screenshot(path=str(above_path), full_page=False)
                        shots[f"{device}.above_fold"] = str(above_path)

                        full_path = out_dir / f"{device}_full.png"
                        page.screenshot(path=str(full_path), full_page=True)
                        shots[f"{device}.full"] = str(full_path)

                        # Best-effort per-section screenshots: compare by index/order.
                        try:
                            locs = page.locator(".rtk-section")
                            n = min(locs.count(), 8)
                            sec_out = out_dir / device / "sections"
                            sec_out.mkdir(parents=True, exist_ok=True)
                            for i in range(n):
                                pth = sec_out / f"{i+1:02d}.png"
                                locs.nth(i).screenshot(path=str(pth))
                            shots[f"{device}.sections_dir"] = str(sec_out)
                        except Exception:
                            pass
                    finally:
                        with contextlib.suppress(Exception):
                            context.close()
            finally:
                with contextlib.suppress(Exception):
                    browser.close()
        with contextlib.suppress(Exception):
            httpd.shutdown()
        return shots


def _pixel_similarity(a_path: Path, b_path: Path) -> float:
    """Return a basic pixel similarity score in [0,1]."""
    try:
        from PIL import Image, ImageChops, ImageStat
    except Exception as e:  # noqa: BLE001
        raise RuntimeError("Similarity comparison requires Pillow (pillow).") from e

    with Image.open(a_path) as a, Image.open(b_path) as b:
        a2 = a.convert("RGB")
        b2 = b.convert("RGB")
        if b2.size != a2.size:
            b2 = b2.resize(a2.size, resample=Image.Resampling.LANCZOS)
        diff = ImageChops.difference(a2, b2)
        stat = ImageStat.Stat(diff)
        rms = stat.rms or [0.0, 0.0, 0.0]
        rms_avg = float(sum(rms) / max(1, len(rms)))
        score = 1.0 - min(1.0, rms_avg / 255.0)
        return max(0.0, min(1.0, score))


def _compare_images(
    *,
    reference_sessions: dict[str, str],
    clone_shots: dict[str, str],
) -> dict[str, Any]:
    scores: dict[str, Any] = {"viewports": {}, "sections": {}}
    overall: list[float] = []

    for device, sess_dir in reference_sessions.items():
        ref_base = Path(sess_dir) / "snapshots" / device
        ref_above = ref_base / "above-fold.png"
        ref_full = ref_base / "full.png"

        dev_scores: dict[str, float] = {}
        if ref_above.exists() and (p := clone_shots.get(f"{device}.above_fold")):
            dev_scores["above_fold"] = _pixel_similarity(ref_above, Path(p))
            overall.append(dev_scores["above_fold"])
        if ref_full.exists() and (p := clone_shots.get(f"{device}.full")):
            dev_scores["full"] = _pixel_similarity(ref_full, Path(p))
            overall.append(dev_scores["full"])
        scores["viewports"][device] = dev_scores

        ref_sec_dir = ref_base / "sections"
        clone_sec_dir = clone_shots.get(f"{device}.sections_dir")
        if ref_sec_dir.exists() and clone_sec_dir:
            ref_secs = sorted(ref_sec_dir.glob("*.png"))
            clone_secs = sorted(Path(clone_sec_dir).glob("*.png"))
            n = min(len(ref_secs), len(clone_secs), 8)
            sec_scores: list[dict[str, Any]] = []
            for i in range(n):
                s = _pixel_similarity(ref_secs[i], clone_secs[i])
                sec_scores.append(
                    {
                        "index": i + 1,
                        "reference": str(ref_secs[i]),
                        "clone": str(clone_secs[i]),
                        "score": s,
                    }
                )
                overall.append(s)
            scores["sections"][device] = sec_scores

    scores["overall"] = float(sum(overall) / len(overall)) if overall else 0.0
    return scores


def _write_runnable_site(
    *,
    out_dir: Path,
    domain: str,
    sections: list[dict[str, Any]],
    tokens: dict[str, Any],
) -> None:
    out_dir.mkdir(parents=True, exist_ok=True)

    css_vars = tokens.get("css_vars") if isinstance(tokens.get("css_vars"), dict) else {}
    colors = tokens.get("colors") if isinstance(tokens.get("colors"), dict) else {}
    typo = tokens.get("typography") if isinstance(tokens.get("typography"), dict) else {}
    spacing = tokens.get("spacing") if isinstance(tokens.get("spacing"), dict) else {}
    layout = tokens.get("layout") if isinstance(tokens.get("layout"), dict) else {}

    bg = colors.get("background") if isinstance(colors.get("background"), str) else None
    fg = colors.get("foreground") if isinstance(colors.get("foreground"), str) else None
    primary = colors.get("primary") if isinstance(colors.get("primary"), str) else "#2563eb"
    border = colors.get("border") if isinstance(colors.get("border"), str) else "rgba(0,0,0,0.1)"

    # Heuristic fallback from extracted vars.
    if not bg or not fg:
        for k, v in css_vars.items():
            if not isinstance(k, str) or not isinstance(v, str):
                continue
            lk = k.lower()
            if not bg and "background" in lk and _looks_like_color(v):
                bg = v
            if not fg and ("text" in lk or "foreground" in lk) and _looks_like_color(v):
                fg = v
            if bg and fg:
                break

    # The clone should not include third-party CSS/fonts. We generate a clean base.
    styles = [
        ":root {",
        f"  --bg: {bg or '#ffffff'};",
        f"  --fg: {fg or '#111111'};",
        f"  --primary: {primary};",
        "  --muted: #666666;",
        f"  --border: {border};",
        f"  --maxw: {int(layout.get('container_max_px') or 1200)}px;",
        f"  --space-xs: {int(spacing.get('xs') or 6)}px;",
        f"  --space-sm: {int(spacing.get('sm') or 10)}px;",
        f"  --space-md: {int(spacing.get('md') or 16)}px;",
        f"  --space-lg: {int(spacing.get('lg') or 24)}px;",
        f"  --space-xl: {int(spacing.get('xl') or 32)}px;",
        f"  --section-py: {int(layout.get('section_pad_y') or 28)}px;",
        f"  --section-px: {int(layout.get('section_pad_x') or 20)}px;",
        f"  --section-gap: {int(layout.get('section_gap') or 18)}px;",
        "  --radius: 12px;",
        "}",
    ]

    # Optionally mirror a few extracted vars as hints.
    for k, v in css_vars.items():
        if isinstance(k, str) and k.startswith("--") and isinstance(v, (str, int, float)):
            styles.insert(-1, f"  {k}: {v};")

    styles.extend(
        [
            "*{box-sizing:border-box}",
            "html,body{height:100%}",
            (
                "body{margin:0;background:var(--bg);color:var(--fg);"
                "font-family:system-ui,-apple-system,Segoe UI,Roboto,Ubuntu,"
                "Cantarell,Noto Sans,Helvetica,Arial,sans-serif;line-height:1.5}"
            ),
            "a{color:inherit}",
            f"html{{font-size:{int(typo.get('base_px') or 16)}px}}",
            ".container{max-width:var(--maxw);margin:0 auto;padding:0 var(--space-md)}",
            "header{border-bottom:1px solid var(--border);padding:var(--space-lg) 0}",
            "nav{display:flex;gap:var(--space-md);flex-wrap:wrap;color:var(--muted);font-size:0.875rem}",
            "main{padding:var(--space-xl) 0}",
            ".rtk-section{padding:var(--section-py) 0;border-bottom:1px solid var(--border)}",
            (
                ".card{border:1px solid var(--border);border-radius:var(--radius);"
                "padding:var(--space-lg)}"
            ),
            "h1{font-size:2rem;margin:0 0 var(--space-sm) 0}",
            "h2{font-size:1.375rem;margin:0 0 var(--space-xs) 0}",
            "p{margin:0 0 var(--space-sm) 0;color:var(--muted)}",
            (
                ".rtk-media{border:1px dashed var(--border);border-radius:var(--radius);"
                "margin:var(--space-md) 0;background:rgba(0,0,0,0.02);"
                "display:flex;align-items:center;justify-content:center;overflow:hidden}"
            ),
            ".rtk-media img{width:100%;height:100%;object-fit:cover;display:block}",
            ".rtk-media video{width:100%;height:100%;display:block;background:black}",
            ".rtk-media audio{width:100%}",
            ".rtk-media-note{font-size:0.75rem;color:var(--muted);padding:8px}",
            "button,.btn{background:var(--primary);color:white;border:none;",
            "border-radius:10px;padding:10px 14px;font-weight:600}",
            "footer{padding:var(--space-xl) 0;color:var(--muted);font-size:0.875rem}",
            "@media (max-width: 768px){.container{padding:0 var(--space-sm)}}",
        ]
    )

    (out_dir / "styles.css").write_text("\n".join(styles) + "\n", encoding="utf-8")

    # HTML skeleton.
    # Avoid copying original text/markup; use placeholders.
    section_html: list[str] = []
    for idx, s in enumerate(sections, start=1):
        if not isinstance(s, dict):
            continue
        name = str(s.get("name") or f"section_{idx:02d}")
        role = str(s.get("role") or "section")
        layout_spec = s.get("layout") if isinstance(s.get("layout"), dict) else {}
        mode = str(layout_spec.get("mode") or "stack")
        columns = int(layout_spec.get("columns") or 1)
        approx = s.get("approx_dimensions") if isinstance(s.get("approx_dimensions"), dict) else {}
        min_h = approx.get("min_height_px") if isinstance(approx, dict) else None
        if isinstance(min_h, (int, float)) and min_h > 0:
            min_h = int(max(120, min(1800, min_h)))
        else:
            min_h = None

        style_attr = f" style=\"min-height:{min_h}px\"" if min_h else ""
        if mode == "grid":
            mode_cls = "layout-grid"
        elif mode == "flex":
            mode_cls = "layout-flex"
        else:
            mode_cls = "layout-stack"
        cols_attr = f" data-columns=\"{columns}\"" if columns > 1 else ""
        section_open = (
            f"    <section class=\"rtk-section {mode_cls}\" "
            f"data-section=\"{name}\" data-role=\"{role}\"{cols_attr}{style_attr}>"
        )
        section_html.extend(
            [
                section_open,
                "      <div class=\"container\">",
                "        <div class=\"card\">",
                f"          <h2>{role.replace('_', ' ').title()}</h2>",
                (
                    "          <p>Placeholder content. Replace with licensed/custom copy "
                    "and assets.</p>"
                ),
                *(
                    _media_placeholders_html(s.get("media_slots"))
                    if isinstance(s.get("media_slots"), list)
                    else []
                ),
                "          <button class=\"btn\" type=\"button\">Call to action</button>",
                "        </div>",
                "      </div>",
                "    </section>",
            ]
        )

    html = "\n".join(
        [
            "<!doctype html>",
            "<html lang=\"en\">",
            "  <head>",
            "    <meta charset=\"utf-8\" />",
            "    <meta name=\"viewport\" content=\"width=device-width, initial-scale=1\" />",
            f"    <title>Local Clone • {domain}</title>",
            "    <link rel=\"stylesheet\" href=\"./styles.css\" />",
            "  </head>",
            "  <body>",
            "    <header>",
            "      <div class=\"container\">",
            f"        <h1>Local Clone: {domain}</h1>",
            "        <nav>",
            "          <a href=\"#\">Home</a>",
            "          <a href=\"#\">Section</a>",
            "          <a href=\"#\">About</a>",
            "        </nav>",
            "      </div>",
            "    </header>",
            "    <main>",
            *section_html,
            "    </main>",
            "    <footer>",
            "      <div class=\"container\">",
            "        <p>Generated clone skeleton. No third-party assets are copied.</p>",
            "      </div>",
            "    </footer>",
            "  </body>",
            "</html>",
        ]
    )
    (out_dir / "index.html").write_text(html + "\n", encoding="utf-8")


@dataclass(frozen=True)
class CloneProjectRequest:
    workspace: str
    url: str
    project_root: Path
    mode: str = "inspired"  # inspired (safe clean-room recreation)
    include_css_hints: bool = True
    snap: bool = True
    use_snapshots: bool = True
    analysis_engine: str = "both"  # gemini|openai|both
    use_gemini: bool | None = None
    gemini_model: str | None = None
    openai_model: str | None = None
    iterations: int = 5
    similarity_threshold: float = 0.85
    strict: bool = False
    media_mode: str = "metadata"  # placeholder|metadata|download-if-allowed
    devices: list[str] | None = None
    sections: str | None = "auto"


@dataclass(frozen=True)
class CloneProjectResult:
    clone_id: str
    clone_dir: str
    domain: str
    sessions: dict[str, dict[str, str]]
    gemini_layout_json: str | None
    validation_report_json: str


class CloneProjectUseCase:
    def __init__(
        self,
        *,
        snap_uc: SnapUseCase,
        repo: SiteRepository,
        id_generator: DeterministicIdGenerator,
        clock: UtcClock,
    ) -> None:
        self._snap_uc = snap_uc
        self._repo = repo
        self._id_gen = id_generator
        self._clock = clock

    def execute(self, request: CloneProjectRequest) -> CloneProjectResult:
        created_at = self._clock.now()
        clone_id = self._id_gen.new_id(created_at=created_at, query=request.url)
        domain = _safe_domain(request.url)

        mode = (request.mode or "inspired").strip().lower() or "inspired"
        if mode != "inspired":
            mode = "inspired"

        slug = f"{_ts_slug(created_at)}_{clone_id}"
        clone_dir = _library_clone_dir(
            project_root=request.project_root,
            workspace=request.workspace,
            domain=domain,
            slug=slug,
        )
        clone_dir.mkdir(parents=True, exist_ok=True)

        # Root layout (required outputs):
        #   snapshots/ (reference)
        #   analysis/
        #   clone/ (runnable project)
        #   clone_screenshots/
        snapshots_out_dir = clone_dir / "snapshots"
        project_dir = clone_dir / "clone"
        project_dir.mkdir(parents=True, exist_ok=True)
        clone_screenshots_dir = clone_dir / "clone_screenshots"
        clone_screenshots_dir.mkdir(parents=True, exist_ok=True)

        # For compatibility, keep the old clones/ path as a symlink when possible.
        legacy_dir = request.project_root / "clones" / domain / slug
        legacy_dir.parent.mkdir(parents=True, exist_ok=True)
        with contextlib.suppress(Exception):
            if not legacy_dir.exists():
                legacy_dir.symlink_to(clone_dir, target_is_directory=True)

        # Stage 1: capture (or reuse) snapshots. These are the ground truth.
        devices = _normalize_devices(request.devices)
        sections_mode, sections_file = _parse_sections_mode(request.sections)

        selectors = []
        sections_auto = False
        if sections_mode == "auto":
            sections_auto = True
        elif sections_mode == "file":
            if not sections_file:
                raise ValueError("--sections file:<path> requires a path")
            selectors = load_named_selectors(sections_file)
        elif sections_mode == "none":
            selectors = []
            sections_auto = False

        session_dirs: dict[str, str] = {}
        session_ids: dict[str, str] = {}

        if request.snap:
            for dev in devices:
                if dev == "mobile":
                    viewport = Viewport(width=390, height=844, device_scale_factor=1)
                elif dev == "tablet":
                    viewport = Viewport(width=834, height=1112, device_scale_factor=1)
                else:
                    viewport = Viewport(width=1440, height=900, device_scale_factor=1)

                opts = SnapOptions(
                    device=dev,
                    viewport=viewport,
                    full_page=True,
                    above_fold=True,
                    selector=None,
                    sections_auto=sections_auto,
                    selectors=selectors,
                    crop=None,
                    wait_until="load",
                    delay_ms=0,
                    headers_path=None,
                    cookies_path=None,
                    image_format="png",
                    timeout_ms=60_000,
                    save_dom=False,
                )
                res = self._snap_uc.execute(
                    SnapRequest(url=request.url, workspace=request.workspace, options=opts)
                )
                session_dirs[dev] = res.session_dir
                session_ids[dev] = res.session_id
        else:
            for dev in devices:
                p = self._repo.latest_session_dir_for_device(
                    workspace=request.workspace,
                    domain=domain,
                    device=dev,
                )
                if not p:
                    raise KeyError(
                        f"No existing snapshot session found for domain={domain} device={dev}. "
                        "Re-run with --snap or capture snapshots first."
                    )
                session_dirs[dev] = p
                meta0 = _read_json(Path(p) / "metadata.json")
                sid = meta0.get("id") if isinstance(meta0, dict) else None
                session_ids[dev] = str(sid or "")

        sessions: dict[str, dict[str, str]] = {
            dev: {"id": session_ids.get(dev, ""), "dir": session_dirs.get(dev, "")}
            for dev in devices
        }

        primary_dev = "desktop" if "desktop" in devices else devices[0]
        primary_session_dir = Path(session_dirs[primary_dev])

        meta = _read_json(primary_session_dir / "metadata.json")
        sections_doc = _read_json(primary_session_dir / "sections.json")
        css_vars_doc = _read_json(primary_session_dir / "page" / "css_vars.json")
        css_links_doc = _read_json(primary_session_dir / "page" / "css_links.json")
        assets_doc = _read_json(primary_session_dir / "page" / "assets.json")

        sections = []
        if isinstance(sections_doc, dict) and isinstance(sections_doc.get("sections"), list):
            sections = [s for s in sections_doc["sections"] if isinstance(s, dict)]

        css_vars: dict[str, Any] = css_vars_doc if isinstance(css_vars_doc, dict) else {}
        css_links = css_links_doc if isinstance(css_links_doc, list) else []
        assets = assets_doc if isinstance(assets_doc, list) else []

        # Snapshot-driven cloning requires snapshot images to exist.
        if request.use_snapshots:
            missing: list[str] = []
            for dev in devices:
                base = Path(session_dirs[dev]) / "snapshots" / dev
                if not (base / "above-fold.png").exists():
                    missing.append(f"{dev}:above-fold.png")
                if not (base / "full.png").exists():
                    missing.append(f"{dev}:full.png")
            if missing:
                raise FileNotFoundError(
                    "Missing required snapshot images (re-run with --snap): "
                    + ", ".join(missing)
                )

        # Stage 2/3: skeleton + tokens
        tokens = _best_effort_tokens(css_vars=css_vars if request.include_css_hints else {})

        analysis_engine = (request.analysis_engine or "both").strip().lower()
        if analysis_engine not in {"gemini", "openai", "both"}:
            raise ValueError("--analysis-engine must be gemini|openai|both")

        if analysis_engine in {"openai", "both"} and not os.getenv("OPENAI_API_KEY"):
            if request.strict:
                raise RuntimeError(
                    "Strict mode with OpenAI analysis requires OPENAI_API_KEY. "
                    "Set OPENAI_API_KEY or use --analysis-engine gemini."
                )

        media_mode = (request.media_mode or "placeholder").strip().lower()
        if media_mode not in {"placeholder", "metadata", "download-if-allowed"}:
            raise ValueError("--media-mode must be placeholder|metadata|download-if-allowed")

        # Persist a snapshot + asset manifest for reproducibility.
        analysis_dir = clone_dir / "analysis"
        analysis_dir.mkdir(parents=True, exist_ok=True)
        snapshot_manifest = {
            "url": request.url,
            "domain": domain,
            "devices": devices,
            "sessions": sessions,
        }
        (analysis_dir / "snapshot_manifest.json").write_text(
            json.dumps(snapshot_manifest, indent=2),
            encoding="utf-8",
        )

        if media_mode in {"metadata", "download-if-allowed"}:
            (analysis_dir / "media_manifest.json").write_text(
                json.dumps({"assets": assets}, indent=2),
                encoding="utf-8",
            )

        # Stage 2: Snapshot-driven spec extraction (Gemini and/or OpenAI vision).
        use_gemini = request.use_gemini
        if use_gemini is None:
            # In inspired mode we require Gemini unless the user explicitly disables it.
            use_gemini = True if mode == "inspired" else _is_gemini_configured()

        if mode == "inspired" and analysis_engine in {"gemini", "both"}:
            if use_gemini is not False and not _is_gemini_configured():
                raise RuntimeError(
                    "Gemini is required for --mode inspired. Set GEMINI_API_KEY (or GOOGLE_API_KEY) "
                    "in your environment/.env, or pass --no-use-gemini (not recommended)."
                )

        gemini_dir = clone_dir / "gemini"
        gemini_dir.mkdir(parents=True, exist_ok=True)
        gemini_layout_path: str | None = None
        gemini_spec: dict[str, Any] | None = None

        gemini_specs_by_device: dict[str, dict[str, Any]] = {}

        specs_by_device: dict[str, Any] = {}

        # Per-device specs are the primary constraints for generation.
        if (
            request.use_snapshots
            and analysis_engine in {"gemini", "both"}
            and use_gemini
            and _is_gemini_configured()
        ):
            analyzer = GeminiLayoutAnalyzer()
            for dev in devices:
                dev_dir = Path(session_dirs[dev])
                imgs = _device_snapshot_images(dev_dir, device=dev)
                # Keep the multimodal prompt bounded: too many images can cause
                # truncated/invalid JSON responses.
                image_paths = (
                    imgs["above_fold"][:1]
                    + imgs["full"][:1]
                    + imgs["sections"][:6]
                )
                try:
                    spec, md = analyzer.analyze_layout(
                        image_paths=[str(p) for p in image_paths],
                        model=request.gemini_model,
                        page_url=request.url,
                        context_json={
                            "device": dev,
                            "devices": devices,
                            "sections_mode": sections_mode,
                            "note": "Snapshot-driven spec extraction.",
                        },
                        want_markdown=True,
                    )
                    specs_by_device[dev] = spec
                    gemini_specs_by_device[dev] = spec
                    if mode == "inspired" and isinstance(spec, dict):
                        _apply_inspired_safety_to_spec(spec=spec, seed=clone_id)
                    (analysis_dir / f"spec_{dev}.gemini.json").write_text(
                        json.dumps(spec, indent=2),
                        encoding="utf-8",
                    )
                    if md:
                        (analysis_dir / f"spec_{dev}.gemini.md").write_text(
                            md,
                            encoding="utf-8",
                        )
                except Exception as e:  # noqa: BLE001
                    # Gemini is best-effort in "both" mode; OpenAI can fill the gap.
                    (analysis_dir / f"spec_{dev}.gemini_error.txt").write_text(
                        f"{type(e).__name__}: {e}\n",
                        encoding="utf-8",
                    )
                    if analysis_engine == "gemini" or mode == "inspired":
                        raise

        if request.use_snapshots and analysis_engine in {"openai", "both"}:
            # OpenAI spec extraction is optional in "both" (Gemini is usually enough),
            # but can be used as fallback when Gemini is unavailable.
            with contextlib.suppress(Exception):
                spec_engine = OpenAISnapshotSpecEngine()
                for dev in devices:
                    if dev in specs_by_device and analysis_engine == "both":
                        continue
                    dev_dir = Path(session_dirs[dev])
                    imgs = _device_snapshot_images(dev_dir, device=dev)
                    image_paths = [
                        p
                        for group in (imgs["above_fold"], imgs["full"], imgs["sections"])
                        for p in group
                    ]
                    spec = spec_engine.extract_spec(
                        url=request.url,
                        device=dev,
                        image_paths=image_paths,
                        context_json={"sections_mode": sections_mode},
                        model=request.openai_model,
                    )
                    if mode == "inspired" and isinstance(spec, dict):
                        _apply_inspired_safety_to_spec(spec=spec, seed=clone_id)
                    specs_by_device[dev] = spec
                    (analysis_dir / f"spec_{dev}.openai.json").write_text(
                        json.dumps(spec, indent=2),
                        encoding="utf-8",
                    )

        # Keep a backwards-compatible Gemini output at the clone root.
        if gemini_specs_by_device.get(primary_dev) and analysis_engine in {"gemini", "both"}:
            gemini_spec = gemini_specs_by_device.get(primary_dev)
            # Required location: analysis/gemini_layout.json
            gemini_layout_path = str(analysis_dir / "gemini_layout.json")
            Path(gemini_layout_path).write_text(json.dumps(gemini_spec, indent=2), encoding="utf-8")
            # Back-compat location: gemini/gemini_layout.json
            (gemini_dir / "gemini_layout.json").write_text(
                json.dumps(gemini_spec, indent=2),
                encoding="utf-8",
            )
        elif use_gemini and not _is_gemini_configured():
            (gemini_dir / "gemini_layout.md").write_text(
                "Gemini not configured (missing GEMINI_API_KEY/GOOGLE_API_KEY).\n",
                encoding="utf-8",
            )

        # Apply snapshot-driven spec guidance when present (never ignore specs).
        primary_spec = (
            specs_by_device.get(primary_dev)
            if isinstance(specs_by_device.get(primary_dev), dict)
            else None
        )
        if isinstance(primary_spec, dict):
            t = primary_spec.get("tokens")
            if isinstance(t, dict):
                tokens = {**tokens, **t}
            sec = primary_spec.get("sections")
            if isinstance(sec, list) and sec:
                new_sections = []
                for i, item in enumerate(sec, start=1):
                    if not isinstance(item, dict):
                        continue
                    name = str(item.get("name") or f"section_{i:02d}")
                    # Prefer new spec field names when provided.
                    role = str(item.get("type") or item.get("role") or "section")
                    layout_spec = item.get("layout") if isinstance(item.get("layout"), dict) else {}
                    approx = (
                        item.get("approx_dimensions")
                        if isinstance(item.get("approx_dimensions"), dict)
                        else {}
                    )
                    min_h = approx.get("min_height_px") if isinstance(approx, dict) else None
                    if not isinstance(min_h, (int, float)):
                        bbox = sections[i - 1].get("bbox") if i - 1 < len(sections) else None
                        min_h = bbox.get("h") if isinstance(bbox, dict) else 0
                    components = (
                        item.get("components")
                        if isinstance(item.get("components"), list)
                        else []
                    )
                    responsive_notes = (
                        item.get("responsive_notes")
                        if isinstance(item.get("responsive_notes"), dict)
                        else {}
                    )
                    media_slots = (
                        item.get("media_slots")
                        if isinstance(item.get("media_slots"), list)
                        else []
                    )
                    new_sections.append(
                        {
                            "name": name,
                            "role": role,
                            "layout": layout_spec,
                            "approx_dimensions": {"min_height_px": int(min_h or 0)},
                            "components": components,
                            "media_slots": media_slots,
                            "notes": str(item.get("notes") or ""),
                            "responsive_notes": responsive_notes,
                        }
                    )
                if new_sections:
                    sections = new_sections

        if mode == "inspired":
            _apply_inspired_safety_to_tokens(tokens=tokens, seed=clone_id)
            # Avoid mirroring extracted third-party CSS vars into generated CSS.
            tokens["css_vars"] = {}

        # Stage 1b: materialize reference snapshots into clone output.
        _materialize_reference_snapshots(
            out_dir=snapshots_out_dir,
            session_dirs=session_dirs,
            devices=devices,
        )

        # Stage 2b: Generate initial code strictly from specs when possible.
        iteration_log_path = clone_dir / "iteration_log.md"
        iteration_lines = [
            "# iteration_log.md",
            "",
            f"URL: {request.url}",
            f"Devices: {', '.join(devices)}",
            f"Analysis engine: {analysis_engine}",
            f"Media mode: {media_mode}",
            "",
        ]

        codegen: OpenAICloneCodegenEngine | None = None
        mismatch_engine: OpenAICloneMismatchEngine | None = None
        if analysis_engine in {"openai", "both"}:
            with contextlib.suppress(Exception):
                codegen = OpenAICloneCodegenEngine()
                mismatch_engine = OpenAICloneMismatchEngine()

        reference_images: list[Path] = []
        for dev in devices:
            dev_dir = Path(session_dirs[dev])
            imgs = _device_snapshot_images(dev_dir, device=dev)
            reference_images.extend(imgs["above_fold"][:1])
            reference_images.extend(imgs["sections"][:2])

        # Initial generation
        generated_via = "fallback"
        if codegen and specs_by_device:
            try:
                out = codegen.generate(
                    url=request.url,
                    specs_by_device=specs_by_device,
                    media_manifest={"assets": assets} if media_mode != "placeholder" else None,
                    reference_images=reference_images,
                    model=request.openai_model,
                )
                index_html = str(out.get("index_html") or "")
                styles_css = str(out.get("styles_css") or "")
                if index_html.strip() and styles_css.strip():
                    (project_dir / "index.html").write_text(
                        index_html.strip() + "\n",
                        encoding="utf-8",
                    )
                    (project_dir / "styles.css").write_text(
                        styles_css.strip() + "\n",
                        encoding="utf-8",
                    )
                    comps = out.get("components") if isinstance(out.get("components"), list) else []
                    (clone_dir / "components.json").write_text(
                        json.dumps(comps, indent=2),
                        encoding="utf-8",
                    )
                    notes_md = str(out.get("notes_md") or "")
                    if notes_md.strip():
                        (analysis_dir / "openai_codegen.md").write_text(
                            notes_md.strip() + "\n",
                            encoding="utf-8",
                        )
                    generated_via = "openai"
            except Exception as e:  # noqa: BLE001
                iteration_lines.append(f"- Initial OpenAI codegen failed: {type(e).__name__}: {e}")

        if generated_via == "fallback":
            _write_runnable_site(out_dir=project_dir, domain=domain, sections=sections, tokens=tokens)
            generated_via = "heuristic"

        # Back-compat: keep root index.html/styles.css if tooling expects it.
        with contextlib.suppress(Exception):
            if not (clone_dir / "index.html").exists() and (project_dir / "index.html").exists():
                (clone_dir / "index.html").symlink_to(project_dir / "index.html")
        with contextlib.suppress(Exception):
            if not (clone_dir / "styles.css").exists() and (project_dir / "styles.css").exists():
                (clone_dir / "styles.css").symlink_to(project_dir / "styles.css")

        iteration_lines.append(f"- Initial generation via: {generated_via}")
        iteration_lines.append("")
        iteration_log_path.write_text("\n".join(iteration_lines) + "\n", encoding="utf-8")

        # Stage 3: iterative render + compare + refine
        validation_dir = clone_dir / "validation"
        reports: list[dict[str, Any]] = []

        css_knobs: dict[str, Any] = {
            "container_max_px": 1200,
            "section_pad_y": 28,
            "section_pad_x": 20,
            "section_gap": 18,
            "base_font_px": 16,
        }

        def apply_knobs_into_tokens() -> None:
            tokens.setdefault("layout", {})
            if isinstance(tokens.get("layout"), dict):
                tokens["layout"].update(css_knobs)
            tokens.setdefault("typography", {})
            if isinstance(tokens.get("typography"), dict):
                tokens["typography"].setdefault("base_px", css_knobs["base_font_px"])

        apply_knobs_into_tokens()

        max_iters = max(1, int(request.iterations or 1))
        threshold = float(request.similarity_threshold or 0.0)

        last_overall: float | None = None
        strict_failed = False
        for it in range(1, max_iters + 1):
            shots: dict[str, str] = {}
            scores: dict[str, Any] = {"overall": 0.0, "viewports": {}, "sections": {}}
            render_error: str | None = None
            try:
                iter_dir = validation_dir / f"iter_{it:02d}"
                iter_dir.mkdir(parents=True, exist_ok=True)
                shots = _render_clone_screenshots(
                    clone_dir=project_dir,
                    out_dir=clone_screenshots_dir / f"iter_{it:02d}",
                    devices=devices,
                )
                scores = _compare_images_from_snapshots_dir(
                    reference_snapshots_dir=snapshots_out_dir,
                    devices=devices,
                    clone_shots=shots,
                )
            except Exception as e:  # noqa: BLE001
                # Best-effort: do not fail cloning if Playwright/Chromium is missing.
                render_error = f"{type(e).__name__}: {e}"

            mismatch: dict[str, Any] | None = None
            if (not render_error) and mismatch_engine and request.use_snapshots:
                mismatch = {"devices": {}}
                for dev in devices:
                    try:
                        dev_dir = Path(session_dirs[dev])
                        mismatch["devices"][dev] = {}

                        ref_base = dev_dir / "snapshots" / dev
                        ref_above = ref_base / "above-fold.png"
                        ref_full = ref_base / "full.png"

                        clone_above = shots.get(f"{dev}.above_fold")
                        if ref_above.exists() and clone_above:
                            mismatch["devices"][dev]["above_fold"] = mismatch_engine.report(
                                url=request.url,
                                device=dev,
                                label="above_fold",
                                original_image=ref_above,
                                clone_image=Path(clone_above),
                                model=request.openai_model,
                            )

                        clone_full = shots.get(f"{dev}.full")
                        if ref_full.exists() and clone_full:
                            mismatch["devices"][dev]["full"] = mismatch_engine.report(
                                url=request.url,
                                device=dev,
                                label="full",
                                original_image=ref_full,
                                clone_image=Path(clone_full),
                                model=request.openai_model,
                            )

                        ref_sec_dir = ref_base / "sections"
                        clone_sec_dir = shots.get(f"{dev}.sections_dir")
                        if ref_sec_dir.exists() and clone_sec_dir:
                            ref_secs = sorted(ref_sec_dir.glob("*.png"))
                            clone_secs = sorted(Path(clone_sec_dir).glob("*.png"))
                            n = min(len(ref_secs), len(clone_secs), 8)
                            sec_reports: list[dict[str, Any]] = []
                            for i in range(n):
                                try:
                                    rep_s = mismatch_engine.report(
                                        url=request.url,
                                        device=dev,
                                        label=f"section_{i+1:02d}",
                                        original_image=ref_secs[i],
                                        clone_image=clone_secs[i],
                                        model=request.openai_model,
                                    )
                                    sec_reports.append({"index": i + 1, "report": rep_s})
                                except Exception:
                                    continue
                            if sec_reports:
                                mismatch["devices"][dev]["sections"] = sec_reports
                    except Exception:
                        continue
                (validation_dir / f"iter_{it:02d}" / "mismatch.json").write_text(
                    json.dumps(mismatch, indent=2),
                    encoding="utf-8",
                )

            rep = {
                "iteration": it,
                "threshold": threshold,
                "scores": scores,
                "knobs": dict(css_knobs),
                "render_error": render_error,
                "mismatch_path": str(validation_dir / f"iter_{it:02d}" / "mismatch.json")
                if mismatch
                else None,
            }
            reports.append(rep)

            # Append iteration notes.
            with contextlib.suppress(Exception):
                overall = float(scores.get("overall") or 0.0)
                delta = None if last_overall is None else overall - last_overall
                last_overall = overall
                line = f"## Iteration {it}: overall={overall:.3f}"
                if delta is not None:
                    line += f" (delta={delta:+.3f})"
                line += "\n"
                with iteration_log_path.open("a", encoding="utf-8") as f:
                    f.write(line)
                    if mismatch:
                        f.write("- Mismatch report generated.\n")
                    if render_error:
                        f.write(f"- Render error: {render_error}\n")
                    f.write("\n")

            if render_error:
                break

            if float(scores.get("overall") or 0.0) >= threshold:
                break

            overall_now = float(scores.get("overall") or 0.0)
            if request.strict and last_overall is not None:
                # last_overall already updated above; compare to previous via delta in log.
                # If it didn't improve, fail immediately.
                prev = (
                    float(reports[-2]["scores"].get("overall") or 0.0)
                    if len(reports) >= 2
                    else None
                )
                if prev is not None and overall_now <= prev + 1e-6:
                    strict_failed = True
                    break

            if it >= max_iters:
                break

            # Refinement step: use OpenAI to patch HTML/CSS using mismatch report;
            # otherwise fallback knobs.
            if codegen and mismatch and specs_by_device:
                try:
                    cur_html = _read_text(project_dir / "index.html")
                    cur_css = _read_text(project_dir / "styles.css")
                    refine_images: list[Path] = []
                    for dev in devices:
                        dev_dir = Path(session_dirs[dev])
                        refine_images.extend(
                            _device_snapshot_images(dev_dir, device=dev)["above_fold"][:1]
                        )
                        clone_above = shots.get(f"{dev}.above_fold")
                        if clone_above:
                            refine_images.append(Path(clone_above))
                    out2 = codegen.refine(
                        url=request.url,
                        specs_by_device=specs_by_device,
                        mismatch_report=mismatch,
                        similarity_scores=scores,
                        current_index_html=cur_html,
                        current_styles_css=cur_css,
                        reference_images=refine_images,
                        model=request.openai_model,
                    )
                    new_html = str(out2.get("index_html") or "")
                    new_css = str(out2.get("styles_css") or "")
                    if new_html.strip() and new_css.strip():
                        (project_dir / "index.html").write_text(
                            new_html.strip() + "\n",
                            encoding="utf-8",
                        )
                        (project_dir / "styles.css").write_text(
                            new_css.strip() + "\n",
                            encoding="utf-8",
                        )
                        with contextlib.suppress(Exception):
                            (clone_dir / "index.html").unlink(missing_ok=True)  # type: ignore[attr-defined]
                            (clone_dir / "styles.css").unlink(missing_ok=True)  # type: ignore[attr-defined]
                        with contextlib.suppress(Exception):
                            (clone_dir / "index.html").symlink_to(project_dir / "index.html")
                            (clone_dir / "styles.css").symlink_to(project_dir / "styles.css")
                    change_summary = (
                        out2.get("change_summary")
                        if isinstance(out2.get("change_summary"), list)
                        else []
                    )
                    with contextlib.suppress(Exception):
                        with iteration_log_path.open("a", encoding="utf-8") as f:
                            for s in change_summary[:12]:
                                f.write(f"- {str(s)}\n")
                            f.write("\n")
                except Exception as e:  # noqa: BLE001
                    with iteration_log_path.open("a", encoding="utf-8") as f:
                        f.write(f"- Refinement failed: {type(e).__name__}: {e}\n\n")
            else:
                css_knobs["section_pad_y"] = int(css_knobs["section_pad_y"] + 6)
                css_knobs["section_gap"] = int(css_knobs["section_gap"] + 4)
                apply_knobs_into_tokens()
                _write_runnable_site(
                    out_dir=project_dir,
                    domain=domain,
                    sections=sections,
                    tokens=tokens,
                )

        # Persist validation report
        validation_dir.mkdir(parents=True, exist_ok=True)
        report_path = validation_dir / "similarity_report.json"
        validation_report_path = validation_dir / "validation_report.json"
        validation_report_root_path = clone_dir / "validation_report.json"
        report_payload = {
            "clone_id": clone_id,
            "url": request.url,
            "domain": domain,
            "devices": devices,
            "threshold": threshold,
            "max_iterations": max_iters,
            "reports": reports,
            "iteration_log": str(iteration_log_path),
            "analysis_engine": analysis_engine,
            "media_mode": media_mode,
            "mode": mode,
            "snapshots_dir": str(snapshots_out_dir),
            "project_dir": str(project_dir),
            "clone_screenshots_dir": str(clone_screenshots_dir),
            "strict": bool(request.strict),
            "strict_failed": bool(strict_failed),
        }
        report_path.write_text(json.dumps(report_payload, indent=2), encoding="utf-8")
        validation_report_path.write_text(json.dumps(report_payload, indent=2), encoding="utf-8")
        validation_report_root_path.write_text(
            json.dumps(report_payload, indent=2),
            encoding="utf-8",
        )

        if request.strict and strict_failed:
            raise RuntimeError(
                "Strict mode enabled and similarity did not improve. "
                f"See {validation_report_path} and {iteration_log_path}."
            )

        # Stage 4: write bundle files for downstream usage
        clone_plan = "\n".join(
            [
                "# clone_plan.md",
                "",
                (
                    "This is a locally runnable *recreation* plan. It does not copy "
                    "third-party HTML/CSS/assets."
                ),
                "",
                f"- Target URL: {request.url}",
                f"- Domain: {domain}",
                f"- Sessions: {json.dumps(sessions)}",
                f"- Mode: {mode}",
                "",
                "## Pipeline",
                "1) Capture snapshots (desktop+mobile by default).",
                "2) Gemini multimodal analysis -> analysis/gemini_layout.json.",
                "3) Generate clone layout using tokens + section map.",
                "4) Render clone screenshots and compute similarity vs snapshots.",
                "5) Iterate until threshold or max iterations.",
                "",
                "## Local run",
                "- Preferred: `research site run <clone_id>`",
                "- Or: `python -m http.server 8000` (from the clone/ subdirectory)",
                "- Open: http://127.0.0.1:8000",
                "",
            ]
        )
        (clone_dir / "clone_plan.md").write_text(clone_plan + "\n", encoding="utf-8")

        (clone_dir / "components.json").write_text(
            json.dumps(
                {
                    "url": request.url,
                    "domain": domain,
                    "sessions": sessions,
                    "sections": sections,
                },
                indent=2,
            ),
            encoding="utf-8",
        )

        (clone_dir / "tokens.json").write_text(json.dumps(tokens, indent=2), encoding="utf-8")

        (clone_dir / "assets.json").write_text(
            json.dumps(
                {
                    "notes": [
                        (
                            "This is an inventory of discovered asset URLs; "
                            "no assets are copied by default."
                        ),
                        "If you have explicit rights, you may download/replace assets separately.",
                    ],
                    "css_links": css_links,
                    "assets": assets,
                },
                indent=2,
            ),
            encoding="utf-8",
        )

        (clone_dir / "clone.json").write_text(
            json.dumps(
                {
                    "id": clone_id,
                    "created_at": _ts_slug(created_at),
                    "url": request.url,
                    "domain": domain,
                    "sessions": sessions,
                    "gemini_layout_json": gemini_layout_path,
                    "validation_report_json": str(validation_report_root_path),
                    "similarity_report_json": str(report_path),
                    "iteration_log_md": str(iteration_log_path),
                    "source_metadata": meta if isinstance(meta, dict) else {},
                },
                indent=2,
            ),
            encoding="utf-8",
        )

        return CloneProjectResult(
            clone_id=clone_id,
            clone_dir=str(clone_dir),
            domain=domain,
            sessions=sessions,
            gemini_layout_json=gemini_layout_path,
            validation_report_json=str(validation_report_root_path),
        )


def _compare_images_from_snapshots_dir(
    *,
    reference_snapshots_dir: Path,
    devices: list[str],
    clone_shots: dict[str, str],
) -> dict[str, Any]:
    scores: dict[str, Any] = {"viewports": {}, "sections": {}}
    overall: list[float] = []

    for device in devices:
        ref_base = reference_snapshots_dir / device
        ref_above = ref_base / "above-fold.png"
        ref_full = ref_base / "full.png"

        dev_scores: dict[str, float] = {}
        if ref_above.exists() and (p := clone_shots.get(f"{device}.above_fold")):
            dev_scores["above_fold"] = _pixel_similarity(ref_above, Path(p))
            overall.append(dev_scores["above_fold"])
        if ref_full.exists() and (p := clone_shots.get(f"{device}.full")):
            dev_scores["full"] = _pixel_similarity(ref_full, Path(p))
            overall.append(dev_scores["full"])
        scores["viewports"][device] = dev_scores

        ref_sec_dir = ref_base / "sections"
        clone_sec_dir = clone_shots.get(f"{device}.sections_dir")
        if ref_sec_dir.exists() and clone_sec_dir:
            ref_secs = sorted(ref_sec_dir.glob("*.png"))
            clone_secs = sorted(Path(clone_sec_dir).glob("*.png"))
            n = min(len(ref_secs), len(clone_secs), 8)
            sec_scores: list[dict[str, Any]] = []
            for i in range(n):
                s = _pixel_similarity(ref_secs[i], clone_secs[i])
                sec_scores.append(
                    {
                        "index": i + 1,
                        "reference": str(ref_secs[i]),
                        "clone": str(clone_secs[i]),
                        "score": s,
                    }
                )
                overall.append(s)
            scores["sections"][device] = sec_scores

    scores["overall"] = float(sum(overall) / len(overall)) if overall else 0.0
    return scores
