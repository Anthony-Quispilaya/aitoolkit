from __future__ import annotations

import json
from pathlib import Path
from urllib.parse import urlparse

import typer
from dotenv import load_dotenv
from rich.console import Console
from rich.table import Table

from research_toolkit.cli.container import Container
from research_toolkit.infra.logging_config import configure_logging
from research_toolkit.site.core.entities import CropRect, NamedSelector, SnapOptions, Viewport
from research_toolkit.site.infra.selector_file import load_named_selectors
from research_toolkit.site.use_cases.clone_bundle import CloneBundleRequest
from research_toolkit.site.use_cases.clone_project import CloneProjectRequest
from research_toolkit.site.use_cases.critique import CritiqueRequest
from research_toolkit.site.use_cases.snap import SnapRequest
from research_toolkit.use_cases.add_url import AddUrlRequest
from research_toolkit.use_cases.deep_research import DeepResearchRequest
from research_toolkit.use_cases.list_entries import ListEntriesRequest
from research_toolkit.use_cases.review_artifacts import ReviewArtifactsRequest
from research_toolkit.use_cases.show_entry import ShowEntryRequest

app = typer.Typer(add_completion=False, help="Agentic Research CLI Toolkit")
site_app = typer.Typer(add_completion=False, help="Website snapshots + critique + clone bundle")
app.add_typer(site_app, name="site")
console = Console()


def _emit_json(payload: object) -> None:
    """Emit strict JSON to stdout.

    We intentionally avoid Rich's `print_json` here because it may wrap long
    strings for display, which can break downstream JSON parsers.
    """
    typer.echo(json.dumps(payload, ensure_ascii=False, default=str, separators=(",", ":")))

PATHS_ARG = typer.Argument(..., help="Local file paths (shell globs ok)")


def _base_library_dir() -> Path:
    # Default to repo-local `research_library/`
    return Path.cwd() / "research_library"


@app.callback()
def _root(
    ctx: typer.Context,
    workspace: str = typer.Option("default", "--workspace", help="Workspace profile name"),
    json_out: bool = typer.Option(False, "--json", help="Machine-readable output"),
    verbose: bool = typer.Option(False, "--verbose", help="Verbose logs (secrets redacted)"),
):
    # Load .env into environment for provider configuration.
    # Never prints values; logging filter also redacts known secrets.
    load_dotenv(override=False)
    configure_logging(verbose=verbose)
    ctx.obj = {
        "workspace": workspace,
        "json": json_out,
        "verbose": verbose,
        "base_dir": _base_library_dir(),
    }


def _resolve_bool_override(ctx: typer.Context, value: bool | None, key: str) -> bool:
    if value is None:
        return bool(ctx.obj.get(key, False))
    return bool(value)


def _resolve_str_override(ctx: typer.Context, value: str | None, key: str) -> str:
    if value is None:
        return str(ctx.obj.get(key))
    return str(value)


def _container_for(ctx: typer.Context, *, workspace: str | None, verbose: bool | None) -> Container:
    resolved_verbose = _resolve_bool_override(ctx, verbose, "verbose")
    configure_logging(verbose=resolved_verbose)
    resolved_workspace = _resolve_str_override(ctx, workspace, "workspace")
    return Container(base_dir=Path(ctx.obj["base_dir"]), workspace=resolved_workspace)


def _workspace_cache_dir(ctx: typer.Context, workspace: str) -> Path:
    base_dir = Path(ctx.obj["base_dir"])
    return base_dir / "workspaces" / workspace / "cache"


def _safe_host_slug(url: str) -> str:
    try:
        p = urlparse(url)
        host = p.netloc or "url"
    except Exception:
        host = "url"
    return host.replace(":", "_")


def _find_clone_dir(*, clone_id: str, workspace: str) -> Path:
    """Find clone directory by id.

    Supports both legacy ./clones output and library output under
    research_library/sites/workspaces/<workspace>/clones.
    """
    candidates: list[Path] = []

    legacy = Path.cwd() / "clones"
    if legacy.exists():
        candidates.extend([p for p in legacy.rglob(f"*_{clone_id}") if p.is_dir()])

    lib = (
        Path.cwd()
        / "research_library"
        / "sites"
        / "workspaces"
        / workspace
        / "clones"
    )
    if lib.exists():
        candidates.extend([p for p in lib.rglob(f"*_{clone_id}") if p.is_dir()])

    candidates = [
        p
        for p in candidates
        if (p / "index.html").exists() or (p / "clone" / "index.html").exists()
    ]
    if not candidates:
        raise typer.BadParameter(f"Clone id not found: {clone_id}")
    candidates.sort(key=lambda p: p.name, reverse=True)
    return candidates[0]


def _parse_devices_csv(raw: str | None) -> list[str] | None:
    if raw is None:
        return None
    s = raw.strip()
    if not s:
        return None
    return [p.strip() for p in s.split(",") if p.strip()]


def _default_viewport(device: str) -> Viewport:
    if device == "mobile":
        return Viewport(width=390, height=844, device_scale_factor=1)
    if device == "tablet":
        return Viewport(width=820, height=1180, device_scale_factor=1)
    return Viewport(width=1440, height=900, device_scale_factor=1)


def _parse_viewport(device: str, viewport: str | None) -> Viewport:
    if not viewport:
        return _default_viewport(device)
    raw = viewport.lower().replace(" ", "")
    if "x" not in raw:
        raise typer.BadParameter("viewport must look like WIDTHxHEIGHT (e.g. 1440x900)")
    w_s, h_s = raw.split("x", 1)
    try:
        w = int(w_s)
        h = int(h_s)
    except Exception as e:
        raise typer.BadParameter("viewport must be two integers like 1440x900") from e
    return Viewport(width=w, height=h, device_scale_factor=1)


def _parse_crop(crop: str | None) -> CropRect | None:
    if not crop:
        return None
    raw = crop.replace(" ", "")
    parts = raw.split(",")
    if len(parts) != 4:
        raise typer.BadParameter("crop must look like x,y,w,h")
    try:
        x, y, w, h = [int(p) for p in parts]
    except Exception as e:
        raise typer.BadParameter("crop must be integers: x,y,w,h") from e
    return CropRect(x=x, y=y, w=w, h=h)


@app.command()
def doctor(
    ctx: typer.Context,
    workspace: str | None = typer.Option(None, "--workspace", help="Workspace profile name"),
    json_out: bool | None = typer.Option(
        None,
        "--json/--no-json",
        help="Machine-readable output (can be provided after the command)",
    ),
    verbose: bool | None = typer.Option(
        None,
        "--verbose/--no-verbose",
        help="Verbose logs (secrets redacted)",
    ),
):
    """Check environment, storage, and basic configuration."""
    c = _container_for(ctx, workspace=workspace, verbose=verbose)
    result = c.doctor_uc.execute()
    if _resolve_bool_override(ctx, json_out, "json"):
        _emit_json({"ok": result.ok, "checks": result.checks})
        raise typer.Exit(code=0 if result.ok else 1)

    table = Table(title="research doctor")
    table.add_column("check")
    table.add_column("ok")
    table.add_column("detail")
    for chk in result.checks:
        table.add_row(chk["name"], "yes" if chk["ok"] else "no", chk["detail"])
    console.print(table)
    raise typer.Exit(code=0 if result.ok else 1)


@app.command("search")
def search_cmd(
    ctx: typer.Context,
    query: str = typer.Argument(..., help="Research query"),
    max_sources: int = typer.Option(20, "--max-sources", min=1, max=50),
    depth: int = typer.Option(3, "--depth", min=1, max=6, help="Decomposition depth"),
    recency_days: int | None = typer.Option(
        30,
        "--recency-days",
        help="Prefer more recent sources (provider-dependent). Use 0 to disable.",
    ),
    include_official_only: bool = typer.Option(
        False,
        "--include-official-only",
        help="Filter to higher-credibility sources only",
    ),
    save_raw: bool = typer.Option(
        False,
        "--save-raw",
        help="Save bounded raw page text/html to the library",
    ),
    workspace: str | None = typer.Option(None, "--workspace", help="Workspace profile name"),
    json_out: bool | None = typer.Option(
        None,
        "--json/--no-json",
        help="Machine-readable output (can be provided after the command)",
    ),
    verbose: bool | None = typer.Option(
        None,
        "--verbose/--no-verbose",
        help="Verbose logs (secrets redacted)",
    ),
):
    """Run web research for a query and store it in the local library."""
    c = _container_for(ctx, workspace=workspace, verbose=verbose)
    resolved_recency: int | None
    if recency_days is None:
        resolved_recency = 30
    elif int(recency_days) <= 0:
        resolved_recency = None
    else:
        resolved_recency = int(recency_days)

    res = c.deep_search_uc.execute(
        DeepResearchRequest(
            query=query,
            max_sources=max_sources,
            depth=depth,
            recency_days=resolved_recency,
            include_official_only=include_official_only,
            save_raw=save_raw,
        )
    )
    resolved_workspace = _resolve_str_override(ctx, workspace, "workspace")
    payload = {"id": res.entry_id, "topic": res.topic_slug, "workspace": resolved_workspace}
    if _resolve_bool_override(ctx, json_out, "json"):
        _emit_json(payload)
    else:
        console.print(f"Saved entry [bold]{res.entry_id}[/] under topic [bold]{res.topic_slug}[/].")


@app.command("add")
def add_cmd(
    ctx: typer.Context,
    url: str = typer.Argument(..., help="URL to fetch, summarize, and store"),
    topic: str | None = typer.Option(None, "--topic", help="Optional topic label"),
    workspace: str | None = typer.Option(None, "--workspace", help="Workspace profile name"),
    json_out: bool | None = typer.Option(
        None,
        "--json/--no-json",
        help="Machine-readable output (can be provided after the command)",
    ),
    verbose: bool | None = typer.Option(
        None,
        "--verbose/--no-verbose",
        help="Verbose logs (secrets redacted)",
    ),
):
    """Add a specific URL into the library."""
    c = _container_for(ctx, workspace=workspace, verbose=verbose)
    res = c.add_url_uc.execute(AddUrlRequest(url=url, topic=topic))
    resolved_workspace = _resolve_str_override(ctx, workspace, "workspace")
    payload = {"id": res.entry_id, "topic": res.topic_slug, "workspace": resolved_workspace}
    if _resolve_bool_override(ctx, json_out, "json"):
        _emit_json(payload)
    else:
        console.print(f"Saved entry [bold]{res.entry_id}[/] under topic [bold]{res.topic_slug}[/].")


@app.command("list")
def list_cmd(
    ctx: typer.Context,
    limit: int = typer.Option(50, "--limit", min=1, max=500),
    workspace: str | None = typer.Option(None, "--workspace", help="Workspace profile name"),
    json_out: bool | None = typer.Option(
        None,
        "--json/--no-json",
        help="Machine-readable output (can be provided after the command)",
    ),
    verbose: bool | None = typer.Option(
        None,
        "--verbose/--no-verbose",
        help="Verbose logs (secrets redacted)",
    ),
):
    """List saved research entries."""
    c = _container_for(ctx, workspace=workspace, verbose=verbose)
    items = c.list_uc.execute(ListEntriesRequest(limit=limit))
    if _resolve_bool_override(ctx, json_out, "json"):
        _emit_json({"entries": items})
        return

    resolved_workspace = _resolve_str_override(ctx, workspace, "workspace")
    table = Table(title=f"research list (workspace={resolved_workspace})")
    table.add_column("id")
    table.add_column("created")
    table.add_column("topic")
    table.add_column("query")
    for e in items:
        table.add_row(
            e.get("id", ""),
            e.get("created_at", ""),
            e.get("topic_slug", ""),
            e.get("query", ""),
        )
    console.print(table)


@app.command("show")
def show_cmd(
    ctx: typer.Context,
    entry_id: str = typer.Argument(..., help="Entry id"),
    workspace: str | None = typer.Option(None, "--workspace", help="Workspace profile name"),
    json_out: bool | None = typer.Option(
        None,
        "--json/--no-json",
        help="Machine-readable output (can be provided after the command)",
    ),
    verbose: bool | None = typer.Option(
        None,
        "--verbose/--no-verbose",
        help="Verbose logs (secrets redacted)",
    ),
):
    """Show a saved entry (summary + citations)."""
    c = _container_for(ctx, workspace=workspace, verbose=verbose)
    data = c.show_uc.execute(ShowEntryRequest(entry_id=entry_id))
    if _resolve_bool_override(ctx, json_out, "json"):
        _emit_json(data)
        return

    meta = data["metadata"]
    console.print(
        f"[bold]Entry {meta['id']}[/] — topic={meta['topic_slug']} created={meta['created_at']}"
    )
    console.print("\n" + data["summary_markdown"].strip() + "\n")
    console.print("[bold]Confidence notes[/]")
    console.print(data.get("confidence_notes") or "(none)")


@app.command("help")
def help_cmd(command: str | None = typer.Argument(None, help="Command name")):
    """Built-in help that mirrors docs."""
    if not command:
        console.print("See docs/START_HERE.md and docs/CLI_REFERENCE.md")
        console.print("\nCore commands: doctor, search, add, list, show, tutorial")
        console.print(
            "\nExamples:\n"
            "  research doctor\n"
            '  research search "what is X"\n'
            "  research list\n"
            "  research show <id>"
        )
        return
    console.print(f"For full CLI help run: research {command} --help")


@app.command("tutorial")
def tutorial_cmd():
    """Guided non-interactive walkthrough."""
    console.print(
        "Tutorial:\n"
        "1) Run `research doctor`\n"
        '2) Run `research search "test query"`\n'
        "3) Run `research list`\n"
        "4) Run `research show <id>`\n\n"
        "Library lives in `research_library/`."
    )


@app.command("review")
def review_cmd(
    ctx: typer.Context,
    paths: list[Path] = PATHS_ARG,
    goal: str = typer.Option("Review and provide actionable feedback.", "--goal"),
    rubric: str = typer.Option(
        "Be specific. Prioritize high-impact issues. Include a checklist.",
        "--rubric",
    ),
    model: str = typer.Option("gemini-3-flash-preview", "--model"),
    workspace: str | None = typer.Option(None, "--workspace", help="Workspace profile name"),
    json_out: bool | None = typer.Option(
        None,
        "--json/--no-json",
        help="Machine-readable output (can be provided after the command)",
    ),
    verbose: bool | None = typer.Option(
        None,
        "--verbose/--no-verbose",
        help="Verbose logs (secrets redacted)",
    ),
):
    """Review local artifacts (images/PDFs/text) and store feedback in the library."""
    resolved_workspace = _resolve_str_override(ctx, workspace, "workspace")
    c = _container_for(ctx, workspace=workspace, verbose=verbose)

    if not getattr(c, "review_uc", None):
        raise typer.BadParameter(
            "Reviewer not configured. Set GEMINI_API_KEY (or GOOGLE_API_KEY) "
            "in your environment/.env."
        )

    file_paths: list[str] = []
    for p in paths:
        if p.is_dir():
            raise typer.BadParameter(f"Directories are not supported: {p}")
        if not p.exists():
            raise typer.BadParameter(f"File not found: {p}")
        file_paths.append(str(p))

    res = c.review_uc.execute(
        ReviewArtifactsRequest(
            paths=file_paths,
            goal=goal,
            rubric=rubric,
            model=model,
            output_format="markdown",
            topic="review",
        )
    )

    payload = {"id": res.entry_id, "topic": res.topic_slug, "workspace": resolved_workspace}
    if _resolve_bool_override(ctx, json_out, "json"):
        _emit_json(payload)
    else:
        console.print(
            f"Saved review [bold]{res.entry_id}[/] under topic [bold]{res.topic_slug}[/]."
        )


@app.command("review-url")
def review_url_cmd(
    ctx: typer.Context,
    url: str = typer.Argument(..., help="URL to review"),
    screenshot: bool = typer.Option(
        False, "--screenshot", help="Capture a screenshot via Playwright"
    ),
    goal: str = typer.Option("Review this page and provide actionable feedback.", "--goal"),
    rubric: str = typer.Option(
        "Be specific. Prioritize high-impact issues. Include a checklist.",
        "--rubric",
    ),
    model: str = typer.Option("gemini-3-flash-preview", "--model"),
    workspace: str | None = typer.Option(None, "--workspace", help="Workspace profile name"),
    json_out: bool | None = typer.Option(
        None,
        "--json/--no-json",
        help="Machine-readable output (can be provided after the command)",
    ),
    verbose: bool | None = typer.Option(
        None,
        "--verbose/--no-verbose",
        help="Verbose logs (secrets redacted)",
    ),
):
    """Review a URL by capturing content (optionally a screenshot) and storing feedback."""
    resolved_workspace = _resolve_str_override(ctx, workspace, "workspace")
    c = _container_for(ctx, workspace=workspace, verbose=verbose)

    if not getattr(c, "review_uc", None):
        raise typer.BadParameter(
            "Reviewer not configured. Set GEMINI_API_KEY (or GOOGLE_API_KEY) "
            "in your environment/.env."
        )

    # Ensure library/cache exist
    c.repo.ensure_initialized()
    cache_dir = _workspace_cache_dir(ctx, resolved_workspace) / "reviews"
    cache_dir.mkdir(parents=True, exist_ok=True)

    artifact_path: Path
    if screenshot:
        try:
            from playwright.sync_api import sync_playwright
        except Exception as e:
            raise typer.BadParameter(
                "Playwright not available. Install deps and run "
                "`python -m playwright install chromium` or re-run without --screenshot."
            ) from e

        artifact_path = cache_dir / f"{_safe_host_slug(url)}.png"
        with sync_playwright() as p:
            browser = p.chromium.launch()
            page = browser.new_page()
            page.goto(url, wait_until="domcontentloaded", timeout=25_000)
            page.screenshot(path=str(artifact_path), full_page=True)
            browser.close()
    else:
        # Fallback: fetch page text and review it as a text artifact
        page = c.fetcher.fetch(url, timeout_s=25.0, max_bytes=400_000)
        artifact_path = cache_dir / f"{_safe_host_slug(url)}.txt"
        artifact_path.write_text(page.text or "", encoding="utf-8")

    res = c.review_uc.execute(
        ReviewArtifactsRequest(
            paths=[str(artifact_path)],
            goal=goal,
            rubric=rubric,
            model=model,
            output_format="markdown",
            topic="review-url",
        )
    )

    payload = {"id": res.entry_id, "topic": res.topic_slug, "workspace": resolved_workspace}
    if _resolve_bool_override(ctx, json_out, "json"):
        _emit_json(payload)
    else:
        console.print(
            f"Saved review [bold]{res.entry_id}[/] under topic [bold]{res.topic_slug}[/]."
        )


@site_app.command("snap")
def site_snap_cmd(
    ctx: typer.Context,
    url: str = typer.Argument(..., help="URL to capture"),
    device: str = typer.Option("desktop", "--device", help="desktop|mobile|tablet"),
    viewport: str | None = typer.Option(None, "--viewport", help="Override viewport: WIDTHxHEIGHT"),
    full_page: bool = typer.Option(True, "--full-page/--no-full-page"),
    above_fold: bool = typer.Option(True, "--above-fold/--no-above-fold"),
    selector: str | None = typer.Option(None, "--selector", help="Capture a specific selector"),
    selectors_file: str | None = typer.Option(
        None,
        "--selectors-file",
        help="JSON/YAML list of {name, selector}",
    ),
    sections_auto: bool = typer.Option(False, "--sections-auto", help="Auto-detect major sections"),
    crop: str | None = typer.Option(None, "--crop", help="Crop after scrolling to y: x,y,w,h"),
    wait_until: str = typer.Option(
        "networkidle",
        "--wait-until",
        help="networkidle|load|domcontentloaded",
    ),
    delay_ms: int = typer.Option(500, "--delay-ms", min=0, max=60_000),
    headers_path: str | None = typer.Option(
        None,
        "--headers",
        help="JSON file of extra HTTP headers",
    ),
    cookies_path: str | None = typer.Option(
        None,
        "--cookies",
        help="JSON cookies array (Playwright format)",
    ),
    image_format: str = typer.Option("png", "--format", help="png|webp"),
    timeout_ms: int = typer.Option(45_000, "--timeout-ms", min=1_000, max=180_000),
    save_dom: bool = typer.Option(False, "--save-dom", help="Save sanitized DOM html"),
    workspace: str | None = typer.Option(None, "--workspace", help="Workspace profile name"),
    json_out: bool | None = typer.Option(None, "--json/--no-json"),
    verbose: bool | None = typer.Option(None, "--verbose/--no-verbose"),
):
    """Capture website screenshots and persist a session under research_library/sites/."""
    c = _container_for(ctx, workspace=workspace, verbose=verbose)
    resolved_workspace = _resolve_str_override(ctx, workspace, "workspace")

    device = device.strip().lower()
    if device not in {"desktop", "mobile", "tablet"}:
        raise typer.BadParameter("--device must be desktop|mobile|tablet")
    if wait_until not in {"networkidle", "load", "domcontentloaded"}:
        raise typer.BadParameter("--wait-until must be networkidle|load|domcontentloaded")
    if image_format not in {"png", "webp"}:
        raise typer.BadParameter("--format must be png|webp")

    selectors: list[NamedSelector] = []
    if selectors_file:
        selectors = load_named_selectors(selectors_file)

    options = SnapOptions(
        device=device,  # type: ignore[arg-type]
        viewport=_parse_viewport(device, viewport),
        full_page=bool(full_page),
        above_fold=bool(above_fold),
        selector=selector,
        selectors=selectors,
        sections_auto=bool(sections_auto),
        crop=_parse_crop(crop),
        wait_until=wait_until,  # type: ignore[arg-type]
        delay_ms=int(delay_ms),
        headers_path=headers_path,
        cookies_path=cookies_path,
        image_format=image_format,  # type: ignore[arg-type]
        timeout_ms=int(timeout_ms),
        save_dom=bool(save_dom),
    )

    try:
        res = c.site_snap_uc.execute(
            SnapRequest(url=url, workspace=resolved_workspace, options=options)
        )
    except Exception as e:  # noqa: BLE001
        if _resolve_bool_override(ctx, json_out, "json"):
            _emit_json({"ok": False, "error": str(e), "error_type": type(e).__name__})
            raise typer.Exit(code=1) from None
        raise typer.BadParameter(str(e)) from e

    payload = {
        "id": res.session_id,
        "url": res.url,
        "domain": res.domain,
        "dir": res.session_dir,
        "snapshots": res.snapshot_paths,
    }
    if _resolve_bool_override(ctx, json_out, "json"):
        _emit_json(payload)
    else:
        console.print(
            f"Saved site session [bold]{res.session_id}[/] at [bold]{res.session_dir}[/]."
        )


@site_app.command("critique")
def site_critique_cmd(
    ctx: typer.Context,
    session_id: str | None = typer.Option(None, "--session-id", help="Critique a specific session"),
    domain: str | None = typer.Option(None, "--domain", help="Use latest session for this domain"),
    rubric: str = typer.Option("ux", "--rubric", help="ux|a11y|implementation (or free text)"),
    model: str = typer.Option("gpt-4o-mini", "--model"),
    output_format: str = typer.Option("md", "--output", help="md|json"),
    workspace: str | None = typer.Option(None, "--workspace", help="Workspace profile name"),
    json_out: bool | None = typer.Option(None, "--json/--no-json"),
    verbose: bool | None = typer.Option(None, "--verbose/--no-verbose"),
):
    """Generate a structured homepage critique from the latest captured snapshots."""
    c = _container_for(ctx, workspace=workspace, verbose=verbose)
    resolved_workspace = _resolve_str_override(ctx, workspace, "workspace")

    if not getattr(c, "site_critique_uc", None):
        raise typer.BadParameter(
            "Critique not configured. Set OPENAI_API_KEY in your environment/.env."
        )

    res = c.site_critique_uc.execute(
        CritiqueRequest(
            workspace=resolved_workspace,
            session_id=session_id,
            domain=domain,
            rubric=rubric,
            model=model,
            output_format=output_format,
        )
    )
    payload = {"session_dir": res.session_dir, "critique_path": res.critique_path}
    if _resolve_bool_override(ctx, json_out, "json"):
        _emit_json(payload)
    else:
        console.print(f"Saved critique at [bold]{res.critique_path}[/].")


@site_app.command("clone")
def site_clone_cmd(
    ctx: typer.Context,
    url: str | None = typer.Argument(
        None,
        help="Target URL to clone into a runnable local project",
    ),
    session_id: str | None = typer.Option(None, "--session-id", help="Clone a specific session"),
    domain: str | None = typer.Option(None, "--domain", help="Use latest session for this domain"),
    output_dir: str | None = typer.Option(
        None,
        "--output",
        help=(
            "Optional output directory for the clone project "
            "(default: research_library/sites/workspaces/<workspace>/clones/"
            "<domain>/<timestamp>_<id>/)"
        ),
    ),
    fmt: str = typer.Option(
        "html",
        "--format",
        "--target",
        help="html|react (react not implemented yet)",
    ),
    mode: str = typer.Option(
        "inspired",
        "--mode",
        help=(
            "inspired (safe mode; clean-room recreation with original copy + placeholders). "
            "Other values are ignored and will fall back to inspired."
        ),
    ),
    snap: bool = typer.Option(True, "--snap/--no-snap", help="Capture snapshots first"),
    use_snapshots: bool = typer.Option(
        True,
        "--use-snapshots/--no-use-snapshots",
        help="Use captured snapshots as hard constraints (recommended)",
    ),
    analysis_engine: str = typer.Option(
        "both",
        "--analysis-engine",
        help="gemini|openai|both (controls spec extraction + refinement)",
    ),
    use_gemini: bool | None = typer.Option(
        None,
        "--use-gemini/--no-use-gemini",
        help="Use Gemini multimodal guidance (defaults to enabled when configured)",
    ),
    gemini_model: str | None = typer.Option(
        None,
        "--gemini-model",
        help="Gemini model id (defaults to best available)",
    ),
    openai_model: str | None = typer.Option(
        None,
        "--openai-model",
        help="OpenAI model id (e.g. gpt-4o-mini)",
    ),
    iterations: int = typer.Option(
        5,
        "--iterations",
        help="Max refinement iterations (3-5 recommended)",
    ),
    similarity_threshold: float = typer.Option(0.85, "--similarity-threshold", help="0..1"),
    strict: bool = typer.Option(
        False,
        "--strict/--no-strict",
        help="Fail if similarity does not strictly improve each iteration",
    ),
    media_mode: str = typer.Option(
        "metadata",
        "--media-mode",
        help="placeholder|metadata|download-if-allowed",
    ),
    devices: str | None = typer.Option(
        None,
        "--devices",
        help="Comma-separated: desktop,mobile,tablet (default: desktop,mobile)",
    ),
    sections: str = typer.Option(
        "auto",
        "--sections",
        help="auto|none|file:<path>",
    ),
    include_css_hints: bool = typer.Option(True, "--include-css-hints/--no-include-css-hints"),
    workspace: str | None = typer.Option(None, "--workspace", help="Workspace profile name"),
    json_out: bool | None = typer.Option(None, "--json/--no-json"),
    verbose: bool | None = typer.Option(None, "--verbose/--no-verbose"),
):
    """Clone a webpage into a runnable local project.

    If no URL is provided, falls back to generating a clone bundle for an existing session.
    """
    c = _container_for(ctx, workspace=workspace, verbose=verbose)
    resolved_workspace = _resolve_str_override(ctx, workspace, "workspace")

    if fmt != "html":
        raise typer.BadParameter("Only --format html is supported right now")

    # URL-based clone: capture snapshots (desktop+mobile) + generate runnable clone project.
    if url:
        json_enabled = _resolve_bool_override(ctx, json_out, "json")

        resolved_mode = (mode or "").strip().lower() or "inspired"
        if resolved_mode != "inspired":
            typer.echo(
                f"Warning: --mode {mode!r} is not supported; falling back to --mode inspired.",
                err=True,
            )
            resolved_mode = "inspired"

        # For safety + reproducibility, URL clones always snapshot first.
        if not snap:
            typer.echo("Warning: forcing --snap for URL cloning.", err=True)
            snap = True

        # Disallow any automated asset downloading in inspired mode.
        if resolved_mode == "inspired" and str(media_mode).strip().lower() == "download-if-allowed":
            typer.echo(
                "Warning: forcing --media-mode metadata in inspired mode (no downloads).",
                err=True,
            )
            media_mode = "metadata"

        # Friendly warning: proceed without Gemini if missing.
        if (use_gemini is True) and (not (Path.cwd() / ".env").exists()):
            # no-op; .env is optional; env vars may still exist.
            pass

        if json_enabled:
            typer.echo("site clone: running (this can take a few minutes)...", err=True)
        try:
            res = c.site_clone_project_uc.execute(
                CloneProjectRequest(
                    workspace=resolved_workspace,
                    url=url,
                    project_root=Path.cwd(),
                    include_css_hints=bool(include_css_hints),
                    mode=resolved_mode,
                    snap=bool(snap),
                    use_snapshots=bool(use_snapshots),
                    analysis_engine=str(analysis_engine),
                    use_gemini=use_gemini,
                    gemini_model=gemini_model,
                    openai_model=openai_model,
                    iterations=int(iterations),
                    similarity_threshold=float(similarity_threshold),
                    strict=bool(strict),
                    media_mode=str(media_mode),
                    devices=_parse_devices_csv(devices),
                    sections=str(sections),
                )
            )
        except Exception as e:  # noqa: BLE001
            if json_enabled:
                _emit_json(
                    {
                        "ok": False,
                        "error": str(e),
                        "error_type": type(e).__name__,
                    }
                )
                raise typer.Exit(code=1) from None
            raise

        # Optional custom output: copy clone folder to requested dir.
        # The canonical output remains stored in the library.
        if output_dir:
            import shutil

            out = Path(output_dir)
            out.mkdir(parents=True, exist_ok=True)
            src = Path(res.clone_dir)
            # Copytree into a subfolder named after the clone id for safety.
            dst = out / src.name
            if not dst.exists():
                shutil.copytree(src, dst)
            clone_dir = str(dst)
        else:
            clone_dir = res.clone_dir

        payload = {
            "clone_id": res.clone_id,
            "clone_dir": clone_dir,
            "domain": res.domain,
            "sessions": res.sessions,
            "gemini_layout_json": res.gemini_layout_json,
            "validation_report_json": res.validation_report_json,
        }
        if json_enabled:
            _emit_json(payload)
        else:
            console.print(f"Wrote runnable clone [bold]{res.clone_id}[/] to [bold]{clone_dir}[/].")
        return

    res = c.site_clone_uc.execute(
        CloneBundleRequest(workspace=resolved_workspace, session_id=session_id, domain=domain)
    )
    payload = {"output_dir": res.output_dir, "session_dir": res.session_dir}
    if _resolve_bool_override(ctx, json_out, "json"):
        _emit_json(payload)
    else:
        console.print(f"Wrote clone bundle to [bold]{res.output_dir}[/].")


@site_app.command("run")
def site_run_cmd(
    ctx: typer.Context,
    clone_id: str = typer.Argument(..., help="Clone id produced by `research site clone <url>`"),
    workspace: str | None = typer.Option(None, "--workspace", help="Workspace profile name"),
    json_out: bool | None = typer.Option(None, "--json/--no-json"),
    verbose: bool | None = typer.Option(None, "--verbose/--no-verbose"),
):
    """Run a cloned site locally (serves the clone directory via a minimal HTTP server)."""
    resolved_workspace = _resolve_str_override(ctx, workspace, "workspace")
    _ = _container_for(ctx, workspace=workspace, verbose=verbose)
    clone_dir = _find_clone_dir(clone_id=clone_id, workspace=resolved_workspace)
    serve_dir = clone_dir / "clone" if (clone_dir / "clone" / "index.html").exists() else clone_dir
    serve_dir = clone_dir / "clone" if (clone_dir / "clone" / "index.html").exists() else clone_dir

    # Start server (blocking).
    import functools
    import http.server
    import socketserver
    import subprocess
    import webbrowser
    from shutil import which

    handler = functools.partial(http.server.SimpleHTTPRequestHandler, directory=str(serve_dir))

    class _ReusableTCPServer(socketserver.TCPServer):
        allow_reuse_address = True

    httpd = None
    chosen_port = None
    for port in range(8000, 8011):
        try:
            httpd = _ReusableTCPServer(("127.0.0.1", port), handler)
            chosen_port = port
            break
        except OSError:
            continue
    if httpd is None or chosen_port is None:
        raise typer.BadParameter("Unable to bind a local port (tried 8000-8010)")

    url = f"http://127.0.0.1:{chosen_port}"
    payload = {"clone_id": clone_id, "clone_dir": str(clone_dir), "serve_dir": str(serve_dir), "url": url}
    if _resolve_bool_override(ctx, json_out, "json"):
        _emit_json(payload)
    else:
        console.print(f"Serving [bold]{clone_dir}[/] at [bold]{url}[/] (Ctrl-C to stop)")

    try:
        if which("xdg-open"):
            subprocess.Popen(
                ["xdg-open", url],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )
        else:
            webbrowser.open(url)
    except Exception:
        pass
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        return
    finally:
        try:
            httpd.server_close()
        except Exception:
            pass


@site_app.command("validate")
def site_validate_cmd(
    ctx: typer.Context,
    clone_id: str = typer.Argument(..., help="Clone id produced by `research site clone <url>`"),
    workspace: str | None = typer.Option(None, "--workspace", help="Workspace profile name"),
    json_out: bool | None = typer.Option(None, "--json/--no-json"),
    verbose: bool | None = typer.Option(None, "--verbose/--no-verbose"),
):
    """Validate a clone project: checks required files and (when available) renders screenshots."""
    resolved_workspace = _resolve_str_override(ctx, workspace, "workspace")
    _ = _container_for(ctx, workspace=workspace, verbose=verbose)
    clone_dir = _find_clone_dir(clone_id=clone_id, workspace=resolved_workspace)

    required = [
        "index.html",
        "styles.css",
        "clone_plan.md",
        "components.json",
        "tokens.json",
        "assets.json",
        "clone.json",
    ]
    missing = [name for name in required if not (clone_dir / name).exists()]
    # Allow runnable files to live under clone/.
    if "index.html" in missing and (clone_dir / "clone" / "index.html").exists():
        missing.remove("index.html")
    if "styles.css" in missing and (clone_dir / "clone" / "styles.css").exists():
        missing.remove("styles.css")
    if missing:
        raise typer.BadParameter(f"Missing required files: {', '.join(missing)}")

    validation_dir = clone_dir / "validation"
    validation_dir.mkdir(parents=True, exist_ok=True)

    screenshots: dict[str, str] = {}
    # Best-effort render screenshots (Playwright already exists in this repo).
    try:
        import functools
        import http.server
        import socketserver

        from playwright.sync_api import sync_playwright  # type: ignore

        class _QuietHTTPRequestHandler(http.server.SimpleHTTPRequestHandler):
            def log_message(self, format: str, *args: object) -> None:  # noqa: A002, ARG002
                return

        handler = functools.partial(
            _QuietHTTPRequestHandler,
            directory=str(serve_dir),
        )
        with socketserver.TCPServer(("127.0.0.1", 0), handler) as httpd:
            port = int(httpd.server_address[1])
            url = f"http://127.0.0.1:{port}"

            # Serve in a background thread.
            import threading

            t = threading.Thread(target=httpd.serve_forever, daemon=True)
            t.start()

            with sync_playwright() as p:
                browser = p.chromium.launch(headless=True)
                page = browser.new_page(viewport={"width": 1440, "height": 900})
                page.goto(url, wait_until="load", timeout=30_000)
                desktop_path = validation_dir / "desktop.png"
                page.screenshot(path=str(desktop_path), full_page=True)
                screenshots["desktop"] = str(desktop_path)

                page.set_viewport_size({"width": 390, "height": 844})
                page.goto(url, wait_until="load", timeout=30_000)
                mobile_path = validation_dir / "mobile.png"
                page.screenshot(path=str(mobile_path), full_page=True)
                screenshots["mobile"] = str(mobile_path)

                browser.close()
            httpd.shutdown()
    except Exception:
        screenshots = {}

    similarity_report_path = clone_dir / "validation" / "similarity_report.json"
    payload = {
        "clone_id": clone_id,
        "clone_dir": str(clone_dir),
        "screenshots": screenshots,
        "similarity_report_json": str(similarity_report_path)
        if similarity_report_path.exists()
        else None,
        "ok": True,
    }
    if _resolve_bool_override(ctx, json_out, "json"):
        _emit_json(payload)
    else:
        console.print(f"Validated clone [bold]{clone_id}[/] at [bold]{clone_dir}[/].")
        if screenshots:
            console.print(f"Wrote validation screenshots to [bold]{validation_dir}[/].")


if __name__ == "__main__":
    app()
