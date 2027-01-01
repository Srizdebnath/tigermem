/**
 * Deterministic token-, character-, and markdown-heading-aware chunking.
 *
 * Every emitted chunk preserves exact `[startOffset, endOffset)` slices
 * into the normalized source text so evidence quotes can be verified cleanly.
 */

export type ChunkMode = "tokens" | "markdown" | "chars";

export interface Chunk {
  index: number;
  text: string;
  startOffset: number;
  endOffset: number;
  tokenCount: number;
  section: string | null;
  headingLevel: number | null;
}

export interface ChunkOptions {
  mode?: ChunkMode;
  maxTokens?: number;
  overlapTokens?: number;
  maxChars?: number;
  overlapChars?: number;
}

const TOKEN_RE = /[\p{L}\p{N}_]+|[^\p{L}\p{N}_\s]/gu;
const HEADING_RE = /^(#{1,6})[ \t]+(.+?)[ \t]*#*[ \t]*$/;
const FENCE_RE = /^[ \t]*(`{3,}|~{3,})/;

export function normalizeSourceText(text: string): string {
  const stripped = text.startsWith("\uFEFF") ? text.slice(1) : text;
  return stripped.replaceAll("\r\n", "\n").replaceAll("\r", "\n");
}

function tokenSpans(text: string): Array<[number, number]> {
  const spans: Array<[number, number]> = [];
  const re = new RegExp(TOKEN_RE.source, TOKEN_RE.flags);
  let match: RegExpExecArray | null = re.exec(text);
  while (match !== null) {
    spans.push([match.index, match.index + match[0].length]);
    match = re.exec(text);
  }
  return spans;
}

export function countTokens(text: string): number {
  if (!text) return 0;
  return tokenSpans(text).length;
}

function chunkByTokens(
  text: string,
  baseOffset: number,
  maxTokens: number,
  overlapTokens: number,
  section: string | null,
  headingLevel: number | null,
  startIndex: number,
): Chunk[] {
  if (!text) return [];
  const spans = tokenSpans(text);
  if (spans.length === 0) return [];

  const chunks: Chunk[] = [];
  const step = maxTokens - overlapTokens;
  let pos = 0;
  let idx = startIndex;

  while (pos < spans.length) {
    const endPos = Math.min(pos + maxTokens, spans.length);
    const startSpan = spans[pos];
    const endSpan = spans[endPos - 1];
    if (!startSpan || !endSpan) break;
    const startChar = startSpan[0];
    const endChar = endSpan[1];
    const sliceText = text.slice(startChar, endChar);
    chunks.push({
      index: idx,
      text: sliceText,
      startOffset: baseOffset + startChar,
      endOffset: baseOffset + endChar,
      tokenCount: endPos - pos,
      section,
      headingLevel,
    });
    idx += 1;
    if (endPos >= spans.length) break;
    pos += step;
  }
  return chunks;
}

function chunkByChars(normalized: string, maxChars: number, overlapChars: number): Chunk[] {
  if (!normalized) return [];
  const length = normalized.length;
  const chunks: Chunk[] = [];
  let start = 0;
  let idx = 0;

  while (start < length) {
    let end = Math.min(start + maxChars, length);
    if (end < length) {
      const ws = normalized.lastIndexOf(" ", end - 1);
      const nl = normalized.lastIndexOf("\n", end - 1);
      const boundary = Math.max(ws, nl);
      if (boundary > start + Math.floor(maxChars / 2)) {
        end = boundary;
      }
    }
    const sliceText = normalized.slice(start, end);
    if (sliceText.length > 0) {
      chunks.push({
        index: idx,
        text: sliceText,
        startOffset: start,
        endOffset: end,
        tokenCount: countTokens(sliceText),
        section: null,
        headingLevel: null,
      });
      idx += 1;
    }
    if (end >= length) break;
    start = Math.max(start + 1, end - overlapChars);
  }
  return chunks;
}

interface MarkdownSection {
  startOffset: number;
  endOffset: number;
  section: string | null;
  headingLevel: number | null;
}

function splitMarkdownSections(normalized: string): MarkdownSection[] {
  const sections: MarkdownSection[] = [];
  const headingStack: Array<{ level: number; title: string }> = [];
  let currentStart = 0;
  let currentSection: string | null = null;
  let currentLevel: number | null = null;
  let inFence = false;
  let fenceChar = "";
  let fenceLen = 0;
  let offset = 0;

  while (offset < normalized.length) {
    const nlIdx = normalized.indexOf("\n", offset);
    const lineEnd = nlIdx === -1 ? normalized.length : nlIdx + 1;
    const lineNoNl = normalized.slice(offset, nlIdx === -1 ? normalized.length : nlIdx);

    const fenceMatch = FENCE_RE.exec(lineNoNl);
    if (fenceMatch) {
      const marker = fenceMatch[1] ?? "";
      const markerChar = marker[0] ?? "";
      if (!inFence) {
        inFence = true;
        fenceChar = markerChar;
        fenceLen = marker.length;
      } else if (markerChar === fenceChar && marker.length >= fenceLen) {
        inFence = false;
        fenceChar = "";
        fenceLen = 0;
      }
    } else if (!inFence) {
      const headingMatch = HEADING_RE.exec(lineNoNl);
      if (headingMatch) {
        if (offset > currentStart) {
          const body = normalized.slice(currentStart, offset);
          if (body.trim().length > 0) {
            sections.push({
              startOffset: currentStart,
              endOffset: offset,
              section: currentSection,
              headingLevel: currentLevel,
            });
          }
        }
        const level = (headingMatch[1] ?? "").length;
        const title = (headingMatch[2] ?? "").trim();
        while (headingStack.length > 0) {
          const top = headingStack[headingStack.length - 1];
          if (!top || top.level < level) break;
          headingStack.pop();
        }
        headingStack.push({ level, title });
        currentStart = offset;
        currentSection = headingStack.map((item) => item.title).join(" > ");
        currentLevel = level;
      }
    }

    offset = lineEnd;
  }

  if (offset > currentStart) {
    const body = normalized.slice(currentStart, offset);
    if (body.trim().length > 0) {
      sections.push({
        startOffset: currentStart,
        endOffset: offset,
        section: currentSection,
        headingLevel: currentLevel,
      });
    }
  }

  return sections;
}

export function chunkText(text: string, options: ChunkOptions = {}): Chunk[] {
  const mode: ChunkMode = options.mode ?? "tokens";
  const maxTokens = options.maxTokens ?? 512;
  const overlapTokens = options.overlapTokens ?? 64;
  const overlapChars = options.overlapChars ?? 0;

  if (mode !== "tokens" && mode !== "markdown" && mode !== "chars") {
    throw new Error(
      `Unsupported chunking mode: ${String(mode)}. Expected 'tokens', 'markdown', or 'chars'.`,
    );
  }
  if (maxTokens <= 0) {
    throw new Error("maxTokens must be positive.");
  }
  if (overlapTokens < 0 || overlapTokens >= maxTokens) {
    throw new Error("overlapTokens must satisfy 0 <= overlapTokens < maxTokens.");
  }

  const normalized = normalizeSourceText(text);
  if (normalized.trim().length === 0) return [];

  if (mode === "chars") {
    const effectiveMax = options.maxChars ?? maxTokens * 4;
    if (effectiveMax <= 0) throw new Error("maxChars must be positive.");
    if (overlapChars < 0 || overlapChars >= effectiveMax) {
      throw new Error("overlapChars must satisfy 0 <= overlapChars < maxChars.");
    }
    return chunkByChars(normalized, effectiveMax, overlapChars);
  }

  if (mode === "tokens") {
    return chunkByTokens(normalized, 0, maxTokens, overlapTokens, null, null, 0);
  }

  const sections = splitMarkdownSections(normalized);
  const result: Chunk[] = [];
  for (const sec of sections) {
    const sliceText = normalized.slice(sec.startOffset, sec.endOffset);
    const subChunks = chunkByTokens(
      sliceText,
      sec.startOffset,
      maxTokens,
      overlapTokens,
      sec.section,
      sec.headingLevel,
      result.length,
    );
    result.push(...subChunks);
  }
  return result;
}

export function verifyQuoteOffset(
  sourceText: string,
  quote: string,
  startOffset: number,
  endOffset: number,
): boolean {
  if (startOffset < 0 || endOffset < startOffset || endOffset > sourceText.length) return false;
  return sourceText.slice(startOffset, endOffset) === quote;
}
