# Architecture (Clean Architecture)

This project follows Clean Architecture:

- **core/**: entities + interfaces (pure domain)
- **use_cases/**: application logic (orchestrates providers + storage)
- **adapters/**: interface adapters (filesystem repository, presenters)
- **infra/**: framework & driver implementations (HTTP, provider clients)
- **cli/**: CLI composition and IO

Dependency rule: outer layers depend inward; core does not import infra/cli.
