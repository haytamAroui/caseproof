import { readFileSync } from 'node:fs';
import { resolve } from 'node:path';
import { describe, expect, it } from 'vitest';
import {
  detectLexicalCue,
  reconcileEvidenceStatusPassages,
} from './lexicalCue';

describe('detectLexicalCue (FE-01)', () => {
  it('flags FR signé vs envoyé pour signature', () => {
    const flag = detectLexicalCue(
      "L'avenant a été signé le 14 mars 2026",
      "Projet d'avenant envoyé pour signature le 14 mars 2026.",
    );
    expect(flag).toEqual({
      kind: 'status_mismatch',
      draftCue: 'signé',
      sourceCue: 'envoyé pour signature',
    });
  });

  it('flags NL ondertekend vs ter ondertekening', () => {
    const flag = detectLexicalCue(
      'De overeenkomst werd ondertekend op 14 maart 2026',
      'Overeenkomst verzonden ter ondertekening op 14 maart 2026.',
    );
    expect(flag).toEqual({
      kind: 'status_mismatch',
      draftCue: 'ondertekend',
      sourceCue: 'ter ondertekening',
    });
  });

  it('flags omitted opening reservation clause immediately before quote', () => {
    const flag = detectLexicalCue(
      'le locataire peut céder son droit au bail',
      "Sous réserve de l'accord écrit du bailleur, le locataire peut céder son droit au bail.",
    );
    expect(flag?.kind).toBe('omitted_reservation');
    expect(flag?.sourceCue).toContain('Sous réserve');
  });

  it('returns null when no targeted lexical trap is present', () => {
    expect(
      detectLexicalCue(
        'Le contrat a été signé le 14 mars 2026',
        'Le présent contrat a été signé le 14 mars 2026.',
      ),
    ).toBeNull();
  });

  it('abstains when draft sentence already states the reservation outside the quote', () => {
    expect(
      detectLexicalCue(
        'le locataire peut céder son droit au bail',
        "Sous réserve de l'accord écrit du bailleur, le locataire peut céder son droit au bail.",
        "Sous réserve de l'accord écrit du bailleur, « le locataire peut céder son droit au bail » (Pièce 1).",
      ),
    ).toBeNull();
  });

  it('abstains when reservation lies in a prior clause or quote occurs multiple times', () => {
    expect(
      detectLexicalCue(
        'le locataire peut céder son droit au bail',
        "Sous réserve d'inspection préalable ; par ailleurs, le locataire peut céder son droit au bail.",
      ),
    ).toBeNull();
    expect(
      detectLexicalCue(
        'le locataire peut céder son droit au bail',
        "Sous réserve de l'accord écrit du bailleur, le locataire peut céder son droit au bail. Annexe : le locataire peut céder son droit au bail.",
      ),
    ).toBeNull();
  });

  it('flags FR/NL invoice issuance vs claimed payment and abstains on counterexamples', () => {
    expect(
      detectLexicalCue(
        'Le client a payé 18.000 EUR le 12 avril 2024.',
        "Facture n° 2024-112 émise le 12 avril 2024 pour 18.000 EUR, mentionnant 'à payer sous 30 jours'.",
      )?.kind,
    ).toBe('invoice_issued_not_paid');

    expect(
      detectLexicalCue(
        'De klant betaalde 18.000 EUR op 12 april 2024.',
        "Factuur nr. 2024-112 uitgereikt op 12 april 2024 voor 18.000 EUR, met vermelding 'betaalbaar binnen 30 dagen'.",
      )?.kind,
    ).toBe('invoice_issued_not_paid');

    // Counterexamples: negation, partial payment, subsequent payment confirmation, unrelated invoice ID/amount, conditional
    expect(
      detectLexicalCue(
        "Le client n'a pas payé la facture de 18.000 EUR.",
        'Facture n° 2024-112 émise le 12 avril 2024 pour 18.000 EUR, à payer sous 30 jours.',
      ),
    ).toBeNull();
    expect(
      detectLexicalCue(
        'De klant betaalde een voorschot van 5.000 EUR.',
        'Factuur nr. 2024-112 uitgereikt op 12 april 2024 voor 5.000 EUR, betaalbaar binnen 30 dagen.',
      ),
    ).toBeNull();
    expect(
      detectLexicalCue(
        'Le client a payé 18.000 EUR.',
        'Facture émise le 12 avril 2024 pour 18.000 EUR, payée le 15 avril 2024.',
      ),
    ).toBeNull();
    expect(
      detectLexicalCue(
        'Le client a payé la facture n° 2024-999 de 18.000 EUR.',
        'Facture n° 2024-112 émise le 12 avril 2024 pour 18.000 EUR, à payer sous 30 jours.',
      ),
    ).toBeNull();
    expect(
      detectLexicalCue(
        'Indien de klant 18.000 EUR heeft betaald, vervalt de boete.',
        'Factuur nr. 2024-112 uitgereikt op 12 april 2024 voor 18.000 EUR, betaalbaar binnen 30 dagen.',
      ),
    ).toBeNull();
  });

  it('flags FR/NL preliminary expert report vs definitive conclusion and abstains on counterexamples', () => {
    expect(
      detectLexicalCue(
        "L'expert judiciaire a conclu à la responsabilité exclusive du sous-traitant électrique.",
        "Rapport préliminaire de l'expert du 19 mai 2024 : l'origine exacte du sinistre demeure à déterminer après essais complémentaires en laboratoire.",
      )?.kind,
    ).toBe('preliminary_expert_not_definitive');

    expect(
      detectLexicalCue(
        'De gerechtsdeskundige besloot tot de uitsluitende aansprakelijkheid van de onderaannemer elektriciteit.',
        'Voorlopig deskundigenverslag van 19 mei 2024: de precieze oorzaak van de schade kan pas na bijkomende labotests worden vastgesteld.',
      )?.kind,
    ).toBe('preliminary_expert_not_definitive');

    // Counterexamples: negation, claim already preliminary, final report present, conditional
    expect(
      detectLexicalCue(
        "L'expert n'a pas conclu à la responsabilité exclusive.",
        "Rapport préliminaire de l'expert : origine à déterminer.",
      ),
    ).toBeNull();
    expect(
      detectLexicalCue(
        'Het voorlopig deskundigenverslag besloot tot een eerste vaststelling.',
        'Voorlopig deskundigenverslag van 19 mei 2024.',
      ),
    ).toBeNull();
    expect(
      detectLexicalCue(
        "L'expert a conclu à la responsabilité exclusive du sous-traitant.",
        "Suite au rapport préliminaire, le rapport définitif de l'expert conclut définitivement à la responsabilité exclusive du sous-traitant.",
      ),
    ).toBeNull();
    expect(
      detectLexicalCue(
        'Si l’expert a conclu à une faute établie, l’indemnité est due.',
        "Rapport préliminaire de l'expert : examens complémentaires requis.",
      ),
    ).toBeNull();
  });

  it('matches backend cross-passage reconciliation on all 56 shared FR/NL parity cases', () => {
    const fixturePath = resolve(
      __dirname,
      '../../../../tests/fixtures/evidence_status_reconciliation_parity.json',
    );
    const fixture = JSON.parse(readFileSync(fixturePath, 'utf-8')) as {
      cases: Array<{
        case_id: string;
        language: string;
        claim: string;
        passages: string[];
        expected_resolution: string;
        expected_kind: string | null;
      }>;
    };
    expect(fixture.cases).toHaveLength(56);
    for (const c of fixture.cases) {
      const res = reconcileEvidenceStatusPassages(c.claim, c.passages);
      expect(res.resolution, c.case_id).toBe(c.expected_resolution);
      expect(res.kind, c.case_id).toBe(c.expected_kind);

      const multiLineFlag = detectLexicalCue(c.claim, c.passages.join('\n'));
      expect(multiLineFlag?.kind ?? null, `${c.case_id} multiline`).toBe(
        c.expected_kind,
      );
    }
  });
});
