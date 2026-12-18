import { useLocale } from '../../shared/i18n';
import { Notice } from '../../shared/ui';

/**
 * Where the brief's quoted passage actually sits in the exhibit it cites.
 *
 * Location only. The engine never reports a pass when the quotation is on another page
 * or the exhibit has no readable text, and this component never upgrades an unresolved
 * result into reassurance: every finding states the cited page and, when it differs, the
 * real page.
 */

type Outcome =
  'on_cited' | 'other_page' | 'unreadable' | 'not_found' | 'ambiguous';

type Finding = {
  reference: string;
  citedPage: number;
  actualPage: number | null;
  outcome: Outcome;
};

// Exact engine reasons. A substring test once made "no readable text" read as
// "not found", which is a different finding for a reviewer.
const OUTCOMES: Record<string, Outcome> = {
  exhibit_quotation_located_on_cited_pdf_page: 'on_cited',
  exhibit_quotation_absent_on_cited_pdf_page_located_on_other_page:
    'other_page',
  exhibit_pdf_text_unavailable_check_impossible: 'unreadable',
  exhibit_quotation_not_found_in_exhibit_text_check_impossible: 'not_found',
  exhibit_quotation_found_on_several_pdf_pages_not_resolved: 'ambiguous',
};

const record = (value: unknown) =>
  value && typeof value === 'object' && !Array.isArray(value)
    ? (value as Record<string, unknown>)
    : null;
const page = (value: unknown): number | null =>
  typeof value === 'number' && Number.isSafeInteger(value) && value > 0
    ? value
    : null;

export function parsePageLocation(input: unknown): Finding[] {
  if (!Array.isArray(input)) return [];
  const out: Finding[] = [];
  for (const item of input) {
    const row = record(item);
    if (
      !row ||
      typeof row.reference !== 'string' ||
      typeof row.reason !== 'string'
    )
      continue;
    const cited = page(row.cited_page);
    if (cited === null) continue;
    const outcome = OUTCOMES[row.reason];
    if (!outcome) continue;
    // A pass is only ever the engine's own located-on-cited-page reason AND its flag.
    const isPass = outcome === 'on_cited' && row.is_pass === true;
    out.push({
      reference: row.reference,
      citedPage: cited,
      actualPage: page(row.actual_page),
      outcome: isPass
        ? 'on_cited'
        : outcome === 'on_cited'
          ? 'ambiguous'
          : outcome,
    });
  }
  return out;
}

const COPY = {
  fr: {
    title: 'Page citée et page réelle',
    onCited: (r: string, cited: number) =>
      `${r} : le passage cité se trouve bien à la page ${cited}.`,
    other: (r: string, cited: number, actual: number) =>
      `${r} : le passage cité n'est pas à la page ${cited}, il se trouve à la page ${actual}.`,
    unreadable: (r: string, cited: number) =>
      `${r} : la pièce n'a pas de texte lisible, la page ${cited} ne peut pas être vérifiée.`,
    notFound: (r: string, cited: number) =>
      `${r} : le passage cité n'a pas été trouvé dans la pièce, la page ${cited} n'est pas confirmée.`,
    ambiguous: (r: string, cited: number) =>
      `${r} : le passage cité apparaît sur plusieurs pages, la page ${cited} n'est pas résolue.`,
    note: "Vérification de l'emplacement seulement : elle ne dit pas que le passage soutient l'affirmation.",
  },
  nl: {
    title: 'Vermelde pagina en werkelijke pagina',
    onCited: (r: string, cited: number) =>
      `${r}: het aangehaalde fragment staat wel op pagina ${cited}.`,
    other: (r: string, cited: number, actual: number) =>
      `${r}: het aangehaalde fragment staat niet op pagina ${cited}, maar op pagina ${actual}.`,
    unreadable: (r: string, cited: number) =>
      `${r}: het stuk heeft geen leesbare tekst, pagina ${cited} kan niet worden nagegaan.`,
    notFound: (r: string, cited: number) =>
      `${r}: het aangehaalde fragment is niet gevonden in het stuk, pagina ${cited} is niet bevestigd.`,
    ambiguous: (r: string, cited: number) =>
      `${r}: het aangehaalde fragment staat op meerdere pagina's, pagina ${cited} is niet bepaald.`,
    note: 'Alleen de plaats wordt nagegaan: dit zegt niet dat het fragment de bewering ondersteunt.',
  },
  en: {
    title: 'Cited page and actual page',
    onCited: (r: string, cited: number) =>
      `${r}: the quoted passage is on the cited page ${cited}.`,
    other: (r: string, cited: number, actual: number) =>
      `${r}: the quoted passage is not on page ${cited}; it is on page ${actual}.`,
    unreadable: (r: string, cited: number) =>
      `${r}: the exhibit has no readable text, page ${cited} cannot be checked.`,
    notFound: (r: string, cited: number) =>
      `${r}: the quoted passage was not found in the exhibit, page ${cited} is not confirmed.`,
    ambiguous: (r: string, cited: number) =>
      `${r}: the quoted passage appears on several pages, page ${cited} is not resolved.`,
    note: 'Location only: this does not say the passage supports the statement.',
  },
} as const;

export function ExhibitPageLocation({ value }: { value: unknown }) {
  const { locale } = useLocale();
  const findings = parsePageLocation(value);
  if (!findings.length) return null;
  const copy = COPY[locale] ?? COPY.en;
  return (
    <section aria-labelledby="exhibit-page-location">
      <h3 id="exhibit-page-location">{copy.title}</h3>
      <ul>
        {findings.map((finding) => (
          <li key={`${finding.reference}-${finding.citedPage}`}>
            {finding.outcome === 'on_cited'
              ? copy.onCited(finding.reference, finding.citedPage)
              : finding.outcome === 'unreadable'
                ? copy.unreadable(finding.reference, finding.citedPage)
                : finding.outcome === 'ambiguous'
                  ? copy.ambiguous(finding.reference, finding.citedPage)
                  : finding.outcome === 'other_page' &&
                      finding.actualPage !== null
                    ? copy.other(
                        finding.reference,
                        finding.citedPage,
                        finding.actualPage,
                      )
                    : copy.notFound(finding.reference, finding.citedPage)}
          </li>
        ))}
      </ul>
      <Notice>{copy.note}</Notice>
    </section>
  );
}
