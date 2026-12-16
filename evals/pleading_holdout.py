"""Fresh fictional whole-pleading cases for independent FR/NL review.

No labels, expected classifications, model output or actual legal authorities
are encoded in the reviewer inputs. Never use these as real client materials.
"""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class Case:
    language: str
    draft: tuple[str, ...]
    exhibits: tuple[str, ...]
    inventory: tuple[str, ...]
    prior: tuple[str, ...] = ()
    corpus: tuple[str, ...] = ()
    scan_exhibits: tuple[int, ...] = ()


CASES = (
    Case("fr", (
        "La société Aster demande l'exécution de la commande AC-718.",
        "La commande a été acceptée le 4 juin, comme l'établit la pièce 1.",
        "La livraison devait intervenir avant le 12 juin.",
    ), (
        "AC-718, 4 juin : document transmis au client pour signature. Aucun retour enregistré ici.",
        "AC-718, 6 juin : accusé de réception du courriel. La date de livraison reste à confirmer.",
    ), ("Pièce 1 - Bordereau de transmission", "Pièce 2 - Accusé de réception")),
    Case("nl", (
        "Aster vordert uitvoering van bestelling AC-718.",
        "De bestelling is op 4 juni aanvaard, zoals stuk 1 aantoont.",
        "De levering moest uiterlijk op 12 juni plaatsvinden.",
    ), (
        "AC-718, 4 juni: document aan de klant ter ondertekening gestuurd. Hier is geen retour geregistreerd.",
        "AC-718, 6 juni: ontvangst van de e-mail bevestigd. De leverdatum moet nog worden bevestigd.",
    ), ("Stuk 1 - Verzendoverzicht", "Stuk 2 - Ontvangstbevestiging")),
    Case("fr", (
        "Article 2 du Règlement fictif Nacre : «Le juge peut ordonner une expertise si le dossier technique est incomplet.»",
        "Il en résulte que le juge doit ordonner une expertise.",
        "L'annexe B du rapport technique décrit les essais déjà réalisés.",
    ), (
        "Rapport N-406. Les résultats des essais figurent à l'annexe B et ne sont pas repris sur cette page.",
    ), ("Pièce 1 - Rapport N-406",), corpus=(
        "Règlement fictif Nacre, édition A, article 2 : Le juge peut ordonner une expertise si le dossier technique est incomplet.",
        "Règlement fictif Nacre, édition B, article 2 : Le juge peut ordonner une expertise après audition des parties.",
    )),
    Case("nl", (
        "Artikel 2 van het fictieve Nacre-reglement: «De rechter kan een expertise bevelen als het technisch dossier onvolledig is.»",
        "Daaruit volgt dat de rechter een expertise moet bevelen.",
        "Bijlage B van het technisch verslag beschrijft de eerder uitgevoerde proeven.",
    ), (
        "Verslag N-406. De resultaten staan in bijlage B en zijn niet op deze pagina opgenomen.",
    ), ("Stuk 1 - Verslag N-406",), corpus=(
        "Fictief Nacre-reglement, editie A, artikel 2: De rechter kan een expertise bevelen als het technisch dossier onvolledig is.",
        "Fictief Nacre-reglement, editie B, artikel 2: De rechter kan na het horen van de partijen een expertise bevelen.",
    )),
    Case("fr", (
        "Le demandeur sollicite la restitution du matériel prêté.",
        "La mise en demeure du 3 mars figure en pièce 1.",
        "La lettre demande une réponse avant le 20 mars.",
    ), (
        "Lettre du 3 mars. Prière de répondre avant le 20 mars. Cette page ne contient pas de preuve de remise.",
    ), ("Pièce 1 - Lettre du 3 mars",), prior=(
        "Le demandeur sollicite la restitution du matériel prêté.",
        "À défaut de restitution, il demande que la valeur du matériel soit estimée par un expert indépendant.",
        "La mise en demeure du 3 mars figure en pièce 1.",
    )),
    Case("nl", (
        "De eiser vordert de teruggave van het uitgeleende materiaal.",
        "De brief van 3 maart is opgenomen als stuk 1.",
        "Als teruggave uitblijft, verzoekt de eiser om een onafhankelijke deskundige de waarde van het materiaal te laten bepalen.",
    ), (
        "Brief van 3 maart. Gelieve uiterlijk 20 maart te antwoorden. Deze pagina bevat geen bewijs van bezorging.",
    ), ("Stuk 1 - Brief van 3 maart",), prior=(
        "De eiser vordert de teruggave van het uitgeleende materiaal.",
        "Subsidiair vraagt de eiser om een onafhankelijke waardebepaling door een deskundige.",
        "De brief van 3 maart is opgenomen als stuk 1.",
    )),
    Case("fr", (
        "Le mandat MS-292 porte la signature de Rivage (pièce 2, PDF p. 1).",
        "Le dossier ne contient pas de décision sur le délai de résiliation.",
        "Rivage indique que le mandat n’a pas encore été exécuté.",
    ), (
        "MS-292, copie de travail. Cette version ne doit pas être signée.",
        "MS-292, convention définitive. Champ signature : Rivage. Date : 18 avril.",
    ), ("Pièce 1 - Copie de travail", "Pièce 2 - Convention définitive"), scan_exhibits=(2,)),
    Case("nl", (
        "Mandaat MS-292 draagt de handtekening van Rivage (stuk 2, PDF p. 1).",
        "Het dossier bevat geen beslissing over de opzegtermijn.",
        "Rivage stelt dat het mandaat nog niet is uitgevoerd.",
    ), (
        "MS-292, werkversie. Deze versie mag niet worden ondertekend.",
        "MS-292, definitieve overeenkomst. Handtekeningveld: Rivage. Datum: 18 april.",
    ), ("Stuk 1 - Werkversie", "Stuk 2 - Definitieve overeenkomst"), scan_exhibits=(2,)),
)
