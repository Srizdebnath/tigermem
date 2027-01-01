# Contributing to TigerMem

Thank you for contributing to TigerMem! Please follow these guidelines to keep the codebase clean, consistent, and reliable across both Python and TypeScript SDKs.

## Getting Started

1. Clone the repository and copy the environment template if testing against TigerGraph Savanna Cloud:
   ```bash
   cp .env.example .env
   ```
2. Install Python and TypeScript development dependencies:
   ```bash
   make dev
   ```
3. Run checks before opening a pull request:
   ```bash
   make lint
   make test
   ```

## Engineering Principles

- **Clean-room implementations:** Write original code following `srs.md` and `STRUCTURE.md`.
- **Canonical layout:** Place new files only in their designated locations documented in `STRUCTURE.md`.
- **Python & TypeScript parity:** Core contracts (IDs, models, error codes, tiers, wire JSON format) must stay byte-for-byte compatible across both SDKs and pass the conformance suite.
- **Minimal core dependencies:** Keep core installs lightweight; gate optional integrations behind extras in `pyproject.toml`.
- **Real implementations & tests:** Avoid placeholder stubs returning hardcoded data. Ship unit tests with every module, and use deterministic fake LLM/embedder clients in tests so CI never makes paid API calls.

## Branch & Commit Conventions

- Create focused feature or phase branches off `main`.
- Write concise, one-line conventional commit messages (e.g., `feat: add canonical id normalization`, `chore: update biome config`).
- Do not force-push `main`.

## Security

- Never commit `.env` files, Savanna Cloud tokens, secrets, passwords, or credentialed URIs.
- Never log or echo credentials in code, error messages, or tests.
- If you discover a security vulnerability, please report it responsibly via a private channel rather than opening a public issue.

## License

By contributing to TigerMem, you agree that your contributions will be licensed under the [Apache License 2.0](LICENSE).
