# Capability Tiers & Presets

TigerMem organizes expensive or optional behaviors into six **capability ladders**. Default tiers are **free and deterministic** — no LLM or embedding API calls are required unless you opt in.

## Ladders

| Capability | Ladder (low → high) |
|---|---|
| `extraction` | `off`, `regex`, `spacy`, `llm` |
| `resolution` | `exact`, `default`, `fuzzy`, `llm` |
| `contradiction` | `off`, `warn`, `supersede`, `llm` |
| `seeds` | `bm25`, `synonyms`, `embeddings`, `tigervector` |
| `traversal` | `bfs`, `dfs`, `ppr` |
| `rerank` | `off`, `lexical`, `embeddings` |

## Presets

| Capability | `light` | `balanced` *(default)* | `max` |
|---|---|---|---|
| `extraction` | `regex` | `spacy` | `llm` |
| `resolution` | `exact` | `default` | `llm` |
| `contradiction` | `warn` | `warn` | `llm` |
| `seeds` | `bm25` | `synonyms` | `embeddings` |
| `traversal` | `bfs` | `bfs` | `ppr` |
| `rerank` | `off` | `off` | `embeddings` |

## Ceilings (`max_tier`)

Setting `max_tier` clamps every capability (including explicit `tier_overrides`) to at most the ceiling for that level:

| Capability | `light` ceiling | `balanced` ceiling | `max` ceiling |
|---|---|---|---|
| `extraction` | `regex` | `spacy` | `llm` |
| `resolution` | `exact` | `fuzzy` | `llm` |
| `contradiction` | `supersede` | `supersede` | `llm` |
| `seeds` | `bm25` | `synonyms` | `tigervector` |
| `traversal` | `ppr` | `ppr` | `ppr` |
| `rerank` | `lexical` | `lexical` | `embeddings` |

## Configuring Tiers

In Python:

```python
from tigermem import TigerMem, clamp

mem = TigerMem(
    store,
    preset="balanced",
    max_tier="light",
    tier_overrides={"traversal": "ppr"},
)
assert mem.tiers["extraction"] == "regex"  # clamped by max_tier="light"
assert mem.tiers["traversal"] == "ppr"     # permitted under light ceiling
```

In TypeScript:

```ts
const mem = new TigerMem(store, {
  preset: "balanced",
  maxTier: "light",
  tierOverrides: { traversal: "ppr" },
});
```

Via environment variables or CLI flags:

- `TIGERMEM_LEVEL` / `--level` (`light`, `balanced`, `max`)
- `TIGERMEM_MAX_TIER` / `--max-tier` (`light`, `balanced`, `max`)
