from __future__ import annotations

import io
import json
import time
from dataclasses import replace
from datetime import datetime, timezone
from typing import Any

from playwright.sync_api import Error as PlaywrightError
from playwright.sync_api import TimeoutError as PlaywrightTimeoutError
from playwright.sync_api import sync_playwright

from research_toolkit.site.core.entities import (
    CapturedImage,
    CapturedSnapshots,
    CropRect,
    DetectedSection,
    PageAssets,
    SnapOptions,
)
from research_toolkit.site.infra.dom_extract import sanitize_dom_html
from research_toolkit.site.infra.url_util import domain_from_url


def _safe_filename_component(value: str) -> str:
    v = (value or "").strip().lower()
    out = []
    for ch in v:
        if ch.isalnum():
            out.append(ch)
        else:
            out.append("_")
    s = "".join(out).strip("_")
    return (s or "section")[:60]


def _load_json_file(path: str) -> Any:  # noqa: ANN401
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def _to_webp(png_bytes: bytes) -> bytes:
    try:
        from PIL import Image
    except Exception as e:  # noqa: BLE001
        raise RuntimeError("WEBP output requires Pillow. Install `pillow`.") from e

    img = Image.open(io.BytesIO(png_bytes))
    out = io.BytesIO()
    img.save(out, format="WEBP", quality=92, method=6)
    return out.getvalue()


_JS_DISMISS_COOKIES = r"""
() => {
  const texts = ['accept', 'agree', 'ok', 'okay', 'got it', 'allow all', 'i agree'];
  const candidates = Array.from(document.querySelectorAll('button, [role="button"], a'));
  for (const el of candidates) {
    const t = (el.innerText || el.textContent || '').trim().toLowerCase();
    if (!t) continue;
    if (texts.some(x => t === x || t.includes(x))) {
      try { el.click(); return true; } catch (e) {}
    }
  }
  return false;
}
"""


_JS_CSS_VARS = r"""
() => {
  const out = {};
  const st = getComputedStyle(document.documentElement);
  for (let i = 0; i < st.length; i++) {
    const prop = st[i];
    if (!prop || !prop.startsWith('--')) continue;
    const val = st.getPropertyValue(prop);
    if (val && val.trim()) out[prop] = val.trim();
  }
  return out;
}
"""


_JS_CSS_LINKS = r"""
() =>
  Array.from(document.querySelectorAll('link[rel="stylesheet"]'))
    .map(l => l.href)
    .filter(Boolean)
"""


_JS_ASSET_INVENTORY = r"""
() => {
  const out = [];
    const push = (kind, url, tag, attr, extra = {}) => {
    if (!url) return;
        out.push({kind, url, tag, attr, ...extra});
  };
  for (const img of document.querySelectorAll('img')) {
    push('image', img.currentSrc || img.src, 'img', 'src');
  }
  for (const s of document.querySelectorAll('source')) {
    push('source', s.src || s.srcset, 'source', 'src/srcset');
  }
    for (const v of document.querySelectorAll('video')) {
        push('video', v.currentSrc || v.src, 'video', 'src', {poster: v.poster || null});
    }
    for (const a of document.querySelectorAll('audio')) {
        push('audio', a.currentSrc || a.src, 'audio', 'src', {});
    }
  for (const a of document.querySelectorAll('a[href]')) {
    push('link', a.href, 'a', 'href');
  }
  for (const l of document.querySelectorAll(
    'link[rel="icon"], link[rel="shortcut icon"], link[rel="apple-touch-icon"]'
  )) {
    push('icon', l.href, 'link', 'href');
  }
  return out;
}
"""


_JS_AUTO_SECTIONS = r"""
() => {
  function cssPath(el) {
    if (!el || el.nodeType !== 1) return null;
    if (el.id) return '#' + CSS.escape(el.id);
    const parts = [];
    let cur = el;
    while (cur && cur.nodeType === 1 && parts.length < 5) {
      const tag = cur.tagName.toLowerCase();
      let sel = tag;
      if (cur.classList && cur.classList.length) {
        const cls = Array.from(cur.classList)
          .slice(0, 2)
          .map(c => '.' + CSS.escape(c))
          .join('');
        if (cls) sel += cls;
      }
      const parent = cur.parentElement;
      if (parent) {
        const siblings = Array.from(parent.children).filter(x => x.tagName === cur.tagName);
        if (siblings.length > 1) {
          const idx = siblings.indexOf(cur) + 1;
          sel += `:nth-of-type(${idx})`;
        }
      }
      parts.unshift(sel);
      cur = parent;
      if (cur && cur.tagName && cur.tagName.toLowerCase() === 'body') break;
    }
    return parts.join(' > ');
  }

  function bbox(el) {
    const r = el.getBoundingClientRect();
    if (!r || r.width < 10 || r.height < 10) return null;
    return {
      x: Math.max(0, Math.floor(r.x)),
      y: Math.max(0, Math.floor(r.y + window.scrollY)),
      w: Math.floor(r.width),
      h: Math.floor(r.height)
    };
  }

  const out = [];
  const landmarks = [
    ['header', document.querySelector('header')],
    ['nav', document.querySelector('nav')],
    ['main', document.querySelector('main')],
    ['footer', document.querySelector('footer')]
  ];
  for (const [name, el] of landmarks) {
    if (!el) continue;
    out.push({name, selector: cssPath(el), bbox: bbox(el)});
  }

  const sections = Array.from(document.querySelectorAll('main section, section'))
    .filter(el => {
      const r = el.getBoundingClientRect();
      return r && r.height > 120 && r.width > 200;
    })
    .slice(0, 8);

  let i = 1;
  for (const el of sections) {
    out.push({name: `section_${String(i).padStart(2,'0')}`, selector: cssPath(el), bbox: bbox(el)});
    i += 1;
  }

    // Fallback: pick a few large top-level blocks so `--sections-auto`
    // produces something even for minimal pages.
    if (out.length === 0) {
        const blocks = Array.from(document.querySelectorAll('body > *'))
            .filter(el => {
                const r = el.getBoundingClientRect();
                return r && r.height > 80 && r.width > 200;
            })
            .slice(0, 6);
        let j = 1;
        for (const el of blocks) {
            out.push({
                name: `block_${String(j).padStart(2,'0')}`,
                selector: cssPath(el),
                bbox: bbox(el)
            });
            j += 1;
        }
    }

  return out;
}
"""


def _dismiss_cookie_banners(page) -> None:  # noqa: ANN001
    try:
        page.evaluate(_JS_DISMISS_COOKIES)
    except Exception:
        return


def _auto_sections(page) -> list[dict[str, Any]]:  # noqa: ANN401
    try:
        return list(page.evaluate(_JS_AUTO_SECTIONS) or [])
    except Exception:
        return []


class PlaywrightScreenshotEngine:
    name = "playwright"

    def capture(self, *, url: str, options: SnapOptions) -> CapturedSnapshots:
        headers = _load_json_file(options.headers_path) if options.headers_path else None
        cookies = _load_json_file(options.cookies_path) if options.cookies_path else None

        images: list[CapturedImage] = []
        sections: list[DetectedSection] = []
        page_assets = PageAssets()

        with sync_playwright() as p:
            browser = p.chromium.launch(headless=True)

            context_kwargs: dict[str, Any] = {
                "viewport": {
                    "width": options.viewport.width,
                    "height": options.viewport.height,
                },
                "device_scale_factor": options.viewport.device_scale_factor,
            }
            if options.device in {"mobile", "tablet"}:
                context_kwargs["is_mobile"] = True

            if isinstance(headers, dict):
                context_kwargs["extra_http_headers"] = {
                    str(k): str(v) for k, v in headers.items() if k and v is not None
                }

            context = browser.new_context(**context_kwargs)
            if isinstance(cookies, list):
                try:
                    context.add_cookies(cookies)
                except Exception:
                    pass

            page = context.new_page()
            try:
                page.goto(url, wait_until=options.wait_until, timeout=options.timeout_ms)
                _dismiss_cookie_banners(page)
                if options.delay_ms > 0:
                    time.sleep(options.delay_ms / 1000.0)

                try:
                    css_vars = dict(page.evaluate(_JS_CSS_VARS) or {})
                    css_links = list(page.evaluate(_JS_CSS_LINKS) or [])
                    assets = list(page.evaluate(_JS_ASSET_INVENTORY) or [])

                    page_assets = PageAssets(
                        title=page.title() or None,
                        final_url=page.url or None,
                        css_links=css_links,
                        css_vars=css_vars if isinstance(css_vars, dict) else {},
                        assets=assets,
                    )
                except Exception:
                    page_assets = PageAssets(title=None, final_url=page.url or None)

                if options.save_dom:
                    try:
                        html = page.content()
                        page_assets = replace(page_assets, dom_html=sanitize_dom_html(html))
                    except Exception:
                        pass

                ext = options.image_format
                if ext not in {"png", "webp"}:
                    ext = "png"

                def add_img(rel: str, png: bytes) -> None:
                    if ext == "webp":
                        data = _to_webp(png)
                        images.append(
                            CapturedImage(
                                relative_path=rel.replace(".png", ".webp"),
                                content_type="image/webp",
                                data=data,
                            )
                        )
                    else:
                        images.append(
                            CapturedImage(
                                relative_path=rel,
                                content_type="image/png",
                                data=png,
                            )
                        )

                base = f"snapshots/{options.device}"

                if options.full_page:
                    png = page.screenshot(full_page=True, type="png")
                    add_img(f"{base}/full.png", png)

                if options.above_fold:
                    png = page.screenshot(full_page=False, type="png")
                    add_img(f"{base}/above-fold.png", png)

                if options.crop:
                    y = max(0, int(options.crop.y))
                    page.evaluate("y => window.scrollTo(0, y)", y)
                    time.sleep(0.15)
                    clip = {
                        "x": max(0, int(options.crop.x)),
                        "y": 0,
                        "width": max(1, int(options.crop.w)),
                        "height": max(1, int(options.crop.h)),
                    }
                    png = page.screenshot(full_page=False, clip=clip, type="png")
                    add_img(f"{base}/crop.png", png)

                if options.selector:
                    try:
                        loc = page.locator(options.selector).first
                        png = loc.screenshot(type="png")
                        add_img(f"{base}/selector.png", png)
                        sections.append(
                            DetectedSection(
                                name="selector",
                                selector=options.selector,
                                bbox=None,
                            )
                        )
                    except Exception:
                        pass

                if options.selectors:
                    for i, sel in enumerate(options.selectors, start=1):
                        try:
                            loc = page.locator(sel.selector).first
                            png = loc.screenshot(type="png")
                            add_img(f"{base}/sections/{i:02d}_{sel.name}.png", png)
                            sections.append(
                                DetectedSection(
                                    name=sel.name,
                                    selector=sel.selector,
                                    bbox=None,
                                )
                            )
                        except Exception:
                            continue

                if options.sections_auto:
                    auto = _auto_sections(page)
                    for idx, item in enumerate(auto, start=1):
                        name = str(item.get("name") or f"section_{idx:02d}")
                        safe_name = _safe_filename_component(name)
                        sel = item.get("selector")
                        bbox = item.get("bbox")

                        rect: CropRect | None = None
                        if isinstance(bbox, dict):
                            rect = CropRect(
                                x=int(bbox.get("x") or 0),
                                y=int(bbox.get("y") or 0),
                                w=int(bbox.get("w") or 0),
                                h=int(bbox.get("h") or 0),
                            )

                        section = DetectedSection(
                            name=name,
                            selector=str(sel) if sel else None,
                            bbox=rect,
                        )
                        sections.append(section)

                        if not section.selector:
                            continue
                        try:
                            loc = page.locator(section.selector).first
                            png = loc.screenshot(type="png")
                            add_img(f"{base}/sections/{idx:02d}_{safe_name}.png", png)
                        except (PlaywrightTimeoutError, PlaywrightError):
                            continue
                        except Exception:
                            continue

            finally:
                try:
                    context.close()
                except Exception:
                    pass
                try:
                    browser.close()
                except Exception:
                    pass

        return CapturedSnapshots(
            url=url,
            domain=domain_from_url(url),
            captured_at=datetime.now(timezone.utc),
            options=options,
            images=images,
            sections=sections,
            page=page_assets,
        )
