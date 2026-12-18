/**
 * Literal navigation over the supplied bounded page text; not verification.
 *
 * Matching ignores whitespace entirely and treats a curly apostrophe as a straight one.
 * Letters, case and punctuation stay exact. This is deliberately looser than the engine's
 * exact matcher: the engine decides whether a quotation is faithful, while this only
 * decides where to paint a highlight, and a highlight that vanishes because a brief wrote
 * «Le juge…» against a page reading « Le juge…» reads to a reviewer as "not found".
 */

const SPACE = /\s/;

type Normalised = { text: string; origin: number[] };

function normalise(text: string): Normalised {
  const origin: number[] = [];
  let out = '';
  for (let index = 0; index < text.length; index += 1) {
    const char = text[index]!;
    if (SPACE.test(char) || char === '\u00a0' || char === '\u202f') continue;
    origin.push(index);
    out += char === '\u2019' ? "'" : char;
  }
  return { text: out, origin };
}

export function quoteMatches(
  source: string,
  quote: string,
): {
  occurrences: number;
  segments: Array<{ text: string; matched: boolean }>;
} {
  const raw = quote.trim();
  if (!raw || !source)
    return { occurrences: 0, segments: [{ text: source, matched: false }] };

  const normalisedSource = normalise(source);
  const normalisedQuote = normalise(raw).text.trim();
  const haystack = normalisedSource.text;

  const positions: number[] = [];
  for (
    let at = haystack.indexOf(normalisedQuote);
    at !== -1;
    at = haystack.indexOf(normalisedQuote, at + 1)
  ) {
    positions.push(at);
  }
  if (positions.length === 0)
    return { occurrences: 0, segments: [{ text: source, matched: false }] };

  const toOriginalStart = (at: number): number =>
    normalisedSource.origin[at] ?? source.length;
  const toOriginalEnd = (at: number): number => {
    const last = at - 1;
    if (last < 0) return 0;
    return (normalisedSource.origin[last] ?? source.length - 1) + 1;
  };

  const spans = positions.map(
    (at) =>
      [
        toOriginalStart(at),
        toOriginalEnd(at + normalisedQuote.length),
      ] as const,
  );

  const segments: Array<{ text: string; matched: boolean }> = [];
  let cursor = 0;
  let index = 0;
  while (index < spans.length) {
    const start = spans[index]![0];
    let end = spans[index]![1];
    index += 1;
    while (index < spans.length && spans[index]![0] < end) {
      end = Math.max(end, spans[index]![1]);
      index += 1;
    }
    if (start > cursor)
      segments.push({ text: source.slice(cursor, start), matched: false });
    segments.push({ text: source.slice(start, end), matched: true });
    cursor = end;
  }
  if (cursor < source.length)
    segments.push({ text: source.slice(cursor), matched: false });
  return { occurrences: spans.length, segments };
}
