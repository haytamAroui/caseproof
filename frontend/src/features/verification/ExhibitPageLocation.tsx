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

type Finding = {
  reference: string;
  citedPage: number;
  actualPage: number | null;
  isPass: boolean;
  unreadable: boolean;
  notFound: boolean;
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
    if (!row || typeof row.reference !== 'string' || typeof row.reason !== 'string')
      continue;
    const cited = page(row.cited_page);
    if (cited === null) continue;
    out.push({
      reference: row.reference,
      citedPage: cited,
      actualPage: page(row.actual_page),
      isPass: row.is_pass === true,
      unreadable: row.reason.includes('text_unavailable'),
      notFound: row.reason.includes('not_found'),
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
    note:
      "Vérification de l'emplacement seulement : elle ne dit pas que le passage soutient l'affirmation.",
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
    note:
      'Alleen de plaats wordt nagegaan: dit zegt niet dat het fragment de bewering ondersteunt.',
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
    note:
      'Location only: this does not say the passage supports the statement.',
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
            {finding.isPass
              ? copy.onCited(finding.reference, finding.citedPage)
              : finding.unreadable
                ? copy.unreadable(finding.reference, finding.citedPage)
                : finding.actualPage !== null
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
