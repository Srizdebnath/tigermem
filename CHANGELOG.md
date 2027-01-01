# Changelog

All notable changes to this project will be documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [Unreleased]

### Added
- Repository foundation: Apache-2.0 `LICENSE`, `.gitignore`, `.env.example`, and `Makefile`.
- Python packaging (`pyproject.toml`) with `hatchling`, minimal core dependencies (`pydantic`, `httpx`), optional extras, `ruff`, `pyright`, and `pytest` configuration.
- TypeScript SDK scaffolding (`typescript/package.json`, `tsconfig.json`, `biome.json`) targeting Node 20+ ESM with strict type checking.
- GitHub Actions CI workflow (`.github/workflows/ci.yml`) for Python, TypeScript, conformance parity, and opt-in Savanna Cloud integration tests.
- Project documentation: `README.md`, `CONTRIBUTING.md`, and `CHANGELOG.md`.
