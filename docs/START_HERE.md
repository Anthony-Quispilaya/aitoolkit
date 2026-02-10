# START HERE

## Purpose
`research` is a CLI that performs web research (via provider adapters) and stores the outputs in a local on-disk library that can be reused offline.

## Quickstart
### 0) Ubuntu setup (clean machine)
If you do not have Python installed, run:

```bash
./scripts/bootstrap.sh
```

This installs `python3`, creates a local virtualenv at `.venv/`, installs dependencies, and runs `research doctor`.

It also runs a smoke test (`search -> list -> show`) to ensure the CLI works.

If you plan to use `research review-url --screenshot`, install Playwright’s Chromium:

```bash
INSTALL_PLAYWRIGHT=1 ./scripts/bootstrap.sh
```

### 1) Create/verify `.env` (never commit it)
Put provider keys in `.env`. The CLI will never print secrets and will redact them from logs.

### 2) Install (dev) if you already have Python

```bash
make dev
```

### 3) Run health check

```bash
source .venv/bin/activate
research doctor
```

### 4) Run a research query

```bash
research search "NJIT Hackathons" --max-sources 20 --depth 3 --recency-days 30
research list
research show <id>
```

Notes:
- `research search` is “deep research” by default (query decomposition + ranking).
- Use `--recency-days 0` to disable recency bias.

### 5) Review artifacts (optional, requires Gemini key)

If you set `GEMINI_API_KEY` (or `GOOGLE_API_KEY`), you can ask Gemini for multimodal feedback and store it in the same library:

```bash
research review docs/START_HERE.md --goal "Critique onboarding" --rubric "Clarity and completeness"
research review-url "https://example.com" --goal "Review this page" --rubric "Actionable feedback"
```

## Where data lives
By default the library is stored in `research_library/` in the repo root.

Each entry is persisted as Markdown/JSON under:

`research_library/workspaces/<workspace>/topics/<topic>/entries/<timestamp>_<id>/`
