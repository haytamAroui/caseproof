import { MissingSourceResearchNotice } from './MissingSourceResearchNotice';
import { HistoricalResearchPanel } from './HistoricalResearchPanel';
import { LocatorQualifierNotice } from './LocatorQualifierNotice';
import { useEffect, useRef, useState } from 'react';
import { ApiError, type ApiClient } from '../../shared/api';
import { useLocale } from '../../shared/i18n';
import { Notice } from '../../shared/ui';
import {
  type DiscoveryCapability,
  type DiscoveryResult,
  type DiscoveryScope,
  type UnexaminedDiscoveryReason,
  type UnresolvedDateReason,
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
  const { locations, unexaminedLocations, partial, schema } = capability;
  const location = locations[selected];
  const unexamined = unexaminedLocations ?? [];
  const coverageUnknown =
    schema === 'caseproof-legal-discovery-v2' &&
    unexaminedLocations === undefined;
  if (!location && !partial && unexamined.length === 0 && !coverageUnknown)
    return null;

  function unexaminedReasonLabel(reason: UnexaminedDiscoveryReason): string {
    switch (reason) {
      case 'unsupported_citation_format':
        return msg(
          'Format de citation non pris en charge.',
          'Citatievorm niet ondersteund.',
          'Citation format not supported.',
        );
      case 'unrecognized_act_alias':
        return msg(
          'Dénomination du texte non reconnue.',
          'Benaming van de wetgeving niet herkend.',
          'Act name not recognized.',
        );
      case 'identity_unbound':
        return msg(
          'Identité du texte ou langue non déterminée.',
          'Identiteit of taal van de wetgeving niet bepaald.',
          'Act identity or language not determined.',
        );
      case 'range_unresolved':
        return msg(
          'Plage d’articles non résolue.',
          'Artikelbereik niet opgelost.',
          'Article range not resolved.',
        );
    }
  }

  function unresolvedDateLabel(reason: UnresolvedDateReason): string {
    switch (reason) {
      case 'missing_explicit_date':
        return msg(
          'Une date de référence est évoquée, sans date explicite.',
          'Er wordt verwezen naar een referentiedatum, zonder expliciete datum.',
          'A reference date is mentioned without an explicit date.',
        );
      case 'invalid_date':
        return msg(
          'La date indiquée est invalide.',
          'De vermelde datum is ongeldig.',
          'The stated date is invalid.',
        );
      case 'ambiguous_date_association':
        return msg(
          'Le rattachement de la date à cette référence est ambigu.',
          'De koppeling van de datum aan deze verwijzing is dubbelzinnig.',
          'It is ambiguous which citation the date belongs to.',
        );
      case 'conflicting_dates':
        return msg(
          'Plusieurs dates de référence se contredisent.',
          'Meerdere referentiedatums spreken elkaar tegen.',
          'Several reference dates conflict.',
        );
      case 'date_language_not_established':
        return msg(
          'La langue du repère temporel n’est pas établie.',
          'De taal van de tijdsaanduiding is niet vastgesteld.',
          'The date reference language is not established.',
        );
      case 'date_scope_outside_bound':
        return msg(
          'Le contexte dépasse les limites du contrôle des dates.',
          'De context overschrijdt de grenzen van de datumcontrole.',
          'The context exceeds the date-checking bounds.',
        );
      case 'date_role_unclear':
        return msg(
          'Le rôle de la date n’est pas clair.',
          'De functie van de datum is niet duidelijk.',
          'The role of the date is unclear.',
        );
    }
  }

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
        setResult(parseDiscoveryResult(value, scope, location, schema));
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
          'Recherche locale dans un index indépendant, non exhaustif. Elle ne modifie aucun contrôle du dossier.',
          'Lokale zoekopdracht in een aparte, niet-uitputtende index. Geen enkele dossiercontrole wordt gewijzigd.',
          'Local lookup in a separate, non-exhaustive index. It does not change any dossier check.',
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
      {coverageUnknown && (
        <Notice>
          {msg(
            'Le serveur n’a pas fourni les références non examinées. Leur nombre n’est pas établi.',
            'De server heeft geen niet-onderzochte verwijzingen verstrekt. Het aantal is niet vastgesteld.',
            'The server did not provide unexamined references. Their count is not established.',
          )}
        </Notice>
      )}
      {unexamined.length > 0 && (
        <details
          className="legal-secondary-disclosure"
          open={unexamined.length <= 5}
        >
          <summary>
            {msg(
              'Références juridiques non examinées',
              'Niet-onderzochte juridische verwijzingen',
              'Unexamined legal references',
            )}{' '}
            ({unexamined.length})
          </summary>
          <p>
            {msg(
              'Aucune recherche de source ni vérification effectuée pour ces références. Précisez-les dans le projet de conclusions.',
              'Voor deze verwijzingen is geen bron gezocht of gecontroleerd. Verduidelijk ze in het ontwerp van conclusies.',
              'No source lookup or verification was performed for these references. Clarify them in the draft.',
            )}
          </p>
          <ul>
            {unexamined.map((loc) => (
              <li key={JSON.stringify([loc.region, loc.start, loc.end])}>
                <strong>
                  {msg('Non examinée', 'Niet onderzocht', 'Not examined')}
                </strong>{' '}
                · Art. {loc.article} (
                {loc.language?.toUpperCase() ??
                  msg(
                    'langue non déterminée',
                    'taal niet bepaald',
                    'unknown language',
                  )}
                ) · {loc.region} [{loc.start}, {loc.end}) ·{' '}
                {unexaminedReasonLabel(loc.reason)}
              </li>
            ))}
          </ul>
        </details>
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
      {result &&
        result.status !== 'NOT_EXAMINED' &&
        result.locatorQualifier && (
          <LocatorQualifierNotice
            msg={msg}
            qualifier={result.locatorQualifier}
          />
        )}
      {result &&
        result.status !== 'NOT_EXAMINED' &&
        schema === 'caseproof-legal-discovery-v2' &&
        !result.dateCapture && (
          <Notice>
            {msg(
              'Le serveur n’a pas fourni l’analyse du repère temporel.',
              'De server heeft geen analyse van de tijdsaanduiding verstrekt.',
              'The server did not provide date-capture details.',
            )}
          </Notice>
        )}
      {result && result.status !== 'NOT_EXAMINED' && result.dateCapture && (
        <section
          aria-label={msg(
            'Date de référence du projet, non validée',
            'Referentiedatum in het ontwerp, niet gevalideerd',
            'Draft reference date, not validated',
          )}
        >
          <h4>
            {msg(
              'Date de référence du projet · non validée',
              'Referentiedatum in het ontwerp · niet gevalideerd',
              'Draft reference date · not validated',
            )}
          </h4>
          {result.dateCapture.state === 'ATTACHED' ? (
            <p>
              {msg(
                'Date explicitement rattachée à la citation :',
                'Datum expliciet gekoppeld aan de verwijzing:',
                'Date explicitly associated with the citation:',
              )}{' '}
              <time dateTime={result.dateCapture.requestedDate}>
                {result.dateCapture.requestedDate}
              </time>
            </p>
          ) : result.dateCapture.state === 'NO_DATE' ? (
            <p>
              {msg(
                'Aucune date de version explicite dans le projet pour cette citation.',
                'Geen expliciete versiedatum in het ontwerp voor deze verwijzing.',
                'No explicit version date in the draft for this citation.',
              )}
            </p>
          ) : (
            <Notice>
              {msg(
                'Date non résolue.',
                'Datum niet opgelost.',
                'Date unresolved.',
              )}{' '}
              {unresolvedDateLabel(result.dateCapture.reason)}
            </Notice>
          )}
          <p>
            {msg(
              'Ce repère ne confirme ni l’entrée en vigueur ni l’édition applicable.',
              'Deze tijdsaanduiding bevestigt noch de inwerkingtreding noch de toepasselijke versie.',
              'This reference does not establish commencement or the applicable edition.',
            )}
          </p>
          {result.dateCapture.spans.length > 0 && location && (
            <details className="legal-secondary-disclosure">
              <summary>
                {msg(
                  'Emplacements des dates dans le projet',
                  'Plaatsen van datums in het ontwerp',
                  'Date locations in the draft',
                )}{' '}
                ({result.dateCapture.spans.length})
              </summary>
              <ul>
                {result.dateCapture.spans.map((span) => (
                  <li key={JSON.stringify([span.start, span.end])}>
                    {span.isoDate ??
                      msg(
                        'Date non normalisée',
                        'Datum niet genormaliseerd',
                        'Date not normalized',
                      )}{' '}
                    · {location.region} [{span.start}, {span.end})
                  </li>
                ))}
              </ul>
            </details>
          )}
        </section>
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
          {result.candidate.title && (
            <p>
              <strong>{result.candidate.title}</strong>
            </p>
          )}
          {result.candidate.signatureDate && (
            <p>
              {msg(
                'Date du texte selon les métadonnées :',
                'Datum van de tekst volgens metadata:',
                'Act date according to metadata:',
              )}{' '}
              {result.candidate.signatureDate}
            </p>
          )}
          {result.candidate.publishedDate && (
            <p>
              {msg(
                'Publication selon les métadonnées :',
                'Publicatie volgens metadata:',
                'Publication according to metadata:',
              )}{' '}
              {result.candidate.publishedDate}
            </p>
          )}
          {result.candidate.region && (
            <p>
              {msg(
                'Région indiquée :',
                'Vermelde regio:',
                'Region in metadata:',
              )}{' '}
              {
                {
                  flandre: msg('Flandre', 'Vlaanderen', 'Flanders'),
                  wallonie: msg('Wallonie', 'Wallonië', 'Wallonia'),
                  bruxelles: msg('Bruxelles', 'Brussel', 'Brussels'),
                  'communaute-francaise': msg(
                    'Communauté française',
                    'Franse Gemeenschap',
                    'French Community',
                  ),
                  'communaute-germanophone': msg(
                    'Communauté germanophone',
                    'Duitstalige Gemeenschap',
                    'German-speaking Community',
                  ),
                }[result.candidate.region]
              }
            </p>
          )}
          {result.requestedDate && !result.dateCapture && (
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
          <p>
            {msg(
              'L’index est un instantané : sa couverture et l’actualité du texte ne sont pas garanties.',
              'De index is een momentopname: dekking en actualiteit zijn niet gegarandeerd.',
              'The index is a snapshot: coverage and currency are not guaranteed.',
            )}
          </p>
          {result.candidate.eli ? (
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
          ) : (
            <Notice>
              {msg(
                'Aucun lien officiel établi dans cet index.',
                'Geen officiële link vastgesteld in deze index.',
                'No official link established in this index.',
              )}
            </Notice>
          )}
        </div>
      )}
      {result?.status === 'AMBIGUOUS' && (
        <Notice>
          {msg(
            'Source ambiguë : plusieurs textes peuvent correspondre. Précisez le NUMAC ou le titre exact dans le projet ; aucun résultat vérifié.',
            'Dubbelzinnige bron: meerdere teksten kunnen overeenkomen. Vermeld het NUMAC-nummer of de exacte titel in het ontwerp; geen geverifieerd resultaat.',
            'Ambiguous source: several acts may match. Specify the NUMAC or exact title in the draft; no verified result.',
          )}
        </Notice>
      )}
      {result?.status === 'NOT_EXAMINED' && (
        <Notice>
          {msg(
            'Référence non examinée. Aucune recherche de source ni vérification effectuée.',
            'Verwijzing niet onderzocht. Geen bron gezocht of gecontroleerd.',
            'Reference not examined. No source lookup or verification was performed.',
          )}{' '}
          {unexaminedReasonLabel(result.reason)}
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
            : result.reason === 'identity_conflict'
              ? msg(
                  'Les identifiants se contredisent : aucune source retenue.',
                  'De identificatoren spreken elkaar tegen: geen bron gekozen.',
                  'Identifiers conflict: no source selected.',
                )
              : result.reason === 'missing_identity'
                ? msg(
                    'Identité du texte insuffisante. Précisez le NUMAC ou le titre exact.',
                    'Onvoldoende identificatie. Vermeld het NUMAC-nummer of de exacte titel.',
                    'Insufficient identity. Specify the NUMAC or exact title.',
                  )
                : result.reason === 'unsupported_act' ||
                    result.reason === 'unsupported_jurisdiction' ||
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
      {result?.status === 'NOT_FOUND' && result.researchHandoffUnavailable && (
        <Notice>
          {msg(
            'La piste complémentaire ne peut pas être affichée.',
            'De aanvullende bronverwijzing kan niet worden getoond.',
            'The supplementary research link could not be displayed.',
          )}
        </Notice>
      )}
      {result?.status === 'NOT_FOUND' && result.researchHandoff && (
        <MissingSourceResearchNotice
          research={result.researchHandoff}
          msg={msg}
        />
      )}
      {result &&
        result.status !== 'NOT_EXAMINED' &&
        schema === 'caseproof-legal-discovery-v2' && (
          <HistoricalResearchPanel
            msg={msg}
            research={result.historicalResearch}
          />
        )}
    </section>
  );
}
