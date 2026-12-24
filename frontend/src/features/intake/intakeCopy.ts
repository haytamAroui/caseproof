import { useLocale } from '../../shared/i18n';

// Feature-local EN/FR/NL copy. Source names, excerpts, hashes and protocol
// identifiers are never translated.
const messages: Record<string, readonly [string, string]> = {
  high: ['élevée', 'hoog'],
  medium: ['moyenne', 'middelmatig'],
  low: ['faible', 'laag'],
  'Suggestion details': [
    'Détails de la suggestion',
    'Details van het voorstel',
  ],
  'Advisory confidence': [
    'Confiance indicative',
    'Indicatieve betrouwbaarheid',
  ],
  'Technical details': ['Détails techniques', 'Technische details'],
  'Rejected files (already preserved originals remain separate)': [
    'Fichiers rejetés (originaux déjà conservés distincts)',
    'Geweigerde bestanden (reeds bewaarde originelen blijven afzonderlijk)',
  ],
  CAPACITY_SOURCE_COUNT: [
    'Nombre de pièces PDF hors limites.',
    'Aantal PDF-stukken buiten de limieten.',
  ],
  CAPACITY_INTAKE_BYTES: [
    'Taille totale du lot supérieure à la limite.',
    'Totale dossiergrootte overschrijdt de limiet.',
  ],
  DUPLICATE_FILENAME: [
    'Chaque original doit avoir un nom unique.',
    'Elk origineel moet een unieke bestandsnaam hebben.',
  ],
  EMPTY_FILE: ['Le fichier est vide.', 'Het bestand is leeg.'],
  OVERSIZED_FILE: [
    'Le fichier dépasse la limite de taille.',
    'Het bestand overschrijdt de maximale grootte.',
  ],
  FILENAME_INVALID: [
    'Nom de fichier non pris en charge.',
    'Bestandsnaam wordt niet ondersteund.',
  ],
  MEDIA_TYPE_MISMATCH: [
    'Extension de fichier incorrecte.',
    'Onjuiste bestandsextensie.',
  ],
  CORRUPT_OR_UNREADABLE: [
    'Le contenu du fichier est corrompu ou illisible.',
    'De bestandsinhoud is beschadigd of onleesbaar.',
  ],
  DIGEST_MISMATCH: [
    'Empreinte du fichier non concordante.',
    'Bestandshash komt niet overeen.',
  ],
  'File validation or preservation failed.': [
    'Le fichier n’a pas passé la validation ou la conservation.',
    'Validatie of bewaring van het bestand is mislukt.',
  ],
  'Reconcile the uncertain rights update before changing sources.': [
    'Réconciliez la mise à jour des droits au résultat incertain avant de changer de source.',
    'Reconcilieer de onzekere rechtenwijziging voordat u van bron wisselt.',
  ],
  'Reconcile the uncertain rights update before submitting different contents.':
    [
      'Réconciliez la mise à jour des droits au résultat incertain avant de soumettre un autre contenu.',
      'Reconcilieer de onzekere rechtenwijziging voordat u andere inhoud indient.',
    ],
  'This matter link is invalid.': [
    'Le lien vers ce dossier est invalide.',
    'Deze dossierlink is ongeldig.',
  ],
  'Back to sources': ['Retour aux pièces', 'Terug naar de stukken'],
  'Confirm inventory': ['Confirmer le bordereau', 'Inventaris bevestigen'],
  'Refresh inventory': ['Actualiser le bordereau', 'Inventaris vernieuwen'],
  'Reading inventory and current revision…': [
    'Lecture du bordereau et de la révision actuelle…',
    'Inventaris en huidige revisie lezen…',
  ],
  'Inventory is unavailable. No cached confirmation can be submitted.': [
    'Le bordereau est indisponible. Aucune confirmation en cache ne peut être envoyée.',
    'De inventaris is niet beschikbaar. Een bevestiging uit de cache kan niet worden verzonden.',
  ],
  'Preserve all originals before confirming inventory.': [
    'Conservez tous les originaux avant de confirmer le bordereau.',
    'Bewaar alle originelen voordat u de inventaris bevestigt.',
  ],
  'Add or discard the unfinished page mapping or inventory exception first.': [
    'Ajoutez ou abandonnez d’abord la pagination ou l’exception de bordereau en cours.',
    'Voeg eerst de onvoltooide paginakoppeling of inventarisuitzondering toe, of verwijder die.',
  ],
  'Save or reconcile the inventory changes before starting a check.': [
    'Enregistrez ou réconciliez les modifications du bordereau avant de lancer un contrôle.',
    'Sla de inventariswijzigingen op of reconcilieer ze voordat u een controle start.',
  ],
  'Check could not be opened. Refresh preserved reports before starting another check.':
    [
      'Le contrôle n’a pas pu être ouvert. Actualisez les rapports conservés avant de relancer un contrôle.',
      'De controle kon niet worden geopend. Vernieuw de bewaarde rapporten voordat u opnieuw controleert.',
    ],
  'Reconcile the previous confirmation before changing its contents. Refresh inventory to load the current server revision.':
    [
      'Réconciliez la confirmation précédente avant d’en modifier le contenu. Actualisez le bordereau pour consulter la révision actuelle.',
      'Reconcilieer de vorige bevestiging voordat u de inhoud wijzigt. Vernieuw de inventaris om de huidige revisie te laden.',
    ],
  'Saving confirmation…': [
    'Enregistrement de la confirmation…',
    'Bevestiging opslaan…',
  ],
  'Inventory confirmation saved and freshly read back. Unbound exhibits and uncertain page mappings remain unresolved.':
    [
      'Confirmation du bordereau enregistrée et relue. Les pièces non associées et les paginations incertaines restent non résolues.',
      'Inventarisbevestiging opgeslagen en opnieuw gelezen. Niet-gekoppelde stukken en onzekere paginakoppelingen blijven onopgelost.',
    ],
  'The confirmation failed validation. Correct the entries or page mappings before saving again.':
    [
      'La confirmation n’a pas passé la validation. Corrigez les entrées ou les paginations avant de réessayer.',
      'De bevestiging is niet gevalideerd. Corrigeer de vermeldingen of paginakoppelingen voordat u opnieuw opslaat.',
    ],
  'Confirmation was rejected, stale or has an unknown outcome. Reconcile the unchanged confirmation, or refresh inventory to inspect the current revision.':
    [
      'La confirmation a été rejetée, est obsolète ou son résultat est inconnu. Réconciliez la même confirmation ou actualisez le bordereau pour examiner la révision actuelle.',
      'De bevestiging is geweigerd, verouderd of heeft een onbekende uitkomst. Reconcilieer de ongewijzigde bevestiging of vernieuw de inventaris.',
    ],
  'Inventory summary': ['Résumé du bordereau', 'Inventarisoverzicht'],
  exhibits: ['pièces', 'stukken'],
  pages: ['pages', 'pagina’s'],
  'suggested (unconfirmed)': [
    'suggérées (non confirmées)',
    'voorgesteld (niet bevestigd)',
  ],
  issues: ['points à vérifier', 'aandachtspunten'],
  Confirmed: ['Confirmé', 'Bevestigd'],
  Unconfirmed: ['Non confirmé', 'Niet bevestigd'],
  'Entries are candidates detected in the preserved inventory. Bind each exhibit explicitly. A completeness declaration describes the inventory, not claim support, source authenticity or complete OCR.':
    [
      'Les entrées sont des pièces candidates détectées dans le bordereau conservé. Associez chaque pièce explicitement. La déclaration d’exhaustivité concerne le bordereau, non le bien-fondé des affirmations, l’authenticité des sources ou l’exhaustivité de l’OCR.',
      'De vermeldingen zijn kandidaat-stukken uit de bewaarde inventaris. Koppel elk stuk expliciet. De volledigheidsverklaring gaat over de inventaris, niet over ondersteuning van beweringen, authenticiteit van bronnen of volledige OCR.',
    ],
  'Inventory matching anomalies': [
    'Anomalies de rapprochement',
    'Afwijkingen bij koppeling',
  ],
  'Detected intake anomalies (advisory)': [
    'Anomalies détectées à l’import (indicatif)',
    'Gedetecteerde invoerafwijkingen (indicatief)',
  ],
  'Missing exhibits:': ['Pièces manquantes :', 'Ontbrekende stukken:'],
  'Duplicate PDF content (same SHA-256):': [
    'Contenu PDF en double (SHA-256 identique) :',
    'Dubbele PDF-inhoud (dezelfde SHA-256):',
  ],
  'Duplicate inventory entries:': [
    'Entrées en double dans le bordereau :',
    'Dubbele inventarisvermeldingen:',
  ],
  'Unexpected uploaded PDFs:': [
    'PDF importés non prévus :',
    'Onverwachte geüploade PDF’s:',
  ],
  'No supported Stuk/Pièce identities were detected. This is not proof that the inventory is complete; unsupported English Exhibit labels require human review.':
    [
      'Aucune référence Stuk/Pièce prise en charge n’a été détectée. Cela ne prouve pas l’exhaustivité du bordereau ; les références anglaises Exhibit non prises en charge exigent une revue humaine.',
      'Er zijn geen ondersteunde Stuk/Pièce-identiteiten gevonden. Dit bewijst niet dat de inventaris volledig is; niet-ondersteunde Engelse Exhibit-vermeldingen vereisen menselijke beoordeling.',
    ],
  'Search exhibits': ['Rechercher des pièces', 'Stukken zoeken'],
  'Search exhibit or filename…': [
    'Rechercher une pièce ou un nom de fichier…',
    'Zoek stuk of bestandsnaam…',
  ],
  Exhibit: ['Pièce', 'Stuk'],
  'Preserved original': ['Original conservé', 'Bewaard origineel'],
  Status: ['État', 'Status'],
  Mappings: ['Paginations', 'Paginakoppelingen'],
  Edit: ['Modifier', 'Bewerken'],
  Editing: ['En cours', 'In bewerking'],
  'Ambiguous (multiple)': [
    'Ambigu (plusieurs candidats)',
    'Dubbelzinnig (meerdere kandidaten)',
  ],
  'Missing source': ['Source manquante', 'Bron ontbreekt'],
  'Suggested (unconfirmed)': [
    'Suggéré (non confirmé)',
    'Voorgesteld (niet bevestigd)',
  ],
  'Bound (unconfirmed)': [
    'Associé (non confirmé)',
    'Gekoppeld (niet bevestigd)',
  ],
  Unbound: ['Non associé', 'Niet gekoppeld'],
  'Candidate binding': ['Association candidate', 'Kandidaatkoppeling'],
  'Inventory detector misses and unsupported notation': [
    'Références non détectées et notations non prises en charge',
    'Niet-gedetecteerde verwijzingen en niet-ondersteunde notaties',
  ],
  'Record exact text visible in the preserved inventory and your reason for review. This note is not a verified exhibit identity. Reconcile by correcting the inventory in a new preserved bundle.':
    [
      'Consignez le texte exact du bordereau conservé et le motif de revue. Cette note n’est pas une identité de pièce vérifiée. Réconciliez en corrigeant le bordereau dans un nouveau lot conservé.',
      'Leg de exacte tekst uit de bewaarde inventaris en uw beoordelingsreden vast. Deze notitie is geen geverifieerde stukidentiteit. Reconcilieer door de inventaris in een nieuw bewaard dossier te corrigeren.',
    ],
  '(review needed)': ['(revue nécessaire)', '(beoordeling nodig)'],
  'Remove exception': ['Supprimer l’exception', 'Uitzondering verwijderen'],
  'Exception type': ['Type d’exception', 'Type uitzondering'],
  'Inventory reference missed by detector': [
    'Référence non détectée dans le bordereau',
    'Niet-gedetecteerde inventarisverwijzing',
  ],
  'Unsupported inventory notation': [
    'Notation non prise en charge',
    'Niet-ondersteunde inventarisnotatie',
  ],
  'Exact inventory excerpt': [
    'Extrait exact du bordereau',
    'Exact inventarisfragment',
  ],
  'Reason for human review': [
    'Motif de la revue humaine',
    'Reden voor menselijke beoordeling',
  ],
  'Provide an exact excerpt of at least three characters, a review reason of at least five characters and no duplicate exception.':
    [
      'Indiquez un extrait exact de trois caractères au minimum et un motif d’au moins cinq caractères, sans doublon.',
      'Geef een exact fragment van minstens drie tekens en een reden van minstens vijf tekens, zonder dubbele uitzondering.',
    ],
  'Exception recorded locally; save confirmation to preserve it. Completeness is blocked.':
    [
      'Exception consignée localement ; enregistrez la confirmation pour la conserver. L’exhaustivité ne peut pas être déclarée.',
      'Uitzondering lokaal vastgelegd; sla de bevestiging op om deze te bewaren. Een volledigheidsverklaring is geblokkeerd.',
    ],
  'Add review-needed exception': [
    'Ajouter une exception à examiner',
    'Uitzondering voor beoordeling toevoegen',
  ],
  'Discard unfinished exception': [
    'Abandonner l’exception en cours',
    'Onvoltooide uitzondering verwijderen',
  ],
  'I reviewed the inventory and declare it complete for this preserved bundle. Pending review exceptions block this declaration.':
    [
      'J’ai examiné le bordereau et le déclare complet pour ce lot conservé. Les exceptions à examiner empêchent cette déclaration.',
      'Ik heb de inventaris beoordeeld en verklaar deze volledig voor dit bewaarde dossier. Openstaande uitzonderingen verhinderen deze verklaring.',
    ],
  'Reconcile confirmation': [
    'Réconcilier la confirmation',
    'Bevestiging reconciliëren',
  ],
  'Save inventory confirmation': [
    'Enregistrer la confirmation du bordereau',
    'Inventarisbevestiging opslaan',
  ],
  'Run explicit check': ['Lancer le contrôle', 'Controle starten'],
  'Suggested match (unconfirmed):': [
    'Association suggérée (non confirmée) :',
    'Voorgestelde koppeling (niet bevestigd):',
  ],
  'Apply suggested binding': [
    'Appliquer l’association suggérée',
    'Voorgestelde koppeling toepassen',
  ],
  'Preserved exhibit': ['Pièce conservée', 'Bewaard stuk'],
  'No source supplied (missing or unavailable)': [
    'Aucune source fournie (manquante ou indisponible)',
    'Geen bron verstrekt (ontbreekt of is niet beschikbaar)',
  ],
  'Start PDF page (optional)': [
    'Première page PDF (facultatif)',
    'Beginpagina PDF (optioneel)',
  ],
  'End PDF page (optional)': [
    'Dernière page PDF (facultatif)',
    'Eindpagina PDF (optioneel)',
  ],
  'This exhibit spans': ['Cette pièce s’étend sur', 'Dit stuk omvat'],
  'ordered PDF parts. Every printed/bundle mapping must select its PDF part.': [
    'parties PDF ordonnées. Chaque pagination imprimée/de dossier doit désigner sa partie PDF.',
    'geordende PDF-delen. Elke gedrukte/dossierpaginakoppeling moet het PDF-deel aangeven.',
  ],
  Part: ['Partie', 'Deel'],
  'Start page': ['Première page', 'Beginpagina'],
  'End page': ['Dernière page', 'Eindpagina'],
  'Remove part': ['Supprimer la partie', 'Deel verwijderen'],
  'Multiple candidate source bindings: identity remains ambiguous until alternatives are resolved.':
    [
      'Plusieurs associations candidates : l’identification reste ambiguë jusqu’à résolution des alternatives.',
      'Meerdere kandidaat-bronkoppelingen: de identiteit blijft dubbelzinnig totdat de alternatieven zijn opgelost.',
    ],
  'No preserved exhibit is bound; source identity is unresolved.': [
    'Aucune pièce conservée n’est associée ; l’identification de la source reste non résolue.',
    'Geen bewaard stuk is gekoppeld; de bronidentiteit blijft onopgelost.',
  ],
  'Selected source awaiting durable reviewer confirmation. Selection alone does not verify identity.':
    [
      'Source sélectionnée en attente de confirmation durable par le réviseur. La sélection seule ne vérifie pas l’identité.',
      'De geselecteerde bron wacht op duurzame bevestiging door de beoordelaar. Selectie alleen verifieert de identiteit niet.',
    ],
  'Add PDF part': ['Ajouter une partie PDF', 'PDF-deel toevoegen'],
  'Add alternative source binding': [
    'Ajouter une autre association de source',
    'Alternatieve bronkoppeling toevoegen',
  ],
  'Remove alternative binding for': [
    'Supprimer l’association alternative pour',
    'Alternatieve koppeling verwijderen voor',
  ],
  'Use a unique literal numeric or canonical Roman label, an existing PDF page and a rationale of at least three characters.':
    [
      'Utilisez une étiquette littérale numérique ou romaine canonique unique, une page PDF existante et une justification d’au moins trois caractères.',
      'Gebruik een uniek letterlijk numeriek of canoniek Romeins paginalabel, een bestaande PDF-pagina en een motivering van minimaal drie tekens.',
    ],
  'Printed / bundle page mappings': [
    'Paginations imprimées / de dossier',
    'Gedrukte / dossierpaginakoppelingen',
  ],
  'Physical PDF pages are separate. Add only mappings you inspected; no offset is inferred.':
    [
      'Les pages physiques PDF sont distinctes. N’ajoutez que des correspondances examinées ; aucun décalage n’est déduit.',
      'Fysieke PDF-pagina’s staan los hiervan. Voeg alleen geïnspecteerde koppelingen toe; er wordt geen verschuiving afgeleid.',
    ],
  'Remove mapping': ['Supprimer la pagination', 'Paginakoppeling verwijderen'],
  'Exhibit PDF part': ['Partie PDF de la pièce', 'PDF-deel van het stuk'],
  'Page space': ['Type de pagination', 'Paginanummering'],
  Printed: ['Imprimée', 'Gedrukt'],
  Bundle: ['Dossier', 'Dossier'],
  'Page label': ['Étiquette de page', 'Paginalabel'],
  'Physical PDF page': ['Page physique PDF', 'Fysieke PDF-pagina'],
  'Mapping rationale': [
    'Justification de la pagination',
    'Motivering paginakoppeling',
  ],
  'Add inspected mapping': [
    'Ajouter la pagination examinée',
    'Geïnspecteerde koppeling toevoegen',
  ],
  'Discard unfinished mapping': [
    'Abandonner la pagination en cours',
    'Onvoltooide koppeling verwijderen',
  ],
  'Could not compare the selected files. The earlier selection was kept.': [
    'Impossible de comparer les fichiers sélectionnés. La sélection précédente a été conservée.',
    'De geselecteerde bestanden konden niet worden vergeleken. De eerdere selectie is behouden.',
  ],
  'Choose a DOCX draft before preserving originals.': [
    'Choisissez un projet DOCX avant de conserver les originaux.',
    'Kies een DOCX-concept voordat u de originelen bewaart.',
  ],
  'Choose a UTF-8 inventory before preserving originals.': [
    'Choisissez un bordereau UTF-8 avant de conserver les originaux.',
    'Kies een UTF-8-inventaris voordat u de originelen bewaart.',
  ],
  'No completed intake receipt was received. One or more files failed fail-closed intake validation; replace the rejected file(s) while keeping valid files selected.':
    [
      'Aucun accusé de réception complet n’a été reçu. Un ou plusieurs fichiers ont échoué à la validation ; remplacez les fichiers rejetés en conservant les fichiers valides.',
      'Geen volledig invoerbewijs ontvangen. Een of meer bestanden zijn niet gevalideerd; vervang de geweigerde bestanden en behoud de geldige bestanden.',
    ],
  'File failed content checks. Replace it and retry.': [
    'Le contenu du fichier n’a pas passé les contrôles. Remplacez-le puis réessayez.',
    'Het bestand doorstond de inhoudscontrole niet. Vervang het en probeer opnieuw.',
  ],
  'Registering source manifest and checking prior readback…': [
    'Enregistrement du manifeste et contrôle des originaux déjà relus…',
    'Bronmanifest registreren en eerdere teruglezing controleren…',
  ],
  'Verified readback': ['Relecture vérifiée', 'Teruglezing geverifieerd'],
  'Waiting for processing rights': [
    'En attente des droits de traitement',
    'Wachten op verwerkingsrechten',
  ],
  'Uploading and verifying…': [
    'Transfert et vérification…',
    'Uploaden en verifiëren…',
  ],
  'File content changed after manifest registration.': [
    'Le contenu du fichier a changé après l’enregistrement du manifeste.',
    'De bestandsinhoud is gewijzigd na registratie van het manifest.',
  ],
  'Processing rights required': [
    'Droits de traitement requis',
    'Verwerkingsrechten vereist',
  ],
  'Validation failed': ['Échec de la validation', 'Validatie mislukt'],
  'Re-register the same originals to refresh the manifest proof, then retry.': [
    'Réenregistrez les mêmes originaux pour actualiser la preuve du manifeste, puis réessayez.',
    'Registreer dezelfde originelen opnieuw om het manifestbewijs te vernieuwen en probeer opnieuw.',
  ],
  'Upload interrupted or rejected; retry to reconcile': [
    'Transfert interrompu ou rejeté ; réessayez pour réconcilier',
    'Upload onderbroken of geweigerd; probeer opnieuw om te reconciliëren',
  ],
  'Originals are reserved. Record processing and export rights for each registered source below, then submit again to preserve bytes and verify signed readback.':
    [
      'Les originaux sont réservés. Consignez les droits de traitement et d’export de chaque source enregistrée, puis renvoyez pour conserver les octets et vérifier la relecture signée.',
      'De originelen zijn gereserveerd. Leg verwerkings- en exportrechten voor elke geregistreerde bron vast en dien opnieuw in om de bytes te bewaren en de ondertekende teruglezing te verifiëren.',
    ],
  'No completed intake receipt was received. Verified files remain preserved; retry unverified uploads or replace rejected file(s).':
    [
      'Aucun accusé de réception complet n’a été reçu. Les fichiers vérifiés restent conservés ; relancez les transferts non vérifiés ou remplacez les fichiers rejetés.',
      'Geen volledig invoerbewijs ontvangen. Geverifieerde bestanden blijven bewaard; probeer niet-geverifieerde uploads opnieuw of vervang geweigerde bestanden.',
    ],
  'Checking the saved originals again. No files are being uploaded.': [
    'Nouveau contrôle des originaux enregistrés. Aucun fichier n’est transféré.',
    'De bewaarde originelen worden opnieuw gecontroleerd. Er worden geen bestanden geüpload.',
  ],
  'Original preservation acknowledged by the backend.': [
    'Conservation des originaux confirmée par le serveur.',
    'Bewaring van originelen bevestigd door de server.',
  ],
  'No completed intake receipt was received. All file receipts were received, but the final check is temporarily unavailable. The bundle is not verified.':
    [
      'Aucun accusé de réception complet n’a été reçu. Tous les reçus de fichiers sont disponibles mais le contrôle final est temporairement indisponible. Le lot n’est pas vérifié.',
      'Geen volledig invoerbewijs ontvangen. Alle bestandsbewijzen zijn ontvangen, maar de eindcontrole is tijdelijk niet beschikbaar. Het dossier is niet geverifieerd.',
    ],
  'Transfer stopped. Already-verified files remain preserved. Refresh or resubmit to reconcile remaining originals.':
    [
      'Transfert arrêté. Les fichiers déjà vérifiés restent conservés. Actualisez ou renvoyez pour réconcilier les autres originaux.',
      'Overdracht gestopt. Reeds geverifieerde bestanden blijven bewaard. Vernieuw of dien opnieuw in om de overige originelen te reconciliëren.',
    ],
  'No completed intake receipt was received. Check file names, formats and limits. If transfer was interrupted, resubmit to reconcile remaining originals.':
    [
      'Aucun accusé de réception complet n’a été reçu. Vérifiez les noms, formats et limites. Si le transfert a été interrompu, renvoyez pour réconcilier les autres originaux.',
      'Geen volledig invoerbewijs ontvangen. Controleer bestandsnamen, formaten en limieten. Dien opnieuw in na een onderbreking om de overige originelen te reconciliëren.',
    ],
  'Development mode sends original document bytes over HTTPS to configured Supabase services (not offline, not zero-egress). Do not upload confidential client files without approved processing rights.':
    [
      'Le mode de développement transmet les originaux par HTTPS aux services Supabase configurés (ni hors ligne ni sans transfert). N’importez aucun fichier client confidentiel sans droits de traitement approuvés.',
      'De ontwikkelmodus verstuurt originele documenten via HTTPS naar de geconfigureerde Supabase-diensten (niet offline en niet zonder gegevensoverdracht). Upload geen vertrouwelijke cliëntbestanden zonder goedgekeurde verwerkingsrechten.',
    ],
  'Reading current source state…': [
    'Lecture de l’état actuel des sources…',
    'Huidige bronstatus lezen…',
  ],
  'The previous receipt is historical. Current authorization and source availability could not be refreshed; do not treat it as current proof.':
    [
      'Le reçu précédent est historique. Les droits actuels et la disponibilité des sources n’ont pas pu être actualisés ; ce reçu n’est pas une preuve actuelle.',
      'Het eerdere bewijs is historisch. De huidige rechten en bronbeschikbaarheid konden niet worden vernieuwd; beschouw het niet als actueel bewijs.',
    ],
  'Current intake could not be read. Reconnect if needed, then refresh. To recover an interrupted transfer, reselect the exact originals; registration and readback reconcile their immutable identity.':
    [
      'L’import actuel n’a pas pu être lu. Reconnectez-vous si nécessaire, puis actualisez. Après un transfert interrompu, resélectionnez les originaux exacts ; l’enregistrement et la relecture réconcilient leur identité immuable.',
      'De huidige invoer kon niet worden gelezen. Maak indien nodig opnieuw verbinding en vernieuw. Selecteer na een onderbroken overdracht de exacte originelen; registratie en teruglezing reconciliëren hun onveranderlijke identiteit.',
    ],
  'Duplicate exhibit content detected (identical SHA-256 across multiple uploaded PDFs):':
    [
      'Contenu de pièces en double détecté (SHA-256 identique dans plusieurs PDF importés) :',
      'Dubbele stukinhoud gedetecteerd (identieke SHA-256 in meerdere PDF’s):',
    ],
  'All originals passed fresh authorized hash readback. Processing and inventory confirmation remain separate.':
    [
      'Tous les originaux ont passé une nouvelle relecture autorisée avec vérification d’empreinte. Le traitement et la confirmation du bordereau restent distincts.',
      'Alle originelen doorstonden een nieuwe geautoriseerde hash-teruglezing. Verwerking en inventarisbevestiging blijven afzonderlijk.',
    ],
  'DOCX draft': ['Projet DOCX', 'DOCX-concept'],
  'UTF-8 inventory': ['Bordereau UTF-8', 'UTF-8-inventaris'],
  'Clear PDF queue': ['Vider la file PDF', 'PDF-wachtrij wissen'],
  'Registered original status': [
    'État des originaux enregistrés',
    'Status van geregistreerde originelen',
  ],
  'Selected originals': ['Originaux sélectionnés', 'Geselecteerde originelen'],
  'Filter registered originals': [
    'Filtrer les originaux enregistrés',
    'Geregistreerde originelen filteren',
  ],
  'Filter originals…': ['Filtrer les originaux…', 'Originelen filteren…'],
  'Upload progress': ['Progression du transfert', 'Uploadvoortgang'],
  Filename: ['Nom du fichier', 'Bestandsnaam'],
  Role: ['Rôle', 'Rol'],
  Pages: ['Pages', 'Pagina’s'],
  Readback: ['Relecture', 'Teruglezing'],
  Processing: ['Traitement', 'Verwerking'],
  Transfer: ['Transfert', 'Overdracht'],
  Provenance: ['Provenance', 'Herkomst'],
  Rights: ['Droits', 'Rechten'],
  'Selected original': ['Original sélectionné', 'Geselecteerd origineel'],
  'Local selection (unregistered)': [
    'Sélection locale (non enregistrée)',
    'Lokale selectie (niet geregistreerd)',
  ],
  'Some pages still require OCR review.': [
    'Certaines pages nécessitent encore une revue OCR.',
    'Sommige pagina’s vereisen nog OCR-beoordeling.',
  ],
  'Processing has not been established.': [
    'Le traitement n’est pas établi.',
    'Verwerking is niet vastgesteld.',
  ],
  'Historical only': ['Historique uniquement', 'Alleen historisch'],
  'Not registered': ['Non enregistré', 'Niet geregistreerd'],
  'Not established': ['Non établi', 'Niet vastgesteld'],
  Remove: ['Supprimer', 'Verwijderen'],
  Version: ['Version', 'Versie'],
  'Next action': ['Action suivante', 'Volgende stap'],
  'Rejected intake files': [
    'Fichiers rejetés à l’import',
    'Geweigerde invoerbestanden',
  ],
  'Files rejected during preflight (no originals written)': [
    'Fichiers rejetés avant import (aucun original écrit)',
    'Bestanden geweigerd tijdens voorcontrole (geen originelen geschreven)',
  ],
  'Valid files passed preflight and can be kept as selected:': [
    'Les fichiers valides ont passé la prévalidation et peuvent rester sélectionnés :',
    'Geldige bestanden doorstonden de voorcontrole en kunnen geselecteerd blijven:',
  ],
  Filter: ['Filtrer', 'Filteren'],
  Draft: ['Projet', 'Concept'],
  Inventory: ['Bordereau', 'Inventaris'],
  Queued: ['En attente', 'In wachtrij'],
  'Hashing…': ['Calcul d’empreinte…', 'Hash berekenen…'],
  Ready: ['Prêt', 'Gereed'],
  verified: ['vérifiée', 'geverifieerd'],
  unknown: ['inconnue', 'onbekend'],
  integrity_mismatch: ['Empreinte non concordante', 'Integriteitsverschil'],
  'Source status list': ['Liste des états des sources', 'Bronstatuslijst'],
  text_extracted: ['Texte extrait', 'Tekst geëxtraheerd'],
  preserved: ['conservé', 'bewaard'],
  partial: ['partiel', 'gedeeltelijk'],
  unavailable: ['indisponible', 'niet beschikbaar'],
  pending: ['en attente', 'in wachtrij'],
  hashing: ['calcul d’empreinte', 'hash wordt berekend'],
  ready: ['prêt', 'gereed'],
  uploading: ['transfert', 'uploaden'],
  rights_required: ['droits requis', 'rechten vereist'],
  failed: ['échec', 'mislukt'],
  printed: ['imprimée', 'gedrukt'],
  bundle: ['dossier', 'dossier'],
  detector_miss: ['Référence non détectée', 'Niet-gedetecteerde verwijzing'],
  unsupported_notation: [
    'Notation non prise en charge',
    'Niet-ondersteunde notatie',
  ],
  'Capacity & processing details': [
    'Capacité et détails du traitement',
    'Capaciteit en verwerkingsdetails',
  ],
  'Selected:': ['Sélectionnés :', 'Geselecteerd:'],
  'PDF exhibit(s)': ['pièce(s) PDF', 'PDF-stuk(ken)'],
  'bytes combined': ['octets au total', 'bytes in totaal'],
  'Active exhibit': ['Pièce active', 'Actief stuk'],
  binding: ['association', 'koppeling'],
  bindings: ['associations', 'koppelingen'],
  All: ['Toutes', 'Alle'],
  Issues: ['À vérifier', 'Aandachtspunten'],
  Suggested: ['Suggérées', 'Voorgesteld'],
  'Multi-PDF': ['PDF multiples', 'Meerdere PDF’s'],
  'PDF parts': ['parties PDF', 'PDF-delen'],
  'Different contents use the same filename: {names}. The earlier selection was kept. Remove it explicitly before adding the replacement.':
    [
      'Des contenus différents portent le même nom : {names}. La sélection précédente a été conservée. Supprimez-la explicitement avant d’ajouter le remplacement.',
      'Verschillende bestanden hebben dezelfde naam: {names}. De eerdere selectie is behouden. Verwijder deze expliciet voordat u het vervangende bestand toevoegt.',
    ],
  'Choose between {min} and {max} PDF exhibits before preserving originals.': [
    'Choisissez entre {min} et {max} pièces PDF avant de conserver les originaux.',
    'Kies tussen {min} en {max} PDF-stukken voordat u de originelen bewaart.',
  ],
  'Hashing {count} selected original(s) for manifest registration…': [
    'Calcul de l’empreinte de {count} original(aux) sélectionné(s) pour le manifeste…',
    'Hashes van {count} geselecteerde originelen berekenen voor het manifest…',
  ],
  'Checking {filename} before registration…': [
    'Contrôle de {filename} avant enregistrement…',
    '{filename} controleren voor registratie…',
  ],
  'Preserving originals ({done} of {total} verified)…': [
    'Conservation des originaux ({done} sur {total} vérifiés)…',
    'Originelen bewaren ({done} van {total} geverifieerd)…',
  ],
  'Verified ({count} p.)': [
    'Vérifié ({count} p.)',
    'Geverifieerd ({count} p.)',
  ],
  'PDF exhibits ({min}–{max} files)': [
    'Pièces PDF ({min}–{max} fichiers)',
    'PDF-stukken ({min}–{max} bestanden)',
  ],
  'Accepts one DOCX draft, one UTF-8 text inventory and {min}–{max} PDF exhibits (including scans). Maximum {file} MiB per file, {bytes} bytes combined, {pages} physical pages per PDF and {total} total dossier pages. Inventory: {inventory} MiB and {identities} distinct Stuk/Pièce identities. Preservation uploads each file individually with readback verification; it does not confirm inventory or verify claims. The isolated OCR worker does not restrict API or browser network paths.':
    [
      'Accepte un projet DOCX, un bordereau texte UTF-8 et {min}–{max} pièces PDF (scans inclus). Maximum {file} Mio par fichier, {bytes} octets au total, {pages} pages physiques par PDF et {total} pages par dossier. Bordereau : {inventory} Mio et {identities} références distinctes Stuk/Pièce. Chaque fichier est conservé individuellement avec vérification de relecture ; cela ne confirme pas le bordereau ni les affirmations. L’OCR isolé ne limite pas les communications réseau de l’API ou du navigateur.',
      'Accepteert één DOCX-concept, één UTF-8-tekstinventaris en {min}–{max} PDF-stukken (inclusief scans). Maximaal {file} MiB per bestand, {bytes} bytes totaal, {pages} fysieke pagina’s per PDF en {total} dossierpagina’s. Inventaris: {inventory} MiB en {identities} afzonderlijke Stuk/Pièce-identiteiten. Elk bestand wordt afzonderlijk bewaard en teruggelezen; dat bevestigt de inventaris of beweringen niet. De geïsoleerde OCR-worker beperkt het netwerkverkeer van API of browser niet.',
    ],
  'Selected: {count} / {max} PDF exhibit(s) · {bytes} / {limit} bytes combined':
    [
      'Sélection : {count} / {max} pièce(s) PDF · {bytes} / {limit} octets au total',
      'Geselecteerd: {count} / {max} PDF-stuk(ken) · {bytes} / {limit} bytes in totaal',
    ],
  '{count} originals preserved': [
    '{count} originaux conservés',
    '{count} originelen bewaard',
  ],
  'Total PDF pages: {count} / {max}': [
    'Total des pages PDF : {count} / {max}',
    'Totaal PDF-pagina’s: {count} / {max}',
  ],
  'Selected: {count} / {max} PDFs · {bytes}': [
    'Sélection : {count} / {max} PDF · {bytes}',
    'Geselecteerd: {count} / {max} PDF’s · {bytes}',
  ],
  'Upload progress ({done} / {total})': [
    'Progression du transfert ({done} / {total})',
    'Uploadvoortgang ({done} / {total})',
  ],
  'PDF parts for {label} {number}': [
    'Parties PDF pour {label} {number}',
    'PDF-delen voor {label} {number}',
  ],
  '4 or iv': ['4 ou iv', '4 of iv'],
  'candidate binding': ['association candidate', 'kandidaatkoppeling'],
  draft: ['projet', 'concept'],
  inventory: ['bordereau', 'inventaris'],
  exhibit: ['pièce', 'stuk'],
  'integrity mismatch': ['Empreinte non concordante', 'Integriteitsverschil'],
};

const englishLabels: Record<string, string> = {
  integrity_mismatch: 'integrity mismatch',
  text_extracted: 'text extracted',
  rights_required: 'processing rights required',
  detector_miss: 'detector miss',
  unsupported_notation: 'unsupported notation',
};

export function useIntakeCopy() {
  const { locale } = useLocale();
  return (key: string, values: Record<string, string | number> = {}) => {
    const text =
      locale === 'en'
        ? (englishLabels[key] ?? key)
        : (messages[key]?.[locale === 'fr' ? 0 : 1] ?? key);
    return text.replace(/\{([a-z]+)\}/g, (original, name: string) =>
      Object.hasOwn(values, name) ? String(values[name]) : original,
    );
  };
}
