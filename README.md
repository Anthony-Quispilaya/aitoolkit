# Agentic Research CLI Toolkit

`research` is a developer-friendly CLI for doing web research and storing the results in a reusable on-disk library. It’s designed for “agentic” workflows: run a query, collect multiple sources, fetch page text, synthesize a long-form report with citations, and keep the artifacts locally for offline reuse.

The project follows Clean Architecture (domain/use cases/adapters/infra/CLI wiring). You can swap providers (search/fetch/summarize/review) without rewriting the core.

Source-of-truth docs:
- docs/START_HERE.md (onboarding + quickstart)
- docs/CLI_REFERENCE.md (commands + flags)

## Prerequisites (Ubuntu-focused)

- Ubuntu (or Debian-based Linux)
- `git`
- Internet access (for search + fetching pages)

You do NOT need Python preinstalled if you use the bootstrap script.

## Quickstart (fresh Ubuntu, copy/paste)

```bash
git clone <YOUR_REPO_URL>
cd aitoolkit

# One-command setup: installs python3 + venv + deps, runs `research doctor`, and a smoke test.
./scripts/bootstrap.sh

# Optional: create .env (never commit it)
printf '%s\n' 'GEMINI_API_KEY=your_key_here' > .env

# Run commands (either activate, or call the venv binary directly)
source .venv/bin/activate
research doctor

# First query (deep research defaults)
research search "NJIT Hackathons" --max-sources 20 --depth 3 --recency-days 30

# View results
research list
research show <id>
```

Real example output from a successful run:

```text
Saved entry 1fa1cb962eb0 under topic njit-hackathons.
```

## How To Run (commands that work)

If you already ran bootstrap:

```bash
source .venv/bin/activate
research doctor
research search "your query here"
research list
research show <id>
```

If you prefer not to activate the venv:

```bash
./.venv/bin/research doctor
./.venv/bin/research search "your query here"
```

## Common workflows

### Research (deep report + citations)

```bash
research search "NJIT Hackathons" --max-sources 20 --depth 3 --recency-days 30
```

### List saved entries

```bash
research list
research list --json
```

### Show an entry

```bash
research show <id>
research show <id> --json
```

### Add a specific URL

```bash
research add "https://example.com" --topic "example"
```

### Review local artifacts (Gemini multimodal)

Requires `GEMINI_API_KEY` (or `GOOGLE_API_KEY`) in your environment or `.env`.

```bash
research review docs/START_HERE.md --goal "Critique onboarding" --rubric "Clarity and completeness"
```

### Review a URL (optionally screenshot)

```bash
research review-url "https://example.com" --goal "Review this page" --rubric "Actionable feedback"
```

For screenshots, Playwright needs a browser install:

```bash
INSTALL_PLAYWRIGHT=1 ./scripts/bootstrap.sh
# or, if deps are already installed:
python -m playwright install chromium

research review-url "https://example.com" --screenshot

## Snapshot Website Tool (Ubuntu, no-guesswork setup)

This installs Playwright Chromium plus the required Ubuntu shared libraries, installs common optional snapshot deps (Pillow + PyYAML), then runs an end-to-end smoke test.

```bash
./scripts/bootstrap_snapshot.sh
```

Run snapshots:

```bash
./.venv/bin/research site snap "https://example.com" --device desktop --full-page --above-fold --sections-auto
./.venv/bin/research site snap "https://example.com" --device mobile --full-page --above-fold --sections-auto
```

Artifacts are saved under:

```text
research_library/sites/workspaces/<workspace>/<domain>/<timestamp>_<id>/
```

If you set `OPENAI_API_KEY` (in env or `.env`), you can also run:

```bash
./.venv/bin/research site critique <session_id>
./.venv/bin/research site clone <session_id>
```

## Webpage Cloning (snapshot → Gemini → iterate similarity)

Clone a URL into a runnable local project.

By default it:
1) Captures snapshots (desktop + mobile)
2) Uses Gemini multimodal guidance when configured (`GEMINI_API_KEY` / `GOOGLE_API_KEY`)
3) Generates a runnable HTML/CSS skeleton (no third-party source/assets copied)
4) Renders clone screenshots + writes a similarity report (best-effort)

Output is stored under:
- `research_library/sites/workspaces/<workspace>/clones/<domain>/<timestamp>_<clone_id>/`

```bash
./.venv/bin/research site clone "https://youtube.com" --iterations 2 --similarity-threshold 0.85
```

Run it locally:

```bash
./.venv/bin/research site run <clone_id>
```

Validate it (checks bundle files; captures screenshots when available):

```bash
./.venv/bin/research site validate <clone_id>
```
```

### Update / Export

There is currently no `research update` or `research export` command.

- **“Update” workaround:** re-run `research search "..."` and treat the new entry as the updated report.
- **“Export” workaround:** the library is already “exported” to disk. Open the saved Markdown file:
	- `research show <id>` to view in-terminal
	- `research show <id> --json` to integrate with scripts
	- `research show <id> > report.md` to export the report to a local file
	- or open `research_library/workspaces/<workspace>/topics/<topic>/entries/<timestamp>_<id>/summary.md`

If you want true `research export` / `research update` commands, I can add them (small, focused change).

Planned interface (NOT implemented yet):

```bash
research export <id> --format md
```

## Command Options Explained

### Global options

- `--workspace <name>`: Separate libraries by workspace profile (default: `default`).
- `--json`: Emit machine-readable JSON output. Works globally or after subcommands.
- `--verbose`: Enables verbose logs (secrets are redacted).

### `research search` options

#### `--max-sources <N>`

Controls how many sources/pages the tool will collect and consider for the final report.

- Higher values = more coverage, longer runtime, potentially more noise.
- Current CLI limit is `1..50`.

Examples:

```bash
# Faster, smaller source set
research search "NJIT Hackathons" --max-sources 10

# Deeper coverage (up to 50 sources)
research search "NJIT Hackathons" --max-sources 50
```

Result difference: `--max-sources 50` attempts to gather up to 50 sources, rank them, and cite from them in the final report.

#### `--depth <N>`

Controls how far the research expands beyond the initial query by generating more sub-queries.

- Depth 1: direct sources about the query
- Depth 2: adds supporting docs, comparisons, “pitfalls”, “latest changes”
- Depth 3+: deeper rabbit holes (implementation details, edge cases, opposing viewpoints)

In this implementation, depth primarily affects **how many sub-queries are generated**, which affects breadth and runtime.

Examples:

```bash
research search "NJIT Hackathons" --depth 1
research search "NJIT Hackathons" --depth 3
```

Result difference: `--depth 3` runs more query variants, collecting a broader set of sources before ranking.

#### `--recency-days <N>`

Biases search results toward newer sources (provider-dependent).

- Useful for fast-changing topics (APIs, policies, pricing)
- Less useful for stable/historical topics
- Use `--recency-days 0` to disable recency bias

Examples:

```bash
# Focus on the last ~30 days where possible
research search "NJIT Hackathons" --recency-days 30

# Disable recency bias
research search "NJIT Hackathons" --recency-days 0
```

Result difference: `--recency-days 30` prefers fresher sources; `0` allows older evergreen documentation to surface.

#### `--include-official-only`

Filters to higher-credibility sources only (heuristic quality score threshold). Helpful when you want fewer, more trustworthy sources.

```bash
research search "NJIT Hackathons" --include-official-only
```

#### `--save-raw`

Stores bounded raw page text/HTML (redacted) under the entry’s `raw/` folder.

```bash
research search "NJIT Hackathons" --save-raw
```

## Troubleshooting

- **`ModuleNotFoundError` after pulling changes**: Your venv likely has older deps.
	- Fix: `./.venv/bin/python -m pip install -e ".[dev]"`
- **`research: command not found`**: You didn’t activate the venv.
	- Fix: `source .venv/bin/activate` or run `./.venv/bin/research ...`
- **`Reviewer not configured`** when running `research review*`:
	- Fix: set `GEMINI_API_KEY` (or `GOOGLE_API_KEY`) in `.env`.
- **Playwright screenshot errors**:
	- Fix: `python -m playwright install chromium` (or re-run bootstrap with `INSTALL_PLAYWRIGHT=1`).

## Security: `.env` and secrets

- Put keys in `.env` (never commit it). `.env` should be in `.gitignore`.
- The CLI does not print secret values and applies redaction in logs and stored content.
- Do not paste secrets into prompts or captured artifacts.

## If you are an AI agent, follow this checklist

1) `research doctor`
2) `research search "test query" --max-sources 10 --depth 2 --recency-days 30`
3) `research list` and capture the newest entry id
4) `research show <id>`
5) Export a copy for downstream tools: `research show <id> > report.md`
6) Locate the output folder under `research_library/workspaces/default/topics/<topic>/entries/<timestamp>_<id>/`
7) If review is needed and keys exist: `research review docs/START_HERE.md --goal "..." --rubric "..."`

