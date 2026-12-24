import { useEffect, useRef, useState } from 'react';
import { type ApiClient } from '../../shared/api';
import { useLocale } from '../../shared/i18n';

const reasons: Record<string, Record<string, string>> = {
  copy_withdrawn: {
    fr: 'Copie retirée',
    nl: 'Kopie ingetrokken',
    en: 'Copy withdrawn',
  },
  copy_unreadable: {
    fr: 'Copie illisible',
    nl: 'Kopie onleesbaar',
    en: 'Copy unreadable',
  },
  ambiguous_select_copy: {
    fr: 'Plusieurs copies correspondent',
    nl: 'Meerdere kopieën komen in aanmerking',
    en: 'Several copies match',
  },
  citation_metadata_conflict: {
    fr: 'Métadonnées en contradiction',
    nl: 'Tegenstrijdige identificatiegegevens',
    en: 'Conflicting identifiers',
  },
};
const wording = {
  fr: [
    'Jurisprudence sélectionnée',
    'Vérifier les copies sélectionnées',
    'Exporter cette revue (JSON)',
    'Aucune copie examinée disponible. Cela ne signifie pas que la décision n’existe pas.',
    'Lien avec la copie',
    'Citation',
    'Texte concordant dans les motifs vérifiés',
    'Citation non retrouvée dans les passages examinés',
    'Correspondance uniquement dans un résumé ou des observations de partie',
    'Non vérifié',
    'Identité concordante dans la copie sélectionnée',
    'La portée de la décision, sa pertinence et ses suites restent à apprécier par l’avocat.',
    'Source inaccessible ou dossier modifié.',
    'Page physique',
  ],
  nl: [
    'Geselecteerde rechtspraak',
    'Geselecteerde kopieën controleren',
    'Deze beoordeling exporteren (JSON)',
    'Geen beoordeelde kopie beschikbaar. Dat betekent niet dat de beslissing niet bestaat.',
    'Identiteit van de kopie',
    'Citaat',
    'Tekst komt overeen in het gecontroleerde oordeel',
    'Citaat niet gevonden in de beoordeelde passages',
    'Alleen gevonden in een samenvatting of partijstandpunt',
    'Niet geverifieerd',
    'Identiteit komt overeen in de geselecteerde kopie',
    'Draagwijdte, relevantie en latere rechtspraak blijven ter beoordeling van de advocaat.',
    'Bron niet toegankelijk of dossier gewijzigd.',
    'Fysieke pagina',
  ],
  en: [
    'Selected case law',
    'Check selected copies',
    'Export this review (JSON)',
    'No reviewed copy available. This does not establish that the decision does not exist.',
    'Copy identity',
    'Quotation',
    'Wording matches a reviewed court passage',
    'Quotation not found in the reviewed passages',
    'Matches a headnote, summary or party submission only',
    'Not verified',
    'Identity matches the selected copy',
    'Holding, relevance and subsequent treatment remain for the lawyer.',
    'Source inaccessible or dossier changed.',
    'Physical page',
  ],
} as const;

type Row = {
  identity: string;
  wording: string;
  source_sha256: string | null;
  court: string | null;
  docket: string | null;
  date: string | null;
  raw_citation: string | null;
  excerpt: string | null;
  page: number | null;
  paragraph: string | null;
};
type Scope = { caseId: string; briefId: string; snapshot: string };

export function parseJudgmentSection(
  value: unknown,
  scope: Scope,
): { rows: Row[]; unavailable: boolean } {
  if (typeof value !== 'object' || value === null)
    throw Error('judgment contract');
  const v = value as Record<string, unknown>;
  if (
    v.case_id !== scope.caseId ||
    v.brief_id !== scope.briefId ||
    v.snapshot !== scope.snapshot ||
    !Array.isArray(v.rows) ||
    v.rows.length > 100
  )
    throw Error('judgment scope');
  if (v.state === 'no_reviewed_selection' || v.state === 'not_configured') {
    if (v.rows.length) throw Error('judgment selection');
    return { rows: [], unavailable: true };
  }
  if (
    v.state !== 'reviewed_selection' ||
    v.section !== 'selected_belgian_judgments_v1' ||
    v.holding_relevance_and_later_treatment !== 'for_lawyer_review'
  )
    throw Error('judgment review');
  const rows = v.rows.map((r: unknown) => {
    if (!r || typeof r !== 'object') throw Error('judgment row');
    const x = r as Record<string, unknown>;
    if (
      typeof x.identity !== 'string' ||
      typeof x.wording !== 'string' ||
      x.holding !== 'lawyer_review_required' ||
      x.later_treatment !== 'not_assessed' ||
      ![x.raw_citation, x.excerpt, x.paragraph].every(
        (s) => s === null || typeof s === 'string',
      ) ||
      !(
        x.page === null ||
        (typeof x.page === 'number' &&
          Number.isSafeInteger(x.page) &&
          x.page > 0)
      ) ||
      (x.excerpt !== null &&
        (x.identity !== 'matched_selected_copy' ||
          x.wording !== 'matches_court_wording_only'))
    )
      throw Error('judgment row contract');
    const id = x.citation_identity;
    const label =
      id && typeof id === 'object' ? (id as Record<string, unknown>) : null;
    if (
      x.identity === 'matched_selected_copy' &&
      (!label ||
        typeof label.court !== 'string' ||
        typeof label.docket !== 'string' ||
        typeof label.decision_date !== 'string' ||
        typeof x.source_sha256 !== 'string' ||
        !/^[0-9a-f]{64}$/.test(x.source_sha256))
    )
      throw Error('judgment identity contract');
    return {
      court: label?.court ?? null,
      docket: label?.docket ?? null,
      date: label?.decision_date ?? null,
      source_sha256: x.source_sha256 ?? null,
      identity: x.identity,
      wording: x.wording,
      raw_citation: x.raw_citation,
      excerpt: x.excerpt,
      page: x.page,
      paragraph: x.paragraph,
    } as Row;
  });
  return { rows, unavailable: rows.length === 0 };
}

export function JudgmentEvidencePanel({
  api,
  ...scope
}: Scope & { api: ApiClient }) {
  const { locale } = useLocale();
  const [
    title,
    inspect,
    exportLabel,
    missing,
    identity,
    quote,
    match,
    notFound,
    nonCourt,
    unverified,
    identityMatch,
    human,
    unavailable,
    page,
  ] = wording[locale];
  const [results, setResults] = useState<ReturnType<
    typeof parseJudgmentSection
  > | null>(null);
  const [error, setError] = useState(false),
    [busy, setBusy] = useState(false);
  const req = useRef<AbortController | null>(null);
  useEffect(
    () => () => {
      req.current?.abort();
    },
    [],
  );
  const read = async (download: boolean) => {
    req.current?.abort();
    const ctrl = new AbortController();
    req.current = ctrl;
    setError(false);
    setBusy(true);
    setResults(null);
    try {
      const url =
        '/v2/matters/' +
        encodeURIComponent(scope.caseId) +
        '/briefs/' +
        encodeURIComponent(scope.briefId) +
        '/dossier/snapshots/' +
        encodeURIComponent(scope.snapshot) +
        '/judgments';
      const response = await api.get(
        url + (download ? '/export' : ''),
        ctrl.signal,
      );
      const safe = parseJudgmentSection(response, scope);
      if (ctrl.signal.aborted) return;
      setResults(safe);
      if (download && !safe.unavailable) {
        const src = URL.createObjectURL(
          new Blob([JSON.stringify(response, null, 2)], {
            type: 'application/json',
          }),
        );
        try {
          const a = document.createElement('a');
          a.href = src;
          a.download = 'selected-judgment-review.json';
          a.click();
        } finally {
          setTimeout(() => URL.revokeObjectURL(src), 1000);
        }
      }
    } catch {
      if (!ctrl.signal.aborted) setError(true);
    } finally {
      if (!ctrl.signal.aborted) setBusy(false);
    }
  };
  return (
    <section className="draft-context" aria-label={title}>
      <h2>{title}</h2>
      <p>{human}</p>
      <button
        type="button"
        className="button button-secondary button-compact"
        disabled={busy}
        onClick={() => void read(false)}
      >
        {inspect}
      </button>
      {results && !results.unavailable && (
        <button
          type="button"
          className="button button-secondary button-compact"
          disabled={busy}
          onClick={() => void read(true)}
        >
          {exportLabel}
        </button>
      )}
      {error && <p role="alert">{unavailable}</p>}
      {results?.unavailable && <p role="status">{missing}</p>}
      {results?.rows.map((r, i) => (
        <div key={i}>
          <p>{r.raw_citation}</p>
          {r.court && (
            <p>
              {r.court} · {r.date} · {r.docket}
            </p>
          )}
          {r.source_sha256 && (
            <details>
              <summary>SHA-256</summary>
              <code>{r.source_sha256}</code>
            </details>
          )}
          <p>
            {identity}:{' '}
            {r.identity === 'matched_selected_copy'
              ? identityMatch
              : (reasons[r.identity]?.[locale] ?? unverified)}
          </p>
          <p>
            {quote}:{' '}
            {r.wording === 'matches_court_wording_only'
              ? match
              : r.wording === 'not_found_in_reviewed_regions'
                ? notFound
                : r.wording === 'matches_non_court_text_only'
                  ? nonCourt
                  : unverified}
          </p>
          {r.excerpt && <blockquote>{r.excerpt}</blockquote>}
          {r.page && (
            <p>
              {page} {r.page}
              {r.paragraph && ' · § ' + r.paragraph}
            </p>
          )}
        </div>
      ))}
    </section>
  );
}
