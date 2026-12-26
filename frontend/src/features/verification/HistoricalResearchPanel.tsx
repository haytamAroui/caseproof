import type {
  HistoricalReason,
  HistoricalResearch,
} from './legalDiscoveryHistoricalContract';

type Message = (fr: string, nl: string, en: string) => string;
const reasons: Record<
  Exclude<HistoricalReason, 'mirror_history_only'>,
  [string, string, string]
> = {
  not_configured: [
    'La recherche historique n’est pas configurée.',
    'Historisch zoeken is niet ingesteld.',
    'Historical lookup is not configured.',
  ],
  primary_unresolved: [
    'Le texte cité n’a pas été identifié sans ambiguïté.',
    'De aangehaalde wetgeving is niet eenduidig geïdentificeerd.',
    'The cited act could not be identified unambiguously.',
  ],
  historical_date_required: [
    'Aucune date de version non ambiguë n’est rattachée à cette citation.',
    'Er is geen eenduidige versiedatum aan deze verwijzing gekoppeld.',
    'No unambiguous version date is attached to this citation.',
  ],
  historical_binding_missing: [
    'Aucune correspondance relue avec l’archive pour cette référence.',
    'Voor deze verwijzing is geen nagekeken koppeling met het archief beschikbaar.',
    'No reviewed archive mapping is available for this citation.',
  ],
  historical_binding_stale: [
    'La correspondance relue ne correspond plus à la source indexée.',
    'De nagekeken koppeling komt niet meer overeen met de geïndexeerde bron.',
    'The reviewed mapping no longer matches the indexed source.',
  ],
  history_artifact_unavailable: [
    'L’index historique est indisponible.',
    'De historische index is niet beschikbaar.',
    'The historical index is unavailable.',
  ],
  source_act_not_indexed: [
    'Le texte ne figure pas dans cet index historique.',
    'De wetgeving ontbreekt in deze historische index.',
    'The act is not in this historical index.',
  ],
  historical_language_unavailable: [
    'L’archive ne couvre pas la langue citée.',
    'Het archief bevat de aangehaalde taal niet.',
    'The archive does not cover the cited language.',
  ],
  mirror_span_unknown: [
    'La période couverte par l’archive est inconnue.',
    'De periode die het archief bestrijkt is onbekend.',
    'The period covered by the archive is unknown.',
  ],
  outside_reported_mirror_span: [
    'La date demandée est en dehors de la période couverte par l’archive.',
    'De gevraagde datum valt buiten het bereik van het archief.',
    'The requested date is outside the period covered by the archive.',
  ],
  source_article_not_indexed: [
    'L’article ne figure pas dans cet index historique.',
    'Het artikel ontbreekt in deze historische index.',
    'The article is not in this historical index.',
  ],
  history_unresolved: [
    'L’historique de l’archive présente une lacune ou une incohérence.',
    'De historiek in het archief is onvolledig of tegenstrijdig.',
    'The archive history is incomplete or inconsistent.',
  ],
  documented_retroactive_window: [
    'L’archive signale une modification rétroactive pour cette période.',
    'Het archief vermeldt een wijziging met terugwerkende kracht voor deze periode.',
    'The archive reports a retroactive change for this period.',
  ],
  before_first_recorded_version: [
    'La date précède la première version enregistrée.',
    'De datum ligt vóór de eerste opgenomen versie.',
    'The date precedes the first recorded version.',
  ],
  mirror_placeholder: [
    'L’archive contient un emplacement réservé, sans texte utilisable.',
    'Het archief bevat alleen een plaatsaanduiding, geen bruikbare tekst.',
    'The archive has only a placeholder, not a usable text.',
  ],
  mirror_repeal_marker: [
    'L’archive contient une mention d’abrogation, pas un texte utilisable.',
    'Het archief bevat een opheffingsmarkering, geen bruikbare tekst.',
    'The archive has a repeal marker, not a usable text.',
  ],
  mirror_deleted: [
    'L’entrée a été supprimée de l’archive. Cela ne prouve pas une abrogation.',
    'De vermelding is uit het archief verwijderd. Dat bewijst geen opheffing.',
    'The entry was removed from the archive. That does not prove repeal.',
  ],
};
/** Metadata only. Kept apart from the official-link action and case verification. */
export function HistoricalResearchPanel({
  research,
  msg,
}: {
  research: HistoricalResearch | undefined;
  msg: Message;
}) {
  const title = msg(
    'Recherche historique · non vérifiée',
    'Historisch onderzoek · niet geverifieerd',
    'Historical research · not verified',
  );
  const lead = research?.status === 'HISTORICAL_LEAD' ? research : null;
  return (
    <section aria-label={title}>
      <h4>{title}</h4>
      {!research ? (
        <p>
          {msg(
            'Le serveur n’a fourni aucun résultat de recherche historique.',
            'De server heeft geen historisch zoekresultaat verstrekt.',
            'The server provided no historical lookup result.',
          )}
        </p>
      ) : (
        research.status !== 'HISTORICAL_LEAD' && (
          <p>
            <strong>
              {research.status === 'NO_LEAD'
                ? msg(
                    'Aucune piste historique retenue.',
                    'Geen historische aanwijzing beschikbaar.',
                    'No historical lead returned.',
                  )
                : msg(
                    'Recherche historique non effectuée.',
                    'Historisch onderzoek niet uitgevoerd.',
                    'Historical lookup not performed.',
                  )}
            </strong>{' '}
            {msg(...reasons[research.reason])}
          </p>
        )
      )}
      {lead && (
        <>
          <p>
            <strong>
              {msg(
                'Piste de l’archive, à contrôler',
                'Aanwijzing uit het archief, te controleren',
                'Archive lead to check',
              )}
            </strong>
          </p>
          <p>
            {lead.lead.dateRole === 'first_recorded_baseline_or_initial_act'
              ? msg(
                  'Première version enregistrée dans l’archive, pas nécessairement la date d’entrée en vigueur :',
                  'Eerste versie in het archief, niet noodzakelijk de datum van inwerkingtreding:',
                  'First version recorded in the archive, not necessarily its commencement date:',
                )
              : msg(
                  'Modification ultérieure enregistrée par l’archive :',
                  'Latere wijziging vastgelegd door het archief:',
                  'Later change recorded by the archive:',
                )}{' '}
            <time dateTime={lead.lead.mirrorDate}>{lead.lead.mirrorDate}</time>
          </p>
          {lead.lead.label && (
            <p>
              {msg(
                'Libellé de l’acte selon l’archive :',
                'Benaming volgens het archief:',
                'Act label reported by the archive:',
              )}{' '}
              {lead.lead.label}
            </p>
          )}
          {lead.lead.publication && (
            <p>
              {msg(
                'Publication indiquée par l’archive :',
                'Publicatie volgens het archief:',
                'Publication reported by the archive:',
              )}{' '}
              <time dateTime={lead.lead.publication}>
                {lead.lead.publication}
              </time>
            </p>
          )}
          <details className="legal-secondary-disclosure">
            <summary>
              {msg(
                'Provenance de la piste historique',
                'Herkomst van de historische aanwijzing',
                'Historical lead provenance',
              )}
            </summary>
            <dl>
              <dt>
                {msg(
                  'Archive et révision figée',
                  'Archief en vastgelegde revisie',
                  'Archive and pinned revision',
                )}
              </dt>
              <dd>
                {lead.mapping.source} · <code>{lead.mapping.pin}</code>
              </dd>
              <dt>
                {msg(
                  'Identifiant dans l’archive',
                  'Identificatie in het archief',
                  'Archive identifier',
                )}
              </dt>
              <dd>
                {lead.mapping.sourceAct} / {lead.mapping.sourceArticle} (
                {lead.mapping.language.toUpperCase()})
              </dd>
              <dt>
                {msg(
                  'Version et chemin dans l’archive',
                  'Versie en pad in het archief',
                  'Archive version and path',
                )}
              </dt>
              <dd>
                <code>{lead.lead.commit}</code> · <code>{lead.lead.path}</code>
              </dd>
              <dt>
                {msg(
                  'Reçu de correspondance',
                  'Bewijs van de koppeling',
                  'Mapping receipt',
                )}
              </dt>
              <dd>
                {lead.mapping.reviewId} ·{' '}
                <code>{lead.mapping.evidenceSha256}</code>
              </dd>
              <dt>Git blob / SHA-256</dt>
              <dd>
                <code>{lead.lead.blob}</code> · <code>{lead.lead.digest}</code>
              </dd>
            </dl>
          </details>
        </>
      )}
      {research && 'timing' in research && research.timing.length > 0 && (
        <ul
          aria-label={msg(
            'Dates signalées par l’archive',
            'Datums volgens het archief',
            'Dates reported by the archive',
          )}
        >
          {research.timing.map((t, i) => (
            <li key={i}>
              {t.label} ·{' '}
              {msg(
                'Effet annoncé :',
                'Vermelde ingangsdatum:',
                'Reported effect:',
              )}{' '}
              {t.effective} ·{' '}
              {msg(
                'Publication annoncée :',
                'Vermelde publicatie:',
                'Reported publication:',
              )}{' '}
              {t.publication}
            </li>
          ))}
        </ul>
      )}
      <p>
        {msg(
          'L’édition applicable n’est pas établie. Vérifiez la publication officielle et les dispositions transitoires avant de vous appuyer sur une date.',
          'De toepasselijke versie is niet vastgesteld. Controleer de officiële publicatie en de overgangsbepalingen voordat u op een datum vertrouwt.',
          'The applicable edition is not established. Check the official publication and transitional provisions before relying on a date.',
        )}
      </p>
    </section>
  );
}
