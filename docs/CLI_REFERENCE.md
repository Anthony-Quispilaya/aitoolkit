# CLI Reference

See `research help` for the same information in-terminal.

## Commands
- `research doctor`
- `research search <query>`
- `research add <url>`
- `research list`
- `research show <id>`
- `research help [command]`
- `research tutorial`
- `research review <path> [<path> ...]`
- `research review-url <url>`
- `research site snap <url>`
- `research site critique`
- `research site clone`
- `research site snap <url>`
- `research site critique`
- `research site clone`

Common flags:
- `--workspace <name>` (separates libraries by workspace profile)
- `--json` (machine-readable output)
- `--verbose` (debug logging with secret redaction)

Note: these flags work both globally and after subcommands.

## `research search` flags

- `--max-sources <N>`: max sources to collect and consider (1..50)
- `--depth <N>`: query decomposition depth (1..6)
- `--recency-days <N>`: bias toward newer sources; use `0` to disable
- `--include-official-only`: stricter credibility filter
- `--save-raw`: save bounded raw page text/html (redacted) in the entry folder

## `research review*` notes

- `research review` and `research review-url` require `GEMINI_API_KEY` (or `GOOGLE_API_KEY`).
- `research review-url --screenshot` requires Playwright’s Chromium: `python -m playwright install chromium`.

## `research site *` notes

- `research site snap` requires Playwright’s Chromium: `python -m playwright install chromium`.
- `research site critique` requires `OPENAI_API_KEY`.
- `research site clone` produces a build-plan bundle (no copying of third-party assets/source).

Doctor includes warning checks for these:
- Playwright import + Chromium availability
- Optional: Pillow (WEBP output) and PyYAML (YAML selectors files)

Examples:
- `research --json list`
- `research list --json`
- `research search "test query" --workspace capstone --json`
- `research search "NJIT Hackathons" --max-sources 20 --depth 3 --recency-days 30`
- `research search "API pricing" --recency-days 30 --max-sources 30 --depth 3 --include-official-only`
- `research review docs/START_HERE.md --goal "Critique onboarding" --rubric "Clarity"`
- `research review-url "https://example.com" --goal "Review" --rubric "Actionable feedback"`
- `research site snap "https://example.com" --device desktop --full-page --sections-auto`
- `research site critique --domain example.com --rubric ux --output md`
- `research site clone --domain example.com`

## `research site` commands

### `research site snap <url>`

Captures screenshots and saves a session under `research_library/sites/workspaces/<workspace>/<domain>/...`.

Key flags:
- `--device desktop|mobile|tablet`
- `--viewport 1440x900` (optional override)
- `--full-page/--no-full-page`
- `--above-fold/--no-above-fold`
- `--selector <css>` (capture a specific element)
- `--selectors-file <json|yml>` (list of `{name, selector}`)
- `--sections-auto` (auto-detect major sections)
- `--crop x,y,w,h`
- `--wait-until networkidle|load|domcontentloaded`
- `--delay-ms <N>`
- `--headers <path.json>` / `--cookies <path.json>`
- `--format png|webp` (WEBP requires `pillow`)
- `--save-dom` (stores a sanitized DOM snapshot)

Playwright note: if the Chromium browser is missing, run `python -m playwright install chromium`.

### `research site critique`

Generates a structured critique based on the latest captured snapshots.

Requires `OPENAI_API_KEY`.

Key flags:
- `--session-id <id>` (optional)
- `--domain <domain>` (use latest session for that domain)
- `--rubric ux|a11y|implementation` (or free text)
- `--model <name>`
- `--output md|json`

### `research site clone`

Two modes:

1) URL clone (recommended): creates a runnable local clone project under `research_library/sites/workspaces/<workspace>/clones/<domain>/<timestamp>_<id>/`.
2) Session clone bundle: creates a clone bundle (plan + component map + tokens) without copying assets or site source.

URL clone runs an automated pipeline by default:
1) Snapshot the target URL (desktop + mobile)
2) Gemini multimodal analysis -> `analysis/gemini_layout.json` (clean-room JSON spec)
3) Generate a runnable inspired clone (HTML/CSS placeholders; no third-party source/assets copied)
4) Render clone screenshots and compute a similarity report; iterate a few times

Key flags:
- `research site clone <url>`: clone a URL into a runnable local project
- `--mode inspired` (default): safe clean-room recreation (original copy + placeholders)
- `--output <dir>`: optionally place clone output in a specific directory
- `--format html|react` (alias: `--target`; currently only `html` is supported)
- `--snap/--no-snap` (default: `--snap`)
- `--use-gemini/--no-use-gemini` (in `--mode inspired`, defaults to enabled and requires `GEMINI_API_KEY`/`GOOGLE_API_KEY`)
- `--gemini-model <model>`
- `--iterations <N>` (default: 2)
- `--similarity-threshold <0..1>` (default: 0.85)
- `--devices desktop,mobile,tablet` (default: desktop,mobile)
- `--sections auto|none|file:<path>`
- `--include-css-hints/--no-include-css-hints`
- `--session-id <id>` (optional)
- `--domain <domain>` (use latest session for that domain)

Artifacts written for URL clone:
- `snapshots/` (reference captures, copied from the snapshot sessions)
- `analysis/gemini_layout.json` (machine-readable spec)
- `clone/` (runnable static site: `index.html`, `styles.css`)
- `clone_screenshots/` (rendered screenshots per iteration)
- `validation_report.json` (overall + per-section similarity and notes)
- `iteration_log.md`

### `research site run`

Serves a cloned site locally (minimal HTTP server) and attempts to open it in your browser.

```bash
research site run <clone_id>
```

### `research site validate`

Checks the clone project contains the required bundle files and (when Playwright/Chromium are available) renders desktop+mobile screenshots under `validation/`.

If the clone was generated via `research site clone <url>`, a similarity report is also written at `validation/similarity_report.json`.

```bash
research site validate <clone_id>
```
