/**
 * Ontology term and synonym normalization and matching.
 */

export type TermKind = "entity_type" | "relation_type" | "entity";
export type MatchKind = "canonical" | "alias" | "synonym";

export interface TermEntry {
  canonical: string;
  kind?: TermKind;
  aliases?: readonly string[];
  synonyms?: readonly string[];
  definition?: string | null;
}

export interface TermMatch {
  canonical: string;
  kind: TermKind;
  matchedSurface: string;
  matchKind: MatchKind;
  span?: [number, number];
  score: number;
}

const SEP_RE = /[\s_\-/]+/g;
const TOKEN_RE = /\.[A-Za-z0-9_]+|[A-Za-z0-9_][A-Za-z0-9_+#.-]*/gu;
const TRIM_PUNCT_LEFT = /^[.,;:!?()[\]{}"'`]+/;
const TRIM_PUNCT_RIGHT = /[.,;:!?()[\]{}"'`]+$/;

export function normalizeTerm(text: string): string {
  if (typeof text !== "string") return "";
  return text.normalize("NFC").normalize("NFKC").toLowerCase().replace(SEP_RE, " ").trim();
}

export function tokenizeTerm(text: string): string[] {
  const norm = normalizeTerm(text);
  if (!norm) return [];
  const out: string[] = [];
  const matches = norm.match(TOKEN_RE) ?? [];
  for (const raw of matches) {
    const cleaned = raw.replace(TRIM_PUNCT_LEFT, "").replace(TRIM_PUNCT_RIGHT, "");
    if (cleaned) out.push(cleaned);
  }
  return out;
}

function tokenizeWithSpans(text: string): Array<[string, number, number]> {
  const spans: Array<[string, number, number]> = [];
  const re = new RegExp(TOKEN_RE.source, "gu");
  let m: RegExpExecArray | null = re.exec(text);
  while (m !== null) {
    const raw = m[0];
    let start = m.index;
    let end = m.index + raw.length;
    const leftTrim = raw.match(TRIM_PUNCT_LEFT)?.[0].length ?? 0;
    const rightTrim = raw.match(TRIM_PUNCT_RIGHT)?.[0].length ?? 0;
    start += leftTrim;
    end -= rightTrim;
    if (start < end) {
      const tok = normalizeTerm(text.slice(start, end));
      if (tok) spans.push([tok, start, end]);
    }
    m = re.exec(text);
  }
  return spans;
}

interface NormalizedEntry {
  canonical: string;
  kind: TermKind;
  matchKind: MatchKind;
}

export class TermIndex {
  private readonly _entries: TermEntry[];
  private readonly _byNorm = new Map<string, NormalizedEntry[]>();
  private readonly _equivalents = new Map<string, Set<string>>();
  private _maxNgram = 1;

  constructor(entries: Iterable<TermEntry> = []) {
    this._entries = Array.from(entries);
    for (const entry of this._entries) {
      const kind: TermKind = entry.kind ?? "entity_type";
      const canonNorm = normalizeTerm(entry.canonical);
      if (canonNorm) {
        this._register(canonNorm, entry.canonical, kind, "canonical");
      }
      let eq = this._equivalents.get(canonNorm);
      if (!eq) {
        eq = new Set<string>();
        this._equivalents.set(canonNorm, eq);
      }
      eq.add(entry.canonical);

      for (const alias of entry.aliases ?? []) {
        const an = normalizeTerm(alias);
        if (an) {
          this._register(an, entry.canonical, kind, "alias");
          eq.add(alias);
        }
      }
      for (const syn of entry.synonyms ?? []) {
        const sn = normalizeTerm(syn);
        if (sn) {
          this._register(sn, entry.canonical, kind, "synonym");
          eq.add(syn);
        }
      }
    }
  }

  private _register(norm: string, canonical: string, kind: TermKind, matchKind: MatchKind): void {
    let bucket = this._byNorm.get(norm);
    if (!bucket) {
      bucket = [];
      this._byNorm.set(norm, bucket);
    }
    if (!bucket.some((e) => e.canonical === canonical && e.kind === kind)) {
      bucket.push({ canonical, kind, matchKind });
    }
    const n = norm.split(" ").length;
    if (n > this._maxNgram) this._maxNgram = n;
  }

  get size(): number {
    return this._entries.length;
  }

  lookup(text: string, kind?: TermKind): TermMatch[] {
    const norm = normalizeTerm(text);
    if (!norm) return [];
    const hits = this._byNorm.get(norm);
    if (!hits) return [];
    const out: TermMatch[] = [];
    for (const h of hits) {
      if (kind && h.kind !== kind) continue;
      out.push({
        canonical: h.canonical,
        kind: h.kind,
        matchedSurface: text,
        matchKind: h.matchKind,
        score: h.matchKind === "canonical" ? 1.0 : 0.95,
      });
    }
    return out;
  }

  expandQuery(query: string, kind?: TermKind): TermMatch[] {
    const spans = tokenizeWithSpans(query);
    if (spans.length === 0) return [];
    const matches: TermMatch[] = [];
    const seen = new Set<string>();
    let i = 0;
    while (i < spans.length) {
      let matchedLen = 0;
      const maxLen = Math.min(this._maxNgram, spans.length - i);
      for (let len = maxLen; len >= 1; len--) {
        const candidate = spans
          .slice(i, i + len)
          .map((s) => s[0])
          .join(" ");
        const hits = this._byNorm.get(candidate);
        if (!hits) continue;
        const filtered = kind ? hits.filter((h) => h.kind === kind) : hits;
        if (filtered.length === 0) continue;
        const startChar = spans[i]?.[1] ?? 0;
        const endChar = spans[i + len - 1]?.[2] ?? startChar;
        const surface = query.slice(startChar, endChar);
        for (const h of filtered) {
          const key = `${h.canonical}\x1f${h.kind}\x1f${startChar}\x1f${endChar}`;
          if (seen.has(key)) continue;
          seen.add(key);
          matches.push({
            canonical: h.canonical,
            kind: h.kind,
            matchedSurface: surface,
            matchKind: h.matchKind,
            span: [startChar, endChar],
            score: h.matchKind === "canonical" ? 1.0 : 0.95,
          });
        }
        matchedLen = len;
        break;
      }
      i += matchedLen > 0 ? matchedLen : 1;
    }
    return matches;
  }

  expandTerms(text: string): string[] {
    const norm = normalizeTerm(text);
    if (!norm) return [];
    const hits = this._byNorm.get(norm);
    if (!hits) return [text];
    const out: string[] = [];
    const seen = new Set<string>();
    for (const h of hits) {
      const eq = this._equivalents.get(normalizeTerm(h.canonical));
      if (!eq) continue;
      for (const val of Array.from(eq).sort()) {
        if (!seen.has(val)) {
          seen.add(val);
          out.push(val);
        }
      }
    }
    return out;
  }

  matchScore(left: string, right: string): number {
    const nl = normalizeTerm(left);
    const nr = normalizeTerm(right);
    if (!nl || !nr) return 0;
    if (nl === nr) return 1.0;

    const leftCanons = new Set((this._byNorm.get(nl) ?? []).map((h) => h.canonical));
    const rightCanons = new Set((this._byNorm.get(nr) ?? []).map((h) => h.canonical));
    for (const c of leftCanons) {
      if (rightCanons.has(c)) return 0.95;
    }

    const tl = new Set(tokenizeTerm(left));
    const tr = new Set(tokenizeTerm(right));
    if (tl.size === 0 || tr.size === 0) return 0;
    let inter = 0;
    for (const t of tl) {
      if (tr.has(t)) inter++;
    }
    const union = tl.size + tr.size - inter;
    return union > 0 ? inter / union : 0;
  }
}

export function similarity(left: string, right: string): number {
  const nl = normalizeTerm(left);
  const nr = normalizeTerm(right);
  if (!nl || !nr) return 0;
  if (nl === nr) return 1.0;
  if (nl.length < 2 || nr.length < 2) return 0;

  const bgL = new Set<string>();
  for (let i = 0; i < nl.length - 1; i++) bgL.add(nl.slice(i, i + 2));
  const bgR = new Set<string>();
  for (let i = 0; i < nr.length - 1; i++) bgR.add(nr.slice(i, i + 2));
  let inter = 0;
  for (const g of bgL) {
    if (bgR.has(g)) inter++;
  }
  const dice = (2 * inter) / (bgL.size + bgR.size);

  const tl = new Set(tokenizeTerm(left));
  const tr = new Set(tokenizeTerm(right));
  let tInter = 0;
  for (const t of tl) {
    if (tr.has(t)) tInter++;
  }
  const union = tl.size + tr.size - tInter;
  const jacc = union > 0 ? tInter / union : 0;
  return Math.max(dice, jacc);
}
