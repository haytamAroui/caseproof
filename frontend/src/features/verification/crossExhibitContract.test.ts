import { describe, expect, it } from 'vitest';
import { parseCrossExhibitReconciliation } from './crossExhibitContract';

const sha = (ch: string) => ch.repeat(64);

const samplePayload = {
  schema: 'caseproof-cross-exhibit-reconciliation-v1',
  rules: 'cross-exhibit-reconciliation-v1',
  sources_scanned: 3,
  pages_scanned: 3,
  events_extracted: 3,
  truncated: false,
  contradictory_clusters: 1,
  warning_clusters: 0,
  corroborated_clusters: 0,
  omitted_clusters: 0,
  excluded_sources: [],
  clusters: [
    {
      cluster_id: 'xrec-0123456789abcdef',
      family: 'payment',
      resolution: 'contradictory_evidence',
      human_review_required: true,
      chronology_status: 'dated_sequence',
      reason_codes: ['payment_reversed'],
      matched_transaction_ids: ['F-2025-104'],
      matched_amounts: [{ value: '25000.00', currency: 'EUR' }],
      matched_parties: ['alpha'],
      linked_finding_ids: ['ref-0001'],
      events: [
        {
          exhibit_label: 'Pièce 4',
          source_id: 'doc-4',
          version_id: 'ver-4',
          source_sha256: sha('a'),
          pdf_page: 1,
          start: 0,
          end: 58,
          excerpt: 'Facture F-2025-104 émise le 01/03/2025 pour 25.000,00 EUR.',
          role: 'invoice_issued',
          event_date: '2025-03-01',
          amounts: [{ value: '25000.00', currency: 'EUR' }],
          transaction_ids: ['F-2025-104'],
          parties: ['alpha'],
          text_origin: 'pdf_text_layer',
        },
        {
          exhibit_label: 'Pièce 7',
          source_id: 'doc-7',
          version_id: 'ver-7',
          source_sha256: sha('b'),
          pdf_page: 1,
          start: 0,
          end: 58,
          excerpt:
            'Virement reçu le 05/03/2025 de 25.000,00 EUR réf F-2025-104.',
          role: 'payment_confirmed',
          event_date: '2025-03-05',
          amounts: [{ value: '25000.00', currency: 'EUR' }],
          transaction_ids: ['F-2025-104'],
          parties: ['alpha'],
          text_origin: 'pdf_text_layer',
        },
        {
          exhibit_label: 'Pièce 12',
          source_id: 'doc-12',
          version_id: 'ver-12',
          source_sha256: sha('c'),
          pdf_page: 1,
          start: 0,
          end: 60,
          excerpt:
            'Virement contrepassé le 10/03/2025 de 25.000,00 EUR réf F-2025-104.',
          role: 'payment_reversed',
          event_date: '2025-03-10',
          amounts: [{ value: '25000.00', currency: 'EUR' }],
          transaction_ids: ['F-2025-104'],
          parties: ['alpha'],
          text_origin: 'reliable_ocr_scan',
        },
      ],
    },
  ],
};

describe('parseCrossExhibitReconciliation', () => {
  it('parses a 3-exhibit contradictory payment chain preserving decimal strings and provenance', () => {
    const parsed = parseCrossExhibitReconciliation(samplePayload);
    expect(parsed).not.toBeNull();
    expect(parsed?.contradictoryClusters).toBe(1);
    expect(parsed?.clusters[0]?.matchedAmounts).toEqual([
      { value: '25000.00', currency: 'EUR' },
    ]);
    expect(parsed?.clusters[0]?.events.map((e) => e.exhibitLabel)).toEqual([
      'Pièce 4',
      'Pièce 7',
      'Pièce 12',
    ]);
    expect(parsed?.clusters[0]?.events[2]?.textOrigin).toBe(
      'reliable_ocr_scan',
    );
  });

  it('rejects clusters without human_review_required === true or malformed amounts', () => {
    expect(
      parseCrossExhibitReconciliation({
        ...samplePayload,
        clusters: [
          { ...samplePayload.clusters[0], human_review_required: false },
        ],
      }),
    ).toBeNull();
    expect(
      parseCrossExhibitReconciliation({
        ...samplePayload,
        clusters: [
          {
            ...samplePayload.clusters[0],
            matched_amounts: [{ value: 25000, currency: 'EUR' }],
          },
        ],
      }),
    ).toBeNull();
    expect(
      parseCrossExhibitReconciliation({
        ...samplePayload,
        schema: 'wrong-schema',
      }),
    ).toBeNull();
  });
});
