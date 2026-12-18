import { describe, expect, it } from 'vitest';
import { parsePageLocation } from './ExhibitPageLocation';

describe('exhibit page location parsing', () => {
  it('keeps the cited page, the real page and the pass flag apart', () => {
    const rows = parsePageLocation([
      {
        reference: 'Pièce 1',
        cited_page: 1,
        actual_page: 2,
        reason: 'exhibit_quotation_absent_on_cited_pdf_page_located_on_other_page',
        is_pass: false,
      },
      {
        reference: 'Pièce 2',
        cited_page: 1,
        actual_page: null,
        reason: 'exhibit_quotation_not_found_in_exhibit_text_check_impossible',
        is_pass: false,
      },
      {
        reference: 'Pièce 3',
        cited_page: 2,
        actual_page: 2,
        reason: 'exhibit_quotation_located_on_cited_pdf_page',
        is_pass: true,
      },
    ]);
    expect(rows).toHaveLength(3);
    expect(rows[0]).toMatchObject({ citedPage: 1, actualPage: 2, isPass: false });
    expect(rows[1]).toMatchObject({ citedPage: 1, actualPage: null, isPass: false, notFound: true });
    expect(rows[2]).toMatchObject({ citedPage: 2, actualPage: 2, isPass: true });
  });

  it('never treats a missing or malformed result as a pass', () => {
    expect(parsePageLocation(undefined)).toEqual([]);
    expect(parsePageLocation([{ reference: 'Pièce 1' }])).toEqual([]);
    expect(
      parsePageLocation([
        { reference: 'Pièce 1', cited_page: 'one', is_pass: true, reason: 'x' },
      ]),
    ).toEqual([]);
    const noFlag = parsePageLocation([
      { reference: 'Pièce 1', cited_page: 1, actual_page: 1, reason: 'exhibit_quotation_located_on_cited_pdf_page' },
    ]);
    expect(noFlag[0]?.isPass).toBe(false);
  });

  it('marks an unreadable exhibit as unreadable, not as a pass', () => {
    const rows = parsePageLocation([
      {
        reference: 'Stuk 2',
        cited_page: 1,
        actual_page: null,
        reason: 'exhibit_pdf_text_unavailable_check_impossible',
        is_pass: false,
      },
    ]);
    expect(rows[0]?.unreadable).toBe(true);
    expect(rows[0]?.isPass).toBe(false);
  });
});
