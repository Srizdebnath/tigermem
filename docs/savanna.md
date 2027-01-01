# TigerGraph Savanna Cloud Setup

TigerMem targets **TigerGraph Savanna Cloud** (TigerGraph 4.x) as its primary graph backend. It communicates over HTTPS using TigerGraph's RESTPP, GSQL, and openCypher endpoints via a zero-dependency transport client (`tigermem.stores._tg_http` / `typescript/src/stores/tgHttp.ts`).

## 1. Provision Savanna Cloud Resources

1. Sign in to [TigerGraph Savanna Cloud](https://savanna.tgcloud.io/).
2. Create or select a **Workgroup** and wait until its status is **Running**.
3. Create a **Workspace** inside that workgroup and attach a **Database**.
4. Create a **Graph** (default name: `tigermem`).
5. Apply the generic schema from [`gsql/schema.gsql`](../gsql/schema.gsql) in GraphStudio or the GSQL shell:
   - Defines `TMNode` vertex, `TMEdge` directed edge (with `DISCRIMINATOR (edge_key STRING)` and `REVERSE_EDGE="reverse_TMEdge"`), and `CREATE GRAPH tigermem (TMNode, TMEdge);`.
6. Optionally install the MPP GSQL queries under [`gsql/queries/`](../gsql/queries/) (`tm_nodes`, `tm_edges`, `tm_ppr`, `tm_impact`, `tm_vector_search`, `tm_schema_version`).

## 2. Credentials: Secret & Token Exchange

In Savanna Cloud, navigate to **Security / Database Access** and create either:

- A **Bearer Token** (`TIGERMEM_TG_TOKEN`), or
- A **Secret** (`TIGERMEM_TG_SECRET`), which TigerMem exchanges automatically for a short-lived token at runtime.

> **Security:** Never commit tokens, secrets, or `.env` files to git, and never embed credentials inside `TIGERMEM_TG_HOST` (e.g. avoid `https://user:pass@...`). TigerMem automatically redacts `tg_token` and `tg_secret` from `repr()`, error messages, CLI output, and MCP error payloads.

## 3. Environment Variables

Copy `.env.example` to `.env` and populate your workspace values:

```env
TIGERMEM_STORE=tigergraph
TIGERMEM_NAMESPACE=default

# Required for TigerGraphStore
TIGERMEM_TG_HOST=https://<your-workspace>.i.tgcloud.io
TIGERMEM_TG_GRAPH=tigermem

# Supply either a bearer token OR a secret for automatic token exchange
TIGERMEM_TG_TOKEN=
TIGERMEM_TG_SECRET=

# Optional transport settings
TIGERMEM_TG_PORT=443
TIGERMEM_TG_TIMEOUT=30
TIGERMEM_TG_VERIFY_SSL=true
```

All `TIGERMEM_*` runtime variables supported by `GraphSettings`:

| Variable | Default | Description |
|---|---|---|
| `TIGERMEM_STORE` | `sqlite` | Backend store: `tigergraph` or `sqlite`. |
| `TIGERMEM_NAMESPACE` | `default` | Logical namespace isolating vertices and edges. |
| `TIGERMEM_LEVEL` | `balanced` | Capability preset: `light`, `balanced`, or `max`. |
| `TIGERMEM_MAX_TIER` | *(none)* | Optional ceiling clamping all capabilities. |
| `TIGERMEM_SCHEMA_MODE` | `warn` | TBox validation mode: `off`, `warn`, or `strict`. |
| `TIGERMEM_TG_HOST` | *(none)* | HTTPS endpoint of your Savanna workspace. |
| `TIGERMEM_TG_GRAPH` | *(none)* | Graph name (e.g. `tigermem`). |
| `TIGERMEM_TG_TOKEN` | *(none)* | Pre-minted bearer token (redacted in logs). |
| `TIGERMEM_TG_SECRET` | *(none)* | Database secret for automatic token exchange (redacted). |
| `TIGERMEM_TG_PORT` | `443` | HTTPS port. |
| `TIGERMEM_TG_TIMEOUT` | `30.0` | Per-request timeout in seconds. |
| `TIGERMEM_TG_VERIFY_SSL` | `true` | Set `false` only for self-signed dev environments. |
| `TIGERMEM_SQLITE_PATH` | `:memory:` | File path when using `sqlite`. |
| `TIGERMEM_MCP_TOOLS` | `read` | MCP tool exposure: `read`, `write`, or `all`. |
| `TIGERMEM_MAX_ROWS` | `500` | Default row cap for raw Cypher queries. |

## 4. Verify Connectivity

Run the built-in doctor check before ingesting data:

```bash
tigermem --store tigergraph doctor
```

If connectivity fails, inspect the error code (see [errors.md](errors.md)):
- `store_auth_failed`: Token/secret missing, expired, or lacks access to the graph.
- `store_not_started`: Savanna workgroup is paused or still warming up.
- `database_not_found`: `TIGERMEM_TG_GRAPH` does not match an existing graph.
- `store_unreachable`: Host, port, DNS, or firewall issue.

## 5. Handling Cold Starts & Paused Workgroups

Savanna Cloud auto-pauses idle workgroups to save credits. When a request hits a paused or starting workgroup, TigerMem detects markers such as `paused`, `stopped`, `not started`, `warming up`, or `cold start` and surfaces a `store_not_started` error.

Recommended handling:
1. Resume the workgroup in the Savanna Cloud console (or API) and wait until it reports **Running**.
2. During cold starts, increase `TIGERMEM_TG_TIMEOUT` (for example, `60` or `90` seconds).
3. Because TigerMem IDs are content-addressed and writes are idempotent upserts, retrying an interrupted ingest is safe.

## 6. Batch Size & Timeout Tuning

- **HTTP transport defaults** (`TigerGraphHTTPConfig`): `timeout=30.0`, `max_retries=3`, `retry_backoff_base=0.25`, `retry_backoff_cap=4.0`.
- **Plain HTTP** is disallowed unless `allow_http=True` is explicitly passed for local testing (`127.0.0.1` / `localhost`).
- **Large ingests:** Chunk large documents before calling `insert` and keep property values compact. If you hit `write_too_large` or `store_busy`, split writes into smaller batches and raise `TIGERMEM_TG_TIMEOUT`.
- **Integration tests in CI:** The `.github/workflows/ci.yml` `savanna-integration` job is opt-in and runs only when repository variable `TIGERMEM_SAVANNA_ENABLED == 'true'` with `TIGERMEM_TG_*` configured as GitHub Actions secrets.
