import { expect, it } from 'vitest';
import { compareExhibits, type ExhibitReading } from './exhibitComparison';

function reading(id: string, text: string): ExhibitReading {
  const reference = 'Stuk ' + id;
  return {
    id,
    digest: id.repeat(64),
    reference,
    advice: {
      state: 'advisory_only',
      draftQuote: reference + ': ' + text,
      sourceQuote: 'Bron ' + id,
      exhibitFilename: id + '.pdf',
      pdfPage: 1,
      disposition: id === '1' ? 'no_issue_suggested' : 'possibly_unsupported',
      tier1Status: 'not_assessed',
      tier1Rejected: false,
      aiConflictWithTier1Rejection: false,
    },
  };
}

it('compares distinct exhibits without merging negations or copies', () => {
  const a = reading('1', 'Het bedrag is betaald.');
  const b = reading('2', 'Het bedrag is betaald.');
  const c = reading('3', 'Het bedrag is niet betaald.');
  expect(compareExhibits([a, b, c])).toEqual([
    ['Het bedrag is betaald.', [a, b]],
  ]);
  expect(compareExhibits([a, { ...b, digest: a.digest }])).toEqual([]);
  expect(compareExhibits([a, c])).toEqual([]);
});
