/**
 * Free, deterministic regex extractor for entities, relations, preferences, decisions, and dates.
 */

export interface ExtractedEntity {
  name: string;
  type: string;
  aliases: string[];
  properties: Record<string, unknown>;
  quote: string;
  startOffset: number;
  endOffset: number;
  confidence: number;
}

export interface ExtractedRelation {
  fromName: string;
  fromType: string;
  type: string;
  toName: string;
  toType: string;
  properties: Record<string, unknown>;
  eventTime: string | null;
  quote: string;
  startOffset: number;
  endOffset: number;
  confidence: number;
}

export interface ExtractedPreference {
  subjectName: string;
  stance: string;
  key: string;
  value: string;
  strength: number;
  quote: string;
  startOffset: number;
  endOffset: number;
  confidence: number;
}

export interface ExtractedDecision {
  actorName: string | null;
  title: string;
  summary: string;
  status: string;
  outcome: string | null;
  quote: string;
  startOffset: number;
  endOffset: number;
  confidence: number;
}

export interface ExtractedDate {
  raw: string;
  normalized: string;
  kind: string;
  startOffset: number;
  endOffset: number;
}

export interface ExtractionBundle {
  entities: ExtractedEntity[];
  relations: ExtractedRelation[];
  preferences: ExtractedPreference[];
  decisions: ExtractedDecision[];
  dates: ExtractedDate[];
  tier: string;
}

export type ExtractionPass = "entities" | "relations" | "preferences" | "decisions";

export const DEFAULT_PASSES: readonly ExtractionPass[] = [
  "entities",
  "relations",
  "preferences",
  "decisions",
];

const STOP_WORDS = new Set([
  "a",
  "an",
  "the",
  "this",
  "that",
  "these",
  "those",
  "it",
  "its",
  "he",
  "she",
  "they",
  "we",
  "you",
  "i",
  "when",
  "where",
  "what",
  "which",
  "who",
  "whom",
  "why",
  "how",
  "after",
  "before",
  "during",
  "since",
  "until",
  "while",
  "because",
  "although",
  "however",
  "therefore",
  "meanwhile",
  "moreover",
  "furthermore",
  "instead",
  "also",
  "then",
  "now",
  "today",
  "tomorrow",
  "yesterday",
  "here",
  "there",
  "yes",
  "no",
  "not",
  "but",
  "and",
  "or",
  "for",
  "nor",
  "so",
  "yet",
  "if",
  "else",
  "in",
  "on",
  "at",
  "to",
  "from",
  "by",
  "with",
  "about",
  "into",
  "over",
  "under",
  "note",
  "summary",
  "decision",
  "example",
  "section",
]);

const MONTHS: Record<string, number> = {
  january: 1,
  jan: 1,
  february: 2,
  feb: 2,
  march: 3,
  mar: 3,
  april: 4,
  apr: 4,
  may: 5,
  june: 6,
  jun: 6,
  july: 7,
  jul: 7,
  august: 8,
  aug: 8,
  september: 9,
  sep: 9,
  sept: 9,
  october: 10,
  oct: 10,
  november: 11,
  nov: 11,
  december: 12,
  dec: 12,
};

const ORG_SUFFIX_RE =
  /\b(?:Inc\.?|Incorporated|LLC|L\.L\.C\.|Ltd\.?|Limited|Corp\.?|Corporation|GmbH|PLC|Labs|Technologies|Systems|Software|Foundation|Group|Holdings|Co\.?)\b/;

const TECH_SYMBOL_RE =
  /(?<![A-Za-z0-9_])(?:\.NET|C\+\+|C#|F#|Node\.js|Next\.js|Vue\.js|React\.js|ASP\.NET|Objective-C|PL\/SQL|GraphQL|PostgreSQL|MySQL|SQLite|TigerGraph|TigerVector|DuckDB|Redis|MongoDB|Kafka|Kubernetes)(?![A-Za-z0-9_])/g;

const ORG_ENTITY_RE =
  /\b([A-Z][A-Za-z0-9&'-]*(?:\s+[A-Z][A-Za-z0-9&'-]*){0,4}\s+(?:Inc\.?|Incorporated|LLC|Ltd\.?|Limited|Corp\.?|Corporation|GmbH|PLC|Labs|Technologies|Systems|Software|Foundation))\b/g;

const PROPER_NOUN_RE = /\b([A-Z][a-zA-Z0-9]+(?:[ \t]+[A-Z][a-zA-Z0-9]+){0,3})\b/g;
const EMAIL_RE = /\b([A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,})\b/g;

const SUBJ = "([A-Z][A-Za-z0-9_.+#-]*(?:[ \\t]+[A-Z][A-Za-z0-9_.+#-]*){0,3})";
const OBJ =
  "([A-Z.][A-Za-z0-9_.+#-]*(?:[ \\t]+(?!(?:since|in|on|from|until|using|with|because|while|when|where|which|who|that|and|but|for|as|by|at|of|into|over|under|after|before|during)\\b)[A-Za-z0-9_.+#-]+){0,4}|C\\+\\+|C#|\\.NET)";

const RELATION_RULES: Array<[string, RegExp]> = [
  ["CO_FOUNDED", new RegExp(`\\b${SUBJ}\\s+co[- ]founded\\s+${OBJ}`, "g")],
  ["FOUNDED", new RegExp(`\\b${SUBJ}\\s+founded\\s+${OBJ}`, "g")],
  ["WORKS_AT", new RegExp(`\\b${SUBJ}\\s+(?:works?\\s+(?:at|for)|joined)\\s+${OBJ}`, "g")],
  ["LEADS", new RegExp(`\\b${SUBJ}\\s+(?:leads?|manages?|heads?)\\s+${OBJ}`, "g")],
  ["ACQUIRED", new RegExp(`\\b${SUBJ}\\s+acquired\\s+${OBJ}`, "g")],
  ["OWNS", new RegExp(`\\b${SUBJ}\\s+owns?\\s+${OBJ}`, "g")],
  ["REPORTS_TO", new RegExp(`\\b${SUBJ}\\s+reports?\\s+to\\s+${OBJ}`, "g")],
  ["PARTNERED_WITH", new RegExp(`\\b${SUBJ}\\s+partnered\\s+with\\s+${OBJ}`, "g")],
  ["DEPENDS_ON", new RegExp(`\\b${SUBJ}\\s+(?:depends?|relies?)\\s+on\\s+${OBJ}`, "g")],
  [
    "MIGRATED_TO",
    new RegExp(`\\b${SUBJ}\\s+migrated(?:\\s+from\\s+[A-Za-z0-9_.+#-]+)?\\s+to\\s+${OBJ}`, "g"),
  ],
  ["REPLACED", new RegExp(`\\b${SUBJ}\\s+replaced\\s+${OBJ}`, "g")],
  [
    "CREATED",
    new RegExp(`\\b${SUBJ}\\s+(?:built|created|authored|designed|developed)\\s+${OBJ}`, "g"),
  ],
  ["USES", new RegExp(`\\b${SUBJ}\\s+uses?\\s+${OBJ}`, "g")],
  [
    "LOCATED_IN",
    new RegExp(`\\b${SUBJ}\\s+(?:is\\s+)?(?:located|based|headquartered)\\s+in\\s+${OBJ}`, "g"),
  ],
];

const PREFERENCE_RULES: Array<[string, number, RegExp]> = [
  [
    "prefer",
    0.8,
    new RegExp(
      `\\b${SUBJ}\\s+(?:prefers?|likes?|loves?|favors?)\\s+([A-Za-z0-9_.+# -]{2,60}?)(?=[.,;\\n]|$)`,
      "g",
    ),
  ],
  [
    "avoid",
    0.8,
    new RegExp(
      `\\b${SUBJ}\\s+(?:dislikes?|hates?|avoids?|rejects?)\\s+([A-Za-z0-9_.+# -]{2,60}?)(?=[.,;\\n]|$)`,
      "g",
    ),
  ],
];

const DECISION_SENTENCE_RE = new RegExp(`\\b${SUBJ}\\s+decided\\s+to\\s+([^.\\n;]{4,160})`, "g");
const DECISION_HEADING_RE = /^(?:Decision|ADR)[:\s-]+([^.\n]{4,160})/gim;

const DATE_PATTERNS: Array<[string, RegExp]> = [
  [
    "iso_datetime",
    /\b(\d{4}-\d{2}-\d{2}T\d{2}:\d{2}(?::\d{2})?(?:\.\d+)?(?:Z|[+-]\d{2}:?\d{2})?)\b/g,
  ],
  ["iso_date", /\b(\d{4})-(\d{2})-(\d{2})\b/g],
  [
    "month_day_year",
    /\b(January|Jan|February|Feb|March|Mar|April|Apr|May|June|Jun|July|Jul|August|Aug|September|Sep|Sept|October|Oct|November|Nov|December|Dec)\.?\s+(\d{1,2})(?:st|nd|rd|th)?,?\s+(\d{4})\b/gi,
  ],
  [
    "day_month_year",
    /\b(\d{1,2})(?:st|nd|rd|th)?\s+(January|Jan|February|Feb|March|Mar|April|Apr|May|June|Jun|July|Jul|August|Aug|September|Sep|Sept|October|Oct|November|Nov|December|Dec)\.?,?\s+(\d{4})\b/gi,
  ],
  ["quarter_year", /\bQ([1-4])\s+(\d{4})\b/gi],
  ["slash_date", /\b(\d{4})\/(\d{2})\/(\d{2})\b/g],
];

function stripTrailingPunct(value: string): string {
  return value.trim().replace(/[.,;:!?"')(\]]+$/g, "");
}

function isStopPhrase(phrase: string): boolean {
  const tokens = phrase.trim().split(/\s+/).filter(Boolean);
  if (tokens.length === 0) return true;
  return tokens.every((tok) => STOP_WORDS.has(tok.toLowerCase().replace(/[.,;:!?]+$/g, "")));
}

function inferEntityType(name: string): string {
  if (/^[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}$/.test(name)) return "Email";
  if (ORG_SUFFIX_RE.test(name)) return "Organization";
  const techCheck = new RegExp(TECH_SYMBOL_RE.source);
  if (techCheck.test(name)) return "Technology";
  return "Entity";
}

function cleanObjPhrase(raw: string): string {
  const trailing = new Set([
    "and",
    "or",
    "the",
    "a",
    "an",
    "in",
    "on",
    "at",
    "for",
    "to",
    "with",
    "by",
    "of",
  ]);
  const words = stripTrailingPunct(raw).split(/\s+/).filter(Boolean);
  while (words.length > 0) {
    const last = words[words.length - 1];
    if (last === undefined || !trailing.has(last.toLowerCase())) break;
    words.pop();
  }
  return words.join(" ");
}

function pad2(n: number): string {
  return String(n).padStart(2, "0");
}

export function extractDates(text: string, baseOffset = 0): ExtractedDate[] {
  const found: ExtractedDate[] = [];
  const seen: Array<[number, number]> = [];
  const overlaps = (s: number, e: number) => seen.some(([rs, re]) => !(e <= rs || s >= re));

  for (const [kind, pattern] of DATE_PATTERNS) {
    const re = new RegExp(pattern.source, pattern.flags);
    let match: RegExpExecArray | null = re.exec(text);
    while (match !== null) {
      const s = match.index;
      const e = s + match[0].length;
      if (!overlaps(s, e)) {
        let normalized = match[0];
        let valid = true;
        if (kind === "iso_date" || kind === "slash_date") {
          const y = Number(match[1] ?? 0);
          const m = Number(match[2] ?? 0);
          const d = Number(match[3] ?? 0);
          valid = m >= 1 && m <= 12 && d >= 1 && d <= 31;
          normalized = `${String(y).padStart(4, "0")}-${pad2(m)}-${pad2(d)}`;
        } else if (kind === "month_day_year") {
          const m = MONTHS[(match[1] ?? "").toLowerCase()];
          const d = Number(match[2] ?? 0);
          const y = Number(match[3] ?? 0);
          valid = m !== undefined && d >= 1 && d <= 31;
          if (m !== undefined) normalized = `${String(y).padStart(4, "0")}-${pad2(m)}-${pad2(d)}`;
        } else if (kind === "day_month_year") {
          const d = Number(match[1] ?? 0);
          const m = MONTHS[(match[2] ?? "").toLowerCase()];
          const y = Number(match[3] ?? 0);
          valid = m !== undefined && d >= 1 && d <= 31;
          if (m !== undefined) normalized = `${String(y).padStart(4, "0")}-${pad2(m)}-${pad2(d)}`;
        } else if (kind === "quarter_year") {
          const q = Number(match[1] ?? 0);
          const y = Number(match[2] ?? 0);
          normalized = `${String(y).padStart(4, "0")}-${pad2((q - 1) * 3 + 1)}-01`;
        }
        if (valid) {
          seen.push([s, e]);
          found.push({
            raw: match[0],
            normalized,
            kind,
            startOffset: baseOffset + s,
            endOffset: baseOffset + e,
          });
        }
      }
      match = re.exec(text);
    }
  }
  found.sort((a, b) => a.startOffset - b.startOffset);
  return found;
}

function nearestDate(dates: ExtractedDate[], start: number, end: number): string | null {
  for (const d of dates) {
    if (d.startOffset >= start && d.startOffset - end <= 120) return d.normalized;
  }
  return null;
}

export function extractWithRegex(
  text: string,
  options: { baseOffset?: number; passes?: readonly ExtractionPass[] } = {},
): ExtractionBundle {
  const baseOffset = options.baseOffset ?? 0;
  const passes = new Set<ExtractionPass>(options.passes ?? DEFAULT_PASSES);
  const dates = extractDates(text, baseOffset);
  const entityMap = new Map<string, ExtractedEntity>();
  const relations: ExtractedRelation[] = [];
  const preferences: ExtractedPreference[] = [];
  const decisions: ExtractedDecision[] = [];

  const addEntity = (
    name: string,
    type: string,
    quote: string,
    s: number,
    e: number,
    confidence = 0.7,
  ) => {
    const cleaned = stripTrailingPunct(name);
    if (!cleaned || cleaned.length < 2 || isStopPhrase(cleaned)) return;
    const key = cleaned.toLowerCase();
    const existing = entityMap.get(key);
    if (!existing || (existing.type === "Entity" && type !== "Entity")) {
      entityMap.set(key, {
        name: cleaned,
        type,
        aliases: [],
        properties: {},
        quote,
        startOffset: baseOffset + s,
        endOffset: baseOffset + e,
        confidence,
      });
    }
  };

  const scan = (pattern: RegExp, fn: (m: RegExpExecArray) => void) => {
    const re = new RegExp(pattern.source, pattern.flags);
    let m: RegExpExecArray | null = re.exec(text);
    while (m !== null) {
      fn(m);
      m = re.exec(text);
    }
  };

  if (passes.has("entities")) {
    scan(EMAIL_RE, (m) =>
      addEntity(m[1] ?? "", "Email", m[0], m.index, m.index + m[0].length, 0.95),
    );
    scan(TECH_SYMBOL_RE, (m) =>
      addEntity(m[0], "Technology", m[0], m.index, m.index + m[0].length, 0.9),
    );
    scan(ORG_ENTITY_RE, (m) =>
      addEntity(m[1] ?? "", "Organization", m[0], m.index, m.index + m[0].length, 0.85),
    );
    scan(PROPER_NOUN_RE, (m) => {
      const noun = m[1] ?? "";
      if (MONTHS[noun.toLowerCase()] !== undefined) return;
      addEntity(noun, inferEntityType(noun), m[0], m.index, m.index + m[0].length, 0.65);
    });
  }

  if (passes.has("relations")) {
    const seenRels = new Set<string>();
    for (const [relType, pattern] of RELATION_RULES) {
      scan(pattern, (m) => {
        const subj = stripTrailingPunct(m[1] ?? "");
        const obj = cleanObjPhrase(m[2] ?? "");
        if (!subj || !obj || isStopPhrase(subj) || isStopPhrase(obj)) return;
        if (subj.toLowerCase() === obj.toLowerCase()) return;
        const rkey = `${subj.toLowerCase()}|${relType}|${obj.toLowerCase()}`;
        if (seenRels.has(rkey)) return;
        seenRels.add(rkey);
        const s = m.index;
        const e = s + m[0].length;
        relations.push({
          fromName: subj,
          fromType: inferEntityType(subj),
          type: relType,
          toName: obj,
          toType: inferEntityType(obj),
          properties: {},
          eventTime: nearestDate(dates, baseOffset + s, baseOffset + e),
          quote: m[0],
          startOffset: baseOffset + s,
          endOffset: baseOffset + e,
          confidence: 0.75,
        });
        if (passes.has("entities")) {
          addEntity(subj, inferEntityType(subj), m[0], s, e, 0.75);
          addEntity(obj, inferEntityType(obj), m[0], s, e, 0.75);
        }
      });
    }
  }

  if (passes.has("preferences")) {
    for (const [stance, strength, pattern] of PREFERENCE_RULES) {
      scan(pattern, (m) => {
        const subj = stripTrailingPunct(m[1] ?? "");
        const val = cleanObjPhrase(m[2] ?? "");
        if (!subj || !val || isStopPhrase(subj) || isStopPhrase(val)) return;
        const s = m.index;
        const e = s + m[0].length;
        preferences.push({
          subjectName: subj,
          stance,
          key: "preference",
          value: val,
          strength,
          quote: m[0],
          startOffset: baseOffset + s,
          endOffset: baseOffset + e,
          confidence: 0.75,
        });
        if (passes.has("entities")) {
          addEntity(subj, inferEntityType(subj), m[0], s, e, 0.75);
        }
      });
    }
  }

  if (passes.has("decisions")) {
    scan(DECISION_SENTENCE_RE, (m) => {
      const actor = stripTrailingPunct(m[1] ?? "");
      const action = stripTrailingPunct(m[2] ?? "");
      if (isStopPhrase(actor) || !action) return;
      decisions.push({
        actorName: actor,
        title: action.slice(0, 120),
        summary: m[0].trim(),
        status: "accepted",
        outcome: null,
        quote: m[0],
        startOffset: baseOffset + m.index,
        endOffset: baseOffset + m.index + m[0].length,
        confidence: 0.75,
      });
    });
    scan(DECISION_HEADING_RE, (m) => {
      const title = stripTrailingPunct(m[1] ?? "");
      if (!title) return;
      decisions.push({
        actorName: null,
        title: title.slice(0, 120),
        summary: m[0].trim(),
        status: "accepted",
        outcome: null,
        quote: m[0],
        startOffset: baseOffset + m.index,
        endOffset: baseOffset + m.index + m[0].length,
        confidence: 0.8,
      });
    });
  }

  const entities = Array.from(entityMap.values()).sort(
    (a, b) => a.startOffset - b.startOffset || a.name.localeCompare(b.name),
  );
  return { entities, relations, preferences, decisions, dates, tier: "regex" };
}
