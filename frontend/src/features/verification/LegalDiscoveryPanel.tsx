import { useEffect, useRef, useState } from 'react';
import { ApiError, type ApiClient } from '../../shared/api';
import { useLocale } from '../../shared/i18n';
import { Notice } from '../../shared/ui';
import {
  type DiscoveryCapability,
  type DiscoveryResult,
  type DiscoveryScope,
  parseDiscoveryCapability,
  parseDiscoveryResult,
} from './legalDiscoveryContract';

export function LegalDiscoveryPanel({
  api,
  scope,
}: {
  api: ApiClient;
  scope: DiscoveryScope;
}) {
  const { locale } = useLocale();
  const msg = (fr: string, nl: string, en: string) =>
    locale === 'fr' ? fr : locale === 'nl' ? nl : en;
  const path =
    '/v2/matters/' +
    encodeURIComponent(scope.caseId) +
    '/briefs/' +
    encodeURIComponent(scope.briefId) +
    '/dossier/snapshots/' +
    encodeURIComponent(scope.snapshot) +
    '/legal-discovery';
  const [capability, setCapability] = useState<
    (DiscoveryCapability & { path: string }) | null
  >(null);
  const [unavailablePath, setUnavailablePath] = useState('');
  const [selected, setSelected] = useState(0);
  const [result, setResult] = useState<DiscoveryResult | null>(null);
  const [busy, setBusy] = useState(false);
  const [failed, setFailed] = useState(false);
  const current = useRef<AbortController | null>(null);
  const { caseId, briefId, snapshot } = scope;

  useEffect(() => {
    const run = new AbortController();
    void api
      .get(path, run.signal)
      .then((value) => {
        const view = parseDiscoveryCapability(value, {
          caseId,
          briefId,
          snapshot,
        });
        if (!run.signal.aborted) {
          setBusy(false);
          setSelected(0);
          setResult(null);
          setFailed(false);
          if (view) {
            setCapability({ ...view, path });
            setUnavailablePath('');
          } else {
            setCapability(null);
            setUnavailablePath(path);
          }
        }
      })
      .catch((error: unknown) => {
        if (run.signal.aborted) return;
        setBusy(false);
        setResult(null);
        setCapability(null);
        // A 404 is expected in the default deployment. Other service errors
        // and malformed successful responses must not look like no citations.
        setUnavailablePath(
          error instanceof ApiError && error.status === 404 ? '' : path,
        );
      });
    return () => {
      run.abort();
      current.current?.abort();
      current.current = null;
    };
  }, [api, caseId, briefId, snapshot, path]);

  if (unavailablePath === path)
    return (
      <Notice error>
        {msg(
          'Recherche de sources indisponible. Aucun contrôle effectué.',
          'Bronnen zoeken niet beschikbaar. Geen controle uitgevoerd.',
          'Source discovery unavailable. No check performed.',
        )}
      </Notice>
    );
  if (capability?.path !== path) return null;
  const { locations, partial } = capability;
  const location = locations[selected];
  if (!location && !partial) return null;

  async function lookup() {
    if (!location || current.current) return;
    const run = new AbortController();
    current.current = run;
    setBusy(true);
    setResult(null);
    setFailed(false);
    try {
      const value = await api.post(
        path,
        {
          region: location.region,
          start: location.start,
          end: location.end,
          article: location.article,
        },
        run.signal,
      );
      if (!run.signal.aborted)
        setResult(parseDiscoveryResult(value, scope, location));
    } catch {
      if (!run.signal.aborted) setFailed(true);
    } finally {
      if (current.current === run) current.current = null;
      if (!run.signal.aborted) setBusy(false);
    }
  }

  return (
    <section
      aria-label={msg(
        'Sources possibles, non vérifiées',
        'Mogelijke bronnen, niet geverifieerd',
        'Possible sources, not verified',
      )}
    >
      <h3>
        {msg(
          'Sources possibles · non vérifiées',
          'Mogelijke bronnen · niet geverifieerd',
          'Possible sources · not verified',
        )}
      </h3>
      <p>
        {msg(
          'Recherche locale dans un index indépendant. Elle ne modifie aucun contrôle du dossier.',
          'Lokale zoekopdracht in een aparte index. Geen enkele dossiercontrole wordt gewijzigd.',
          'Local lookup in a separate index. It does not change any dossier check.',
        )}
      </p>
      {partial && (
        <Notice>
          {msg(
            'Recherche limitée : certains passages ne sont pas examinés.',
            'Beperkte zoekopdracht: sommige passages zijn niet onderzocht.',
            'Limited lookup: some passages were not examined.',
          )}
        </Notice>
      )}
      {location && (
        <>
          <label>
            {msg(
              'Référence dans le projet',
              'Verwijzing in het ontwerp',
              'Draft reference',
            )}
            <select
              value={selected}
              disabled={busy}
              onChange={(event) => {
                setSelected(Number(event.currentTarget.value));
                setResult(null);
                setFailed(false);
              }}
            >
              {locations.map((loc, i) => (
                <option
                  key={loc.region + ':' + loc.start + ':' + loc.end}
                  value={i}
                >
                  Art. {loc.article} ({loc.language.toUpperCase()}) ·{' '}
                  {loc.region} [{loc.start}, {loc.end})
                </option>
              ))}
            </select>
          </label>
          <button
            type="button"
            className="button button-secondary"
            disabled={busy}
            onClick={() => void lookup()}
          >
            {msg('Rechercher la source', 'Bron zoeken', 'Locate source')}
          </button>
        </>
      )}
      {busy && <Notice>{msg('Recherche…', 'Zoeken…', 'Looking up…')}</Notice>}
      {failed && (
        <Notice error>
          {msg(
            'Recherche indisponible. Rouvrez la révision actuelle.',
            'Zoekopdracht niet beschikbaar. Open de huidige versie opnieuw.',
            'Lookup unavailable. Reopen the current revision.',
          )}
        </Notice>
      )}
      {result?.status === 'CANDIDATE' && location && (
        <div role="status">
          <p>
            <strong>
              {msg(
                'Source possible · non vérifiée',
                'Mogelijke bron · niet geverifieerd',
                'Possible source · not verified',
              )}
            </strong>
          </p>
          <p>
            {msg(
              'Édition applicable non établie. Le lien officiel peut renvoyer à un texte plus récent.',
              'Toepasselijke versie niet vastgesteld. De officiële link kan naar een recentere tekst verwijzen.',
              'Applicable edition not established. The official link may point to a later text.',
            )}
          </p>
          {result.requestedDate && (
            <p>
              {msg(
                'Date mentionnée, non validée :',
                'Vermelde datum, niet gevalideerd:',
                'Mentioned date, not validated:',
              )}{' '}
              {result.requestedDate}
            </p>
          )}
          <p>
            NUMAC <code>{result.candidate.numac}</code> ·{' '}
            {location.language.toUpperCase()}
          </p>
          <p>
            {msg(
              'Copie indexée au',
              'Geïndexeerde kopie van',
              'Indexed copy dated',
            )}{' '}
            {result.candidate.snapshot_date}
            {' · '}
            {result.candidate.source}{' '}
            <code>{result.candidate.commit.slice(0, 12)}</code>
          </p>
          {result.candidate.last_amended && (
            <p>
              {msg(
                'Dernière modification indiquée dans la copie :',
                'Laatst vermelde wijziging in de kopie:',
                'Last amendment reported by the mirror:',
              )}{' '}
              {result.candidate.last_amended}
            </p>
          )}
          <a
            href={result.candidate.eli}
            target="_blank"
            rel="noopener noreferrer"
            referrerPolicy="no-referrer"
          >
            {msg(
              'Ouvrir la source officielle',
              'Officiële bron openen',
              'Open official source',
            )}
          </a>
        </div>
      )}
      {result?.status === 'AMBIGUOUS' && (
        <Notice>
          {msg(
            'Source ambiguë. Identifiez le texte exact ; aucun résultat vérifié.',
            'Dubbelzinnige bron. Identificeer de juiste tekst; geen geverifieerd resultaat.',
            'Ambiguous source. Identify the exact act; no verified result.',
          )}
        </Notice>
      )}
      {result?.status === 'NOT_FOUND' && (
        <Notice>
          {result.reason === 'index_unavailable'
            ? msg(
                'Index indisponible. Aucun contrôle effectué.',
                'Index niet beschikbaar. Geen controle uitgevoerd.',
                'Index unavailable. No check performed.',
              )
            : result.reason === 'unsupported_act' ||
                result.reason === 'unsupported_subdivision'
              ? msg(
                  'Hors du périmètre de cet index. Aucun contrôle effectué.',
                  'Buiten het bereik van deze index. Geen controle uitgevoerd.',
                  'Outside this index’s scope. No check performed.',
                )
              : result.reason === 'language_not_indexed'
                ? msg(
                    'Non trouvé dans la langue citée. Aucun remplacement par une autre langue.',
                    'Niet gevonden in de geciteerde taal. Geen vervanging door een andere taal.',
                    'Not found in the cited language. No substitution from another language.',
                  )
                : msg(
                    'Introuvable dans cet index. Cela ne prouve pas l’inexistence de l’article.',
                    'Niet gevonden in deze index. Dat bewijst niet dat het artikel niet bestaat.',
                    'Not found in this index. This does not prove that the article is nonexistent.',
                  )}
        </Notice>
      )}
    </section>
  );
}
