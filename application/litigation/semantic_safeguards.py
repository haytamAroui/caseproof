"""Pure bilingual FR/NL deterministic semantic safeguards (PR #292).

Strictly advisory protection layer covering six recurring failure classes
symmetrically across French and Dutch WITHOUT calling any AI model:
1. missing_legal_condition (incl. Art. 5.90 C.civ. / Artikel 5.90 BW)
2. exception_or_reservation_omitted
3. procedural_prerequisite_omitted
4. partial_vs_complete_performance
5. wrong_party_attribution
6. unsupported_causal_conclusion

Always preserves `human_review_required: True` and never mutates raw AI metrics.
"""
from __future__ import annotations

import re
from collections.abc import Iterator, Mapping
from typing import Any

SEMANTIC_SAFEGUARD_RULES = "semantic-safeguard-v1"

_CLAIM_NEGATION_RE = re.compile(
    r"(?<!\w)(?:ne|pas|jamais|aucun|aucune|niet|nooit|geen|nog\s+niet|geenszins)(?!\w)|\bn['’]"
    r"|(?<!\w)non(?!\s+(?:conforme|respect|ex[ée]cution|paiement|livraison|valid|recev))(?!\w)",
    re.IGNORECASE,
)

# 1. Missing legal condition.
_CONDITION_GROUPS: tuple[tuple[re.Pattern[str], re.Pattern[str], str], ...] = (
    (
        re.compile(r"(?<!\w)(?:mise\s+en\s+demeure\s+pr[ée]alable|voorafgaande\s+ingebrekestelling|mise\s+en\s+demeure|ingebrekestelling)(?!\w)", re.IGNORECASE),
        re.compile(r"(?<!\w)(?:mise\s+en\s+demeure|ingebrekestelling|sauf\s+urgence|behoudens\s+hoogdringendheid|dispense\s+l[ée]gale|wettelijke\s+vrijstelling)(?!\w)", re.IGNORECASE),
        "prior_formal_notice",
    ),
    (
        re.compile(r"(?<!\w)(?:d[ée]lai\s+raisonnable|redelijke\s+termijn)(?!\w)", re.IGNORECASE),
        re.compile(r"(?<!\w)(?:d[ée]lai\s+raisonnable|redelijke\s+termijn)(?!\w)", re.IGNORECASE),
        "reasonable_period",
    ),
    (
        re.compile(r"(?<!\w)(?:suffisamment\s+grave|voldoende\s+ernstig(?:e)?)(?!\w)", re.IGNORECASE),
        re.compile(r"(?<!\w)(?:suffisamment\s+grave|grave|voldoende\s+ernstig(?:e)?|ernstig(?:e)?)(?!\w)", re.IGNORECASE),
        "gravity_threshold",
    ),
    (
        re.compile(r"(?<!\w)(?:[àa]\s+condition\s+que|op\s+voorwaarde\s+dat|moyennant\s+l['’]accord|mits\s+akkoord)(?!\w)", re.IGNORECASE),
        re.compile(r"(?<!\w)(?:[àa]\s+condition\s+que|op\s+voorwaarde\s+dat|si|indien|mits|sous\s+r[ée]serve|onder\s+voorbehoud)(?!\w)", re.IGNORECASE),
        "explicit_condition",
    ),
)
_RIGHT_OR_REMEDY_CLAIM_RE = re.compile(
    r"(?<!\w)(?:peut\s+(?:r[ée]soudre|suspendre|r[ée]silier|exiger|obtenir)|r[ée]sout|r[ée]soudre\s+le\s+contrat|"
    r"est\s+en\s+droit|a\s+le\s+droit|sanctions?\s+s['’]appliquent?|automatiquement\s+r[ée]solu|"
    r"(?:kan|mag)\s+(?:[^.]{0,90}\s+)?(?:ontbinden|opschorten|vorderen|eisen|verkrijgen)|"
    r"ontbindt|heeft\s+het\s+recht|sancties?\s+(?:zijn|gelden)|automatisch\s+ontbonden|"
    r"droit\s+[àa]\s+l['’]ex[ée]cution|recht\s+op\s+uitvoering|indemnit[ée]|vergoeding|r[ée]solution|ontbinding)(?!\w)",
    re.IGNORECASE,
)

# 2. Exception or reservation omitted.
_SOURCE_EXCEPTION_RE = re.compile(
    r"(?<!\w)(?:sauf|hormis|sous\s+r[ée]serve(?:\s+de|\s+que)?|[àa]\s+moins\s+que|[àa]\s+l['’]exception\s+de|except[ée]|"
    r"behoudens|tenzij|onder\s+voorbehoud(?:\s+van|\s+dat)?|met\s+uitzondering\s+van)(?!\w)",
    re.IGNORECASE,
)
_DRAFT_ABSOLUTE_RE = re.compile(
    r"(?<!\w)(?:toujours|sans\s+exception|en\s+tout\s+cas|dans\s+tous\s+les\s+cas|automatiquement|"
    r"de\s+plein\s+droit|syst[ée]matiquement|imp[ée]rativement|obligatoirement|"
    r"altijd|zonder\s+uitzondering|in\s+elk\s+geval|in\s+alle\s+gevallen|automatisch|"
    r"van\s+rechtswege|steeds|verplicht)(?!\w)",
    re.IGNORECASE,
)
_DRAFT_PRESERVES_EXCEPTION_RE = re.compile(
    r"(?<!\w)(?:sauf|hormis|sous\s+r[ée]serve|[àa]\s+moins\s+que|(?<!sans\s)exception|except[ée]|"
    r"behoudens|tenzij|voorbehoud|(?<!zonder\s)uitzondering)(?!\w)",
    re.IGNORECASE,
)

# 3. Procedural prerequisite omitted.
_PROCEDURAL_GROUPS: tuple[tuple[re.Pattern[str], re.Pattern[str], str], ...] = (
    (
        re.compile(r"(?<!\w)(?:[àa]\s+peine\s+de\s+nullit[ée]|op\s+straffe\s+van\s+nietigheid)(?!\w)", re.IGNORECASE),
        re.compile(r"(?<!\w)(?:nullit[ée]|motifs?|dispositif|signature|nietigheid|gronden|beschikkend|handtekening)(?!\w)", re.IGNORECASE),
        "nullity_prerequisite",
    ),
    (
        re.compile(r"(?<!\w)(?:[àa]\s+peine\s+de\s+d[ée]ch[ée]ance|[àa]\s+peine\s+d['’]irrecevabilit[ée]|op\s+straffe\s+van\s+verval|op\s+straffe\s+van\s+onontvankelijkheid)(?!\w)", re.IGNORECASE),
        re.compile(r"(?<!\w)(?:d[ée]ch[ée]ance|irrecevab\w*|d[ée]lai|verval|onontvankelijk\w*|termijn)(?!\w)", re.IGNORECASE),
        "admissibility_deadline",
    ),
    (
        re.compile(r"(?<!\w)(?:autorisation\s+pr[ée]alable|communication\s+pr[ée]alable|conclusions?\s+communiqu[ée]es?\s+tardivement|"
                   r"voorafgaande\s+machtiging|voorafgaande\s+mededeling|laattijdige\s+conclusies?)(?!\w)", re.IGNORECASE),
        re.compile(r"(?<!\w)(?:autorisation\s+pr[ée]alable|communication\s+pr[ée]alable|calendrier|d[ée]lai|tardiv\w*|"
                   r"voorafgaande\s+machtiging|voorafgaande\s+mededeling|conclusiekalender|termijn|laattijdig\w*)(?!\w)", re.IGNORECASE),
        "prior_procedural_step",
    ),
)
_PROCEDURAL_EFFECT_CLAIM_RE = re.compile(
    r"(?<!\w)(?:est\s+(?:recevable|valable|valide|admis(?:e)?|efficace)|sont\s+(?:recevables|valables|valides|admis(?:es)?)|"
    r"produit\s+ses\s+effets|pris(?:e)?\s+en\s+compte|pleinement\s+valable|"
    r"is\s+(?:ontvankelijk|geldig|toelaatbaar|aanvaard)|zijn\s+(?:ontvankelijk|geldig|toelaatbaar|aanvaard)|"
    r"heeft\s+(?:uitwerking|gevolg)|volledig\s+geldig|in\s+aanmerking\s+genomen)(?!\w)",
    re.IGNORECASE,
)

# 4. Partial vs complete performance.
_COMPLETE_CLAIM_RE = re.compile(
    r"(?<!\w)(?:int[ée]gralement|enti[èe]rement|totalement|solde\s+complet|pleinement\s+ex[ée]cut[ée]|"
    r"en\s+totalit[ée]|compl[èe]tement|sold[ée]e?|"
    r"volledig(?:e)?|geheel|integraal|in\s+zijn\s+geheel|volledig\s+(?:uitgevoerd|betaald|geleverd)|vereffend)(?!\w)",
    re.IGNORECASE,
)
_PARTIAL_SOURCE_RE = re.compile(
    r"(?<!\w)(?:acomptes?|partiellement|paiements?\s+partiels?|ex[ée]cution\s+partielle|"
    r"livraisons?\s+partielles?|en\s+partie|tranches?|reste\s+[àa]\s+(?:payer|livrer|ex[ée]cuter)|"
    r"voorschot(?:ten)?|gedeeltelijk(?:e)?|deelbetaling(?:en)?|gedeeltelijke\s+(?:uitvoering|levering)|"
    r"ten\s+dele|schijf|nog\s+te\s+(?:betalen|leveren|uitvoeren))(?!\w)",
    re.IGNORECASE,
)
_PARTIAL_CLAIM_RE = re.compile(
    r"(?<!\w)(?:acomptes?|partiellement|partiel(?:le)?|en\s+partie|voorschot|gedeeltelijk(?:e)?|deelbetaling|ten\s+dele)(?!\w)",
    re.IGNORECASE,
)

# 5. Wrong party attribution.
_LEGAL_ENTITY_RE = re.compile(
    r"\b([A-ZÀ-ÖØ-Þ][A-Za-zÀ-öø-ÿ0-9&'’\-]*(?:\s+(?:[A-ZÀ-ÖØ-Þ][A-Za-zÀ-öø-ÿ0-9&'’\-]*|de|du|des|van|der|den|het|en|et)){0,3})"
    r"\s+(?:SA|SRL|SPRL|BV|NV|ASBL|VZW|SC|CV|BVBA)\b"
)
_PARTY_STOPWORDS = frozenset({
    "sa", "srl", "sprl", "bv", "nv", "asbl", "vzw", "sc", "cv", "bvba",
    "de", "du", "des", "la", "le", "les", "van", "der", "den", "het", "en", "et", "the",
})
# 6. Unsupported causal conclusion.
_CAUSAL_DEFINITIVE_CLAIM_RE = re.compile(
    r"(?<!\w)(?:a\s+directement\s+caus[ée]|est\s+la\s+cause\s+exclusive|cause\s+directe\s+et\s+exclusive|"
    r"r[ée]sulte\s+exclusivement\s+de|[ée]tablit\s+le\s+lien\s+causal|prouve\s+la\s+cause|cause\s+unique|"
    r"heeft\s+rechtstreeks\s+(?:[^.]{0,90}\s+)?veroorzaakt|is\s+de\s+uitsluitende\s+oorzaak|rechtstreekse\s+en\s+uitsluitende\s+oorzaak|"
    r"vloeit\s+uitsluitend\s+voort\s+uit|toont\s+het\s+causaal\s+verband\s+aan|bewijst\s+de\s+oorzaak|enige\s+oorzaak)(?!\w)",
    re.IGNORECASE,
)
_CAUSAL_UNCERTAIN_SOURCE_RE = re.compile(
    r"(?<!\w)(?:cause\s+ind[ée]termin[ée]e|origine\s+inconnue|lien\s+causal\s+non\s+[ée]tabli|"
    r"plusieurs\s+causes\s+possibles|ne\s+permet\s+pas\s+d['’][ée]tablir\s+la\s+cause|aucun\s+lien\s+causal|"
    r"multiples\s+facteurs|causes?\s+concurrentes?|sans\s+lien\s+causal|"
    r"oorzaak\s+onbepaald|onbekende\s+oorzaak|geen\s+causaal\s+verband\s+vastgesteld|"
    r"meerdere\s+mogelijke\s+oorzaken|laat\s+niet\s+toe\s+.*oorzaak\s+vast\s+te\s+stellen|"
    r"geen\s+causaal\s+verband|verschillende\s+factoren|samenlopende\s+oorzaken)(?!\w)",
    re.IGNORECASE,
)


def _canonical_entities(text: str) -> frozenset[str]:
    out: set[str] = set()
    for match in _LEGAL_ENTITY_RE.finditer(text):
        tokens = [
            tok
            for tok in re.findall(r"[a-zà-öø-ÿ0-9]+", match.group(1).casefold())
            if tok not in _PARTY_STOPWORDS and not tok.isdigit()
        ]
        if tokens:
            out.add(" ".join(tokens))
    return frozenset(out)


# Clause boundaries exclude decimal points, hyphenated words and lists. In
# particular, keep conditions attached to the assertion they qualify.
_ASSERTION_BREAK_RE = re.compile(
    r"(?<=[.!?])\s+(?=[A-ZÀ-Þ])|[;\n]+|\s+(?i:mais|maar|tandis que|terwijl|alors que)\s+"
)
_COORDINATE_RE = re.compile(
    r"\s+(?i:et|en)\s+(?=(?i:le|la|les|il|elle|de|het|hij|zij)\s+|[A-ZÀ-Þ])"
)

def _assertions(text: str) -> Iterator[str]:
    for clause in _ASSERTION_BREAK_RE.split(text):
        # Do not split ordinary noun lists or sever affirmative qualifications.
        if _CLAIM_NEGATION_RE.search(clause):
            yield from _COORDINATE_RE.split(clause)
        else:
            yield clause


# Only establish an actor through an affirmative, recognisable grammatical
# relation. An organisation in the same paragraph is not a participant by default.
_ROLE_FORMS = {
    "payment": r"paie|betaalt|pay[eé](?:e|es|s)?|r[eé]gl[eé](?:e|es|s)?|vers[eé](?:e|es|s)?|betaald(?:e)?|overgeschreven",
    "signature": r"sign[eé](?:e|es|s)?|ondertekend(?:e)?",
    "performance": r"ex[eé]cut[eé](?:e|es|s)?|uitgevoerd",
    "liability": r"responsable|aansprakelijk",
    "contract": r"conclu(?:e|es|s)?|gesloten",
    "order": r"command[eé](?:e|es|s)?|besteld(?:e)?",
    "obligation": r"doit|verschuldigd|moet",
}
_ROLE_VERB_RE = re.compile(r"\b(?:" + "|".join(f"(?P<{k}>{v})" for k, v in _ROLE_FORMS.items()) + r")\b", re.I)


def _party_attributions(sentence: str) -> list[tuple[str, str]]:
    if _CLAIM_NEGATION_RE.search(sentence):
        return []
    entities = list(_LEGAL_ENTITY_RE.finditer(sentence))
    roles: list[tuple[str, str]] = []
    for verb in _ROLE_VERB_RE.finditer(sentence):
        # Passive: "[signé / ondertekend] [par / door] X".
        actor = next(
            (e for e in entities if e.start() >= verb.end() and
             re.fullmatch(r"\s+(?:par|door)\s+", sentence[verb.end():e.start()], re.I)), None,
        )
        if actor is None:
            for entity in entities:
                if entity.end() > verb.start():
                    break
                between = sentence[entity.end():verb.start()]
                # French adjacent subject or auxiliary; Dutch auxiliary may
                # enclose an object (including another named organisation).
                finite = verb.group().casefold() in {"paie", "betaalt", "betaalde", "ondertekende", "bestelde", "doit", "moet"}
                copular = verb.lastgroup in {"liability", "obligation"}
                if (
                    (finite and not between.strip())
                    or (copular and re.fullmatch(r"\s+(?:est|is)\s+", between, re.I))
                    or re.fullmatch(r"\s+(?:a|avait|heeft|had)\s+", between, re.I)
                    or re.fullmatch(r"\s+(?:heeft|had)\s+[^,;:.!?]{1,120}\s+", between, re.I)
                ):
                    actor = entity
                    break
        if actor is not None and verb.lastgroup is not None:
            roles.extend((verb.lastgroup, name) for name in _canonical_entities(actor.group(0)))
    # Source may explicitly assign liability to the party following a
    # preposition, without using the adjective "responsable/aansprakelijk".
    for entity in entities:
        if re.search(r"\bimpute\b[^,;:.!?]{0,100}\s+à\s+$|\bschrijft\b[^,;:.!?]{0,100}\btoe\s+aan\s+$",
                     sentence[:entity.start()], re.I):
            roles.extend(("liability", name) for name in _canonical_entities(entity.group(0)))
    return roles


def _wrong_party(claim_text: str, items: list[tuple[str, str]]) -> dict[str, Any] | None:
    for action, actor in _party_attributions(claim_text):
        sources = [
            (key, source_actor)
            for key, text in items
            for sentence in _assertions(text)
            for source_action, source_actor in _party_attributions(sentence)
            if source_action == action
        ]
        if sources and all(source_actor != actor for _, source_actor in sources):
            key, source_actor = sources[0]
            return _build_hit("wrong_party_attribution", key, source_actor, actor)
    return None


def _build_hit(category: str, source_key: str, cue: str, claim_cue: str) -> dict[str, Any]:
    return {
        "rules": SEMANTIC_SAFEGUARD_RULES,
        "category": category,
        "source_key": source_key,
        "source_cue": cue,
        "claim_cue": claim_cue,
        "human_review_required": True,
    }


def detect_semantic_safeguard(
    claim: str,
    source_paragraphs: Mapping[str, str],
) -> dict[str, Any] | None:
    """Return the highest-priority bilingual advisory safeguard hit, or None."""
    items = [(str(k), str(v)) for k, v in sorted(source_paragraphs.items()) if str(v).strip()]
    if not items:
        return None

    # Do not let an independent negated assertion silence a positive one.
    # Preserve the established priority across assertions, not just within one.
    priorities = (
        "partial_vs_complete_performance", "unsupported_causal_conclusion",
        "wrong_party_attribution", "missing_legal_condition",
        "procedural_prerequisite_omitted", "exception_or_reservation_omitted",
    )
    hits = (
        hit for assertion in _assertions(claim)
        if assertion.strip() and not _CLAIM_NEGATION_RE.search(assertion)
        if (hit := _check_assertion(assertion, items)) is not None
    )
    return min(hits, key=lambda hit: priorities.index(hit["category"]), default=None)


def _check_assertion(claim_text: str, items: list[tuple[str, str]]) -> dict[str, Any] | None:
    # 1. Partial vs complete performance.
    complete_hit = _COMPLETE_CLAIM_RE.search(claim_text)
    if complete_hit is not None and _PARTIAL_CLAIM_RE.search(claim_text) is None:
        for key, text in items:
            partial_hit = _PARTIAL_SOURCE_RE.search(text)
            if partial_hit is not None:
                return _build_hit("partial_vs_complete_performance", key, partial_hit.group(0), complete_hit.group(0))

    # 2. Unsupported causal conclusion.
    causal_hit = _CAUSAL_DEFINITIVE_CLAIM_RE.search(claim_text)
    if causal_hit is not None:
        for key, text in items:
            uncertain_hit = _CAUSAL_UNCERTAIN_SOURCE_RE.search(text)
            if uncertain_hit is not None:
                return _build_hit("unsupported_causal_conclusion", key, uncertain_hit.group(0), causal_hit.group(0))

    # 3. Wrong party attribution.
    party_hit = _wrong_party(claim_text, items)
    if party_hit is not None:
        return party_hit

    # 4. Missing legal condition.
    remedy_hit = _RIGHT_OR_REMEDY_CLAIM_RE.search(claim_text)
    if remedy_hit is not None:
        for key, text in items:
            for src_re, draft_re, _label in _CONDITION_GROUPS:
                src_cond = src_re.search(text)
                if src_cond is not None and draft_re.search(claim_text) is None:
                    return _build_hit("missing_legal_condition", key, src_cond.group(0), remedy_hit.group(0))

    # 5. Procedural prerequisite omitted.
    proc_effect = _PROCEDURAL_EFFECT_CLAIM_RE.search(claim_text)
    if proc_effect is not None:
        for key, text in items:
            for src_re, draft_re, _label in _PROCEDURAL_GROUPS:
                src_proc = src_re.search(text)
                if src_proc is not None and draft_re.search(claim_text) is None:
                    return _build_hit("procedural_prerequisite_omitted", key, src_proc.group(0), proc_effect.group(0))

    # 6. Exception or reservation omitted.
    abs_hit = _DRAFT_ABSOLUTE_RE.search(claim_text)
    if abs_hit is not None and _DRAFT_PRESERVES_EXCEPTION_RE.search(claim_text) is None:
        for key, text in items:
            exc_hit = _SOURCE_EXCEPTION_RE.search(text)
            if exc_hit is not None:
                return _build_hit("exception_or_reservation_omitted", key, exc_hit.group(0), abs_hit.group(0))

    return None
