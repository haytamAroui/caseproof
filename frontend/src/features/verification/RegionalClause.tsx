import { useState } from 'react';
import { type ApiClient } from '../../shared/api';
import { useLocale } from '../../shared/i18n';

type Scope = { caseId: string; briefId: string; snapshot: string };
type Row = {
  reference_id: string;
  article: string;
  language: string | null;
  requested_date: string | null;
  reason: string;
  quote_status: string;
  edition_id: string | null;
  text?: string;
};
type Obj = Record<string, unknown>;
const obj = (x: unknown): Obj =>
  typeof x === 'object' && x !== null && !Array.isArray(x) ? (x as Obj) : {};
const sha = (x: unknown): boolean =>
  typeof x === 'string' && /^[a-f0-9]{64}$/.test(x);
function verifiedRows(
  x: unknown,
  scope: Scope,
  binding: Obj,
  ref?: string,
): Row[] {
  const y = obj(x),
    source = obj(y.source);
  if (
    y.schema !== 'caseproof-regional-dossier-v1' ||
    y.case_id !== scope.caseId ||
    y.brief_id !== scope.briefId ||
    y.snapshot_hash !== scope.snapshot ||
    !sha(y.server_receipt) ||
    !sha(y.word_sha256) ||
    y.legal_applicability !== 'not_assessed' ||
    [
      'collection',
      'act',
      'issuer',
      'instrument_type',
      'language',
      'article',
      'release_sha256',
      'manifest_sha256',
      'source_sha256',
      'catalog_sha256',
      'chain_sha256',
      'derived_sha256',
      'dataset_scope',
    ].some((k) => source[k] !== binding[k]) ||
    JSON.stringify(source.jurisdictions) !==
      JSON.stringify(binding.jurisdictions) ||
    !Array.isArray(y.rows) ||
    y.rows.length > 48
  )
    throw Error('scope');
  const rows = y.rows.map((v: unknown) => {
    const a = obj(v);
    if (
      typeof a.reference_id !== 'string' ||
      !/^vl-[a-f0-9]{64}$/.test(a.reference_id) ||
      typeof a.article !== 'string' ||
      (a.language !== null && typeof a.language !== 'string') ||
      (a.requested_date !== null && typeof a.requested_date !== 'string') ||
      (a.edition_id !== null && typeof a.edition_id !== 'string') ||
      typeof a.reason !== 'string' ||
      typeof a.quote_status !== 'string' ||
      a.claim_support !== 'not_assessed' ||
      (a.text !== undefined &&
        (typeof a.text !== 'string' ||
          a.text.length > 32000 ||
          a.representation !== 'vlaamse_codex_consolidation'))
    )
      throw Error('row');
    return a as Row;
  });
  if (ref && (rows.length !== 1 || rows[0]?.reference_id !== ref))
    throw Error('reference');
  return rows;
}
export function RegionalClause({
  api,
  scope,
  binding,
  history,
}: {
  api: ApiClient;
  scope: Scope;
  binding: unknown;
  history: boolean;
}) {
  const { locale } = useLocale();
  const nl = locale === 'nl',
    fr = locale === 'fr';
  const msg = (f: string, n: string, e: string) => (nl ? n : fr ? f : e);
  const pin = obj(binding);
  const [rows, setRows] = useState<Row[] | null>(null),
    [chosen, setChosen] = useState<Row | null>(null),
    [busy, setBusy] = useState(false),
    [error, setError] = useState(false);
  if (
    pin.schema === 'caseproof-regional-unavailable-v1' &&
    pin.collection === 'be.vlaamse-codex.bestuursdecreet.v1'
  ) {
    return (
      <p role="status">
        {msg(
          'Vlaamse Codex : source indisponible pour cette r\u00e9vision.',
          'Vlaamse Codex: bron niet beschikbaar voor deze versie.',
          'Vlaamse Codex: source unavailable for this revision.',
        )}
      </p>
    );
  }
  if (
    pin.schema !== 'caseproof-frozen-regional-identity-v1' ||
    pin.collection !== 'be.vlaamse-codex.bestuursdecreet.v1' ||
    pin.issuer !== 'be.vlaams-parlement' ||
    pin.language !== 'nl' ||
    pin.act !== 'be:vl:decreet:2018-12-07:2018032457' ||
    pin.article !== 'I.2' ||
    pin.instrument_type !== 'decreet' ||
    JSON.stringify(pin.jurisdictions) !==
      JSON.stringify(['be.vlaamse-gemeenschap', 'be.vlaams-gewest']) ||
    ![
      'release_sha256',
      'manifest_sha256',
      'catalog_sha256',
      'source_sha256',
      'derived_sha256',
      'chain_sha256',
    ].every((k) => sha(pin[k]))
  )
    return null;
  const path =
    '/v2/matters/' +
    encodeURIComponent(scope.caseId) +
    '/briefs/' +
    encodeURIComponent(scope.briefId) +
    '/dossier/snapshots/' +
    scope.snapshot +
    '/regional-law';
  async function read(ref?: string, view = 'check') {
    setBusy(true);
    setError(false);
    setChosen(null);
    if (!ref) setRows(null);
    try {
      const out = verifiedRows(
        await api.get(path + (ref ? '/' + ref + '/' + view : '')),
        scope,
        pin,
        ref,
      );
      if (ref) setChosen(out[0] ?? null);
      else setRows(out);
    } catch {
      setError(true);
    } finally {
      setBusy(false);
    }
  }
  function reason(x: Row) {
    if (x.reason === 'dated_edition_evidence_bound') {
      if (x.quote_status === 'quote_located')
        return msg(
          'Citation retrouvée dans la version datée.',
          'Citaat teruggevonden in de gedateerde versie.',
          'Quotation found in the dated edition.',
        );
      if (x.quote_status === 'quote_not_located')
        return msg(
          'Citation non retrouvée dans la version datée.',
          'Citaat niet teruggevonden in de gedateerde versie.',
          'Quotation not found in the dated edition.',
        );
      return msg(
        'Version datée identifiée. Aucun contrôle positif de citation.',
        'Gedateerde versie geïdentificeerd. Geen positieve citaatcontrole.',
        'Dated edition identified; no positive quotation check.',
      );
    }
    if (x.reason === 'not_checked')
      return msg('Non examiné', 'Niet onderzocht', 'Not examined');
    if (x.reason === 'subdivision_or_context_not_supported')
      return msg(
        'Seul l’article entier peut être vérifié. Ce renvoi précis n’a pas été vérifié.',
        'Alleen het volledige artikel kan worden gecontroleerd. Deze specifieke verwijzing is niet geverifieerd.',
        'Only the whole article can be checked. This specific reference was not verified.',
      );
    if (x.reason.includes('language'))
      return msg(
        'Source NL requise. Aucune autre langue substituée.',
        'Een NL-bron is vereist. Geen taal vervangen.',
        'NL source required; no language substitution.',
      );
    if (x.reason.includes('date') || x.reason.includes('coverage'))
      return msg(
        'Date absente ou hors de la période couverte.',
        'Datum ontbreekt of valt buiten de dekking.',
        'Date missing or outside reviewed coverage.',
      );
    return msg(
      'Référence non résolue.',
      'Verwijzing niet bevestigd.',
      'Reference unresolved.',
    );
  }
  return (
    <section className="draft-context" aria-label="Vlaamse Codex">
      <h3>Vlaamse Codex · Bestuursdecreet I.2</h3>
      <p>
        {msg(
          'Parlement flamand · Communauté et Région flamandes · texte NL uniquement.',
          'Vlaams Parlement · Vlaamse Gemeenschap en Vlaams Gewest · alleen NL.',
          'Flemish Parliament · Flemish Community and Region · NL source only.',
        )}
      </p>
      <p className="small">
        {msg(
          'Comparaison du libellé, pas de conclusion sur l’applicabilité.',
          'Tekstvergelijking, geen uitspraak over toepasselijkheid.',
          'Wording check, not a finding of legal applicability.',
        )}
      </p>
      {pin.dataset_scope === 'synthetic_rehearsal' && (
        <p>
          {msg(
            'Données de test, pas une source juridique.',
            'Testgegevens, geen rechtsbron.',
            'Test materials, not legal authority.',
          )}
        </p>
      )}
      {history ? (
        <p>
          {msg(
            'Identité archivée ; aucune version actuelle substituée.',
            'Gearchiveerde bronidentiteit; geen vervanging door een actuele versie.',
            'Archived source identity; no current-edition substitution.',
          )}
        </p>
      ) : (
        <button
          type="button"
          className="button"
          disabled={busy}
          onClick={() => void read()}
        >
          {msg(
            'Voir les références régionales',
            'Regionale verwijzingen bekijken',
            'Inspect regional references',
          )}
        </button>
      )}
      {rows && rows.length === 0 && (
        <p>
          {msg(
            'Aucune référence explicite dans le corps du document.',
            'Geen expliciete verwijzing in de hoofdtekst.',
            'No explicit reference in the main document body.',
          )}
        </p>
      )}
      {rows?.map((row) => (
        <div key={row.reference_id}>
          <span>
            {row.article || '?'} · {row.language?.toUpperCase() || '?'} ·{' '}
            {row.requested_date || '?'} · {reason(row)}{' '}
          </span>
          <button
            type="button"
            disabled={busy}
            onClick={() => void read(row.reference_id)}
          >
            {msg(
              'Vérifier cette référence',
              'Deze verwijzing controleren',
              'Check this reference',
            )}
          </button>
        </div>
      ))}
      {chosen && (
        <div aria-live="polite">
          <p>
            {reason(chosen)} {chosen.edition_id ?? ''}
          </p>
          {chosen.reason === 'dated_edition_evidence_bound' && !chosen.text && (
            <button
              type="button"
              disabled={busy}
              onClick={() => void read(chosen.reference_id, 'passage')}
            >
              {msg(
                'Lire le texte consolidé',
                'Geconsolideerde tekst lezen',
                'Read consolidated wording',
              )}
            </button>
          )}
          {chosen.text && <blockquote lang="nl">{chosen.text}</blockquote>}
        </div>
      )}
      {error && (
        <p role="status">
          {msg(
            'Lecture indisponible pour cette révision.',
            'Lezen is niet beschikbaar voor deze versie.',
            'Source access unavailable for this revision.',
          )}
        </p>
      )}
    </section>
  );
}
