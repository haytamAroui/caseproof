import type { ResearchHandoff } from './legalDiscoveryResearchHandoff';

type Msg = (fr: string, nl: string, en: string) => string;

export function MissingSourceResearchNotice({
  research: r,
  msg,
}: {
  research: ResearchHandoff;
  msg: Msg;
}) {
  const title = msg(
    'Piste officielle à consulter',
    'Officiële bron om te raadplegen',
    'Official source to investigate',
  );
  const linkLabel = {
    archive: msg(
      'Ouvrir la version archivée de Justel',
      'Open de gearchiveerde Justel-versie',
      'Open the archived Justel version',
    ),
    repeal_publication: msg(
      'Lire la publication relative à l’abrogation',
      'Lees de publicatie over de opheffing',
      'Read the repeal publication',
    ),
    tax_year_publication: msg(
      'Ouvrir le volume fiscal daté',
      'Open de gedateerde fiscale uitgave',
      'Open the dated tax volume',
    ),
    amending_publication: msg(
      'Lire la modification et sa règle d’application',
      'Lees de wijziging en de toepassingsregel',
      'Read the amendment and its application rule',
    ),
  };
  return (
    <section aria-label={title} className="legal-secondary-disclosure">
      <h4>{title}</h4>
      <p>
        Art. {r.article}
        {r.kind === 'amending_publication' ? ', § ' + r.paragraph : ''} ·{' '}
        {r.language.toUpperCase()} · NUMAC <code>{r.numac}</code>
      </p>
      {r.kind === 'repeal_archive' && (
        <p>
          {msg(
            `L’archive Justel n° ${r.archive} signale une abrogation au ${r.repeal}. Pour une situation antérieure, examinez les dispositions transitoires.`,
            `Justel-archief nr. ${r.archive} vermeldt een opheffing op ${r.repeal}. Controleer voor een oudere situatie de overgangsbepalingen.`,
            `Justel archive ${r.archive} records a repeal on ${r.repeal}. For earlier events, check the transitional provisions.`,
          )}
        </p>
      )}
      {r.kind === 'tax_year_publication' && (
        <p>
          {msg(
            `Ce volume fiscal couvre les revenus ${r.incomeYear} (exercice d’imposition ${r.assessmentYear}). Les dispositions fédérales y sont mises à jour jusqu’au ${r.updatedThrough}. Il ne confirme pas le texte actuel.`,
            `Deze fiscale uitgave betreft inkomstenjaar ${r.incomeYear} (aanslagjaar ${r.assessmentYear}). De federale bepalingen zijn bijgewerkt tot ${r.updatedThrough}. Dit bevestigt niet de huidige tekst.`,
            `This tax volume covers income year ${r.incomeYear} (assessment year ${r.assessmentYear}). Its federal provisions were updated through ${r.updatedThrough}. It does not confirm the current wording.`,
          )}
        </p>
      )}
      {r.kind === 'amending_publication' && (
        <p>
          {msg(
            `Cette publication concerne uniquement le § ${r.paragraph} de l’article cité. L’article ${r.amendment} de la loi modificative contient la modification ; l’article ${r.application}, sa règle d’application. Ce n’est pas une version consolidée de l’article entier.`,
            `Deze publicatie betreft alleen § ${r.paragraph} van het aangehaalde artikel. Artikel ${r.amendment} van de wijzigingswet bevat de wijziging en artikel ${r.application} de toepassingsregel. Dit is geen geconsolideerde versie van het volledige artikel.`,
            `This publication concerns only § ${r.paragraph} of the cited article. Article ${r.amendment} of the amending act gives the amendment; article ${r.application} gives its application rule. This is not a consolidation of the full article.`,
          )}
        </p>
      )}
      <p>
        {msg(
          'Piste de recherche uniquement : le texte de la citation n’a pas été vérifié et l’édition applicable n’est pas établie.',
          'Alleen een aanwijzing voor onderzoek: de aangehaalde tekst is niet gecontroleerd en de toepasselijke versie is niet vastgesteld.',
          'Research only: the quoted text has not been verified and the applicable edition has not been established.',
        )}
      </p>
      <ul>
        {r.links.map((l) => (
          <li key={l.role}>
            <a
              href={l.url}
              target="_blank"
              rel="noopener noreferrer"
              referrerPolicy="no-referrer"
            >
              {linkLabel[l.role]}
            </a>
          </li>
        ))}
      </ul>
    </section>
  );
}
