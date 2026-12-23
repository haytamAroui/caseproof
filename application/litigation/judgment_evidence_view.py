"""Separate Belgian judgment section for a host report. No statute or AI verdicts here."""

from __future__ import annotations

from dataclasses import asdict, dataclass

from application.litigation.judgment_references import Citation, SelectedCopies, review_judgment


@dataclass(frozen=True)
class PinnedJudgmentRow:
    citation: Citation
    copy_id: str
    source_sha256: str


def judgment_section(
    repo: SelectedCopies, signed_matter: str, rows: tuple[PinnedJudgmentRow, ...], *, export: bool
) -> dict[str, object]:
    """Output is private to the current signed request. Never publish or cache it as an unrestricted file."""
    return {
        "section": "selected_belgian_judgments_v1",
        "scope": "reviewed_copies_not_a_comprehensive_search",
        "holding_relevance_and_later_treatment": "for_lawyer_review",
        "examined_rows": min(100, len(rows)),
        "omitted_rows": max(0, len(rows) - 100),
        "rows": [
            asdict(
                review_judgment(
                    repo,
                    signed_matter,
                    row.citation,
                    copy_id=row.copy_id,
                    expected_sha=row.source_sha256,
                    export_excerpt=export,
                )
            )
            for row in rows[:100]
        ],
    }
