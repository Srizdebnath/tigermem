/**
 * Deterministic seeded fuzz and property-style hardening tests (TypeScript).
 *
 * Mirrors tests/test_hardening.py across:
 * - ids.ts: Unicode combining marks, RTL/invisible chars, control chars,
 *   surrogates, org suffixes, symbols (C++, C#, .NET), oversized IDs (>1024 bytes),
 *   idempotency, collision resistance, __proto__ & JSON depth/NaN/Inf/unsafe-int.
 * - cypherGuard.ts: mutation bypass attempts with zero false negatives on writes
 *   and zero false positives on valid reads.
 * - errors.ts: secret redaction (bearer, basic auth, query-string, key=value).
 */

import assert from "node:assert/strict";
import { describe, it } from "node:test";
import { assertReadOnlyCypher, isReadOnlyCypher } from "../src/cypherGuard.ts";
import { ValidationError, maskUri, redactSecret, redactUrls } from "../src/errors.ts";
import {
  MAX_ID_BYTES,
  MAX_JSON_DEPTH,
  MAX_SAFE_INTEGER,
  canonicalEntityId,
  entityId,
  foldName,
  hashParts,
  namespaceProblem,
  normalizeRelType,
  normalizeText,
  rejectProtoKeys,
  requireCleanJson,
  requireIdSize,
  requireJsonDepth,
} from "../src/ids.ts";

// --- Deterministic PRNG (Mulberry32) ---

function makeRng(seed: number): () => number {
  let state = seed >>> 0;
  return () => {
    state = (state + 0x6d2b79f5) >>> 0;
    let t = Math.imul(state ^ (state >>> 15), 1 | state);
    t = (t + Math.imul(t ^ (t >>> 7), 61 | t)) ^ t;
    return ((t ^ (t >>> 14)) >>> 0) / 4294967296;
  };
}

function pick<T>(rng: () => number, items: readonly T[]): T {
  return items[Math.floor(rng() * items.length)];
}

function randInt(rng: () => number, min: number, max: number): number {
  return min + Math.floor(rng() * (max - min + 1));
}

function randToken(rng: () => number, minLen = 12, maxLen = 36): string {
  const alphabet = "abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789_.-~";
  const len = randInt(rng, minLen, maxLen);
  let out = "";
  for (let i = 0; i < len; i += 1) {
    out += alphabet[Math.floor(rng() * alphabet.length)];
  }
  return out;
}

function randCase(rng: () => number, text: string): string {
  let out = "";
  for (const ch of text) {
    out += rng() < 0.5 ? ch.toUpperCase() : ch.toLowerCase();
  }
  return out;
}

const BASE_WORDS = [
  "Acme",
  "TigerGraph",
  "Atlas",
  "Nova",
  "Orion",
  "Cafe",
  "Uber",
  "Tokyo",
  "Zeta",
  "Alpha",
  "Beta",
  "Delta",
  "Sigma",
  "Lambda",
  "Vector",
  "Graph",
  "Memory",
  "Node",
  "Edge",
] as const;

const COMBINING_MARKS = ["\u0300", "\u0301", "\u0302", "\u0303", "\u0308", "\u0327"] as const;
const INVISIBLE_CHARS = [
  "\u00ad",
  "\u200b",
  "\u200c",
  "\u200d",
  "\u200e",
  "\u200f",
  "\u202a",
  "\u202e",
  "\u2060",
  "\ufeff",
] as const;
const CONTROL_CHARS = [
  "\x00",
  "\x01",
  "\x07",
  "\x08",
  "\x0b",
  "\x0c",
  "\x0e",
  "\x1b",
  "\x1f",
  "\x7f",
  "\x85",
  "\x9f",
] as const;
const SURROGATES = ["\ud800", "\ud83d", "\udc00", "\udfff"] as const;
const ORG_SUFFIXES = [
  "Inc.",
  "Inc",
  "LLC",
  "Corp.",
  "Corporation",
  "Ltd.",
  "Limited",
  "GmbH",
  "S.A.",
  "PLC",
  "Group",
  "Holdings",
  "Pvt Ltd",
  "SpA",
] as const;

function randNoise(rng: () => number, word: string): string {
  let out = "";
  for (const ch of word) {
    if (rng() < 0.15) out += pick(rng, INVISIBLE_CHARS);
    out += ch;
    if (/[A-Za-z]/.test(ch) && rng() < 0.25) out += pick(rng, COMBINING_MARKS);
  }
  return out;
}

describe("hardening: ids.ts", () => {
  it("keeps 1,200+ unicode/invisible-fuzzed entity IDs NFC, idempotent, and collision-free", () => {
    const rng = makeRng(20270101);
    const seen = new Map<string, string>();
    const types = ["person", "org", "company", "concept", "project", "service"] as const;

    for (let i = 0; i < 1200; i += 1) {
      const etype = pick(rng, types);
      const w1 = pick(rng, BASE_WORDS);
      const w2 = pick(rng, BASE_WORDS);
      const noisy = `  ${randNoise(rng, w1)}  ${randNoise(rng, w2)}  `;

      const eid = entityId(etype, noisy);
      assert.ok(eid.includes(":"));
      assert.equal(normalizeText(eid), eid);
      assert.ok(!eid.includes("\x00"));
      assert.ok(canonicalEntityId(eid).includes(":"));
      assert.equal(eid, entityId(etype, noisy.normalize("NFC")));

      const colon = eid.indexOf(":");
      const outType = eid.slice(0, colon);
      const outName = eid.slice(colon + 1);
      assert.equal(entityId(outType, outName), eid);

      const key = `${etype}|${w1.toLowerCase()}|${w2.toLowerCase()}`;
      const prev = seen.get(eid);
      if (prev !== undefined) {
        assert.ok(prev === key || outType === "org" || outType === "company");
      } else {
        seen.set(eid, key);
      }
    }
  });

  it("handles symbols (C++, C#, .NET), combining marks, Turkic I, and org suffixes", () => {
    assert.equal(entityId("language", "C++"), "language:c-plus-plus");
    assert.equal(entityId("language", "C#"), "language:c-sharp");
    assert.equal(entityId("language", ".NET"), "language:dot-net");
    assert.equal(
      new Set(["C", "C++", "C#", ".NET"].map((s) => entityId("language", s))).size,
      4,
    );

    const base = entityId("company", "Acme");
    assert.equal(entityId("company", "The Acme"), base);
    for (const suffix of ORG_SUFFIXES) {
      assert.equal(entityId("company", `Acme ${suffix}`), base);
      assert.equal(entityId("company", `The Acme, ${suffix}`), base);
    }

    assert.equal(
      entityId("person", "José García".normalize("NFD")),
      entityId("person", "José García".normalize("NFC")),
    );
    assert.equal(foldName("İstanbul"), foldName("istanbul"));
  });

  it("rejects control characters and unpaired surrogates across 300 fuzzed inputs", () => {
    const rng = makeRng(4242);
    const badChars = [...CONTROL_CHARS, ...SURROGATES];
    for (let i = 0; i < 300; i += 1) {
      const base = pick(rng, BASE_WORDS);
      const pos = randInt(rng, 0, base.length);
      const bad = pick(rng, badChars);
      const payload = base.slice(0, pos) + bad + base.slice(pos);

      assert.throws(() => entityId("person", payload), ValidationError);
      assert.throws(() => normalizeRelType(payload), ValidationError);
      if (bad === "\x00" || SURROGATES.includes(bad as (typeof SURROGATES)[number])) {
        assert.throws(() => requireCleanJson("props", { k: payload }), ValidationError);
      }
      assert.throws(() => requireCleanJson("props", { [payload]: "v" }), ValidationError);
    }
  });

  it("rejects oversized IDs and bad namespaces", () => {
    const okId = `entity:${"a".repeat(MAX_ID_BYTES - "entity:".length)}`;
    assert.doesNotThrow(() => requireIdSize("entity", okId));
    assert.throws(() => requireIdSize("entity", `${okId}x`), ValidationError);
    assert.throws(() => requireIdSize("entity", `entity:${"🚀".repeat(300)}`), ValidationError);

    assert.equal(namespaceProblem("prod"), null);
    assert.notEqual(namespaceProblem("prod\u200b"), null);
    assert.notEqual(namespaceProblem("prod\u202e"), null);
    assert.notEqual(namespaceProblem("café".normalize("NFD")), null);
    assert.notEqual(namespaceProblem("n".repeat(MAX_ID_BYTES + 1)), null);
  });

  it("produces collision-resistant 24-hex BLAKE2b digests across 1,500+ tuples", () => {
    const rng = makeRng(99991);
    const seen = new Map<string, string>();
    const boundaryPairs: Array<Array<string | null>> = [
      ["ab", "c"],
      ["a", "bc"],
      ["a\x00b", "c"],
      ["a", "b\x00c"],
      ["", "a"],
      ["a", ""],
      [null, ""],
      ["", null],
      ["N", null],
      ["S1\x00a", null],
    ];
    for (const parts of boundaryPairs) {
      const d = hashParts(...parts);
      const key = JSON.stringify(parts);
      assert.equal(d.length, 24);
      const prev = seen.get(d);
      if (prev !== undefined) assert.equal(prev, key);
      seen.set(d, key);
    }

    for (let i = 0; i < 1500; i += 1) {
      const arity = randInt(rng, 1, 5);
      const parts: Array<string | null> = [];
      for (let j = 0; j < arity; j += 1) {
        parts.push(rng() < 0.1 ? null : `${i}:${pick(rng, BASE_WORDS)}:${randInt(rng, 0, 999)}`);
      }
      const d = hashParts(...parts);
      const key = JSON.stringify(parts);
      assert.equal(d.length, 24);
      const prev = seen.get(d);
      if (prev !== undefined) {
        assert.equal(prev, key, `collision between ${prev} and ${key}`);
      }
      seen.set(d, key);
    }
    assert.ok(seen.size > 1400);
  });

  it("rejects __proto__, excessive nesting depth, NaN/Inf, and unsafe integers", () => {
    const proto1 = JSON.parse('{"__proto__":{"admin":true}}');
    const proto2 = { a: { b: [{ c: JSON.parse('{"__proto__":1}') }] } };
    assert.throws(() => rejectProtoKeys(proto1), ValidationError);
    assert.throws(() => rejectProtoKeys(proto2), ValidationError);

    const safe = { a: [1, { b: "ok" }] };
    assert.equal(rejectProtoKeys(safe), safe);

    let okNested: Record<string, unknown> = { leaf: 1 };
    for (let i = 0; i < MAX_JSON_DEPTH - 1; i += 1) {
      okNested = { n: okNested };
    }
    assert.doesNotThrow(() => requireJsonDepth("props", okNested));
    assert.doesNotThrow(() => requireCleanJson("props", okNested));

    const tooDeep = { n: okNested };
    assert.throws(() => requireJsonDepth("props", tooDeep), ValidationError);
    assert.throws(() => requireCleanJson("props", tooDeep), ValidationError);

    for (const nf of [Number.NaN, Number.POSITIVE_INFINITY, Number.NEGATIVE_INFINITY]) {
      assert.throws(() => requireCleanJson("props", { x: nf }), ValidationError);
    }

    assert.doesNotThrow(() => requireCleanJson("props", { ok: MAX_SAFE_INTEGER }));
    assert.doesNotThrow(() => requireCleanJson("props", { ok: -MAX_SAFE_INTEGER }));
    assert.throws(() => requireCleanJson("props", { big: MAX_SAFE_INTEGER + 1 }), ValidationError);
    assert.throws(() => requireCleanJson("props", { big: -(MAX_SAFE_INTEGER + 1) }), ValidationError);
  });
});

describe("hardening: cypherGuard.ts", () => {
  const WRITE_KEYWORDS = [
    "CREATE",
    "MERGE",
    "DELETE",
    "DETACH",
    "SET",
    "REMOVE",
    "DROP",
    "ALTER",
    "LOAD",
    "FOREACH",
    "IMPORT",
    "EXPORT",
    "GRANT",
    "REVOKE",
    "DENY",
    "INSTALL",
    "UNINSTALL",
    "TRUNCATE",
    "COPY",
    "USE",
  ] as const;

  const WRITE_PROCS = [
    "apoc.periodic.iterate",
    "apoc.refactor.mergeNodes",
    "apoc.export.json.all",
    "apoc.load.json",
    "apoc.do.when",
    "db.create.setNodeProperty",
    "custom.graph.write",
    "custom.graph.deleteAll",
    "gds.graph.drop",
    "system.exec",
  ] as const;

  const ALLOWED_PROCS = [
    "db.labels",
    "db.propertyKeys",
    "db.relationshipTypes",
    "db.indexes",
    "db.constraints",
    "db.schema.visualization",
  ] as const;

  it("blocks 1,000+ mutation bypass attempts with zero false negatives", () => {
    const rng = makeRng(133700);
    for (let i = 0; i < 1000; i += 1) {
      const kw = randCase(rng, pick(rng, WRITE_KEYWORDS));
      const pattern = randInt(rng, 0, 7);
      let query: string;

      switch (pattern) {
        case 0:
          query = `MATCH (n:Entity) ${kw} (m:Entity) RETURN n`;
          break;
        case 1:
          query = `MATCH (n:Entity) /* read only */ ${kw} /* ok */ n RETURN n`;
          break;
        case 2:
          query = `MATCH (n:Entity) // harmless\n${kw} n RETURN n`;
          break;
        case 3:
          query = `MATCH (n:Entity) -- harmless\n${kw} n`;
          break;
        case 4:
          query = `MATCH (n:Entity) RETURN n; ${kw} (x:Entity)`;
          break;
        case 5:
          query = `MATCH (n:Entity) CALL { WITH n ${kw} n } RETURN n`;
          break;
        case 6: {
          const proc = randCase(rng, pick(rng, WRITE_PROCS));
          query = `CALL ${proc}('arg') YIELD value RETURN value`;
          break;
        }
        default: {
          const proc = randCase(rng, pick(rng, WRITE_PROCS));
          query = `/* hdr */ CALL /* mid */ ${proc}() /* tail */`;
          break;
        }
      }

      assert.equal(isReadOnlyCypher(query), false, `false negative for: ${query}`);
      assert.throws(
        () => assertReadOnlyCypher(query),
        (err: unknown) => err instanceof ValidationError && err.code === "read_only_query",
      );
    }
  });

  it("allows 500+ valid read queries containing keywords in strings, backticks, and comments", () => {
    const rng = makeRng(55500);
    for (let i = 0; i < 500; i += 1) {
      const word = randCase(rng, pick(rng, WRITE_KEYWORDS));
      const pattern = randInt(rng, 0, 4);
      let query: string;

      switch (pattern) {
        case 0:
          query = `MATCH (n:Entity) WHERE n.note = 'please ${word} ''now'';' RETURN n LIMIT ${(i % 50) + 1}`;
          break;
        case 1:
          query = `MATCH (n:Entity) WHERE n.note = "${word} \\"ok\\"; DROP" RETURN n`;
          break;
        case 2:
          query = `MATCH (n:\`${word}\`)-[r:\`${word}\`\`TYPE\`]->(m:Entity) RETURN n, r, m`;
          break;
        case 3:
          query = `/* ${word}; CALL apoc.do.when() */ MATCH (n:Entity) RETURN n.name // ${word}`;
          break;
        default: {
          const proc = pick(rng, ALLOWED_PROCS);
          query = `CALL ${proc}() YIELD * RETURN *`;
          break;
        }
      }

      assert.equal(isReadOnlyCypher(query), true, `false positive for: ${query}`);
      assert.equal(assertReadOnlyCypher(query), query.trim());
    }
  });

  it("rejects unterminated block comments", () => {
    assert.equal(isReadOnlyCypher("MATCH (n) RETURN n /* unterminated"), false);
    assert.equal(isReadOnlyCypher("MATCH (n) RETURN n; /* trailing comment */"), true);
  });
});

describe("hardening: errors.ts secret redaction", () => {
  it("redacts 1,000+ generated bearer, basic auth, query-string, and key=value secrets", () => {
    const rng = makeRng(77777);
    const queryKeys = [
      "token",
      "api_key",
      "apikey",
      "access_token",
      "secret",
      "password",
      "passwd",
      "pwd",
      "sig",
    ] as const;
    const envKeys = [
      "token",
      "secret",
      "password",
      "passwd",
      "pwd",
      "api_key",
      "API-KEY",
      "Authorization",
    ] as const;

    for (let i = 0; i < 1000; i += 1) {
      const bearer = randToken(rng, 20, 40);
      const basic = randToken(rng, 16, 32);
      const user = `u_${randToken(rng, 6, 10)}`;
      const passwd = `p_${randToken(rng, 14, 24)}`;
      const qkey = pick(rng, queryKeys);
      const qval = `q_${randToken(rng, 16, 28)}`;
      const ekey = pick(rng, envKeys);
      const eval_ = `e_${randToken(rng, 16, 28)}`;

      const uri = `https://${user}:${passwd}@example.tgcloud.io:443/restpp?${qkey}=${qval}&mode=read`;
      const masked = maskUri(uri);
      assert.ok(!masked.includes(passwd));
      assert.ok(!masked.includes(qval));
      assert.ok(masked.includes("mode=read"));

      const msg =
        `request failed url=${uri} ` +
        `Authorization: Bearer ${bearer} ` +
        `Proxy-Authorization: Basic ${basic} ` +
        `${ekey}=${eval_}`;
      const cleaned = redactSecret(msg);
      for (const leak of [passwd, qval, bearer, basic, eval_]) {
        assert.ok(!cleaned.includes(leak), `secret leaked: ${leak} in ${cleaned}`);
      }

      const urlCleaned = redactUrls(`connecting to ${uri}`);
      assert.ok(!urlCleaned.includes(passwd));
      assert.ok(!urlCleaned.includes(qval));
    }
  });
});
