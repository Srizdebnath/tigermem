# Schema Design

TigerMem uses a **fixed generic graph schema** in TigerGraph (`TMNode` / `TMEdge`) paired with an optional application-level **TBox schema** (`Schema`) for validation.

## Physical Storage Schema (`gsql/schema.gsql`)

Keeping a single generic vertex/edge model eliminates DDL churn on TigerGraph while preserving native edge-level bitemporal history:

```gsql
CREATE VERTEX TMNode (
  PRIMARY_ID pk STRING,
  ns STRING,
  label STRING,
  extra_label STRING,
  node_id STRING,
  doc STRING
) WITH primary_id_as_attribute="true";

CREATE DIRECTED EDGE TMEdge (
  FROM TMNode, TO TMNode,
  DISCRIMINATOR (edge_key STRING),
  ns STRING,
  edge_type STRING,
  edge_id STRING,
  revision INT,
  is_current BOOL,
  from_label STRING,
  to_label STRING,
  doc STRING
) WITH REVERSE_EDGE="reverse_TMEdge";

CREATE GRAPH tigermem (TMNode, TMEdge);
```

### Composite Key Conventions

- `TMNode.pk = "<ns>\x1f<label>\x1f<node_id>"`
- `TMEdge.edge_key = "<edge_id>#<revision>"` (TigerGraph edge `DISCRIMINATOR`)
- Domain attributes (entity properties, aliases, evidence, timestamps) are serialized as canonical JSON inside `doc`.
- `is_current` flags the active revision of an edge for fast current-state traversal without losing historical revisions.

`SQLiteStore` mirrors these exact tables (`tm_nodes` and `tm_edges`) and composite keys so offline tests behave identically to TigerGraph.

## Namespace Isolation

Every vertex and edge stores its `ns` attribute and encodes `ns` in `TMNode.pk`. Queries always scope by namespace so multiple projects, users, or agents can share one TigerGraph graph safely.

## Application-Level TBox Schema

Pass a `Schema` object to `TigerMem(store, schema=...)` (or call `save_schema()` / `load_schema()` to persist it in the namespace):

- **Validation modes** (`schema_mode` / `TIGERMEM_SCHEMA_MODE`):
  - `off`: No TBox validation.
  - `warn` *(default)*: Emit structured warnings (`unknown_entity_type`, `property_type_mismatch`, etc.) while still storing facts.
  - `strict`: Reject writes that violate the schema with `schema_violation`.
- **Versioning:** Attempting to overwrite a newer stored schema with an older version fails with `schema_outdated`.
- **Exporting to TigerGraph DDL:** `tigermem._export_tg_schema` (and `typescript/src/exportTgSchema.ts`) can generate TigerGraph-specific schema exports when needed.
