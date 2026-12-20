import type { ExhibitDecision1Advisory } from './lunaMultipassContract';

type Advice = Extract<ExhibitDecision1Advisory, { state: 'advisory_only' }>;

export type ExhibitReading = {
  id: string;
  digest: string;
  reference: string;
  advice: Advice;
};

// Compare only identical propositions with one citation at an edge. Preserve
// negation, amounts, dates and conditions. Different advice is a review cue.
function proposition({ reference, advice }: ExhibitReading): string | null {
  const parts = advice.draftQuote.split(reference);
  if (!reference || parts.length !== 2) return null;
  const [before, after] = parts.map((p) => p.trim());
  if (before && after) return null;
  const text = (before || after || '').replace(/^[:;,]\s*/, '').trim();
  return text.length >= 12 ? text : null;
}

export function compareExhibits(readings: ExhibitReading[]) {
  const grouped = new Map<string, ExhibitReading[]>();
  for (const reading of readings) {
    const key = proposition(reading);
    if (!key || !/^[a-f0-9]{64}$/.test(reading.digest)) continue;
    const group = grouped.get(key) ?? [];
    group.push(reading);
    grouped.set(key, group);
  }
  return [...grouped].filter(([, group]) =>
    group.some((a) =>
      group.some(
        (b) =>
          a.digest !== b.digest &&
          a.advice.disposition !== b.advice.disposition,
      ),
    ),
  );
}
