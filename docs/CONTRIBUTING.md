# Contributing

## Adding a provider (search/fetch/summarize)
1) Implement the relevant interface in `src/research_toolkit/core/interfaces.py`.
2) Add a concrete implementation in `src/research_toolkit/infra/`.
3) Wire it in `src/research_toolkit/cli/container.py`.
4) Add tests using fakes (avoid network in CI).
