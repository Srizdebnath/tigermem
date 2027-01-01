import { FIND_HINT, ValidationError } from "./errors.js";

export const MAX_JSON_DEPTH = 64;
export const MAX_SAFE_INTEGER = Number.MAX_SAFE_INTEGER;
export const MAX_ID_BYTES = 1024;

// --- Pure RFC 7693 BLAKE2b (matches Python hashlib.blake2b(data, digest_size=12)) ---

const BLAKE2B_IV = [
  0x6a09e667f3bcc908n,
  0xbb67ae8584caa73bn,
  0x3c6ef372fe94f82bn,
  0xa54ff53a5f1d36f1n,
  0x510e527fade682d1n,
  0x9b05688c2b3e6c1fn,
  0x1f83d9abfb41bd6bn,
  0x5be0cd19137e2179n,
] as const;

const BLAKE2B_SIGMA = [
  [0, 1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 12, 13, 14, 15],
  [14, 10, 4, 8, 9, 15, 13, 6, 1, 12, 0, 2, 11, 7, 5, 3],
  [11, 8, 12, 0, 5, 2, 15, 13, 10, 14, 3, 6, 7, 1, 9, 4],
  [7, 9, 3, 1, 13, 12, 11, 14, 2, 6, 5, 10, 4, 0, 15, 8],
  [9, 0, 5, 7, 2, 4, 10, 15, 14, 1, 11, 12, 6, 8, 3, 13],
  [2, 12, 6, 10, 0, 11, 8, 3, 4, 13, 7, 5, 15, 14, 1, 9],
  [12, 5, 1, 15, 14, 13, 4, 10, 0, 7, 6, 3, 9, 2, 8, 11],
  [13, 11, 7, 14, 12, 1, 3, 9, 5, 0, 15, 4, 8, 6, 2, 10],
  [6, 15, 14, 9, 11, 3, 0, 8, 12, 2, 13, 7, 1, 4, 10, 5],
  [10, 2, 8, 4, 7, 6, 1, 5, 15, 11, 9, 14, 3, 12, 13, 0],
  [0, 1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 12, 13, 14, 15],
  [14, 10, 4, 8, 9, 15, 13, 6, 1, 12, 0, 2, 11, 7, 5, 3],
] as const;

const MASK64 = 0xffffffffffffffffn;

function bigAt(arr: readonly bigint[], idx: number): bigint {
  return arr[idx] ?? 0n;
}

function rotr64(x: bigint, n: bigint): bigint {
  return ((x >> n) | (x << (64n - n))) & MASK64;
}

function blake2bCompress(h: bigint[], block: Uint8Array, t: bigint, isLast: boolean): void {
  const v: bigint[] = new Array<bigint>(16).fill(0n);
  for (let i = 0; i < 8; i += 1) {
    v[i] = bigAt(h, i);
    v[i + 8] = bigAt(BLAKE2B_IV, i);
  }
  v[12] = (bigAt(v, 12) ^ (t & MASK64)) & MASK64;
  v[13] = (bigAt(v, 13) ^ ((t >> 64n) & MASK64)) & MASK64;
  if (isLast) v[14] = (bigAt(v, 14) ^ MASK64) & MASK64;

  const m: bigint[] = new Array<bigint>(16).fill(0n);
  for (let i = 0; i < 16; i += 1) {
    let word = 0n;
    const base = i * 8;
    for (let j = 7; j >= 0; j -= 1) {
      word = (word << 8n) | BigInt(block[base + j] ?? 0);
    }
    m[i] = word;
  }

  const mix = (a: number, b: number, c: number, d: number, x: bigint, y: bigint): void => {
    v[a] = (bigAt(v, a) + bigAt(v, b) + x) & MASK64;
    v[d] = rotr64(bigAt(v, d) ^ bigAt(v, a), 32n);
    v[c] = (bigAt(v, c) + bigAt(v, d)) & MASK64;
    v[b] = rotr64(bigAt(v, b) ^ bigAt(v, c), 24n);
    v[a] = (bigAt(v, a) + bigAt(v, b) + y) & MASK64;
    v[d] = rotr64(bigAt(v, d) ^ bigAt(v, a), 16n);
    v[c] = (bigAt(v, c) + bigAt(v, d)) & MASK64;
    v[b] = rotr64(bigAt(v, b) ^ bigAt(v, c), 63n);
  };

  for (let r = 0; r < 12; r += 1) {
    const s = BLAKE2B_SIGMA[r] ?? BLAKE2B_SIGMA[0];
    if (!s) continue;
    const mv = (k: number): bigint => bigAt(m, s[k] ?? 0);
    mix(0, 4, 8, 12, mv(0), mv(1));
    mix(1, 5, 9, 13, mv(2), mv(3));
    mix(2, 6, 10, 14, mv(4), mv(5));
    mix(3, 7, 11, 15, mv(6), mv(7));
    mix(0, 5, 10, 15, mv(8), mv(9));
    mix(1, 6, 11, 12, mv(10), mv(11));
    mix(2, 7, 8, 13, mv(12), mv(13));
    mix(3, 4, 9, 14, mv(14), mv(15));
  }

  for (let i = 0; i < 8; i += 1) {
    h[i] = (bigAt(h, i) ^ bigAt(v, i) ^ bigAt(v, i + 8)) & MASK64;
  }
}

export function blake2bHex(input: Uint8Array, digestSize = 12): string {
  const h: bigint[] = [...BLAKE2B_IV];
  h[0] = (h[0] ?? 0n) ^ 0x01010000n ^ BigInt(digestSize);

  const block = new Uint8Array(128);
  let offset = 0;
  let total = 0n;

  while (input.length - offset > 128) {
    block.set(input.subarray(offset, offset + 128));
    offset += 128;
    total += 128n;
    blake2bCompress(h, block, total, false);
  }

  block.fill(0);
  const rem = input.subarray(offset);
  block.set(rem);
  total += BigInt(rem.length);
  blake2bCompress(h, block, total, true);

  const out = new Uint8Array(64);
  for (let i = 0; i < 8; i += 1) {
    let w = h[i] ?? 0n;
    for (let j = 0; j < 8; j += 1) {
      out[i * 8 + j] = Number(w & 0xffn);
      w >>= 8n;
    }
  }
  let hex = "";
  for (let i = 0; i < digestSize; i += 1) {
    hex += (out[i] ?? 0).toString(16).padStart(2, "0");
  }
  return hex;
}

const textEncoder = new TextEncoder();

export function contentHash(content: Uint8Array): string {
  return blake2bHex(content, 12);
}

export function hashParts(...parts: Array<string | null | undefined>): string {
  let encoded = "";
  for (const part of parts) {
    if (part === null || part === undefined) {
      encoded += "N\x00";
    } else {
      encoded += `S${part.length}\x00${part}\x00`;
    }
  }
  return blake2bHex(textEncoder.encode(encoded), 12);
}

// --- Unicode Hygiene & Regexes ---

const PROTO_KEY_ERROR = "property and external id keys cannot be '__proto__'";
const SURROGATE_RE = /[\ud800-\udfff]/;
const unicodeEscape = (hex: string): string => `\\u${hex}`;
const SURROGATE_RANGE = `${unicodeEscape("d800")}-${unicodeEscape("dfff")}`;
const UNSTORABLE_RE = new RegExp(`[${unicodeEscape("0000")}${SURROGATE_RANGE}]`);
const CONTROL_RE = new RegExp(
  `[${unicodeEscape("0000")}-${unicodeEscape("001f")}${unicodeEscape("007f")}-${unicodeEscape("009f")}${SURROGATE_RANGE}]`,
);
const LINE_CONTROL_RE = new RegExp(
  `[${unicodeEscape("0000")}-${unicodeEscape("0008")}${unicodeEscape("000b")}${unicodeEscape("000c")}${unicodeEscape("000e")}-${unicodeEscape("001f")}${unicodeEscape("007f")}-${unicodeEscape("009f")}${SURROGATE_RANGE}]`,
);
const WS_RE = /\s+/g;
const IDENT_RE = /^[A-Za-z_][A-Za-z0-9_]*$/;
const HIDDEN_RE = /[\u00ad\u17b4\u17b5\u200b\u2060\u3164\ufeff\uffa0]/g;
const TRADE_MARKS_RE = /[\u00a9\u00ae\u2120\u2122]/g;
const FORMAT_RE = /[\u00ad\u061c\u180e\u200b-\u200f\u202a-\u202e\u2060-\u2064\u2066-\u206f\ufeff]/g;
const FORMAT_UNICODE_RE = /\p{Cf}/gu;
const HAN_KANA =
  "\\u3005\\u3007\\u3021-\\u3029\\u3038-\\u303b\\u3041-\\u30ff\\u31f0-\\u31ff\\u3400-\\u4dbf\\u4e00-\\u9fff\\uf900-\\ufaff\\u{20000}-\\u{323af}";
const HAN_KANA_GAP_RE = new RegExp(`(?<=[${HAN_KANA}])\\s+(?=[${HAN_KANA}])`, "gu");
const LEGAL_SPA_RE = /(?<![^\s,])(?:SpA|S\.[Pp]\.A)\.?$/;
const APOSTROPHE_RE = /(?<=[\p{L}\p{N}\p{M}_])['\u2019](?=[\p{L}\p{N}_])/gu;
const DOTTED_RE =
  /(?:(?<![\p{L}\p{N}\p{M}_])(?<![a-z]\.)|(?<=[\p{L}\p{N}\p{M}_][a-z]\.))(?:[a-z]\.)+[a-z]\.?$/u;
const LEADING_DOT_SPLIT_RE = /(?<![\p{L}\p{N}\p{M}_.])\.(?=[0-9A-Za-z\x80-\u{10ffff}])/gu;
const SIGN_RE = /(?<!\S)[-\u2212](?=\d)/g;
const CAMEL_RE = /(?<=[a-z])(?=[A-Z])|(?<=[A-Z])(?=[A-Z][a-z])/g;
const DIGIT_LETTER_RE = /(?<=[0-9])(?=[A-Z])/g;
const NON_IDENT_RE = /[^\p{L}\p{N}_]+/gu;
const PUNCT_KEEP_SYMBOLS_RE = /[^\p{L}\p{N}\p{M}\p{S}\p{Z}_]+/gu;
const SYMBOL_RE = /\p{S}/gu;
const ALNUM_RE = /[\p{L}\p{N}]/u;

const SYMBOL_WORDS: ReadonlyArray<readonly [string, string]> = [
  ["+", " plus "],
  ["#", " sharp "],
  ["%", " percent "],
  ["!", " bang "],
];
const SIGN_WORD = " minus ";
const DOT_WORD = " dot ";

const ENTITY_SUFFIXES = new Set([
  "inc",
  "incorporated",
  "corp",
  "corporation",
  "co",
  "company",
  "ltd",
  "limited",
  "llc",
  "llp",
  "lp",
  "plc",
  "group",
  "holdings",
  "gmbh",
  "ag",
  "sa",
  "nv",
  "sas",
  "pty",
  "kk",
  "bv",
  "ab",
  "oy",
  "srl",
  "pvt",
  "the",
]);

const ORG_TYPES = new Set([
  "company",
  "organization",
  "organisation",
  "org",
  "corporation",
  "corp",
  "business",
  "firm",
  "institution",
  "agency",
  "employer",
  "vendor",
  "bank",
]);

export const RESERVED_ID_PREFIXES = new Set([
  "relation",
  "preference",
  "decision",
  "decisionstep",
  "profile",
  "source",
  "sv",
  "evidence",
  "entitymerge",
  "tombstone",
  "entityembedding",
]);

export function hasSurrogate(text: string): boolean {
  return SURROGATE_RE.test(text);
}

export function isUnstorable(text: string): boolean {
  return UNSTORABLE_RE.test(text);
}

export function hasControl(text: string, lines = false): boolean {
  return (lines ? LINE_CONTROL_RE : CONTROL_RE).test(text);
}

function isBlank(value: string): boolean {
  return value.replace(FORMAT_RE, "").trim().length === 0;
}

function stripInvisible(text: string): string {
  return text.replace(FORMAT_UNICODE_RE, "").replace(/[\u17b4\u17b5\u3164\uffa0]/g, "");
}

function isPlainObject(value: unknown): value is Record<string, unknown> {
  return (
    value !== null && typeof value === "object" && !Array.isArray(value) && !(value instanceof Date)
  );
}

export function rejectProtoKeys<T>(value: T): T {
  const pending: unknown[] = [value];
  const seen = new Set<object>();
  while (pending.length > 0) {
    const item = pending.pop();
    if (item === null || typeof item !== "object" || seen.has(item)) continue;
    seen.add(item);
    if (Array.isArray(item)) {
      for (const child of item) pending.push(child);
    } else {
      if (Object.prototype.hasOwnProperty.call(item, "__proto__")) {
        throw new ValidationError(PROTO_KEY_ERROR);
      }
      for (const child of Object.values(item as Record<string, unknown>)) {
        pending.push(child);
      }
    }
  }
  return value;
}

export function requireJsonDepth(name: string, value: unknown): void {
  const pending: Array<[unknown, number]> = [[value, 0]];
  while (pending.length > 0) {
    const popped = pending.pop();
    if (!popped) break;
    const [item, depth] = popped;
    if (depth > MAX_JSON_DEPTH) {
      throw new ValidationError(
        `${name} is nested too deeply; keep it under ${MAX_JSON_DEPTH} levels`,
      );
    }
    if (Array.isArray(item)) {
      for (const child of item) pending.push([child, depth + 1]);
    } else if (isPlainObject(item)) {
      for (const child of Object.values(item)) pending.push([child, depth + 1]);
    }
  }
}

export function typeName(value: unknown): string {
  if (value === null) return "null";
  if (typeof value === "boolean") return "boolean";
  if (typeof value === "number") return "number";
  if (typeof value === "string") return "string";
  if (Array.isArray(value)) return "array";
  if (value instanceof Date) return "Date";
  if (typeof value === "object") return "object";
  return typeof value;
}

export function numberText(value: number): string {
  if (Number.isInteger(value) && Math.abs(value) < 1e16 && !Object.is(value, -0)) {
    return String(value);
  }
  return String(value);
}

function unsafeIntegerError(name: string, key: string | null): ValidationError {
  const target = key === null ? "it" : `'${key}'`;
  return new ValidationError(
    `${name} integer is outside the safe range; store ${target} as a string`,
    {
      field: key ?? name,
    },
  );
}

export function requireCleanJson(
  name: string,
  value: unknown,
  depth = 0,
  safeInts = true,
  key: string | null = null,
): void {
  if (depth > MAX_JSON_DEPTH) {
    throw new ValidationError(
      `${name} is nested too deeply; keep it under ${MAX_JSON_DEPTH} levels`,
    );
  }
  if (typeof value === "string") {
    if (isUnstorable(value)) {
      throw new ValidationError(
        `${name} values cannot contain NUL or unpaired surrogate characters`,
      );
    }
  } else if (value === null || typeof value === "boolean") {
    return;
  } else if (typeof value === "number") {
    if (!Number.isFinite(value)) {
      throw new ValidationError(
        `${name} cannot hold NaN or Infinity; use a finite number or a string`,
      );
    }
    if (safeInts && Number.isInteger(value) && Math.abs(value) > MAX_SAFE_INTEGER) {
      throw unsafeIntegerError(name, key);
    }
  } else if (value instanceof Date) {
    throw new ValidationError(`${name} cannot hold Date values; use an ISO 8601 string`);
  } else if (Array.isArray(value)) {
    for (const item of value) {
      requireCleanJson(name, item, depth + 1, safeInts, key);
    }
  } else if (isPlainObject(value)) {
    for (const [k, item] of Object.entries(value)) {
      if (hasControl(k)) {
        throw new ValidationError(`${name} keys cannot contain control or surrogate characters`);
      }
      requireCleanJson(name, item, depth + 1, safeInts, depth === 0 ? k : key);
    }
  } else {
    throw new ValidationError(`${name} cannot hold ${typeName(value)} values; use plain JSON`);
  }
}

export function requireNoControl(label: string, value: string, field?: string): void {
  if (hasControl(value)) {
    throw new ValidationError(`${label} cannot contain control or surrogate characters`, { field });
  }
}

export function requireStr(label: string, value: unknown, field?: string): asserts value is string {
  const last = label.includes(" ") ? label.slice(label.lastIndexOf(" ") + 1) : label;
  const resolvedField = field ?? (last !== "id" ? last : undefined);
  if (typeof value !== "string") {
    throw new ValidationError(`${label} must be a string, got ${typeName(value)}`, {
      field: resolvedField,
    });
  }
  if (isBlank(value)) {
    throw new ValidationError(`${label} cannot be empty`, { field: resolvedField });
  }
  requireNoControl(label, value, resolvedField);
}

export function requireUnit(label: string, value: unknown, finite = false, field?: string): void {
  if (typeof value !== "number") {
    throw new ValidationError(`${label} must be a number, got ${typeName(value)}`, { field });
  }
  if (finite && !Number.isFinite(value)) {
    throw new ValidationError(`${label} must be a finite number`, { field });
  }
  if (value < 0 || value > 1 || Number.isNaN(value)) {
    throw new ValidationError(`${label} must be between 0 and 1, got ${numberText(value)}`, {
      field,
    });
  }
}

export function requireNamespace(value: unknown): asserts value is string {
  requireStr("namespace", value, "namespace");
  if (value !== value.trim()) {
    throw new ValidationError("namespace cannot start or end with whitespace", {
      field: "namespace",
    });
  }
}

export function namespaceProblem(value: string): string | null {
  if (FORMAT_RE.test(value) || HIDDEN_RE.test(value) || FORMAT_UNICODE_RE.test(value)) {
    return `namespace '${value}' holds an invisible character; remove it`;
  }
  if (normalizeText(value) !== value) {
    return `namespace '${value}' is not in Unicode NFC form, so it would differ from the same text in NFC; use NFC`;
  }
  const size = textEncoder.encode(value).length;
  if (size > MAX_ID_BYTES) {
    return `namespace is too long (${size} bytes); keep namespaces under ${MAX_ID_BYTES} bytes`;
  }
  return null;
}

export function requireIdSize(kind: string, oid: string): void {
  const size = textEncoder.encode(oid).length;
  if (size > MAX_ID_BYTES) {
    throw new ValidationError(
      `${kind} id is too long (${size} bytes); keep ids under ${MAX_ID_BYTES} bytes`,
    );
  }
}

export function normalizeText(value: string): string {
  return value.normalize("NFC");
}

export function cleanName(value: string): string {
  return normalizeText(value.replace(HIDDEN_RE, "")).trim();
}

export function normalizeSourceText(text: string): string {
  const stripped = text.startsWith("\ufeff") ? text.slice(1) : text;
  return stripped.replace(/\r\n/g, "\n").replace(/\r/g, "\n");
}

export function foldName(value: string): string {
  return value
    .normalize("NFKC")
    .replace(/\u0130/g, "i")
    .toLowerCase()
    .normalize("NFKC");
}

export function preferenceKey(key: string): string {
  return foldName(key);
}

function nameSlug(text: string): string {
  return foldName(text).trim().replace(WS_RE, "-");
}

export function slug(text: string): string {
  return normalizeText(text.trim().toLowerCase().replace(WS_RE, "-"));
}

function isOrgType(entityType: string): boolean {
  return ORG_TYPES.has(slug(normalizeText(entityType)));
}

function spellSymbols(text: string): string {
  let out = text.replace(TRADE_MARKS_RE, "").normalize("NFKC");
  out = out.replace(LEADING_DOT_SPLIT_RE, DOT_WORD);
  out = out.replace(SIGN_RE, SIGN_WORD);
  for (const [sym, word] of SYMBOL_WORDS) {
    out = out.split(sym).join(word);
  }
  return out;
}

function undotSuffix(match: string): string {
  const joined = match.replace(/\./g, "");
  return ENTITY_SUFFIXES.has(joined) ? joined : match;
}

function cutLegalSpa(name: string): string {
  const match = LEGAL_SPA_RE.exec(name);
  if (match && ALNUM_RE.test(name.slice(0, match.index))) {
    return name.slice(0, match.index);
  }
  return name;
}

function canonicalName(entityType: string, name: string): string {
  const cleaned = stripInvisible(name);
  const stripped = cleaned
    .replace(TRADE_MARKS_RE, "")
    .replace(/\u0640/g, "")
    .trim();
  const isOrg = isOrgType(entityType);
  let folded = foldName(isOrg ? cutLegalSpa(stripped) : stripped);
  folded = folded.replace(APOSTROPHE_RE, "");
  folded = folded.replace(HAN_KANA_GAP_RE, "");
  if (isOrg) {
    folded = folded.replace(DOTTED_RE, undotSuffix);
  }
  const words: string[] = [];
  const parts = folded.split(LEADING_DOT_SPLIT_RE);
  for (let i = 0; i < parts.length; i += 1) {
    const part = parts[i];
    if (part === undefined) continue;
    const spelled = spellSymbols(part);
    const padded = spelled.replace(SYMBOL_RE, " $& ");
    const cleanedPart = padded.replace(PUNCT_KEEP_SYMBOLS_RE, " ").trim();
    const partWords = cleanedPart ? cleanedPart.split(/\s+/) : [];
    if (i > 0 && partWords.length > 0) {
      partWords[0] = `${DOT_WORD.trim()}-${partWords[0]}`;
    }
    words.push(...partWords);
  }
  if (isOrg) {
    if (words.length > 0 && words[0] === "the") {
      words.shift();
    }
    while (words.length > 1) {
      const last = words[words.length - 1];
      if (last === undefined || !ENTITY_SUFFIXES.has(last)) break;
      words.pop();
    }
  }
  return words.length > 0 ? words.join("-") : nameSlug(name);
}

export function entityId(type: string, name: string): string {
  requireStr("entity type", type);
  requireStr("entity name", name);
  if (type.includes(":")) {
    throw new ValidationError(
      `entity type '${type}' cannot contain ':', which separates an entity id's type and name`,
      { field: "type" },
    );
  }
  const cleanedType = cleanName(type);
  return `${slug(cleanedType)}:${canonicalName(cleanedType, name)}`;
}

function canonicalIdRaw(eid: string | null): string | null {
  if (typeof eid !== "string" || !eid.includes(":")) return eid;
  const colon = eid.indexOf(":");
  const prefix = eid.slice(0, colon);
  const name = eid.slice(colon + 1);
  return `${slug(prefix)}:${nameSlug(name)}`;
}

export function canonicalEntityId(eid: string): string {
  requireStr("entity id", eid);
  const canon = canonicalIdRaw(eid) ?? eid;
  if (!canon.includes(":")) {
    throw new ValidationError(
      `entity id must be 'type:name', e.g. 'person:jane', got '${canon}'; ${FIND_HINT}`,
    );
  }
  const colon = canon.indexOf(":");
  if (!canon.slice(0, colon).trim() || !canon.slice(colon + 1).trim()) {
    throw new ValidationError(
      `entity id must be 'type:name' with a non-empty prefix and name, got '${canon}'`,
    );
  }
  return canon;
}

export function normalizeRelType(type: string): string {
  requireStr("relation type", type);
  const step = normalizeText(type).trim().replace(CAMEL_RE, "_").toLowerCase();
  const underscored = step
    .replace(NON_IDENT_RE, "_")
    .replace(/^_+|_+$/g, "")
    .toUpperCase();
  const normalized = normalizeText(underscored.replace(DIGIT_LETTER_RE, "_"));
  if (!normalized) {
    throw new ValidationError(
      "relation type cannot be empty; use a verb phrase, e.g. 'works at' or 'WORKS_AT'",
      {
        field: "type",
      },
    );
  }
  return normalized;
}

export function relationId(fromEntity: string, type: string, toEntity: string): string {
  requireStr("from_entity", fromEntity);
  requireStr("to_entity", toEntity);
  return `relation:${hashParts(canonicalIdRaw(fromEntity), normalizeRelType(type), canonicalIdRaw(toEntity))}`;
}

export function preferenceId(
  subjectEntity: string,
  stance: string,
  key: string,
  valueEntity: string,
): string {
  requireStr("subject_entity", subjectEntity);
  requireStr("preference stance", stance);
  requireStr("preference key", key);
  requireStr("value_entity", valueEntity);
  return `preference:${hashParts(canonicalIdRaw(subjectEntity), stance, preferenceKey(key), canonicalIdRaw(valueEntity))}`;
}

export function decisionId(actorEntity: string | null, title: string): string {
  if (actorEntity !== null) {
    requireStr("actor_entity", actorEntity);
  }
  requireStr("decision title", title);
  return `decision:${hashParts(canonicalIdRaw(actorEntity), normalizeText(title))}`;
}

export function profileId(subjectEntity: string): string {
  requireStr("subject_entity", subjectEntity);
  return `profile:${canonicalIdRaw(subjectEntity)}`;
}

export function sourceNodeId(sourceId: string): string {
  requireStr("source_id", sourceId);
  return `source:${sourceId}`;
}

export function sourceVersionId(sourceId: string, contentHashValue: string): string {
  requireStr("source_id", sourceId);
  return `sv:${hashParts(sourceId, contentHashValue)}`;
}

export function textDigest(text: string, sizes: readonly [number, number] | null = null): string {
  const digest = contentHash(textEncoder.encode(text));
  return sizes === null
    ? digest
    : contentHash(textEncoder.encode(`${digest}:${sizes[0]}:${sizes[1]}`));
}

export function textVersionId(
  sourceId: string,
  text: string,
  sizes: readonly [number, number] | null = null,
): string {
  return sourceVersionId(sourceId, textDigest(text, sizes));
}

export function chunkId(sourceVersion: string, index: number): string {
  return `${sourceVersion}:chunk:${index}`;
}

export function evidenceId(
  targetId: string,
  sourceId: string,
  sourceVersion: string,
  chunkIdValue: string | null,
  quote: string | null,
  startOffset: number | null,
  endOffset: number | null,
): string {
  return `evidence:${hashParts(
    targetId,
    sourceId,
    sourceVersion,
    chunkIdValue,
    quote,
    startOffset === null ? null : String(startOffset),
    endOffset === null ? null : String(endOffset),
  )}`;
}

export function entityMergeId(survivorId: string, absorbedId: string): string {
  requireStr("survivor_id", survivorId);
  requireStr("absorbed_id", absorbedId);
  return `entitymerge:${hashParts(survivorId, absorbedId)}`;
}

export function tombstoneId(kind: string, targetId: string, deletedAt: string): string {
  return `tombstone:${hashParts(kind, targetId, deletedAt)}`;
}

export function embeddingId(entityIdValue: string): string {
  return `entityembedding:${entityIdValue}`;
}

export function embeddingKey(model: string | null, text: string): string {
  return hashParts(model, text);
}

export function mergeEntryId(mergeId: string, kind: string, seq: number): string {
  return `${mergeId}:${kind}:${seq}`;
}

export function stepId(traceId: string, order: number): string {
  return `decisionstep:${traceId}:step:${order}`;
}

export function traceOfStep(sid: string): string {
  const rest = sid.slice("decisionstep:".length);
  const idx = rest.lastIndexOf(":step:");
  return idx === -1 ? rest : rest.slice(0, idx);
}

export function quoteLabel(name: string): string {
  if (!name || !name.trim()) {
    throw new ValidationError("label / type names cannot be empty");
  }
  if (IDENT_RE.test(name)) return name;
  return `\`${name.replace(/`/g, "``")}\``;
}

export const quoteReltype = quoteLabel;

export function requireIdentifier(name: string, what = "property name"): string {
  if (!IDENT_RE.test(name)) {
    throw new ValidationError(
      `${what} '${name}' must be a plain identifier of letters, digits, and underscores`,
    );
  }
  return name;
}
