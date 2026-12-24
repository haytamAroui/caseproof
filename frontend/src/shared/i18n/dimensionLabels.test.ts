import { describe, expect, it } from 'vitest';
import { localizeStateLabel } from './index';

// Independently transcribed from the 19 dimension-qualified values in
// CaseProof Design Reference v1.3, Appendix A. No lookup of implementation tables.
const rows = [
  [
    'identity',
    'resolved',
    'Identified',
    'Pièce identifiée',
    'Stuk geïdentificeerd',
  ],
  [
    'identity',
    'not_in_inventory',
    'Not in the inventory',
    'Absente du bordereau',
    'Niet in de inventaris',
  ],
  [
    'identity',
    'source_missing',
    'Source missing',
    'Source introuvable',
    'Bron niet gevonden',
  ],
  [
    'identity',
    'ambiguous',
    'Ambiguous',
    'Identification ambiguë',
    'Identificatie dubbelzinnig',
  ],
  [
    'identity',
    'not_assessed',
    'Not assessed',
    'Non évaluée',
    'Niet beoordeeld',
  ],
  [
    'page_mapping',
    'mapped',
    'Page located',
    'Page localisée',
    'Pagina gevonden',
  ],
  [
    'page_mapping',
    'unmapped',
    'Page not located',
    'Page non localisée',
    'Pagina niet gevonden',
  ],
  [
    'page_mapping',
    'conflicting',
    'Conflicting pagination',
    'Pagination contradictoire',
    'Paginering tegenstrijdig',
  ],
  ['fidelity', 'exact_match', 'Exact match', 'Citation exacte', 'Citaat exact'],
  [
    'fidelity',
    'quote_not_found',
    'Quote not found',
    'Citation absente',
    'Citaat niet gevonden',
  ],
  [
    'fidelity',
    'representation_conflict',
    'Representation conflict',
    'Représentation contradictoire',
    'Weergave tegenstrijdig',
  ],
  [
    'fidelity',
    'translation_review_required',
    'Translation to review',
    'Traduction à vérifier',
    'Vertaling te controleren',
  ],
  [
    'fidelity',
    'multiple_matches',
    'Multiple matches',
    'Plusieurs correspondances',
    'Meerdere overeenkomsten',
  ],
  [
    'fidelity',
    'ocr_unreliable',
    'OCR unreliable',
    'Texte OCR peu fiable',
    'OCR-tekst onbetrouwbaar',
  ],
  [
    'fidelity',
    'not_assessed',
    'Not assessed',
    'Non évaluée',
    'Niet beoordeeld',
  ],
  [
    'support',
    'supported',
    'Support confirmed',
    'Appui confirmé',
    'Ondersteuning bevestigd',
  ],
  [
    'support',
    'qualified',
    'Support qualified',
    'Appui nuancé',
    'Ondersteuning genuanceerd',
  ],
  [
    'support',
    'contradicted',
    'Support contradicted',
    'Appui contredit',
    'Ondersteuning tegengesproken',
  ],
  [
    'support',
    'not_assessed',
    'No decision',
    'Aucune décision',
    'Geen beslissing',
  ],
] as const;

describe('Appendix A labels: 19 dimension/value combinations', () => {
  for (const [dimension, value, en, fr, nl] of rows) {
    it(`${dimension}.${value}: EN/FR/NL`, () => {
      expect(localizeStateLabel('en', value, dimension)).toBe(en);
      expect(localizeStateLabel('fr', value, dimension)).toBe(fr);
      expect(localizeStateLabel('nl', value, dimension)).toBe(nl);
    });
  }
});
