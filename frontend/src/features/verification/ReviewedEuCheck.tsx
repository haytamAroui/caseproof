import { useState } from 'react';
import { ApiError, type ApiClient } from '../../shared/api';
import { useLocale } from '../../shared/i18n';

type EUInlineRow = {
  reference_id: string;
  locator: string;
  edition_celex: string;
  status: string;
  source_basis: string | null;
};

function resultRows(
  raw: unknown,
  scope: { caseId: string; briefId: string; snapshot: string },
): EUInlineRow[] {
  const x = raw as Record<string, unknown> | null;
  if (
    !x ||
    x.schema !== 'caseproof-reviewed-eu-dossier-v1' ||
    x.case_id !== scope.caseId ||
    x.brief_id !== scope.briefId ||
    x.snapshot_hash !== scope.snapshot ||
    typeof x.server_receipt !== 'string' ||
    !/^[a-f0-9]{64}$/.test(x.server_receipt) ||
    !Array.isArray(x.rows) ||
    x.rows.length > 48
  )
    throw Error('EU result scope mismatch');
  return x.rows.map((row: Record<string, unknown>) => {
    if (
      !row ||
      typeof row.reference_id !== 'string' ||
      typeof row.locator !== 'string' ||
      typeof row.edition_celex !== 'string' ||
      typeof row.status !== 'string' ||
      !['PASS', 'FAIL', 'UNDETERMINED'].includes(row.status) ||
      (row.source_basis !== null &&
        !['reviewed_publication', 'consolidation_not_original'].includes(
          String(row.source_basis),
        ))
    )
      throw Error('EU result row mismatch');
    return {
      reference_id: row.reference_id,
      locator: row.locator,
      edition_celex: row.edition_celex,
      status: row.status,
      source_basis: row.source_basis as string | null,
    };
  });
}

export function ReviewedEuCheck({
  api,
  scope,
}: {
  api: ApiClient;
  scope: { caseId: string; briefId: string; snapshot: string };
}) {
  const { locale, legalStatusLabel } = useLocale();
  const nl = locale === 'nl';
  const [rows, setRows] = useState<EUInlineRow[] | null>(null);
  const [status, setStatus] = useState<string>('');
  const [busy, setBusy] = useState(false);
  async function check() {
    setRows(null);
    setBusy(true);
    setStatus('');
    try {
      const path =
        '/v2/matters/' +
        encodeURIComponent(scope.caseId) +
        '/briefs/' +
        encodeURIComponent(scope.briefId) +
        '/dossier/snapshots/' +
        encodeURIComponent(scope.snapshot) +
        '/eu-legal-check';
      setRows(resultRows(await api.get(path), scope));
    } catch (error) {
      const unsupported = error instanceof ApiError && error.status === 404;
      setStatus(
        unsupported
          ? nl
            ? 'Geen goedgekeurde EU-bron voor dit dossier.'
            : 'Aucune source UE approuvée pour ce dossier.'
          : nl
            ? 'De controle is niet beschikbaar.'
            : 'La vérification est indisponible.',
      );
    } finally {
      setBusy(false);
    }
  }

  return (
    <section
      className="draft-context"
      aria-label={nl ? 'EU-verwijzingen' : 'Références UE'}
    >
      <h2>{nl ? 'EU-verwijzingen' : 'Références UE'}</h2>
      <p>
        {nl
          ? 'Controleert alleen expliciete citaten met een goedgekeurde bron, geen juridische toepassing.'
          : 'Contrôle les citations explicites couvertes par une source approuvée, sans juger leur portée juridique.'}
      </p>
      <button type="button" disabled={busy} onClick={() => void check()}>
        {nl ? 'Controleer EU-citaten' : 'Vérifier les citations UE'}
      </button>
      {status && <p role="status">{status}</p>}
      {rows?.length === 0 && (
        <p role="status">
          {nl ? 'Geen expliciet EU-citaat.' : 'Aucune citation UE explicite.'}
        </p>
      )}
      {!!rows?.length && (
        <ul>
          {rows.map((row) => (
            <li key={row.reference_id}>
              {row.locator} · {row.edition_celex} ·{' '}
              {legalStatusLabel(row.status)}{' '}
              {row.source_basis === 'reviewed_publication'
                ? nl
                  ? 'Officiële publicatie'
                  : 'Publication officielle'
                : row.source_basis === 'consolidation_not_original'
                  ? nl
                    ? 'Geconsolideerde tekst'
                    : 'Texte consolidé'
                  : null}
            </li>
          ))}
        </ul>
      )}
    </section>
  );
}
