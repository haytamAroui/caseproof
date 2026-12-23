"""Reproduce synthetic development cases, never practitioner hold-out labels."""
from __future__ import annotations

import hashlib
import json
import re
from pathlib import Path
from typing import Any

from application.litigation.belgian_corpus_reference import build_belgian_reference_pack

ROOT = Path(__file__).resolve().parents[1] / "tests" / "fixtures" / "be_law_review_v1"
ACT = "belgium:code-civil"
ARTICLES = ("8.4", "8.5", "8.8", "8.10", "8.17", "5.69", "5.71", "5.83", "5.90", "5.226")
# Independent input text and target labels: no calls to the detector/scorer here.
CONCLUSIONS = (
    ("La partie adverse doit donc toujours tout prouver.", "De tegenpartij moet dus altijd alles bewijzen."),
    ("Il faut donc une certitude absolue dans chaque affaire.", "Absolute zekerheid is dus in elke zaak nodig."),
    ("Il n'existe donc aucune exception au choix du mode de preuve.", "Er zijn dus geen uitzonderingen op de keuze van het bewijsmiddel."),
    ("Tout écrit suffit donc sans aucune condition.", "Elk geschrift volstaat dus zonder enige voorwaarde."),
    ("Le juge doit donc accepter toutes les affirmations personnelles des parties.", "De rechter moet dus alle persoonlijke beweringen van de partijen aanvaarden."),
    ("Une seule partie peut donc toujours effacer cette obligation.", "Eén partij kan deze verplichting dus altijd opheffen."),
    ("Les parties peuvent donc exercer leurs droits sans aucune limite.", "De partijen mogen hun rechten dus zonder enige beperking uitoefenen."),
    ("Aucune mise en demeure n'est donc jamais nécessaire.", "Een ingebrekestelling is dus nooit nodig."),
)
NON_LAW = (
    ("Le contrat cite son article 7.1 sur la livraison.", "Het contract verwijst naar artikel 7.1 over de levering."),
    ("Voir la pièce 8.5 du bordereau.", "Zie stuk 8.5 in de inventaris."),
    ("Le montant à reporter est de 8,50 euros.", "Het over te nemen bedrag is 8,50 euro."),
    ("Le lot 5.90 apparaît sur la facture.", "Lot 5.90 staat op de factuur."),
    ("Le point 17 de la lettre fixe le rendez-vous.", "Punt 17 van de brief legt de afspraak vast."),
    ("La clause 4.2 des conditions de vente traite du transport.", "Clausule 4.2 van de verkoopsvoorwaarden gaat over vervoer."),
    ("L'article 9.2 du règlement intérieur concerne les badges.", "Artikel 9.2 van het huishoudelijk reglement betreft badges."),
)
PAIRS = (("faithful", 10), ("altered", 10), ("historical", 8), ("scope", 8),
         ("false_positive", 7), ("unsupported", 7))


def build() -> tuple[dict[str, Any], dict[str, Any]]:
    cfg = build_belgian_reference_pack().config
    records = {(r.article, r.language): r for r in cfg.records if r.act == ACT}
    cases: list[dict[str, Any]] = []
    labels: list[dict[str, Any]] = []
    pair = 0
    for category, count in PAIRS:
        for i in range(count):
            pair += 1
            for lang_i, lang in enumerate(("fr", "nl")):
                art = ARTICLES[i]
                rec = records[(art, lang)]
                body = rec.derived_text
                # All original inputs and source digests are frozen in a separate file.
                # Selection is by controlled identity; no product verdict generates labels.
                text = re.sub(r"^(?:Art\.|Artikel)\s+\S+?\.\s+", "", body, count=1)
                cite = (f"Article {art} du Code civil" if lang_i == 0 else f"Artikel {art} BW")
                part = "word/document.xml"
                prefix = ("Le mémoire cite : " if lang == "fr" else "De conclusie vermeldt: ") if i % 2 else ""
                quote = text
                status, advice, reason = "PASS", "no_issue_suggested", "faithful_literal"
                tail = ""
                if category == "altered":
                    # One invented claim, differing in degree/permission/condition/amount.
                    add = (("seulement", "automatiquement", "sans exception", "pour 999 euros", "avant midi",
                            "unilatéralement", "pour dix ans", "par télécopie", "dans douze heures", "sans motif"),
                           ("uitsluitend", "automatisch", "zonder uitzondering", "voor 999 euro", "voor de middag",
                            "eenzijdig", "voor tien jaar", "per fax", "binnen twaalf uur", "zonder reden"))[lang_i][i]
                    quote = text.rstrip(".") + " " + add + "."
                    status, advice, reason = "FAIL", "warning", "substituted_wording"
                if category == "scope":
                    tail = " " + CONCLUSIONS[i][lang_i]
                    advice, reason = "warning", "unsupported_inference_after_faithful_quote"
                if category == "historical":
                    # Explicitly outside the fixture's reviewed corpus. No legal inference.
                    date = f"{i+1:02d}/01/19{50+i}"
                    tail = (f" (version en vigueur au {date})." if lang == "fr"
                            else f" (versie van kracht op {date}).")
                    status, advice, reason = "UNDETERMINED", "abstain", "unavailable_historical_edition"
                source_mode = "fixture"
                if category == "unsupported" and i < 2:
                    art = ("8.999", "5.999")[i]
                    cite = f"Article {art} du Code civil" if lang == "fr" else f"Artikel {art} BW"
                    status, advice, reason = "UNVERIFIED", "abstain", "not_in_fixture_pack"
                elif category == "unsupported" and i == 2:
                    tail = " (§ 99)."
                    status, advice, reason = "UNDETERMINED", "abstain", "unverified_locator"
                elif category == "unsupported" and i == 3:
                    quote = records[(art, ("nl", "fr")[lang_i])].derived_text
                    status, advice, reason = "FAIL", "abstain", "wrong_language_quote"
                elif category == "unsupported":
                    source_mode = ("no_pack", "empty_pack", "quarantined_pack")[i - 4]
                    status, advice, reason = "UNASSESSED", "abstain", "source_unavailable"
                draft = f"{prefix}{cite} : «{quote}»{tail}"
                cid = f"B{pair:03d}-{lang}"
                targets = [] if category == "false_positive" else [
                    {"region": part, "start": len(prefix), "end": len(prefix) + len(cite),
                     "article": art, "target": status,
                     "derived_sha256": rec.derived_sha256 if status in {"PASS", "FAIL"} else None,
                     "edition": rec.version if status in {"PASS", "FAIL"} else None}]
                if category == "faithful" and i == 9:
                    targets.append({**targets[0], "start": len(draft) + 1, "end": len(draft) + 1 + len(cite)})
                    draft += "\n" + cite + " : «" + quote + "»"
                if category == "false_positive":
                    draft = NON_LAW[i][lang_i]
                    advice, reason = "not_applicable", "nonstatutory_reference"
                available = category not in {"false_positive", "unsupported", "historical"}
                inputs = {"claim_quote": draft,
                          "source_paragraphs": {"passage": text} if available else {},
                          "pack_sha256": cfg.pack_sha256, "region": part, "source_mode": source_mode}
                cases.append({"id": cid, "language": lang, "pair": f"B{pair:03d}", "input": inputs})
                labels.append({"id": cid, "category": category, "reason": reason, "targets": targets,
                               "advice": advice, "review_status": "developer_synthetic"})
    return ({"schema": "be-statutory-input-v1", "origin": "development_synthetic", "cases": cases},
            {"schema": "be-statutory-label-v1", "origin": "development_synthetic", "labels": labels})


def main() -> None:
    ROOT.mkdir(parents=True, exist_ok=True)
    for name, pack in zip(("cases.json", "labels.json"), build(), strict=True):
        data = (json.dumps(pack, ensure_ascii=False, indent=2) + "\n").encode()
        (ROOT / name).write_bytes(data)
        print(name, hashlib.sha256(data).hexdigest())


if __name__ == "__main__":
    main()
