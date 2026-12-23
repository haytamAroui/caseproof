"""Versioned, offline-verifiable Belgian legal corpus ingestion & freeze pipeline (PR #291).

Pure Python module (zero FastAPI, ORM, LLM SDK, or network imports).
Preserves original publisher bytes byte-identically, validates every derived article
span through the existing fail-closed loader (`load_corpus_config`), enforces ADR 0043
per-act edition coherence, records Justel/ELI URIs + effective dates + amendment history,
and packages immutable content-addressed ZIP packs (`encode_corpus_pack`).
"""
from __future__ import annotations

import hashlib
import re
import tempfile
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Literal

from application.litigation.consolidation_html import static_html_layer
from application.litigation.corpus import (
    HTML_KIND,
    PDF_KIND,
    ArticleRecord,
    CorpusError,
    _ws,
    check_derived_binding,
    is_article_span_boundary,
    is_structural_title,
    strip_footers,
)
from application.litigation.legal_references import LegalCorpusConfig, load_corpus_config
from application.litigation.local_corpus_library import (
    LocalCorpusLibrary,
    _toml,
    encode_corpus_pack,
)

PIPELINE_FREEZE_SCHEMA = "caseproof-belgian-corpus-freeze-v1"
DEFAULT_ACT_ALIASES: dict[str, str] = {
    "C.civ.": "belgium:code-civil",
    "Ger.W.": "belgium:code-judiciaire",
    "WER": "belgium:code-droit-economique",
}

_ARTICLE_HEAD_RE = re.compile(
    r"^\s*(?:Art\.|Article|Artikel)\s+((?:[IVXLCDM]+(?:\.[0-9]+(?:/[0-9]+)?(?:bis|ter|quater)?)|[0-9]+(?:\.[0-9]+)?(?:/[0-9]+)?(?:bis|ter|quater)?))(?:\.|\s)"
)


@dataclass(frozen=True)
class BelgianActSpec:
    act: str
    book: str
    parser_code: str
    title_fr: str
    title_nl: str
    eli_path: str
    default_effective_from: str


BELGIAN_ACT_CATALOG: tuple[BelgianActSpec, ...] = (
    BelgianActSpec(
        act="belgium:code-civil",
        book="book-5",
        parser_code="C.civ.",
        title_fr="Code civil — Livre 5 : Les obligations",
        title_nl="Burgerlijk Wetboek — Boek 5: Verbintenissen",
        eli_path="2022/04/28/2022A32058",
        default_effective_from="2023-01-01",
    ),
    BelgianActSpec(
        act="belgium:code-civil",
        book="book-8",
        parser_code="C.civ.",
        title_fr="Code civil — Livre 8 : La preuve",
        title_nl="Burgerlijk Wetboek — Boek 8: Bewijs",
        eli_path="2019/04/13/2019A12168",
        default_effective_from="2020-11-01",
    ),
    BelgianActSpec(
        act="belgium:code-judiciaire",
        book="part-1",
        parser_code="Ger.W.",
        title_fr="Code judiciaire — Première partie : Principes généraux",
        title_nl="Gerechtelijk Wetboek — Eerste deel : Algemene beginselen",
        eli_path="1967/10/10/1967101052",
        default_effective_from="1970-11-01",
    ),
    BelgianActSpec(
        act="belgium:code-judiciaire",
        book="part-4",
        parser_code="Ger.W.",
        title_fr="Code judiciaire — Quatrième partie : De la procédure civile",
        title_nl="Gerechtelijk Wetboek — Deel IV : Burgerlijke rechtspleging",
        eli_path="1967/10/10/1967101055",
        default_effective_from="1970-11-01",
    ),
    BelgianActSpec(
        act="belgium:code-droit-economique",
        book="wer-book-vi",
        parser_code="WER",
        title_fr="Code de droit économique — Livre VI",
        title_nl="Wetboek van economisch recht — Boek VI",
        eli_path="2013/02/28/2013A11134",
        default_effective_from="2014-05-31",
    ),
)


@dataclass(frozen=True)
class AmendmentRecord:
    date: str
    act_ref: str
    moniteur_date: str = ""
    summary: str = ""
    source_uri: str = ""

    def to_dict(self) -> dict[str, str]:
        data: dict[str, str] = {"date": self.date, "act_ref": self.act_ref}
        if self.moniteur_date:
            data["moniteur_date"] = self.moniteur_date
        if self.summary:
            data["summary"] = self.summary
        if self.source_uri:
            data["source_uri"] = self.source_uri
        return data


@dataclass(frozen=True)
class BelgianSourceBundle:
    act: str
    book: str
    language: Literal["fr", "nl"]
    version: str
    source_uri: str
    eli_uri: str
    acquired_at: str
    consolidated: bool
    original_bytes: bytes
    effective_from: str = ""
    effective_to: str = ""
    amendment_history: tuple[AmendmentRecord, ...] = ()
    source_artifact_kind: Literal["official_text_capture", "official_consolidated_pdf", "official_static_html", "synthetic"] = (
        "official_text_capture"
    )
    source_notes: str = ""
    original_text_layer: str = ""
    parser_aliases: Mapping[str, str] = field(default_factory=dict)
    article_overrides: Mapping[str, Mapping[str, Any]] = field(default_factory=dict)
    # Optional independently enumerated subset; entire original remains byte-identical.
    included_articles: tuple[str, ...] | None = None


@dataclass(frozen=True)
class IngestionPipelineResult:
    config: LegalCorpusConfig
    pack_bytes: bytes
    pack_sha256: str
    installed_digest: str | None
    skipped: tuple[dict[str, str], ...]
    freeze_receipt: dict[str, Any]


def split_official_capture(
    raw_text: str,
    *,
    artifact_kind: str = "official_text_capture",
    layer: bool = False,
) -> tuple[dict[str, str], list[dict[str, str]]]:
    """Split a captured Belgian legal text into `{article_number: article_text}`.

    Fails closed on duplicate headings within a capture. Articles whose span fails
    `check_derived_binding` are returned in `skipped` (or raise if duplicate).
    """
    cleaned = strip_footers(raw_text) if layer else raw_text
    lines = cleaned.splitlines()
    spans: dict[str, str] = {}
    duplicates: set[str] = set()
    skipped: list[dict[str, str]] = []

    i = 0
    while i < len(lines):
        match = _ARTICLE_HEAD_RE.match(lines[i])
        if match is None:
            i += 1
            continue
        article = match.group(1)
        j = i + 1
        while j < len(lines):
            # For PDF layers use the identical boundary rule as the loader. In
            # plain text, an ordinary line such as 'Titre de propriete ...' can
            # be body prose; only a numbered structural title ends its span.
            if _ARTICLE_HEAD_RE.match(lines[j]) or is_structural_title(lines[j]) or (
                layer and is_article_span_boundary(lines[j])
            ):
                break
            j += 1
        text = _ws(" ".join(ln for ln in lines[i:j] if ln.strip()))
        if article in spans:
            duplicates.add(article)
        spans[article] = text
        i = j

    if duplicates:
        raise CorpusError(f"duplicate article headings in capture: {sorted(duplicates)}")
    if not spans:
        raise CorpusError("no article headings found in capture")

    original_bytes = raw_text.encode("utf-8")
    accepted: dict[str, str] = {}
    for article, text in spans.items():
        try:
            check_derived_binding(artifact_kind, original_bytes, text, article, layer=layer)
        except CorpusError as exc:
            skipped.append({"article": article, "reason": str(exc)})
            continue
        accepted[article] = text
    return accepted, skipped


def _write_manifest_entry(entry: Mapping[str, Any]) -> str:
    lines = ["[[publication]]"]
    for key, value in entry.items():
        lines.append(f"{key} = {_toml(value)}")
    return "\n".join(lines) + "\n"


def _stage_and_load(
    staging: Path,
    bundles: Sequence[BelgianSourceBundle],
    *,
    act_aliases: Mapping[str, str],
    chosen_versions: Mapping[str, str],
    allow_partial: bool,
) -> tuple[LegalCorpusConfig, list[dict[str, str]], list[dict[str, Any]]]:
    if not bundles:
        raise CorpusError("at least one BelgianSourceBundle is required")
    staging.mkdir(parents=True, exist_ok=True)
    data_dir = staging / "data"
    data_dir.mkdir(exist_ok=True)

    manifest_blocks = ['format = "caseproof-corpus-manifest-v1"']
    skipped_all: list[dict[str, str]] = []
    originals_meta: list[dict[str, Any]] = []
    seen_keys: set[str] = set()

    for idx, bundle in enumerate(bundles):
        if bundle.language not in ("fr", "nl"):
            raise CorpusError(f"unsupported corpus language: {bundle.language!r}")
        if not bundle.original_bytes:
            raise CorpusError(f"empty original_bytes in bundle {bundle.act}/{bundle.book}/{bundle.language}")
        orig_sha = hashlib.sha256(bundle.original_bytes).hexdigest()
        ext = ".pdf" if bundle.source_artifact_kind == PDF_KIND else ".txt"
        orig_rel = f"data/src-{idx}{ext}"
        (staging / orig_rel).write_bytes(bundle.original_bytes)

        layer_rel = ""
        layer_sha = ""
        if bundle.source_artifact_kind in (PDF_KIND, HTML_KIND):
            layout = bundle.original_text_layer
            if bundle.source_artifact_kind == HTML_KIND:
                try:
                    generated = static_html_layer(bundle.original_bytes,bundle.language)
                except ValueError as exc:
                    raise CorpusError("HTML layout requires manual review") from exc
                if layout and layout != generated:
                    raise CorpusError("HTML layer differs from preserved original")
                layout = generated
            if not layout:
                raise CorpusError("official_consolidated_pdf bundle requires original_text_layer")
            layer_bytes = layout.encode("utf-8")
            layer_sha = hashlib.sha256(layer_bytes).hexdigest()
            layer_rel = f"data/src-{idx}-layer.txt"
            (staging / layer_rel).write_bytes(layer_bytes)
            capture_text = layout
            split_kind = "official_text_capture"
            use_layer = bundle.source_artifact_kind == PDF_KIND
        else:
            try:
                capture_text = bundle.original_bytes.decode("utf-8")
            except UnicodeDecodeError as exc:
                raise CorpusError(f"capture is not valid UTF-8: {bundle.act}/{bundle.book}/{bundle.language}") from exc
            split_kind = bundle.source_artifact_kind
            use_layer = False

        articles, skipped = split_official_capture(capture_text, artifact_kind=split_kind, layer=use_layer)
        if skipped and not allow_partial:
            raise CorpusError(f"articles failed strict span binding in {bundle.book}/{bundle.language}: {skipped}")
        for item in skipped:
            skipped_all.append({
                "act": bundle.act,
                "book": bundle.book,
                "language": bundle.language,
                **item,
            })

        if bundle.included_articles is not None:
            selection = frozenset(bundle.included_articles)
            if (not selection or len(selection) != len(bundle.included_articles) or not selection <= articles.keys()):
                raise CorpusError("explicit provision subset missing or duplicated")
            articles = {k: v for k, v in articles.items() if k in selection}

        originals_meta.append({
            "act": bundle.act,
            "book": bundle.book,
            "language": bundle.language,
            "version": bundle.version,
            "source_artifact_kind": bundle.source_artifact_kind,
            "source_uri": bundle.source_uri,
            "eli_uri": bundle.eli_uri,
            "acquired_at": bundle.acquired_at,
            "consolidated": bundle.consolidated,
            "original_sha256": orig_sha,
            "byte_length": len(bundle.original_bytes),
            "articles_ingested": len(articles),
        })

        for art_idx, (article, text) in enumerate(sorted(articles.items())):
            key = f"{bundle.act}#{article}#{bundle.language}#{bundle.version}"
            if key in seen_keys:
                raise CorpusError(f"duplicate article identity across bundles: {key}")
            seen_keys.add(key)

            derived_rel = f"data/src-{idx}-art-{art_idx}.txt"
            (staging / derived_rel).write_text(text, encoding="utf-8")

            override = bundle.article_overrides.get(article) or {}
            eff_from = str(override.get("effective_from", bundle.effective_from))
            eff_to = str(override.get("effective_to", bundle.effective_to))
            eli_uri = str(override.get("eli_uri", bundle.eli_uri))
            raw_amendments = override.get("amendment_history")
            if raw_amendments is not None:
                amendments = [
                    a.to_dict() if isinstance(a, AmendmentRecord) else dict(a)
                    for a in raw_amendments
                ]
            else:
                amendments = [a.to_dict() for a in bundle.amendment_history]

            entry: dict[str, Any] = {
                "act": bundle.act,
                "article": article,
                "language": bundle.language,
                "version": bundle.version,
                "source_uri": bundle.source_uri,
                "acquired_at": bundle.acquired_at,
                "consolidated": bundle.consolidated,
                "original_file": orig_rel,
                "original_sha256": orig_sha,
                "derived_file": derived_rel,
                "source_artifact_kind": bundle.source_artifact_kind,
                "source_notes": bundle.source_notes,
            }
            if layer_rel:
                entry["original_text_layer_file"] = layer_rel
                entry["original_text_layer_sha256"] = layer_sha
            elif override.get("body_start"):
                entry["body_start"] = str(override["body_start"])
            if eff_from:
                entry["effective_from"] = eff_from
            if eff_to:
                entry["effective_to"] = eff_to
            if eli_uri:
                entry["eli_uri"] = eli_uri
            if amendments:
                entry["amendment_history"] = amendments
            manifest_blocks.append(_write_manifest_entry(entry))

    (staging / "corpus-manifest.toml").write_text("\n\n".join(manifest_blocks) + "\n", encoding="utf-8")

    alias_lines = ["[act_aliases]"]
    for code, target in sorted(act_aliases.items()):
        alias_lines.append(f"{_toml(code)} = {_toml(target)}")
    alias_lines.append("")
    alias_lines.append("[chosen_versions]")
    for act_id, ver in sorted(chosen_versions.items()):
        alias_lines.append(f"{_toml(act_id)} = {_toml(ver)}")
    (staging / "act-aliases.toml").write_text("\n".join(alias_lines) + "\n", encoding="utf-8")

    config = load_corpus_config(staging)
    if config.failures:
        raise CorpusError("corpus ingestion failed closed: " + "; ".join(config.failures[:5]))
    if not config.records:
        raise CorpusError("corpus ingestion produced zero articles")
    return config, skipped_all, originals_meta


def ingest_belgian_sources_to_pack(
    bundles: Sequence[BelgianSourceBundle],
    *,
    act_aliases: Mapping[str, str] | None = None,
    chosen_versions: Mapping[str, str] | None = None,
    library_dir: Path | None = None,
    allow_partial: bool = False,
) -> IngestionPipelineResult:
    """Ingest, validate, freeze, and optionally install a Belgian legal corpus pack."""
    merged_aliases = dict(DEFAULT_ACT_ALIASES if act_aliases is None else act_aliases)
    for bundle in bundles:
        merged_aliases.update(bundle.parser_aliases)

    versions_by_act: dict[str, set[str]] = {}
    for bundle in bundles:
        versions_by_act.setdefault(bundle.act, set()).add(bundle.version)
    resolved_chosen = dict(chosen_versions or {})
    # Enforce ADR 0043 edition coherence at freeze time.
    for act_id, versions in sorted(versions_by_act.items()):
        if len(versions) > 1 and act_id not in resolved_chosen:
            raise CorpusError(
                f"ADR 0043 edition coherence violation: act {act_id!r} has versions {sorted(versions)} with no chosen_versions entry"
            )
        if act_id not in resolved_chosen and len(versions) == 1:
            resolved_chosen[act_id] = next(iter(versions))

    with tempfile.TemporaryDirectory(prefix="caseproof-belgian-ingest-") as tmp:
        config, skipped, originals_meta = _stage_and_load(
            Path(tmp),
            bundles,
            act_aliases=merged_aliases,
            chosen_versions=resolved_chosen,
            allow_partial=allow_partial,
        )
    pack_bytes = encode_corpus_pack(config)
    pack_sha = config.pack_sha256
    installed: str | None = None
    if library_dir is not None:
        installed = LocalCorpusLibrary(library_dir).install(pack_bytes)

    coverage: dict[str, dict[str, int]] = {}
    for rec in config.records:
        bucket = coverage.setdefault(rec.act, {})
        bucket[rec.language] = bucket.get(rec.language, 0) + 1

    receipt: dict[str, Any] = {
        "schema": PIPELINE_FREEZE_SCHEMA,
        "pack_sha256": pack_sha,
        "pack_byte_length": len(pack_bytes),
        "network_used": False,
        "articles_total": len(config.records),
        "coverage_by_act_language": {k: dict(sorted(v.items())) for k, v in sorted(coverage.items())},
        "act_aliases": dict(sorted(merged_aliases.items())),
        "chosen_versions": dict(sorted(resolved_chosen.items())),
        "original_documents": originals_meta,
        "skipped": skipped,
        "installed_digest": installed,
    }
    return IngestionPipelineResult(
        config=config,
        pack_bytes=pack_bytes,
        pack_sha256=pack_sha,
        installed_digest=installed,
        skipped=tuple(skipped),
        freeze_receipt=receipt,
    )


def _selected_articles(config: LegalCorpusConfig) -> dict[str, ArticleRecord]:
    """Project the selected edition of each act, never individual historical fallback rows."""
    by_act: dict[str, set[str]] = {}
    for record in config.records:
        by_act.setdefault(record.act, set()).add(record.version)
    chosen = dict(config.chosen_versions)
    for act, edition in chosen.items():
        if edition not in by_act.get(act, set()):
            raise CorpusError(f"requested edition {edition!r} absent for act {act!r}")
    for act, editions in by_act.items():
        if act not in chosen:
            if len(editions) != 1:
                raise CorpusError(f"ambiguous editions for act {act!r}; choose a version")
            chosen[act] = next(iter(editions))
    result: dict[str, ArticleRecord] = {}
    for record in config.records:
        if record.version == chosen[record.act]:
            if record.base_key in result:
                raise CorpusError(f"duplicate article in selected edition: {record.key}")
            result[record.base_key] = record
    return result


def compare_corpus_editions(older: LegalCorpusConfig, newer: LegalCorpusConfig) -> dict[str, Any]:
    """Deterministically diff two frozen corpus editions by `(act, article, language)`."""
    old_map = _selected_articles(older)
    new_map = _selected_articles(newer)
    old_keys = set(old_map)
    new_keys = set(new_map)

    added = sorted(new_keys - old_keys)
    removed = sorted(old_keys - new_keys)
    text_modified: list[dict[str, str]] = []
    metadata_modified: list[dict[str, Any]] = []

    for key in sorted(old_keys & new_keys):
        o = old_map[key]
        n = new_map[key]
        if o.derived_sha256 != n.derived_sha256:
            text_modified.append({
                "base_key": key,
                "old_version": o.version,
                "new_version": n.version,
                "old_sha256": o.derived_sha256,
                "new_sha256": n.derived_sha256,
            })
        meta_diffs: list[str] = []
        for attr in ("effective_from", "effective_to", "eli_uri", "source_uri", "consolidated"):
            if getattr(o, attr) != getattr(n, attr):
                meta_diffs.append(attr)
        if o.amendment_history != n.amendment_history:
            meta_diffs.append("amendment_history")
        if meta_diffs:
            metadata_modified.append({
                "base_key": key,
                "changed_fields": meta_diffs,
            })

    return {
        "older_pack_sha256": older.pack_sha256,
        "newer_pack_sha256": newer.pack_sha256,
        "added": added,
        "removed": removed,
        "text_modified": text_modified,
        "metadata_modified": metadata_modified,
    }
