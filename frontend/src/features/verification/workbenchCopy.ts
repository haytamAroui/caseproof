type Locale = 'en' | 'fr' | 'nl';

const passReasons: Record<string, Record<Locale, string>> = {
  skipped_heading: {
    en: 'Heading, not examined',
    fr: 'Titre, non examiné',
    nl: 'Kop, niet onderzocht',
  },
  skipped_oversize: {
    en: 'Paragraph exceeds analysis limit',
    fr: 'Paragraphe au-delà de la limite d’analyse',
    nl: 'Alinea overschrijdt de analyselimiet',
  },
  skipped_budget: {
    en: 'Analysis budget reached',
    fr: 'Budget d’analyse atteint',
    nl: 'Analysebudget bereikt',
  },
  skipped_after_interrupt: {
    en: 'Not examined after an interruption',
    fr: 'Non examiné après une interruption',
    nl: 'Niet onderzocht na een onderbreking',
  },
  interrupted_consent: {
    en: 'Authorization interrupted',
    fr: 'Autorisation interrompue',
    nl: 'Toestemming onderbroken',
  },
  interrupted_provider: {
    en: 'Provider response interrupted',
    fr: 'Réponse du prestataire interrompue',
    nl: 'Antwoord van de aanbieder onderbroken',
  },
  not_targeted: {
    en: 'Not selected for this pass',
    fr: 'Non sélectionné pour cette passe',
    nl: 'Niet geselecteerd voor deze analysefase',
  },
  not_run: {
    en: 'Pass not run',
    fr: 'Passe non exécutée',
    nl: 'Analysefase niet uitgevoerd',
  },
  done: {
    en: 'Pass completed',
    fr: 'Passe exécutée',
    nl: 'Analysefase uitgevoerd',
  },
};
export function passReason(locale: Locale, status: string) {
  return (
    passReasons[status]?.[locale] ??
    {
      en: 'Reason not established',
      fr: 'Motif non établi',
      nl: 'Reden niet vastgesteld',
    }[locale]
  );
}

export const workbenchCopy = {
  en: {
    matter: 'Matter',
    revision: 'Word revision',
    exhibits: 'Exhibit findings',
    legal: 'Legal citation rows',
    legalNotExamined: 'Legal references not examined against a source',
    omitted: 'Omitted by scan limit',
    skippedRegions: 'Unexamined Word parts',
    dateRequested: 'Date used to select the edition',
    noDate: 'Applicable date not established',
    fromDraft: 'Date stated in draft',
    lawyerSelected: 'Date selected by reviewer',
    legalReview: 'Legal applicability still requires human review',
    editionUnavailable: 'Edition not resolved',
    coverageReviewedThrough: 'Catalog reviewed up to (exclusive)',
  },
  fr: {
    matter: 'Dossier',
    revision: 'Révision Word',
    exhibits: 'Constats sur pièces',
    legal: 'Contrôles de citations juridiques',
    legalNotExamined: 'Références juridiques non examinées sur une source',
    omitted: 'Omissions dues à la limite du contrôle',
    skippedRegions: 'Parties Word non examinées',
    dateRequested: 'Date utilisée pour sélectionner l’édition',
    noDate: 'Date applicable non établie',
    fromDraft: 'Date déclarée dans le projet',
    lawyerSelected: 'Date sélectionnée par la personne chargée de la revue',
    legalReview: 'L’applicabilité juridique reste à apprécier par une personne',
    editionUnavailable: 'Édition non résolue',
    coverageReviewedThrough: 'Couverture du catalogue jusqu’au (exclu)',
  },
  nl: {
    matter: 'Dossier',
    revision: 'Word-revisie',
    exhibits: 'Bevindingen over stukken',
    legal: 'Controles van juridische citaten',
    legalNotExamined:
      'Juridische verwijzingen niet onderzocht aan de hand van een bron',
    omitted: 'Weggelaten wegens de controlelimiet',
    skippedRegions: 'Niet-onderzochte Word-onderdelen',
    dateRequested: 'Datum gebruikt om de editie te selecteren',
    noDate: 'Toepasselijke datum niet vastgesteld',
    fromDraft: 'Datum vermeld in het ontwerp',
    lawyerSelected: 'Datum gekozen door de beoordelaar',
    legalReview:
      'Juridische toepasselijkheid vereist nog menselijke beoordeling',
    editionUnavailable: 'Editie niet vastgesteld',
    coverageReviewedThrough: 'Catalogusdekking tot (exclusief)',
  },
} as const;
