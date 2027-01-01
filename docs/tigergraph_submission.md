# TigerGraph Ecosystem & Community Submission Package — TigerMem

> **Draft only — nothing has been submitted externally.** Review all links, attach the checklist items below (live Savanna Cloud screenshots, release tags, benchmark output), and submit manually when ready.

- **Project:** TigerMem (`https://github.com/Srizdebnath/tigermem`)
- **Packages:** `tigermem` (Python `>= 3.10`) · `@tigermem/sdk` (TypeScript / Node `>= 20`)
- **License:** Apache-2.0
- **Current Version Prepared:** `0.1.0` (see [CHANGELOG.md](../CHANGELOG.md); verify `v0.1.0` and `ts-v0.1.0` tags/releases are pushed before submitting)

---

## 1. Verified Target Channels & Repositories

| Channel / Repo | URL | Best Submission Path |
| --- | --- | --- |
| **TigerGraph Ecosystem (`tigergraph/ecosys`)** | `https://github.com/tigergraph/ecosys` | Fork & open a PR adding TigerMem to `docs/awesome.md` (Client Drivers / Developer Tools) — or add a lightweight README/pointer under `tools/` linking to the standalone repo. Confirm default branch (`master` vs `main`) and follow `CONTRIBUTING.md` in the repo before opening the PR. |
| **TigerGraph Community Forum** | `https://community.tigergraph.com/` | Post a walkthrough / showcase write-up (architecture, Savanna Cloud setup, code snippets, benchmark numbers). Can count toward the TigerGraph Community Contribution Program. |
| **TigerGraph Discord (`#app-showcase`)** | `https://discord.com/invite/tigergraph` | Share a concise project announcement, repo link, and screenshot/demo clip in `#app-showcase`. |
| **TigerGraph Developer Hub** | `https://dev.tigergraph.com/` | Reference hub for verifying current community programs, showcase links, and Discord invites. |
| **TigerGraph DevRel Spotlight (Email)** | `devrelations@tigergraph.com` | Optional short email requesting consideration for a community newsletter / Project Showcase spotlight once releases and live Savanna proof are public. |
| **Related Official Repos (Context / Cross-Link Only)** | `https://github.com/tigergraph/tigergraph-mcp`<br>`https://github.com/tigergraph/graphrag`<br>`https://github.com/tigergraph/gsql-graph-algorithms` | **Do not** open unsolicited PRs pushing TigerMem code into these repos. Only reference them as complementary ecosystem projects or open a brief Discussion/Issue if there is a concrete integration question. |
| **TigerGraph Savanna Cloud** | `https://savanna.tgcloud.io/` | Managed database backend targeted by `TigerGraphStore`. (Note: Savanna itself is listed on AWS Marketplace; there is no public self-serve third-party OSS "Savanna Marketplace" listing form—use the community channels above, or PartnerGraph via `https://www.tigergraph.com/` for formal partnerships.) |

> **Repository ownership note:** Keep `https://github.com/Srizdebnath/tigermem` under its own account. Do **not** transfer the repository to an external org as part of a community listing.

---

## 2. Ready-to-Paste PR — `tigergraph/ecosys`

Use this PR when adding a link to TigerMem in `docs/awesome.md` (or a small pointer entry in `tools/`). Verify the target file path and section headers in your fork of `tigergraph/ecosys` first.

### PR Title

```text
Add TigerMem (Python + TypeScript temporal context graph SDK for TigerGraph)
```

### Suggested `docs/awesome.md` Line

```markdown
- [TigerMem](https://github.com/Srizdebnath/tigermem) - Open-source, Apache-2.0 temporal context and knowledge graph framework for AI agents with dual Python (`tigermem`) and TypeScript (`@tigermem/sdk`) SDKs, Savanna Cloud / GSQL 4.x + TigerVector support, deterministic bitemporal versioning, CLI, and MCP server.
```

### PR Body

```markdown
## Summary

Adds **TigerMem** (`https://github.com/Srizdebnath/tigermem`), an open-source (Apache-2.0) TigerGraph-native temporal context and knowledge graph framework for AI agents and applications, to the ecosystem resource list.

## What TigerMem Provides

- **TigerGraph-native storage (`TigerGraphStore`):** Targets TigerGraph Savanna Cloud via RESTPP + GSQL 4.x, with automatic secret-to-token exchange, typed `TMNode`/`TMEdge` schema (`REVERSE_EDGE`), and opt-in TigerVector embedding sync & `vector_search`. Includes an offline `SQLiteStore` for local unit tests and CI.
- **Bitemporal context graph model:** Deterministic NFC/BLAKE2b-96 IDs, edge discriminators (`edge_key`) for version history, `as_of` / `known_at` filtering, source versioning/diff/forget, certification locks, contradiction detection, and merge/unmerge with edge rewriting.
- **Dual-SDK parity (Python + TypeScript):** `tigermem` (Python `>= 3.10`) and `@tigermem/sdk` (Node `>= 20`) share the same 24-primitive `GraphPrimitives` contract, wire formats, and conformance test suite.
- **Free & deterministic by default:** Capability ladders (`extraction`, `resolution`, `contradiction`, `seeds`, `traversal`, `rerank`) let developers start without mandatory LLM or embedding calls.
- **Developer surfaces:** Python SDK, TypeScript SDK, CLI (including `export-typed-schema`), JSON-RPC 2.0 `MCPServer`, and incremental code-graph indexing.

## Links

- Repository: https://github.com/Srizdebnath/tigermem
- Changelog (`0.1.0`): https://github.com/Srizdebnath/tigermem/blob/main/CHANGELOG.md
- License: Apache-2.0

## Notes

- Tested against TigerGraph Savanna Cloud (GSQL 4.x) and locally via `SQLiteStore`.
- All examples and docs exclude credentials and use `TIGERMEM_TG_*` environment variables.
- Let me know if you prefer this listed under a different section or with a shorter description!
```

---

## 3. Ready-to-Paste TigerGraph Community Forum Post

**Suggested Title:** `Showcase: TigerMem — Open-Source Temporal Context & Knowledge Graph SDK for TigerGraph (Python + TypeScript + MCP)`

**Body:**

```markdown
Hi everyone,

I've been building **TigerMem**, an open-source (Apache-2.0) **TigerGraph-native temporal context and knowledge graph framework** for AI agents and applications, and I'd love to share it with the community and gather feedback.

**GitHub:** https://github.com/Srizdebnath/tigermem

### Why I built it

Flat vector retrieval drops entity relationships, provenance, and how facts change over time. TigerMem gives agents a durable, queryable memory layer built specifically around TigerGraph's strengths:

- **Context graph with bitemporal history:** Track entities, typed relations, preferences, decisions, source passages, and `as_of` / `known_at` validity using a fixed `TMNode` / `TMEdge` schema and `edge_key` discriminators (avoiding DDL churn while keeping full version history).
- **Savanna Cloud & GSQL 4.x ready:** `TigerGraphStore` handles RESTPP + GSQL 4.x queries, secret-to-token exchange, `REVERSE_EDGE`, and opt-in TigerVector embedding sync & `vector_search`.
- **Deterministic & low-cost by default:** Content-addressed BLAKE2b-96 IDs, idempotent upserts, and configurable capability ladders (`off`/`regex`/`spacy`/`llm`, BM25/synonyms/TigerVector, BFS/DFS/PPR) so you can run without mandatory LLM or embedding calls.
- **Python + TypeScript parity:** `tigermem` (Python >= 3.10) and `@tigermem/sdk` (Node >= 20) share identical wire formats and ID derivation, backed by conformance tests.
- **Built-in CLI & MCP server:** Includes a CLI (with `export-typed-schema` for typed GSQL/TigerVector DDL export) and a JSON-RPC 2.0 `MCPServer` with structured error hints.
- **Fast local testing:** Includes a zero-dependency `SQLiteStore` alongside `TigerGraphStore` for offline unit tests and CI.

### Quickstart (Python)

```python
import asyncio
from tigermem import TigerMem, TigerGraphStore


async def main() -> None:
    store = TigerGraphStore.from_env()
    async with TigerMem(store=store, ns="demo") as mem:
        await mem.insert.text(
            "Alice joined Acme as Principal Engineer in 2025.",
            source_id="team-notes",
        )
        result = await mem.retrieve("Who works at Acme?")
        print(result.context)


asyncio.run(main())
```

Configure `TIGERMEM_TG_HOST`, `TIGERMEM_TG_GRAPH`, and `TIGERMEM_TG_TOKEN` (or `TIGERMEM_TG_SECRET`) in your environment.

### What's included in 0.1.0

- Core contracts, bitemporal ops, schema validation (`off`/`warn`/`strict`), extraction & entity resolution, contradiction detection, citation checks, shortest path, and explainability.
- GSQL 4.x schema & queries (`gsql/schema.gsql`, `gsql/queries/`) plus typed DDL export (`export-typed-schema`).
- `scripts/benchmark_savanna.py` for running benchmarks locally (`--sqlite`) or against a live Savanna Cloud workspace.
- Offline quickstart examples (`examples/python_quickstart.py`, `examples/typescript_quickstart.ts`) and 8 guides in `docs/`.

**[ATTACH: Savanna Cloud GraphStudio/query screenshot + live benchmark summary + v0.1.0 / ts-v0.1.0 release links]**

Would love feedback from the TigerGraph team and community—especially on GSQL 4.x / TigerVector patterns, schema ergonomics, and any integrations you'd want to see next!
```

---

## 4. Ready-to-Paste Discord `#app-showcase` Message

```text
**TigerMem — Open-Source Temporal Context & Knowledge Graph SDK for TigerGraph**

Built an Apache-2.0 memory/context-graph layer for AI agents targeting **TigerGraph Savanna Cloud** (RESTPP + GSQL 4.x + opt-in TigerVector):
- Dual SDKs with wire/ID parity: Python (`tigermem`) & TypeScript (`@tigermem/sdk`)
- Bitemporal `TMNode`/`TMEdge` schema (no DDL churn, `edge_key` version history, `as_of`/`known_at`)
- Deterministic BLAKE2b-96 IDs, source versioning/diff/forget, contradiction detection, citation checks
- Free/deterministic default tiers (no mandatory LLM calls), plus CLI (`export-typed-schema`) & JSON-RPC 2.0 MCP server
- Offline `SQLiteStore` for local CI + `scripts/benchmark_savanna.py`

Repo: https://github.com/Srizdebnath/tigermem
Releases: [insert v0.1.0 / ts-v0.1.0 release links]

Would appreciate feedback on GSQL 4.x / TigerVector usage! [attach screenshot of Savanna Cloud / benchmark output]
```

---

## 5. Optional DevRel Spotlight Email (`devrelations@tigergraph.com`)

**Subject:** `Community Project Submission: TigerMem (Apache-2.0 Python + TS Context Graph SDK for Savanna Cloud)`

```text
Hi TigerGraph Developer Relations team,

I'd like to share **TigerMem** (https://github.com/Srizdebnath/tigermem), a new open-source (Apache-2.0) temporal context and knowledge graph framework built for TigerGraph Savanna Cloud and GSQL 4.x (with opt-in TigerVector support).

Key highlights:
- Dual Python (`tigermem`) and TypeScript (`@tigermem/sdk`) SDKs with byte-for-byte parity tests
- Fixed `TMNode`/`TMEdge` schema with `edge_key` discriminators for bitemporal history, plus a typed DDL exporter (`export-typed-schema`)
- Deterministic defaults (no mandatory LLM/embedding calls), CLI, and JSON-RPC 2.0 MCP server
- Benchmarked and contract-tested against Savanna Cloud (details attached / linked below)

Links:
- Repository: https://github.com/Srizdebnath/tigermem
- Releases: [attach v0.1.0 and ts-v0.1.0 links]
- Community Forum post: [attach forum link after posting]

Happy to share screenshots, a short demo clip, or write up a tutorial if it's a good fit for a community spotlight or newsletter.

Best,
[Your Name]
```

---

## 6. Pre-Submission Checklist (User Action Required)

Complete these items before opening the PR or posting publicly:

- [ ] **Push release tags & verify GitHub Releases:**
  - Confirm `v0.1.0` (Python) and `ts-v0.1.0` (TypeScript) tags are created and pushed (not yet tagged in local git as of commit `97c5b4c`).
  - Verify GitHub Release URLs load cleanly and PyPI/npm publish workflow (`.github/workflows/publish.yml`) succeeded (or remove install claims until published).
- [ ] **Attach live Savanna Cloud screenshots:**
  - Workspace schema view (`TMNode` / `TMEdge` / `REVERSE_EDGE`) in Savanna Cloud.
  - Installed GSQL queries (`gsql/queries/`) or sample query output.
  - **Double-check:** Crop or blur any hostnames, org IDs, tokens, or secrets before posting.
- [ ] **Attach live contract test & benchmark proof:**
  - Summary output of `scripts/benchmark_savanna.py` (both `--sqlite` baseline and live Savanna Cloud run, with workspace credentials redacted).
  - Pass summary of Python, TypeScript, and conformance test suites (`make test`) plus any live Savanna contract test run (command, date, pass count).
- [ ] **Verify `tigergraph/ecosys` target branch & guidelines:**
  - Fork `https://github.com/tigergraph/ecosys`, check its default branch (`master` vs `main`), read `CONTRIBUTING.md`, and inspect `docs/awesome.md` to match exact formatting.
- [ ] **Double-check secrets hygiene:**
  - Ensure no `.env` files, bearer tokens, or private workspace URLs appear in screenshots, gists, or PR/post text.
