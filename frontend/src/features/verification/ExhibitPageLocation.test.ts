import { describe, expect, it } from 'vitest';
import { parsePageLocation } from './ExhibitPageLocation';

describe('exhibit page location parsing', () => {
  it('keeps the cited page, the real page and the pass flag apart', () => {
    const rows = parsePageLocation([
      {
        reference: 'Pièce 1',
        cited_page: 1,
        actual_page: 2,
        reason:
          'exhibit_quotation_absent_on_cited_pdf_page_located_on_other_page',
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
    expect(rows[0]).toMatchObject({
      citedPage: 1,
      actualPage: 2,
      outcome: 'other_page',
    });
    expect(rows[1]).toMatchObject({
      citedPage: 1,
      actualPage: null,
      outcome: 'not_found',
    });
    expect(rows[2]).toMatchObject({
      citedPage: 2,
      actualPage: 2,
      outcome: 'on_cited',
    });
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
      {
        reference: 'Pièce 1',
        cited_page: 1,
        actual_page: 1,
        reason: 'exhibit_quotation_located_on_cited_pdf_page',
      },
    ]);
    expect(noFlag[0]?.outcome).not.toBe('on_cited');
  });

  it('keeps "no readable text" distinct from "not found"', () => {
    const rows = parsePageLocation([
      {
        reference: 'Stuk 2',
        cited_page: 1,
        actual_page: null,
        reason: 'exhibit_pdf_text_unavailable_check_impossible',
        is_pass: false,
      },
      {
        reference: 'Stuk 3',
        cited_page: 1,
        actual_page: null,
        reason: 'exhibit_quotation_not_found_in_exhibit_text_check_impossible',
        is_pass: false,
      },
    ]);
    expect(rows[0]?.outcome).toBe('unreadable');
    expect(rows[1]?.outcome).toBe('not_found');
  });

  it('drops an unknown reason instead of guessing at it', () => {
    expect(
      parsePageLocation([
        {
          reference: 'Pièce 9',
          cited_page: 1,
          reason: 'something_new',
          is_pass: true,
        },
      ]),
    ).toEqual([]);
  });
});
