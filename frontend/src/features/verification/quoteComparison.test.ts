import { describe, expect, it } from 'vitest';
import { quoteMatches } from './quoteComparison';

describe('bounded literal navigation', () => {
  it('retains exact occurrences and all original characters', () => {
    const result = quoteMatches('A €1 and A €1', 'A €1');
    expect(result.occurrences).toBe(2);
    expect(result.segments.map((segment) => segment.text).join('')).toBe(
      'A €1 and A €1',
    );
    expect(result.segments.filter((segment) => segment.matched)).toHaveLength(
      2,
    );
    expect(quoteMatches('A €1', 'A €2').occurrences).toBe(0);
  });
  it('counts overlapping occurrences without duplicating characters', () => {
    const result = quoteMatches('aaaa', 'aaa');
    expect(result.occurrences).toBe(2);
    expect(result.segments).toEqual([{ text: 'aaaa', matched: true }]);
    expect(quoteMatches('é', 'e\u0301').occurrences).toBe(0);
    expect(quoteMatches('text', '').occurrences).toBe(0);
  });
});

describe('whitespace shape never hides an accepted quotation', () => {
  it('finds a quote that differs only by the space inside the guillemets', () => {
    const source =
      'Article 8.4 : « Le juge ne peut faire usage de cette faculté. »';
    const result = quoteMatches(
      source,
      '«Le juge ne peut faire usage de cette faculté.»',
    );
    expect(result.occurrences).toBe(1);
    expect(
      result.segments.filter((segment) => segment.matched).map((s) => s.text),
    ).toEqual(['« Le juge ne peut faire usage de cette faculté. »']);
    expect(result.segments.map((segment) => segment.text).join('')).toBe(
      source,
    );
  });

  it('treats a non-breaking space and a doubled space as one space', () => {
    expect(
      quoteMatches('Total\u00a0dû : 1.200,00 EUR', 'Total dû : 1.200,00 EUR')
        .occurrences,
    ).toBe(1);
    expect(
      quoteMatches('le  juge a veillé', 'le juge a veillé').occurrences,
    ).toBe(1);
  });

  it('treats a curly apostrophe as a straight one', () => {
    expect(
      quoteMatches('l’article 8.4 du Code civil', "l'article 8.4 du Code civil")
        .occurrences,
    ).toBe(1);
  });

  it('still refuses a different letter, a different case and a different number', () => {
    expect(quoteMatches('A €1', 'A €2').occurrences).toBe(0);
    expect(quoteMatches('Le juge', 'le juge').occurrences).toBe(0);
    expect(quoteMatches('article 8.4', 'article 8.5').occurrences).toBe(0);
  });
});
