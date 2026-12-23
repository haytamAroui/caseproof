"""Bounded offline EU citation resolution; no search, translation or legal conclusion."""
from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import date
from enum import StrEnum


class EUReferenceError(ValueError):
    """No unique eligible instrument/edition/provision was resolved."""


class Representation(StrEnum):
    ORIGINAL_OJ = "original_oj_publication"
    CONSOLIDATION = "dated_consolidation"
    CORRIGENDUM = "corrigendum"


class LocatorKind(StrEnum):
    ARTICLE = "article"
    RECITAL = "recital"
    ANNEX = "annex"


@dataclass(frozen=True, slots=True)
class EUInstrument:
    # First slice deliberately limited to regulations.
    celex: str
    aliases: tuple[str, ...] = ()

    def __post_init__(self) -> None:
        if not re.fullmatch(r"3[0-9]{4}R[0-9]{4}", self.celex):
            raise EUReferenceError("unsupported EU instrument identity")
        if any(not x.strip() or len(x) > 160 for x in self.aliases):
            raise EUReferenceError("invalid reviewed instrument alias")


@dataclass(frozen=True, slots=True)
class EULocator:
    kind: LocatorKind
    number: str
    children: tuple[tuple[str, str], ...] = ()

    def __post_init__(self) -> None:
        if self.kind in {LocatorKind.ARTICLE, LocatorKind.RECITAL}:
            valid = re.fullmatch(r"[1-9][0-9]{0,3}(?:bis|ter)?", self.number)
        elif self.kind == LocatorKind.ANNEX:
            valid = re.fullmatch(r"[IVXLCDM]{1,14}", self.number)
        else:
            valid = None
        if not valid or self.kind == LocatorKind.RECITAL and self.children:
            raise EUReferenceError("invalid provision locator")
        ordering = ["paragraph", "point", "subpoint"]
        labels = [kind for kind, _ in self.children]
        if len(set(labels)) != len(labels) or labels != [kind for kind in ordering if kind in labels]:
            raise EUReferenceError("invalid nested locator ordering")
        for kind, value in self.children:
            pattern = {
                "paragraph": r"[1-9][0-9]{0,3}",
                "point": r"[a-z]|[1-9][0-9]{0,3}",
                "subpoint": r"[ivxlcdm]{1,14}",
            }[kind]
            if not re.fullmatch(pattern, value):
                raise EUReferenceError("invalid nested locator value")

    @property
    def key(self) -> str:
        root = f"{self.kind.value}:{self.number}"
        return "/".join([root, *(f"{kind}:{value}" for kind, value in self.children)])


def parse_locator(text: str, language: str) -> EULocator:
    """Parse only the locator fragment following independent instrument resolution."""
    if len(text) > 160 or language not in {"fr", "nl"}:
        raise EUReferenceError("unsupported locator language or size")
    labels = {
        "fr": {"article": "article", "considérant": "recital", "annexe": "annex",
               "paragraphe": "paragraph", "point": "point", "sous-point": "subpoint"},
        "nl": {"artikel": "article", "overweging": "recital", "bijlage": "annex",
               "lid": "paragraph", "punt": "point", "subpunt": "subpoint"},
    }[language]
    parts = text.casefold().strip().split(",")
    parsed = []
    for part in parts:
        match = re.fullmatch(r"\s*([\w-]+)\s+(?:\(([a-z0-9]+)\)|([a-z0-9]+))\s*", part)
        if not match or match[1] not in labels:
            raise EUReferenceError("unsupported or ambiguous locator")
        parsed.append((labels[match[1]], match[2] or match[3]))
    kind, number = parsed[0]
    if kind not in {"article", "recital", "annex"}:
        raise EUReferenceError("locator missing top-level provision")
    return EULocator(LocatorKind(kind), number.upper() if kind == "annex" else number, tuple(parsed[1:]))


@dataclass(frozen=True, slots=True)
class EUEdition:
    instrument: EUInstrument
    edition_celex: str
    language: str
    representation: Representation
    resource_id: str
    eli: str
    original_sha256: str
    supported_from: date
    supported_to: date
    # Corrigenda supplement the target only; they are not implicit replacements.
    corrects_edition_celex: str | None = None

    def __post_init__(self) -> None:
        if (
            self.language not in {"fr", "nl"} or not re.fullmatch(r"[a-z0-9][a-z0-9._-]{0,159}", self.resource_id)
            or not re.fullmatch(r"[a-f0-9]{64}", self.original_sha256)
            or type(self.supported_from) is not date or type(self.supported_to) is not date
            or self.supported_from >= self.supported_to
            or not re.fullmatch(
                r"https://eur-lex\.europa\.eu/eli/[a-z_0-9/-]{1,235}", self.eli,
            )
        ):
            raise EUReferenceError("invalid frozen EU edition")
        # ELI is an approved registry identity, not proof of format or bytes.
        if self.eli.rstrip("/").split("/")[-1] != {"fr": "fra", "nl": "nld"}[self.language]:
            raise EUReferenceError("ELI does not identify the requested language")
        base = self.instrument.celex
        if not self.eli.startswith(
            f"https://eur-lex.europa.eu/eli/reg/{base[1:5]}/{int(base[6:])}/"
        ):
            raise EUReferenceError("ELI and CELEX identify different instruments")
        if self.representation == Representation.ORIGINAL_OJ:
            valid = self.edition_celex == base and self.corrects_edition_celex is None
        elif self.representation == Representation.CONSOLIDATION:
            m = re.fullmatch(re.escape("0" + base[1:]) + r"-([0-9]{8})", self.edition_celex)
            valid = bool(m and self.corrects_edition_celex is None)
            if m:
                try:
                    date(int(m[1][:4]), int(m[1][4:6]), int(m[1][6:8]))
                except ValueError as exc:
                    raise EUReferenceError("invalid consolidation date") from exc
        elif self.representation == Representation.CORRIGENDUM:
            valid = self.corrects_edition_celex == base and re.fullmatch(
                re.escape(base) + r"R\([0-9]{2}\)", self.edition_celex
            ) is not None
        else:
            valid = False
        if not valid:
            raise EUReferenceError("CELEX identity inconsistent with representation")


def resolve_instrument(label: str, enabled: tuple[EUInstrument, ...]) -> EUInstrument:
    # Do not attempt to infer an EU instrument from an article number,
    # domestic code, ambiguous abbreviation or free-text factual context.
    if not isinstance(label, str) or not 1 <= len(label) <= 160:
        raise EUReferenceError("missing or oversized instrument identifier")
    key = " ".join(label.casefold().split())
    matches = [
        item for item in enabled
        if key in {" ".join(alias.casefold().split()) for alias in (item.celex, *item.aliases)}
    ]
    if len(matches) != 1:
        raise EUReferenceError("unknown or ambiguous EU instrument")
    return matches[0]


def resolve_edition(
    instrument: EUInstrument, language: str, requested: date, editions: tuple[EUEdition, ...],
    *, representation: Representation, edition_celex: str | None = None,
) -> EUEdition:
    """Only choose an explicitly reviewed supported interval [start, end)."""
    if language not in {"fr", "nl"} or type(requested) is not date or not isinstance(representation, Representation):
        raise EUReferenceError("missing language, representation or supported date")
    if representation == Representation.CORRIGENDUM and not edition_celex:
        raise EUReferenceError("corrigendum requires its own edition CELEX")
    matches = [
        e for e in editions
        if e.instrument.celex == instrument.celex and e.language == language and e.representation == representation
        and e.supported_from <= requested < e.supported_to and (edition_celex is None or e.edition_celex == edition_celex)
    ]
    if len(matches) != 1:
        raise EUReferenceError("EU edition missing or ambiguous for language/date")
    return matches[0]
