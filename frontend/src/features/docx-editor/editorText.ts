/** Localized editor UI copy. Evidence text, IDs and signed payloads are never translated. */
const labels: Record<string, readonly [string, string]> = {
  'Structured Word candidate editor': [
    'Éditeur de la version Word candidate',
    'Editor voor Word-kandidaatversie',
  ],
  'CaseProof · DOCX candidate workspace': [
    'CaseProof · Version Word candidate',
    'CaseProof · DOCX-kandidaatwerkruimte',
  ],
  'Edit the preserved draft': [
    'Modifier la version conservée',
    'Bewaarde versie bewerken',
  ],
  'Word paragraphs, ordinary tables, supported textboxes and textual tracked changes. No source document is overwritten.':
    [
      'Paragraphes Word, tableaux simples, zones de texte et modifications suivies prises en charge. Aucun document source n’est écrasé.',
      'Word-alinea’s, gewone tabellen, ondersteunde tekstvakken en tekstuele bijgehouden wijzigingen. Geen brondocument wordt overschreven.',
    ],
  'Return to evidence review': [
    'Retour à l’examen des preuves',
    'Terug naar bewijsbeoordeling',
  ],
  'Candidate editing tools': [
    'Outils de modification de la version candidate',
    'Bewerkingstools voor kandidaatversie',
  ],
  'Track changes in Word': [
    'Suivre les modifications dans Word',
    'Wijzigingen bijhouden in Word',
  ],
  'Checking…': ['Vérification…', 'Controleren…'],
  'Preview edits': ['Prévisualiser les modifications', 'Wijzigingen bekijken'],
  'Download DOCX candidate': [
    'Télécharger le DOCX candidat',
    'DOCX-kandidaat downloaden',
  ],
  'Discard local edits': [
    'Abandonner les modifications locales',
    'Lokale wijzigingen verwerpen',
  ],
  'Candidate only.': [
    'Version candidate uniquement.',
    'Alleen kandidaatversie.',
  ],
  'This is a structured text editor, not a pixel-faithful Word renderer. Complex structures abstain. Download does not commit, approve, activate or recheck a legal document.':
    [
      'Il s’agit d’un éditeur de texte structuré, pas d’un rendu Word fidèle au pixel. Les structures complexes ne sont pas modifiées. Le téléchargement ne valide, n’active ni ne revérifie le document juridique.',
      'Dit is een gestructureerde teksteditor, geen pixelgetrouwe Word-weergave. Complexe structuren worden niet bewerkt. Downloaden legt niet vast, keurt niet goed, activeert en hercontroleert niet.',
    ],
  'Document summary': ['Résumé du document', 'Documentoverzicht'],
  'Source identity': ['Identité de la source', 'Bronidentiteit'],
  blocks: ['blocs', 'blokken'],
  'text-editable': ['modifiables', 'tekstbewerkbaar'],
  'staged replacements': ['remplacements préparés', 'voorbereide vervangingen'],
  'revision decisions': ['décisions sur modifications', 'revisiebeslissingen'],
  'Text replacements and revision decisions must be prepared separately.': [
    'Les remplacements de texte et les décisions sur les modifications suivies doivent être préparés séparément.',
    'Tekstvervangingen en revisiebeslissingen moeten afzonderlijk worden voorbereid.',
  ],
  'At most 40 edits per candidate.': [
    'Au maximum 40 modifications par version candidate.',
    'Maximaal 40 wijzigingen per kandidaatversie.',
  ],
  'Review boundary': ['Périmètre de la revue', 'Beoordelingsbereik'],
  'A new document-wide authorization, durable import and independent recheck are required before this candidate becomes a CaseProof version.':
    [
      'Une nouvelle autorisation portant sur le document entier, un import durable et une revérification indépendante sont nécessaires avant que cette version candidate devienne une version CaseProof.',
      'Een nieuwe autorisatie voor het hele document, duurzame import en onafhankelijke hercontrole zijn vereist voordat dit een CaseProof-versie wordt.',
    ],
  'Editable DOCX text blocks': [
    'Blocs de texte DOCX modifiables',
    'Bewerkbare DOCX-tekstblokken',
  ],
  'Document text': ['Texte du document', 'Documenttekst'],
  Blocks: ['Blocs', 'Blokken'],
  Paragraph: ['Paragraphe', 'Alinea'],
  'Unsupported for editing': [
    'Modification non prise en charge',
    'Bewerking niet ondersteund',
  ],
  'Source-bound paragraph': [
    'Paragraphe lié à la source',
    'Brongebonden alinea',
  ],
  'Locally modified': ['Modifié localement', 'Lokaal gewijzigd'],
  'Tracked replacement': ['Remplacement suivi', 'Bijgehouden vervanging'],
  'Direct replacement': ['Remplacement direct', 'Directe vervanging'],
  'Document block pagination': [
    'Pagination des blocs du document',
    'Paginering documentblokken',
  ],
  'Previous blocks': ['Blocs précédents', 'Vorige blokken'],
  'Next blocks': ['Blocs suivants', 'Volgende blokken'],
  Page: ['Page', 'Pagina'],
  of: ['sur', 'van'],
  'Native Word revision review': [
    'Revue des modifications Word natives',
    'Beoordeling native Word-wijzigingen',
  ],
  'Tracked changes': ['Modifications suivies', 'Bijgehouden wijzigingen'],
  'Reading revision identities…': [
    'Lecture des identifiants de modifications…',
    'Revisie-identiteiten lezen…',
  ],
  'Revision inventory unavailable.': [
    'Inventaire des modifications indisponible.',
    'Revisie-inventaris niet beschikbaar.',
  ],
  'Revision receipt does not match this document.': [
    'Le reçu de modification ne correspond pas à ce document.',
    'Het revisiebewijs komt niet overeen met dit document.',
  ],
  'No native textual revisions identified.': [
    'Aucune modification de texte native identifiée.',
    'Geen native tekstwijzigingen vastgesteld.',
  ],
  Insertion: ['Insertion', 'Invoeging'],
  Deletion: ['Suppression', 'Verwijdering'],
  Decision: ['Décision', 'Beslissing'],
  'Keep unresolved': ['Laisser non résolu', 'Onopgelost laten'],
  Accept: ['Accepter', 'Aanvaarden'],
  Reject: ['Rejeter', 'Afwijzen'],
  'Document-wide review and activation': [
    'Revue du document entier et activation',
    'Beoordeling van het volledige document en activering',
  ],
  'These consequential actions require an independently approved, actor-scoped document-review database contract. If it is unavailable, CaseProof refuses the request and preserves the original.':
    [
      'Ces actions requièrent un contrat de revue approuvé indépendamment et limité au compte autorisé. Si ce contrat est indisponible, CaseProof refuse la demande et conserve l’original.',
      'Deze handelingen vereisen een onafhankelijk goedgekeurd, gebruikersgebonden beoordelingscontract. Indien onbeschikbaar weigert CaseProof de aanvraag en bewaart het origineel.',
    ],
  'Human review rationale (required)': [
    'Motivation de la revue humaine (obligatoire)',
    'Motivering menselijke beoordeling (verplicht)',
  ],
  'Reconcile exact review request': [
    'Réconcilier la demande de revue exacte',
    'Exact beoordelingsverzoek herstellen',
  ],
  'Save document-wide human review': [
    'Enregistrer la revue humaine du document entier',
    'Menselijke beoordeling volledig document opslaan',
  ],
  'Retry identical commit': [
    'Réessayer la même activation',
    'Identieke activering herhalen',
  ],
  'Commit reviewed new draft': [
    'Activer la nouvelle version revue',
    'Beoordeelde nieuwe versie activeren',
  ],
  'Reconcile durable commit status': [
    'Réconcilier l’état durable d’activation',
    'Duurzame activeringsstatus herstellen',
  ],
  'Saved document-wide review confirmed.': [
    'Revue du document entier enregistrée et confirmée.',
    'Opgeslagen beoordeling volledig document bevestigd.',
  ],
  'Candidate preview receipt': [
    'Reçu de prévisualisation de la version candidate',
    'Voorbeeldbewijs kandidaatversie',
  ],
  'Prepared derivative': ['Dérivé préparé', 'Voorbereide afgeleide versie'],
  'operation(s)': ['opération(s)', 'bewerking(en)'],
  bytes: ['octets', 'bytes'],
  'Not committed.': ['Non activé.', 'Niet geactiveerd.'],
  'Source SHA-256 and frozen snapshot remain unchanged.': [
    'L’empreinte SHA-256 de la source et la révision figée restent inchangées.',
    'Bron-SHA-256 en bevroren revisie blijven ongewijzigd.',
  ],
  'Provide a valid matter, draft version and snapshot.': [
    'Sélectionnez un dossier, une version et une révision valides.',
    'Selecteer een geldig dossier, een geldige versie en revisie.',
  ],
  'Opening source-bound document blocks…': [
    'Ouverture des blocs liés à la source…',
    'Brongebonden documentblokken openen…',
  ],
  'Full Word interface · native Office': [
    'Interface Word complète · Office natif',
    'Volledige Word-interface · native Office',
  ],
  'Author in Microsoft Word, verify in CaseProof': [
    'Rédiger dans Microsoft Word, vérifier dans CaseProof',
    'Opstellen in Microsoft Word, controleren in CaseProof',
  ],
  'Use real Word typography, tables, textboxes, comments, images and Track Changes. CaseProof never rewrites the selected DOCX or treats the document as evidence until a separate signed review.':
    [
      'Utilisez les fonctions natives de Word : typographie, tableaux, zones de texte, commentaires, images et suivi des modifications. CaseProof ne réécrit pas le DOCX choisi et ne le traite pas comme preuve avant une revue signée distincte.',
      'Gebruik de echte Word-functies: typografie, tabellen, tekstvakken, opmerkingen, afbeeldingen en bijgehouden wijzigingen. CaseProof herschrijft de DOCX niet en behandelt het document niet als bewijs zonder afzonderlijke ondertekende beoordeling.',
    ],
  '1. Download preserved DOCX for Word': [
    '1. Télécharger le DOCX conservé pour Word',
    '1. Bewaarde DOCX voor Word downloaden',
  ],
  '2. Choose Word-edited DOCX': [
    '2. Choisir le DOCX modifié dans Word',
    '2. In Word bewerkte DOCX kiezen',
  ],
  '3. Inspect imported Word document': [
    '3. Examiner le document Word importé',
    '3. Geïmporteerd Word-document inspecteren',
  ],
  'Selected file:': ['Fichier sélectionné :', 'Geselecteerd bestand:'],
  'modified DOCX package parts;': [
    'parties du conteneur DOCX modifiées ;',
    'gewijzigde DOCX-pakketonderdelen;',
  ],
  'removed. All changes require human review.': [
    'supprimées. Toutes les modifications requièrent une revue humaine.',
    'verwijderd. Alle wijzigingen vereisen menselijke beoordeling.',
  ],
  'Candidate SHA-256:': [
    'Empreinte SHA-256 du candidat :',
    'SHA-256 kandidaat:',
  ],
  'Human full-document review rationale': [
    'Motivation de la revue humaine du document entier',
    'Motivering menselijke beoordeling volledig document',
  ],
  'Retry exact approval': [
    'Réessayer l’autorisation exacte',
    'Exacte goedkeuring herhalen',
  ],
  '4. Save whole-document review': [
    '4. Enregistrer la revue du document entier',
    '4. Beoordeling volledig document opslaan',
  ],
  '5. Commit reviewed Word DOCX': [
    '5. Activer le DOCX Word revu',
    '5. Beoordeelde Word-DOCX activeren',
  ],
  'Reconcile signed commit': [
    'Réconcilier l’activation signée',
    'Ondertekende activering herstellen',
  ],
  'Document-wide approval saved. The candidate has not been activated until the commit succeeds.':
    [
      'Revue du document entier enregistrée. La version candidate reste inactive jusqu’à la confirmation de son activation.',
      'Beoordeling volledig document opgeslagen. De kandidaatversie blijft inactief tot de activering slaagt.',
    ],
  '6. Recheck activated draft': [
    '6. Revérifier la version activée',
    '6. Geactiveerde versie hercontroleren',
  ],
  'No browser Word-like renderer or external office service is implied. This is the real Microsoft Word authoring experience with a signed CaseProof import. Microsoft Word and LibreOffice fidelity must be accepted by practitioners before legal production release.':
    [
      'Aucun rendu Word dans le navigateur ni service bureautique externe n’est impliqué. Il s’agit de rédiger dans Microsoft Word puis d’importer dans CaseProof avec une revue signée. La fidélité de Microsoft Word et LibreOffice doit être validée avant la mise en production juridique.',
      'Geen Word-weergave in de browser of externe kantoordienst. U werkt in Microsoft Word en importeert in CaseProof met een ondertekende beoordeling. De getrouwheid in Microsoft Word en LibreOffice moet vóór juridische productie worden gevalideerd.',
    ],
  'Source-bound candidate prepared. No change has been committed.': [
    'Version candidate liée à la source préparée. Aucune modification activée.',
    'Brongebonden kandidaatversie voorbereid. Geen wijziging geactiveerd.',
  ],
  'Human document review recorded. No new version is yet active.': [
    'Revue humaine enregistrée. Aucune nouvelle version n’est active.',
    'Menselijke documentbeoordeling geregistreerd. Geen nieuwe versie actief.',
  ],
  'Checking and downloading the exact prepared candidate…': [
    'Contrôle et téléchargement du candidat exact préparé…',
    'Exacte voorbereide kandidaat controleren en downloaden…',
  ],
  'Requesting a signed whole-document review receipt…': [
    'Demande d’un reçu signé de revue du document entier…',
    'Ondertekend beoordelingsbewijs volledig document aanvragen…',
  ],
  'Saving and readback-verifying the reviewed new DOCX version…': [
    'Enregistrement et contrôle de la nouvelle version DOCX revue…',
    'Beoordeelde nieuwe DOCX-versie opslaan en teruglezen…',
  ],
  'Reading durable status for the exact request ID…': [
    'Lecture de l’état durable de cette demande exacte…',
    'Duurzame status exact verzoek lezen…',
  ],
  'Unsaved local changes discarded.': [
    'Modifications locales non enregistrées abandonnées.',
    'Niet-opgeslagen lokale wijzigingen verworpen.',
  ],
  'DOCX staged in browser memory. Verify changes before review.': [
    'DOCX préparé en mémoire du navigateur. Vérifiez les modifications avant la revue.',
    'DOCX voorbereid in browsergeheugen. Controleer wijzigingen vóór beoordeling.',
  ],
  'Saving the exact human document-wide approval…': [
    'Enregistrement de la revue humaine exacte du document entier…',
    'Exacte menselijke beoordeling volledig document opslaan…',
  ],
  'Signed whole-document review saved. No edited draft is active.': [
    'Revue signée du document entier enregistrée. Aucun document modifié actif.',
    'Ondertekende beoordeling volledig document opgeslagen. Geen bewerkte versie actief.',
  ],
  'Reading the exact durable DOCX edit status…': [
    'Lecture de l’état durable exact de la modification DOCX…',
    'Exacte duurzame DOCX-bewerkingsstatus lezen…',
  ],
};
export function editorText(locale: 'en' | 'fr' | 'nl', value: string): string {
  const translated = Object.hasOwn(labels, value) ? labels[value] : undefined;
  return locale === 'en' || !translated
    ? value
    : translated[locale === 'fr' ? 0 : 1];
}
