"""Offline Lexifina historical *leads*, never evidence of a legally applicable edition.

Only the operator's pinned, full Git object history is read. An article binding
belongs to the discovery index, not to an arbitrary dossier-supplied path. No
text returned by this adapter may become an ArticleRecord or model prompt.
"""
from __future__ import annotations

import hashlib
import os
import re
import subprocess
import time
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import date
from pathlib import Path, PurePosixPath
from typing import Literal

LEXIFINA_PIN = "7023dea256288742b76655079a4c4722555975d4"
Edition = Literal["NOT_ESTABLISHED"]
HistorySource = Literal["lexifina/belgium-law", "synthetic:test"]
HistoryStatus = Literal["HISTORICAL_LEAD", "UNAVAILABLE", "AMBIGUOUS"]
Reason = Literal[
    "historical_lead_only", "date_required", "invalid_requested_date",
    "historical_language_unavailable", "adapter_not_built", "historical_binding_missing",
    "historical_binding_ambiguous", "historical_snapshot_unknown", "after_observed_snapshot",
    "history_unavailable", "history_shallow", "history_not_linear",
    "history_provenance_missing", "history_not_found", "history_limit",
    "history_path_unbound", "history_identity_ambiguous", "history_missing_trailer",
    "history_ambiguous_dates", "history_before_first_record", "history_gap_reported",
    "retroactive_timing", "mirror_article_absent", "mirror_text_unavailable",
]
_SHA = re.compile(r"[0-9a-f]{40}\Z")
_PATH = re.compile(r"[a-z0-9][a-z0-9._/-]{0,299}\.md\Z")
_DATE = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}\Z")
_ARTICLE = re.compile(r"art-[0-9]+(?:-[0-9]+)*(?:-[a-z]+)?\.md\Z")
_IDENTIFIER = re.compile(
    r"([1-9][0-9]{0,3}(?:[./-][0-9]{1,4})*)(bis|ter|quater|quinquies|sexies|"
    r"septies|octies|novies|decies)?\Z",
)
# These are bounded layout aliases, not arbitrary paths accepted from drafts.
_PATH_ROOTS = {
    "belgium:code-civil": ("code/civil/", "code-civil/"),
    "belgium:old-code-civil": (
        "code/civil-ancien/", "code/ancien-civil/", "code/ancien-code-civil/", "ancien-code-civil/",
    ),
    "belgium:code-judiciaire": ("code/judiciaire/", "code-judiciaire/"),
}
_MAX_EVENTS = 256
_MAX_BLOB = 2 * 1024 * 1024
_MAX_PROVENANCE = 8 * 1024 * 1024
_TIMEOUT_SECONDS = 30.0
_SCOPE: dict[str, tuple[str, ...]] = {
    "belgium:code-civil": ("Code civil (2019-):", "Code civil:"),
    "belgium:old-code-civil": ("Ancien Code civil:",),
    "belgium:code-judiciaire": ("Code judiciaire (10 octobre 1967):",),
}


def _day(value: str) -> date:
    if not _DATE.fullmatch(value):
        raise ValueError("invalid ISO day")
    return date.fromisoformat(value)


def _path(value: str) -> str:
    if (
        not _PATH.fullmatch(value)
        or PurePosixPath(value).as_posix() != value
        or any(p in {"..", "."} for p in PurePosixPath(value).parts)
    ):
        raise ValueError("invalid repository path")
    return value


def _article_path(value: str) -> str:
    _path(value)
    if not _ARTICLE.fullmatch(PurePosixPath(value).name):
        raise ValueError("invalid article path")
    return value


def _validate_binding_identity(act: str, article: str, subdivision: str | None, path: str) -> None:
    known = _PATH_ROOTS.get(act, ())
    if not any(path.startswith(prefix) for prefix in known):
        raise ValueError("article path outside bound act")
    match = _IDENTIFIER.fullmatch(article)
    if not match:
        raise ValueError("invalid provision identity")
    expected = [str(int(n)) for n in re.split(r"[./-]", match[1])]
    if match[2]:
        expected.append(match[2])
    actual = [
        str(int(token)) if token.isdigit() else token
        for token in PurePosixPath(path).stem.removeprefix("art-").split("-")
    ]
    if expected != actual:
        raise ValueError("article path does not match provision identifier")
    if act == "belgium:code-civil" and (
        subdivision not in {"book-5", "book-8"} or subdivision != "book-" + expected[0]
    ):
        raise ValueError("article does not belong to bound civil book")
    if act == "belgium:old-code-civil" and subdivision is not None:
        raise ValueError("unsupported old civil code subdivision")
    if act == "belgium:code-judiciaire" and subdivision not in {f"part-{n}" for n in range(1, 9)}:
        raise ValueError("unsupported judicial code subdivision")


@dataclass(frozen=True)
class HistoricalBinding:
    """Trusted configuration locator for an exact discovery identity, not a document input.

    previous_paths are explicit old paths for the same article (e.g. the
    mirror's documented November 2026 layout move). Renumbering is not a
    path move and is not accepted automatically.
    """
    act: str
    subdivision: str | None
    article: str
    language: str
    path: str
    previous_paths: tuple[str, ...] = ()
    observed_on: date | None = None

    def __post_init__(self) -> None:
        _article_path(self.path)
        _validate_binding_identity(self.act, self.article, self.subdivision, self.path)
        for previous in self.previous_paths:
            _article_path(previous)
            _validate_binding_identity(self.act, self.article, self.subdivision, previous)
            if PurePosixPath(previous).name != PurePosixPath(self.path).name:
                raise ValueError("renumbering is not a historical path alias")
        if self.observed_on is not None and type(self.observed_on) is not date:
            raise ValueError("invalid observation date")


@dataclass(frozen=True)
class HistoricalQuery:
    act: str
    subdivision: str | None
    article: str
    language: str
    requested_date: date | None


@dataclass(frozen=True)
class HistoricalTiming:
    """Dates reported by pinned reconstruction notes; neither is independently verified."""
    reported_effective_date: date
    reported_publication_date: date
    amending_act_label: str
    provenance_blob_sha: str
    provenance_path: str = "REPRODUCE.md"


@dataclass(frozen=True)
class HistoricalLead:
    repository: HistorySource
    synthetic: bool
    pinned_commit: str
    history_commit: str
    article_blob_sha: str
    article_sha256: str
    article_path_at_commit: str
    mirror_in_force_trailer: date
    git_author_timestamp: str
    git_committer_timestamp: str
    amending_act_label: str | None  # Git attribution only, not verified legal identity.
    observation_upper_bound: date
    provenance_blob_sha: str
    provenance_sha256: str
    timing: HistoricalTiming | None
    edition: Edition = "NOT_ESTABLISHED"


@dataclass(frozen=True)
class HistoricalLeadResult:
    status: HistoryStatus
    reason: Reason
    requested_date: date | None
    lead: HistoricalLead | None = None
    timing: HistoricalTiming | None = None
    edition: Edition = "NOT_ESTABLISHED"


class _HistoryError(ValueError):
    def __init__(self, reason: Reason) -> None:
        super().__init__(reason)
        self.reason = reason


@dataclass(frozen=True)
class _Event:
    commit: str
    path: str
    day: date
    authored: str
    committed: str
    attribution: str | None
    change: str


def _git_oid(kind: bytes, raw: bytes) -> str:
    # Git's SHA-1 object-format identity check is not CaseProof authority;
    # the lead also carries raw-content SHA-256 digests.
    object_bytes = kind + b" " + str(len(raw)).encode("ascii") + b"\x00" + raw
    return hashlib.sha1(object_bytes, usedforsecurity=False).hexdigest()


class _Git:
    """Bounded subprocess interface; no Git transport, replacement refs or worktree content."""

    def __init__(self, repo: Path) -> None:
        self.repo = repo.resolve()
        self.deadline = time.monotonic() + _TIMEOUT_SECONDS
        # Do not inherit Git plumbing, credential helpers, hooks or repository selectors.
        self.env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
        self.env.update(
            GIT_CONFIG_GLOBAL=os.devnull, GIT_CONFIG_NOSYSTEM="1",
            GIT_NO_REPLACE_OBJECTS="1", GIT_NO_LAZY_FETCH="1",
            GIT_OPTIONAL_LOCKS="0", GIT_TERMINAL_PROMPT="0", GIT_PROTOCOL_FROM_USER="0",
            GIT_ALLOW_PROTOCOL="",
            LC_ALL="C", GIT_PAGER="cat",
        )

    def run(self, *args: str) -> bytes:
        remaining = self.deadline - time.monotonic()
        if remaining <= 0:
            raise _HistoryError("history_limit")
        try:
            proc = subprocess.run(
                ["git", "--no-pager", "--literal-pathspecs", "-c", "protocol.allow=never",
                 "-c", f"core.hooksPath={os.devnull}", "-C", str(self.repo), *args],
                env=self.env, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                timeout=remaining, check=True,
            )
        except subprocess.TimeoutExpired as exc:
            raise _HistoryError("history_limit") from exc
        except (OSError, subprocess.CalledProcessError) as exc:
            raise _HistoryError("history_unavailable") from exc
        return proc.stdout

    def verify_pin(self, pin: str) -> None:
        if self.run("cat-file", "-t", pin).strip() != b"commit" or (
            _git_oid(b"commit", self.run("cat-file", "commit", pin)) != pin
        ):
            raise _HistoryError("history_unavailable")
        if self.run("rev-parse", "--is-shallow-repository").strip() != b"false":
            raise _HistoryError("history_shallow")
        # A local graft could change the apparent ancestry of an otherwise valid SHA.
        grafts = self.run("rev-parse", "--git-path", "info/grafts").decode("utf-8").strip()
        if (self.repo / grafts).exists() or self.run(
            "rev-list", "--merges", "--max-count=1", pin,
        ).strip():
            raise _HistoryError("history_not_linear")

    def blob(self, commit: str, path: str, limit: int) -> tuple[str, str] | None:
        tree = self.run("ls-tree", "-z", commit, "--", path)
        if not tree:
            return None
        match = re.fullmatch(rb"100644 blob ([0-9a-f]{40})\t([^\x00]+)\x00", tree)
        if not match or match[2] != path.encode("ascii"):
            raise _HistoryError("history_unavailable")
        oid = match[1].decode("ascii")
        size = self.run("cat-file", "-s", oid).strip()
        if not size.isdigit() or len(size) > 10 or int(size) > limit:
            raise _HistoryError("history_limit")
        raw = self.run("cat-file", "blob", oid)
        if len(raw) != int(size) or _git_oid(b"blob", raw) != oid:
            raise _HistoryError("history_unavailable")
        try:
            return oid, raw.decode("utf-8", errors="strict")
        except UnicodeDecodeError as exc:
            raise _HistoryError("history_unavailable") from exc

    def lineage(self, pin: str, binding: HistoricalBinding) -> list[_Event]:
        raw = self.run(
            "log", "--follow", "--find-renames=100%", "--no-ext-diff", "--no-textconv",
            "--no-color", "--no-show-signature", f"--max-count={_MAX_EVENTS + 1}", "--format=%x00X%x00%H%x00",
            "--name-status", "-z", pin, "--", binding.path,
        )
        if not raw:
            raise _HistoryError("history_not_found")
        frames = raw.split(b"\x00X\x00")
        if frames[0] or len(frames) - 1 > _MAX_EVENTS:
            raise _HistoryError("history_limit")
        current_path = binding.path
        allowed = {binding.path, *binding.previous_paths}
        events: list[_Event] = []
        for frame in frames[1:]:
            # Git -z produces NUL-separated paths even with odd names. We
            # accept one exact A/M/D change, or a wholly unchanged path move.
            fields = frame.rstrip(b"\x00").split(b"\x00")
            try:
                commit = fields[0].decode("ascii")
                if not _SHA.fullmatch(commit) or len(fields) not in {4, 5} or fields[1]:
                    raise ValueError("unknown history shape")
                status, *paths = (f.decode("ascii") for f in fields[2:])
            except (UnicodeDecodeError, ValueError) as exc:
                raise _HistoryError("history_identity_ambiguous") from exc
            if status == "\nR100" and len(paths) == 2 and paths[1] == current_path:
                if paths[0] not in allowed:
                    raise _HistoryError("history_path_unbound")
                current_path = paths[0]
                continue  # Entirely unchanged text; not a legal change event.
            if status not in {"\nA", "\nM", "\nD"} or paths != [current_path]:
                raise _HistoryError("history_identity_ambiguous")
            event = self.event(commit, current_path, status.strip())
            if events and events[-1].day <= event.day:
                raise _HistoryError("history_ambiguous_dates")
            events.append(event)
        if not events or events[-1].change != "A" or sum(e.change == "A" for e in events) != 1:
            raise _HistoryError("history_identity_ambiguous")
        return events

    def event(self, commit: str, path: str, change: str) -> _Event:
        if _git_oid(b"commit", self.run("cat-file", "commit", commit)) != commit:
            raise _HistoryError("history_unavailable")
        raw = self.run(
            "show", "--no-patch", "--no-notes", "--no-show-signature",
            "--format=%aI%x00%cI%x00%an%x00%(trailers:key=In-force,valueonly,separator=%x1f)",
            commit,
        )
        try:
            authored, committed, author, trailer = raw.decode("utf-8").rstrip("\n").split("\x00")
            day = _day(trailer)
        except (UnicodeDecodeError, ValueError) as exc:
            raise _HistoryError("history_missing_trailer") from exc
        # The mirror attributes changes to the amending act in its Git
        # author field; the publisher's name often marks unexplained changes.
        # Return recognizable labels only and never treat them as authority.
        label = author.strip()
        attribution = label if (
            0 < len(label) <= 120 and re.fullmatch(
                r"[\w .,/()'’°§-]+", label,
            ) and re.search(r"\d{4}", label)
        ) else None
        return _Event(commit, path, day, authored, committed, attribution, change)


def _notes(
    text: str, binding: HistoricalBinding, provenance_blob: str,
) -> tuple[tuple[HistoricalTiming, ...], bool]:
    lines = [
        line for line in text.splitlines()
        if any(line.startswith(f"- {prefix}") for prefix in _SCOPE[binding.act])
    ]
    if not lines:
        raise _HistoryError("history_provenance_missing")
    article = PurePosixPath(binding.path).stem
    token = re.compile(rf"(?<![a-z0-9-]){re.escape(article)}(?![a-z0-9-])")
    notes: list[HistoricalTiming] = []
    gap = False
    retro = re.compile(
        rf"(?<![a-z0-9-]){re.escape(article)} in force (\d{{4}}-\d{{2}}-\d{{2}}), "
        r"published (\d{4}-\d{2}-\d{2}) \(([a-z0-9,-]{1,120})\)",
    )
    for line in lines:
        if not token.search(line):
            continue
        if any(phrase in line for phrase in (
            "not committed on their own", "no new dated note", "whose in-force day is earlier",
            "renumbered away", "are absent from the newest",
        )):
            gap = True
        if "took effect retroactively" in line:
            matches = list(retro.finditer(line))
            if len(matches) != len(list(token.finditer(line))):
                gap = True
            for match in matches:
                try:
                    effective, publication = _day(match[1]), _day(match[2])
                except ValueError:
                    gap = True
                    continue
                if effective >= publication:
                    gap = True
                    continue
                notes.append(HistoricalTiming(effective, publication, match[3], provenance_blob))
    return tuple(notes), gap


def _has_text(text: str) -> bool:
    # The mirror itself may use placeholders where archived wordings are
    # unavailable. Neither a placeholder nor a repeal marker is source text.
    folded = text.casefold()
    body = "\n".join(line for line in text.splitlines() if not line.lstrip().startswith("#"))
    return bool(body.strip()) and not any(
        marker in folded for marker in (
            "la source ne donne pas le texte en vigueur", "droit futur",
        )
    ) and not re.search(r"(?m)^\s*\(abrogé\)\s*$", folded)


class LexifinaHistory:
    """Exact FR history leads from the pinned local mirror, independent of engine/review.

    observed_on is an operator-supplied upper bound, not a claim that the
    history is complete. A more restrictive per-binding bound takes priority.
    """

    def __init__(
        self, repo: Path, bindings: Iterable[HistoricalBinding], *,
        pinned_commit: str = LEXIFINA_PIN, observed_on: date | None = None,
        synthetic: bool = False,
    ) -> None:
        if not _SHA.fullmatch(pinned_commit):
            raise ValueError("pin must be a full Git commit SHA")
        if synthetic is not True:
            if pinned_commit != LEXIFINA_PIN:
                raise ValueError("unexpected historical mirror pin")
            # Real operation stays unavailable in this slice. It needs the
            # independent, scope-bound operator rights receipt and a reviewed
            # importer of the pinned paths.json / article manifest first.
            raise ValueError("reviewed historical mirror installation not configured")
        if pinned_commit == LEXIFINA_PIN:
            raise ValueError("real historical mirror cannot be a synthetic fixture")
        if observed_on is not None and type(observed_on) is not date:
            raise ValueError("invalid observation date")
        self.repo = repo
        self.bindings = tuple(bindings)
        self.pin = pinned_commit
        self.observed_on = observed_on

    def lookup(self, query: HistoricalQuery) -> HistoricalLeadResult:
        def unavailable(reason: Reason, timing: HistoricalTiming | None = None) -> HistoricalLeadResult:
            status: HistoryStatus = "AMBIGUOUS" if reason in {
                "historical_binding_ambiguous", "history_ambiguous_dates", "history_identity_ambiguous",
                "retroactive_timing", "history_gap_reported", "history_path_unbound",
            } else "UNAVAILABLE"
            return HistoricalLeadResult(status, reason, query.requested_date, timing=timing)

        if query.act not in _SCOPE or (
            query.act == "belgium:code-civil" and query.subdivision not in {"book-5", "book-8"}
        ):
            return unavailable("adapter_not_built")
        if query.language != "fr":
            return unavailable("historical_language_unavailable")
        if query.requested_date is None:
            return unavailable("date_required")
        if type(query.requested_date) is not date:
            return HistoricalLeadResult("UNAVAILABLE", "invalid_requested_date", None)
        matching = [
            b for b in self.bindings
            if (b.act, b.subdivision, b.article, b.language)
            == (query.act, query.subdivision, query.article, query.language)
        ]
        if not matching:
            return unavailable("historical_binding_missing")
        if len(matching) != 1:
            return unavailable("historical_binding_ambiguous")
        binding = matching[0]
        bounds = [day for day in (self.observed_on, binding.observed_on) if day is not None]
        if not bounds:
            return unavailable("historical_snapshot_unknown")
        observed = min(bounds)
        if query.requested_date > observed:
            return unavailable("after_observed_snapshot")
        try:
            git = _Git(self.repo)
            git.verify_pin(self.pin)
            provenance = git.blob(self.pin, "REPRODUCE.md", _MAX_PROVENANCE)
            if provenance is None:
                return unavailable("history_provenance_missing")
            timing_notes, gap = _notes(provenance[1], binding, provenance[0])
            if gap:
                return unavailable("history_gap_reported")
            for note in timing_notes:
                if note.reported_effective_date <= query.requested_date < note.reported_publication_date:
                    return unavailable("retroactive_timing", note)
            events = git.lineage(self.pin, binding)
            if any(not any(e.day == n.reported_publication_date for e in events) for n in timing_notes):
                return unavailable("history_gap_reported")
            winner = next((e for e in events if e.day <= query.requested_date), None)
            if winner is None:
                return unavailable("history_before_first_record")
            if winner.change == "D":
                return unavailable("mirror_article_absent")
            blob = git.blob(winner.commit, winner.path, _MAX_BLOB)
            if blob is None or not _has_text(blob[1]):
                return unavailable("mirror_text_unavailable")
            # REPRODUCE.md documents shifts of some effective dates to the
            # publication date. Attach a note only on a unique exact match.
            published = [n for n in timing_notes if n.reported_publication_date == winner.day]
            if len(published) > 1:
                return unavailable("retroactive_timing")
            timing = published[0] if published else None
            lead = HistoricalLead(
                repository="synthetic:test", synthetic=True, pinned_commit=self.pin,
                history_commit=winner.commit, article_blob_sha=blob[0],
                article_sha256=hashlib.sha256(blob[1].encode("utf-8")).hexdigest(),
                article_path_at_commit=winner.path, mirror_in_force_trailer=winner.day,
                git_author_timestamp=winner.authored, git_committer_timestamp=winner.committed,
                amending_act_label=timing.amending_act_label if timing else winner.attribution,
                observation_upper_bound=observed, provenance_blob_sha=provenance[0],
                provenance_sha256=hashlib.sha256(provenance[1].encode("utf-8")).hexdigest(),
                timing=timing,
            )
            return HistoricalLeadResult(
                "HISTORICAL_LEAD", "historical_lead_only", query.requested_date, lead, timing,
            )
        except _HistoryError as exc:
            return unavailable(exc.reason)
        except (OSError, UnicodeError, ValueError):
            return unavailable("history_unavailable")
