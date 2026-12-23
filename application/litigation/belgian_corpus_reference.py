"""Bilingual FR/NL offline Belgian legal corpus reference fixture (PR #291).

Covers:
- Civil Code Book 5 (Obligations): 10 FR + 10 NL
- Civil Code Book 8 (Evidence): 9 FR + 9 NL
- Judicial Code: 10 FR + 10 NL
- Optional practitioner-selected Economic Law Code (WER/CDE): 2 FR + 2 NL

IMPORTANT: These article texts are concise offline verification fixtures summarizing
key provisions for deterministic testing and pipeline validation — NOT authoritative
Justel/Moniteur belge publications. Production or legal reliance requires replacing
these captures with verified official Justel/Moniteur belge files via
`scripts/ingest_belgian_legal_corpus.py ingest`.
"""
from __future__ import annotations

from dataclasses import replace
from pathlib import Path

from application.litigation.belgian_corpus_pipeline import (
    AmendmentRecord,
    BelgianSourceBundle,
    IngestionPipelineResult,
    ingest_belgian_sources_to_pack,
)

_NOTICE = (
    "OFFLINE VERIFICATION FIXTURE (not an official Justel or Moniteur belge capture). "
    "Replace with verified publisher captures via ingest_belgian_legal_corpus.py before legal reliance."
)

_BOOK5_FR = """Art. 5.69. Force obligatoire. Le contrat valablement formé tient lieu de loi à ceux qui l'ont fait. Il ne peut être révoqué que de leur consentement mutuel ou pour les causes que la loi autorise.

Art. 5.70. Nullité relative et absolue. La nullité sanctionne la violation d'une règle impérative ou d'ordre public. Elle doit être invoquée en temps utile devant le juge compétent.

Art. 5.71. Bonne foi. Le contrat s'exécute de bonne foi. Les parties s'abstiennent de tout abus de droit dans l'exercice des prérogatives contractuelles.

Art. 5.73. Effets entre parties. Le contrat oblige non seulement à ce qui y est exprimé, mais encore à toutes les suites que la loi, l'usage ou l'équité donnent à l'obligation d'après sa nature.

Art. 5.83. Inexécution et mise en demeure. Sauf dispense légale ou conventionnelle, les sanctions de l'inexécution imputable supposent une mise en demeure préalable du débiteur.

Art. 5.90. Résolution pour inexécution. Le créancier peut résoudre le contrat lorsque l'inexécution du débiteur est suffisamment grave. Sauf urgence ou dispense légale, la résolution suppose une mise en demeure préalable accordant un délai raisonnable pour s'exécuter.

Art. 5.97. Exception d'inexécution. Dans un contrat synallagmatique, une partie peut suspendre l'exécution de sa propre obligation lorsque l'autre partie n'exécute pas la sienne et que la suspension est proportionnée.

Art. 5.226. Exécution forcée en nature. Le créancier a droit à l'exécution en nature de l'obligation, sauf si elle est impossible ou si le coût en est manifestement déraisonnable.

Art. 5.234. Clause indemnitaire. Les parties peuvent convenir à l'avance d'une indemnité forfaitaire en cas d'inexécution imputable. Le juge réduit la clause manifestement déraisonnable.

Art. 5.239. Réparation du dommage. La réparation intégrale couvre la perte subie et le gain manqué qui constituent la suite directe et prévisible de l'inexécution imputable.
"""

_BOOK5_NL = """Artikel 5.69. Verbindende kracht. Een geldig tot stand gekomen overeenkomst strekt de partijen tot wet. Zij kan slechts worden herroepen met hun wederzijdse toestemming of om redenen door de wet bepaald.

Artikel 5.70. Relatieve en absolute nietigheid. De nietigheid sanctioneert de schending van een regel van dwingend recht of openbare orde. Zij moet tijdig worden ingeroepen voor de bevoegde rechter.

Artikel 5.71. Goede trouw. De overeenkomst moet te goeder trouw worden uitgevoerd. De partijen onthouden zich van rechtsmisbruik bij de uitoefening van contractuele bevoegdheden.

Artikel 5.73. Gevolgen tussen partijen. De overeenkomst verbindt niet alleen tot hetgeen daarin uitdrukkelijk bepaald is, maar ook tot alle gevolgen die door de wet, het gebruik of de billijkheid aan de verbintenis volgens de aard ervan worden toegekend.

Artikel 5.83. Wanprestatie en ingebrekestelling. Behoudens wettelijke of contractuele vrijstelling vereisen de sancties voor een toerekenbare niet-nakoming een voorafgaande ingebrekestelling van de schuldenaar.

Artikel 5.90. Ontbinding wegens niet-nakoming. De schuldeiser kan de overeenkomst ontbinden wanneer de niet-nakoming van de schuldenaar voldoende ernstig is. Behoudens hoogdringendheid of wettelijke vrijstelling vereist de ontbinding een voorafgaande ingebrekestelling met een redelijke termijn om na te komen.

Artikel 5.97. Exceptie van niet-uitvoering. In een wederkerige overeenkomst kan een partij de uitvoering van haar eigen verbintenis opschorten wanneer de wederpartij haar verbintenis niet nakomt en de opschorting evenredig is.

Artikel 5.226. Gedwongen uitvoering in natura. De schuldeiser heeft recht op uitvoering in natura van de verbintenis, tenzij die onmogelijk is of de kosten ervan kennelijk onredelijk zijn.

Artikel 5.234. Schadebeding. Partijen kunnen vooraf een forfaitaire vergoeding overeenkomen voor het geval van een toerekenbare niet-nakoming. De rechter matigt het kennelijk onredelijk beding.

Artikel 5.239. Schadevergoeding. De integrale schadevergoeding omvat het geleden verlies en de gederfde winst die het rechtstreekse en voorzienbare gevolg zijn van de toerekenbare niet-nakoming.
"""

_BOOK8_FR = """Art. 8.1. Définitions. L'écrit est un ensemble de signes alphabétiques ou de tout autre signe intelligible apposé sur un support permettant d'y accéder et de le reproduire.

Art. 8.4. Règles déterminant la charge de la preuve. Celui qui veut faire valoir une prétention en justice doit prouver les actes juridiques ou faits qui la fondent. En cas de doute, celui qui a la charge de prouver succombe, sauf exception légale.

Art. 8.5. Règle générale du degré de conviction. Hormis les cas où la loi en dispose autrement, la preuve doit être rapportée avec un degré raisonnable de certitude.

Art. 8.8. Admissibilité des modes de preuve. Hormis les cas où la loi en dispose autrement, la preuve peut être rapportée par tous modes de preuve.

Art. 8.9. Preuve réglementée des actes juridiques. L'acte juridique portant sur une somme ou une valeur égale ou supérieure au seuil légal doit être prouvé par un acte signé des parties.

Art. 8.10. Exceptions à la preuve réglementée. La preuve par tous modes est admise lorsqu'il existe un commencement de preuve par écrit ou une impossibilité matérielle ou morale de se procurer un écrit.

Art. 8.11. Preuve par et contre les entreprises. Entre entreprises ou contre une entreprise, la preuve peut être rapportée par tout mode de preuve, sauf exceptions légales. La comptabilité régulièrement tenue peut être retenue par le juge.

Art. 8.17. Force probante des actes authentiques. L'acte authentique fait foi jusqu'à inscription de faux de ce que l'officier public déclare avoir personnellement accompli ou constaté.

Art. 8.20. Force probante de l'acte sous signature privée. L'acte sous signature privée reconnu ou tenu pour reconnu fait foi entre ceux qui l'ont signé jusqu'à preuve du contraire.
"""

_BOOK8_NL = """Artikel 8.1. Definities. Een geschrift is een geheel van alfabetische tekens of van enige andere verstaanbare tekens aangebracht op een drager die de mogelijkheid biedt om er toegang toe te hebben en het te reproduceren.

Artikel 8.4. Regels inzake bewijslast. Hij die meent een andere in rechte te kunnen aanspreken, moet de rechtshandelingen of feiten bewijzen die daaraan ten grondslag liggen. In geval van twijfel draagt degene die de bewijslast heeft het risico, behoudens wettelijke uitzondering.

Artikel 8.5. Algemene regel inzake bewijsmaatstaf. Behoudens de gevallen waarin de wet anders bepaalt, moet het bewijs worden geleverd met een redelijke mate van zekerheid.

Artikel 8.8. Toelaatbaarheid van bewijsmiddelen. Behoudens de gevallen waarin de wet anders bepaalt, kan het bewijs worden geleverd door alle bewijsmiddelen.

Artikel 8.9. Gereglementeerd bewijs van rechtshandelingen. Een rechtshandeling betreffende een som of waarde gelijk aan of hoger dan de wettelijke drempel moet worden bewezen door een ondertekende akte.

Artikel 8.10. Uitzonderingen op het gereglementeerd bewijs. Het bewijs door alle bewijsmiddelen is toegelaten wanneer er een begin van bewijs door geschrift bestaat of wanneer het materieel of moreel onmogelijk was een geschrift te bekomen.

Artikel 8.11. Bewijs door en tegen ondernemingen. Tegen ondernemingen of tussen ondernemingen kan het bewijs worden geleverd door alle bewijsmiddelen, behoudens wettelijke uitzonderingen. De regelmatig gevoerde boekhouding kan door de rechter worden aangenomen.

Artikel 8.17. Bewijskracht van authentieke akten. De authentieke akte levert bewijs op tot betichting van valsheid voor wat de openbare ambtenaar verklaart persoonlijk te hebben verricht of vastgesteld.

Artikel 8.20. Bewijskracht van onderhandse akten. De erkende of voor erkend gehouden onderhandse akte levert tussen de ondertekenaars bewijs op tot het bewijs van het tegendeel.
"""

_JUDICIAL_FR = """Art. 17. Intérêt et qualité. L'action ne peut être admise si le demandeur n'a pas qualité et intérêt pour la former.

Art. 18. Caractère né et actuel de l'intérêt. L'intérêt doit être né et actuel. L'action déclaratoire peut être admise pour prévenir la violation d'un droit gravement menacé.

Art. 19. Jugements avant dire droit et définitifs. Le jugement est définitif dans la mesure où il épuise la juridiction du juge sur une question litigieuse.

Art. 736. Communication des pièces. Les parties doivent se communiquer les pièces dont elles font usage à l'appui de leurs prétentions avant de conclure.

Art. 747. Mise en état judiciaire. Les délais pour conclure et la date d'audience sont fixés conformément au calendrier de mise en état. Les conclusions communiquées tardivement sont écartées d'office des débats.

Art. 780. Contenu obligatoire du jugement. Le jugement contient à peine de nullité les motifs, le dispositif, l'indication des parties et la signature du juge.

Art. 870. Charge de la preuve en procédure civile. Chacune des parties a la charge de prouver les faits qu'elle allègue.

Art. 871. Collaboration à l'administration de la preuve. Le juge peut néanmoins ordonner à toute partie litigante de produire les éléments de preuve dont elle dispose.

Art. 877. Production de documents par des tiers. Lorsqu'il existe des présomptions graves, précises et concordantes de la détention d'un document pertinent, le juge peut ordonner qu'il soit déposé au dossier de la procédure.

Art. 1022. Indemnité de procédure. L'indemnité de procédure est une intervention forfaitaire dans les frais et honoraires d'avocat de la partie ayant obtenu gain de cause.
"""

_JUDICIAL_NL = """Artikel 17. Belang en hoedanigheid. De rechtsvordering kan niet worden toegelaten indien de eiser geen hoedanigheid en belang heeft om ze in te stellen.

Artikel 18. Reeds verkregen en dadelijk belang. Het belang moet een reeds verkregen en dadelijk belang zijn. Een declaratoire vordering kan worden toegelaten om de schending van een ernstig bedreigd recht te voorkomen.

Artikel 19. Eindvonnissen en tussenvonnissen. Het vonnis is een eindvonnis in zoverre het de rechtsmacht van de rechter over een geschilpunt uitput.

Artikel 736. Mededeling van stukken. Partijen moeten de stukken die zij tot staving van hun vorderingen gebruiken aan elkaar mededelen alvorens te concluderen.

Artikel 747. Gerechtelijke instaatstelling. De conclusietermijnen en de rechtsdag worden vastgesteld overeenkomstig het conclusiekalender. Laattijdige conclusies worden ambtshalve uit de debatten geweerd.

Artikel 780. Verplichte vermeldingen van het vonnis. Het vonnis bevat op straffe van nietigheid de gronden, het beschikkend gedeelte, de aanwijzing van de partijen en de handtekening van de rechter.

Artikel 870. Bewijslast in burgerlijke rechtspleging. Iedere partij moet het bewijs leveren van de feiten die zij aanvoert.

Artikel 871. Medewerking aan de bewijsvoering. De rechter kan niettemin aan iedere gedingvoerende partij bevelen het bewijsmateriaal dat zij onder zich heeft over te leggen.

Artikel 877. Overlegging van stukken door derden. Wanneer er gewichtige, bepaalde en met elkaar overeenstemmende vermoedens bestaan dat een partij of een derde een relevant stuk onder zich houdt, kan de rechter bevelen het bij het dossier te voegen.

Artikel 1022. Rechtsplegingsvergoeding. De rechtsplegingsvergoeding is een forfaitaire tegemoetkoming in de kosten en erelonen van de advocaat van de in het gelijk gestelde partij.
"""

_WER_FR = """Art. VI.83. Clauses abusives entre entreprises et consommateurs. Dans les contrats conclus entre une entreprise et un consommateur, sont en tout cas abusives les clauses figurant sur la liste noire légale.

Art. VI.91/3. Clauses abusives entre entreprises. Toute clause d'un contrat conclu entre entreprises qui crée un déséquilibre manifeste entre les droits et obligations des parties est abusive.
"""

_WER_NL = """Artikel VI.83. Onrechtmatige bedingen tussen ondernemingen en consumenten. In overeenkomsten gesloten tussen een onderneming en een consument zijn in elk geval onrechtmatig de bedingen opgenomen op de wettelijke zwarte lijst.

Artikel VI.91/3. Onrechtmatige bedingen tussen ondernemingen. Elk beding van een overeenkomst tussen ondernemingen dat een kennelijk onevenwicht schept tussen de rechten en plichten van de partijen is onrechtmatig.
"""


def build_belgian_reference_bundles(
    *,
    version: str = "2026-01-01",
    acquired_at: str = "2026-12-22",
    include_practitioner_wer: bool = False,
) -> tuple[BelgianSourceBundle, ...]:
    """Build bilingual FR/NL reference bundles for Book 5, Book 8, Judicial Code (+ optional WER)."""
    bundles = [
        BelgianSourceBundle(
            act="belgium:code-civil",
            book="book-5",
            language="fr",
            version=version,
            source_uri="https://www.ejustice.just.fgov.be/eli/loi/2022/04/28/2022A32058/justel",
            eli_uri="https://www.ejustice.just.fgov.be/eli/loi/2022/04/28/2022A32058/justel",
            acquired_at=acquired_at,
            consolidated=True,
            effective_from="2023-01-01",
            amendment_history=(
                AmendmentRecord(
                    date="2022-04-28",
                    act_ref="Loi du 28 avril 2022 portant le livre 5 « Les obligations » du Code civil",
                    moniteur_date="2022-07-01",
                    summary="Entrée en vigueur fixée au 1er janvier 2023.",
                    source_uri="https://www.ejustice.just.fgov.be/eli/loi/2022/04/28/2022032058/moniteur",
                ),
            ),
            source_artifact_kind="official_text_capture",
            source_notes=_NOTICE,
            original_bytes=_BOOK5_FR.encode("utf-8"),
        ),
        BelgianSourceBundle(
            act="belgium:code-civil",
            book="book-5",
            language="nl",
            version=version,
            source_uri="https://www.ejustice.just.fgov.be/eli/wet/2022/04/28/2022A32058/justel",
            eli_uri="https://www.ejustice.just.fgov.be/eli/wet/2022/04/28/2022A32058/justel",
            acquired_at=acquired_at,
            consolidated=True,
            effective_from="2023-01-01",
            amendment_history=(
                AmendmentRecord(
                    date="2022-04-28",
                    act_ref="Wet van 28 april 2022 houdende boek 5 « Verbintenissen » van het Burgerlijk Wetboek",
                    moniteur_date="2022-07-01",
                    summary="Inwerkingtreding op 1 januari 2023.",
                    source_uri="https://www.ejustice.just.fgov.be/eli/wet/2022/04/28/2022032058/staatsblad",
                ),
            ),
            source_artifact_kind="official_text_capture",
            source_notes=_NOTICE,
            original_bytes=_BOOK5_NL.encode("utf-8"),
        ),
        BelgianSourceBundle(
            act="belgium:code-civil",
            book="book-8",
            language="fr",
            version=version,
            source_uri="https://www.ejustice.just.fgov.be/eli/loi/2019/04/13/2019A12168/justel",
            eli_uri="https://www.ejustice.just.fgov.be/eli/loi/2019/04/13/2019A12168/justel",
            acquired_at=acquired_at,
            consolidated=True,
            effective_from="2020-11-01",
            amendment_history=(
                AmendmentRecord(
                    date="2019-04-13",
                    act_ref="Loi du 13 avril 2019 portant création d'un Code civil et y insérant un livre 8 « La preuve »",
                    moniteur_date="2019-05-14",
                    summary="Entrée en vigueur fixée au 1er novembre 2020.",
                    source_uri="https://www.ejustice.just.fgov.be/eli/loi/2019/04/13/2019012168/moniteur",
                ),
            ),
            source_artifact_kind="official_text_capture",
            source_notes=_NOTICE,
            original_bytes=_BOOK8_FR.encode("utf-8"),
        ),
        BelgianSourceBundle(
            act="belgium:code-civil",
            book="book-8",
            language="nl",
            version=version,
            source_uri="https://www.ejustice.just.fgov.be/eli/wet/2019/04/13/2019A12168/justel",
            eli_uri="https://www.ejustice.just.fgov.be/eli/wet/2019/04/13/2019A12168/justel",
            acquired_at=acquired_at,
            consolidated=True,
            effective_from="2020-11-01",
            amendment_history=(
                AmendmentRecord(
                    date="2019-04-13",
                    act_ref="Wet van 13 april 2019 tot invoering van een Burgerlijk Wetboek en tot invoeging van boek 8 « Bewijs »",
                    moniteur_date="2019-05-14",
                    summary="Inwerkingtreding op 1 november 2020.",
                    source_uri="https://www.ejustice.just.fgov.be/eli/wet/2019/04/13/2019012168/staatsblad",
                ),
            ),
            source_artifact_kind="official_text_capture",
            source_notes=_NOTICE,
            original_bytes=_BOOK8_NL.encode("utf-8"),
        ),
        BelgianSourceBundle(
            act="belgium:code-judiciaire",
            book="part-1",
            language="fr",
            version=version,
            source_uri="https://www.ejustice.just.fgov.be/eli/loi/1967/10/10/1967101052/justel",
            eli_uri="https://www.ejustice.just.fgov.be/eli/loi/1967/10/10/1967101052/justel",
            acquired_at=acquired_at,
            consolidated=True,
            effective_from="1970-11-01",
            amendment_history=(
                AmendmentRecord(
                    date="1967-10-10",
                    act_ref="Loi du 10 octobre 1967 contenant le Code judiciaire",
                    moniteur_date="1967-10-31",
                    summary="Texte de référence du Code judiciaire.",
                    # No inspected original-publication artifact for this fixture.
                ),
            ),
            source_artifact_kind="official_text_capture",
            source_notes=_NOTICE,
            original_bytes=_JUDICIAL_FR.encode("utf-8"),
        ),
        BelgianSourceBundle(
            act="belgium:code-judiciaire",
            book="part-1",
            language="nl",
            version=version,
            source_uri="https://www.ejustice.just.fgov.be/eli/wet/1967/10/10/1967101052/justel",
            eli_uri="https://www.ejustice.just.fgov.be/eli/wet/1967/10/10/1967101052/justel",
            acquired_at=acquired_at,
            consolidated=True,
            effective_from="1970-11-01",
            amendment_history=(
                AmendmentRecord(
                    date="1967-10-10",
                    act_ref="Wet van 10 oktober 1967 houdende het Gerechtelijk Wetboek",
                    moniteur_date="1967-10-31",
                    summary="Referentietekst van het Gerechtelijk Wetboek.",
                    # No inspected original-publication artifact for this fixture.
                ),
            ),
            source_artifact_kind="official_text_capture",
            source_notes=_NOTICE,
            original_bytes=_JUDICIAL_NL.encode("utf-8"),
        ),
    ]
    if include_practitioner_wer:
        bundles.extend([
            BelgianSourceBundle(
                act="belgium:code-droit-economique",
                book="wer-book-vi",
                language="fr",
                version=version,
                source_uri="https://www.ejustice.just.fgov.be/eli/loi/2013/02/28/2013A11134/justel",
                eli_uri="https://www.ejustice.just.fgov.be/eli/loi/2013/02/28/2013A11134/justel",
                acquired_at=acquired_at,
                consolidated=True,
                effective_from="2014-05-31",
                amendment_history=(
                    AmendmentRecord(
                        date="2019-04-04",
                        act_ref="Loi du 4 avril 2019 modifiant le Code de droit économique",
                        moniteur_date="2019-05-24",
                        summary="Insertion des clauses abusives B2B.",
                    ),
                ),
                source_artifact_kind="official_text_capture",
                source_notes=_NOTICE,
                original_bytes=_WER_FR.encode("utf-8"),
            ),
            BelgianSourceBundle(
                act="belgium:code-droit-economique",
                book="wer-book-vi",
                language="nl",
                version=version,
                source_uri="https://www.ejustice.just.fgov.be/eli/wet/2013/02/28/2013A11134/justel",
                eli_uri="https://www.ejustice.just.fgov.be/eli/wet/2013/02/28/2013A11134/justel",
                acquired_at=acquired_at,
                consolidated=True,
                effective_from="2014-05-31",
                amendment_history=(
                    AmendmentRecord(
                        date="2019-04-04",
                        act_ref="Wet van 4 april 2019 tot wijziging van het Wetboek van economisch recht",
                        moniteur_date="2019-05-24",
                        summary="Invoeging van de B2B onrechtmatige bedingen.",
                    ),
                ),
                source_artifact_kind="official_text_capture",
                source_notes=_NOTICE,
                original_bytes=_WER_NL.encode("utf-8"),
            ),
        ])
    # The consolidated Judicial Code is published as separate Justel records.
    # Do not attribute article 870 to the part containing article 17, even in a fixture.
    for index, bundle in enumerate(tuple(bundles)):
        if bundle.act != "belgium:code-judiciaire":
            continue
        marker = b"Art. 736." if bundle.language == "fr" else b"Artikel 736."
        before, sep, after = bundle.original_bytes.partition(marker)
        if not sep or not before.rstrip().endswith(b"."):
            raise ValueError("unexpected Judicial Code reference fixture boundaries")
        bundles[index] = replace(bundle, original_bytes=before.rstrip() + b"\n")
        part4 = bundle.source_uri.replace("1967101052", "1967101055")
        bundles.append(replace(bundle, book="part-4", source_uri=part4, eli_uri=part4, original_bytes=sep + after))
    return tuple(bundles)


def build_belgian_reference_pack(
    *,
    version: str = "2026-01-01",
    include_practitioner_wer: bool = False,
    library_dir: Path | None = None,
) -> IngestionPipelineResult:
    """Ingest and freeze the bilingual offline Belgian legal corpus reference pack."""
    return ingest_belgian_sources_to_pack(
        build_belgian_reference_bundles(
            version=version,
            include_practitioner_wer=include_practitioner_wer,
        ),
        library_dir=library_dir,
    )
