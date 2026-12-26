"""Independent FR/NL version-date grammar checks using exact draft citation offsets."""
from __future__ import annotations

import unittest

from apps.api.legal_discovery_dates import CitationSpan, Language, capture_requested_dates


class DateScopeTest(unittest.TestCase):
    def assert_dates(
        self, text: str, language: Language | None,
        expected: tuple[tuple[str, str | None, str | None], ...],
    ) -> None:
        anchors = [CitationSpan(text.index(ref), text.index(ref) + len(ref), language)
                   for ref, _, _ in expected]
        results = capture_requested_dates(text, anchors)
        self.assertEqual(len(results), len(expected))
        self.assertEqual(results, capture_requested_dates(text, anchors))
        for result, (_, day, raw) in zip(results, expected, strict=True):
            self.assertEqual(result.requested_date, day, msg=text)
            if day is not None:
                self.assertEqual(result.state, "ATTACHED")
                self.assertEqual([text[s.start:s.end] for s in result.spans], [raw], msg=text)
            else:
                self.assertNotEqual(result.state, "ATTACHED", msg=text)

    def test_explicit_version_questions_preserve_offsets(self) -> None:
        fr = "art. 8.5 C. civ."
        nl = "art. 848 Ger.W."
        examples: tuple[tuple[Language, str, str, str, str], ...] = (
            ("fr", f"La facture du 6 avril 2012 est contestée. Au 29 février 2012, "
             f"quel était le texte de l’article suivant : {fr} ?", fr, "2012-02-29", "29 février 2012"),
            ("nl", f"Welke versie was van kracht op 31/01/2003 voor dit contract? "
             f"Welke tekst gold op 2 februari 2003 voor deze bepaling: {nl}?", nl,
             "2003-02-02", "2 februari 2003"),
            ("fr", "Pour la version applicable au 01/08/2019, consulter l’article 7 du Code civil.",
             "article 7 du Code civil", "2019-08-01", "01/08/2019"),
            ("nl", f"Voor de versie op 1 mei 2002: raadpleeg {nl}.", nl, "2002-05-01", "1 mei 2002"),
            ("fr", f"Demande fondée sur {fr} dans sa rédaction applicable le 1er mars 2016, "
             "et non sur la date du contrat du 1er avril 2016.", fr, "2016-03-01", "1er mars 2016"),
            ("nl", f"Verweerster verwijst naar {nl}, zoals die luidde op 21 mei 2010. "
             "Het vonnis volgt op 22 mei 2010.", nl, "2010-05-21", "21 mei 2010"),
            ("fr", f"Au 2000-12-31, quelle était la version de la disposition suivante : {fr} ?",
             fr, "2000-12-31", "2000-12-31"),
            ("nl", f"Welke versie was van kracht op 2010-03-05 voor het volgende artikel: {nl}?",
             nl, "2010-03-05", "2010-03-05"),
        )
        for language, text, ref, expected, raw in examples:
            with self.subTest(text=text):
                self.assert_dates(text, language, ((ref, expected, raw),))

    def test_no_date_from_fact_amendment_publication_deadline_or_nested_clause(self) -> None:
        cases: tuple[tuple[Language, str, tuple[str, ...]], ...] = (
            ("fr", "art. 8.5", (
                "Pour la rédaction du contrat du 22 novembre 2012, voir {}.",
                "Pour la version publiée le 22 novembre 2012, voir {}.",
                "Au 22 novembre 2012, la facture était exigible ; voir {}.",
                "Au 22 novembre 2012, quelle était la rédaction de la clause suivante : {} ?",
                "Pour la version applicable au 22 novembre 2012, après examen des faits, voir {}.",
                "Pour la version applicable au 22 novembre 2012, voir le commentaire qui cite {}.",
                "Pour la version applicable au 22 novembre 2012 ou au 24 novembre 2012, voir {}.",
                "Pour la version applicable du 22 novembre 2012, voir {}.",
                "{} modifié par la loi du 22 novembre 2012.",
                "{} publié le 22 novembre 2012.",
                "« Pour la version applicable au 22 novembre 2012, voir {} ».",
                "Selon un courriel pour la version applicable au 22 novembre 2012, voir {}.",
                "{}\u2029dans sa rédaction applicable le 22 novembre 2012.",
            )),
            ("nl", "art. 870", (
                "Voor de tekst van de overeenkomst op 2 april 2002: zie {}.",
                "Welke versie gold op 2 april 2002 voor de volgende levering: {}?",
                "Voor de versie gepubliceerd op 2 april 2002: zie {}.",
                "Voor de versie op 2 april 2002: zie het contract dat verwijst naar {}.",
                "Voor de versie op 2 april 2002: zie, behoudens andere afspraak, {}.",
                "{} gewijzigd bij wet van 2 april 2002.",
                "{}: betalingstermijn verstreken op 2 april 2002.",
                "{} zoals de overeenkomst luidde op 2 april 2002.",
                "{} zoals die luidde op 2 april 2002 of 3 mei 2002.",
                "Voor de versie op 2 april 2002 of 3 mei 2002: zie {}.",
                "Voor de versie op 31 februari 2002: zie {}.",
                "{}\u2028zoals die luidde op 2 april 2002.",
            )),
        )
        for language, ref, examples in cases:
            for example in examples:
                with self.subTest(text=example):
                    self.assert_dates(example.format(ref), language, ((ref, None, None),))

    def test_neighbour_protection_and_conflict(self) -> None:
        a, b = "art. 36 Gw.", "art. 848 Ger.W."
        text = f"Voor de versie op 1 mei 2010: zie {a}. {b}, zoals die luidde op 4 mei 2010."
        self.assert_dates(text, "nl", ((a, "2010-05-01", "1 mei 2010"), (b, "2010-05-04", "4 mei 2010")))
        self.assert_dates(f"Voor de versie op 1 mei 2010: zie {a} evenals {b}.", "nl",
                          ((a, None, None), (b, None, None)))
        self.assert_dates(f"Voor de versie op 1 mei 2010: zie {a}, zoals die luidde op 4 mei 2010.",
                          "nl", ((a, None, None),))
        text = f"Voor de versie op 1 mei 2010: zie {a}. Ter vergelijking: {b}."
        self.assert_dates(text, "nl", ((a, "2010-05-01", "1 mei 2010"), (b, None, None)))
        a, b = "article 31 du Code civil", "article 119 du Code civil"
        text = f"L’{a} est cité ; l’{b} est invoqué dans sa rédaction applicable le 1er mars 2013."
        self.assert_dates(text, "fr", ((a, None, None), (b, "2013-03-01", "1er mars 2013")))
        text = f"L’{a} est invoqué dans le contrat rédigé le 1er mars 2013 ; voir l’{b}."
        self.assert_dates(text, "fr", ((a, None, None), (b, None, None)))

    def test_coordinated_explicit_versions_cannot_pick_either_date(self) -> None:
        cases: tuple[tuple[Language, str, str, str, str], ...] = (
            ("fr", "article 41 CODIP", "8 août 2006", "9 août 2006",
             "{} dans sa rédaction applicable le {} ou celle du {}"),
            ("fr", "art. 8.5 C. civ.", "30 juin 2008", "2 juillet 2008",
             "{} dans sa rédaction applicable le {}, ou la version en vigueur le {}"),
            ("nl", "art. 353 Sv.", "2 juni 2017", "3 juni 2017",
             "{} zoals die luidde op {} of de versie van {}"),
            ("nl", "art. 8.5 BW", "10 juli 2015", "11 juli 2015",
             "{} zoals die luidde op {} of die van {}"),
            ("fr", "article 41 CODIP", "8 août 2006", "9 août 2006",
             "Version applicable le {1} ou version applicable le {2} : {0}"),
            ("nl", "art. 353 Sv.", "2 juni 2017", "3 juni 2017",
             "Versie van {1} of versie van {2}: {0}"),
            ("fr", "art. 121 C. civ.", "1 août 2003", "2 août 2003",
             "La rédaction applicable au {1} et celle du {2} ({0})"),
            ("nl", "art. 848 Ger.W.", "5 juni 2001", "6 juni 2001",
             "Tekst van {1} of die van {2} ({0})"),
            ("fr", "art. 8.5 C. civ.", "5 septembre 2009", "8 septembre 2009",
             "La rédaction applicable au {1}, ou la version du {2}: {0}"),
            ("nl", "art. 848 Ger.W.", "5 juni 2001", "6 juni 2001",
             "Versie van {1}, of de versie van {2}: {0}"),
        )
        for language, ref, first, second, template in cases:
            text = template.format(ref, first, second)
            with self.subTest(text=text):
                start = text.index(ref)
                result, = capture_requested_dates(text, [CitationSpan(start, start + len(ref), language)])
                self.assertEqual(result.state, "UNRESOLVED")
                self.assertEqual(result.reason, "conflicting_dates")
                self.assertIsNone(result.requested_date)
                self.assertEqual([text[span.start:span.end] for span in result.spans], [first, second])
        # Even two identical days connected by an explicit "or" do not imply
        # two competing requests may be silently treated as a single request.
        self.assert_dates("art. 8.5 C. civ. dans sa version au 8 août 2006 ou celle du 8 août 2006",
                          "fr", (("art. 8.5 C. civ.", None, None),))

    def test_fact_or_negated_version_not_a_competing_request(self) -> None:
        fr = "art. 15 de la loi"
        nl = "art. 31 Sv."
        for suffix in (
            " et non celle du 9 août 2006.",
            ", tandis que la facture est datée du 9 août 2006.",
            " et le contrat du 9 août 2006.",
        ):
            self.assert_dates(f"{fr} dans sa rédaction applicable le 8 août 2006{suffix}",
                              "fr", ((fr, "2006-08-08", "8 août 2006"),))
        for suffix in (
            " en niet die van 9 augustus 2006.",
            ", terwijl de akte is opgesteld op 9 augustus 2006.",
            " en de factuur van 9 augustus 2006.",
        ):
            self.assert_dates(f"{nl} zoals die luidde op 8 augustus 2006{suffix}",
                              "nl", ((nl, "2006-08-08", "8 augustus 2006"),))

    def test_language_never_borrowed_and_bad_or_relative_dates_not_guessed(self) -> None:
        ref = "art. 41 CODIP"
        cases: tuple[tuple[str, Language | None], ...] = (
            (f"Pour la rédaction en vigueur le 3 juin 2019, voir {ref}.", None),
            (f"Pour la rédaction en vigueur le 3 juin 2019, voir {ref}.", "nl"),
            (f"Pour la rédaction en vigueur le 3 juni 2019, voir {ref}.", "fr"),
            (f"Au lendemain de la modification, quelle était la rédaction de la disposition suivante : {ref}?",
             "fr"),
            (f"Pour la rédaction en vigueur le 29 février 2019, voir {ref}.", "fr"),
        )
        for text, language in cases:
            with self.subTest(text=text, language=language):
                self.assert_dates(text, language, ((ref, None, None),))
