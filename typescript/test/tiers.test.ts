import assert from "node:assert/strict";
import { describe, it } from "node:test";
import { ValidationError } from "../src/errors.js";
import {
  CEILINGS,
  LADDERS,
  LEVELS,
  PRESETS,
  clamp,
  requireLevel,
  requireTier,
} from "../src/tiers.js";

describe("tiers", () => {
  it("defines complete tier tables matching Python", () => {
    assert.deepEqual(LEVELS, ["light", "balanced", "max"]);
    const caps = [
      "extraction",
      "resolution",
      "contradiction",
      "seeds",
      "traversal",
      "rerank",
    ] as const;
    for (const level of LEVELS) {
      for (const cap of caps) {
        assert.ok(LADDERS[cap].includes(PRESETS[level][cap]));
        assert.ok(LADDERS[cap].includes(CEILINGS[level][cap]));
      }
    }
    assert.equal(PRESETS.balanced.extraction, "spacy");
    assert.equal(PRESETS.balanced.seeds, "synonyms");
    assert.equal(PRESETS.balanced.rerank, "off");
    assert.equal(CEILINGS.balanced.extraction, "spacy");
    assert.equal(CEILINGS.max.extraction, "llm");
  });

  it("validates levels and tiers", () => {
    for (const lvl of LEVELS) {
      assert.doesNotThrow(() => requireLevel("level", lvl));
    }
    assert.throws(
      () => requireLevel("level", "ultra"),
      (err: unknown) => err instanceof ValidationError && err.field === "level",
    );
    assert.doesNotThrow(() => requireTier("extraction", "regex"));
    assert.throws(
      () => requireTier("extraction", "turbo", "ext"),
      (err: unknown) => err instanceof ValidationError && err.field === "ext",
    );
  });

  it("clamps requested tiers to cost ceilings", () => {
    assert.equal(clamp("extraction", "llm", "balanced"), "spacy");
    assert.equal(clamp("extraction", "llm", "light"), "regex");
    assert.equal(clamp("extraction", "llm", "max"), "llm");
    assert.equal(clamp("extraction", "regex", "balanced"), "regex");
    assert.equal(clamp("resolution", "llm", "balanced"), "fuzzy");
    assert.equal(clamp("traversal", "ppr", "light"), "ppr");
    assert.equal(clamp("rerank", "embeddings", "balanced"), "lexical");
  });
});
