"""One-pass, source-native Lexifina history research index.

The artifact is separate from the CaseProof discovery/edition/authority stores.
It contains public identifiers, hashes and mirror-reported metadata only.
No article body, model call, rights grant, selected edition, or verdict.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import subprocess
import threading
from collections import Counter, defaultdict
from collections.abc import Iterator
from dataclasses import asdict, dataclass, field
from datetime import date
from pathlib import Path, PurePosixPath
from typing import IO, Literal

LEXIFINA_PIN = "7023dea256288742b76655079a4c4722555975d4"
ZERO = "0" * 40
FRAME = b"\0CASEPROOFHISTORY\0"
SHA = re.compile(r"[0-9a-f]{40}\Z")
ROOT = re.compile(r"[a-z0-9][a-z0-9/-]{0,159}\Z")
ARTICLE = re.compile(r"art-[a-z0-9-]{1,120}\.md\Z")
DAY = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}\Z")
RAW = re.compile(
    rb":([0-7]{6}) ([0-7]{6}) ([0-9a-f]{40}) ([0-9a-f]{40}) ([AMD])\Z",
)
FORMAT = (
    "%x00CASEPROOFHISTORY%x00%H%x00%(trailers:key=In-force,valueonly,separator=%x1f)"
    "%x00%(trailers:key=Published,valueonly,separator=%x1f)"
    "%x00%(trailers:key=Law,valueonly,separator=%x1f)%x00"
)
MAX_LOG = 64 * 1024 * 1024
MAX_BLOB = 8 * 1024 * 1024
MAX_RECORDS = 100_000
MAX_EVENTS = 200_000
BlobKind = Literal["text", "placeholder", "repeal_marker", "deleted"]


class HistoryImportError(ValueError):
    """Fixed diagnostic codes; never includes text read from a source."""


def _day(raw: str) -> str | None:
    try:
        if DAY.fullmatch(raw) and date.fromisoformat(raw).isoformat() == raw:
            return raw
    except ValueError:
        pass
    return None


def _oid(kind: bytes, raw: bytes) -> str:
    return hashlib.sha1(kind + b" " + str(len(raw)).encode() + b"\0" + raw,
                        usedforsecurity=False).hexdigest()


def _unique_pairs(pairs: list[tuple[str, object]]) -> dict[str, object]:
    result: dict[str, object] = {}
    for key, value in pairs:
        if key in result:
            raise HistoryImportError("duplicate_manifest_key")
        result[key] = value
    return result


@dataclass(frozen=True)
class Act:
    source_act: str
    root: str
    language: Literal["fr", "nl"]
    reported_first: str | None
    reported_last: str | None


@dataclass(frozen=True)
class Event:
    commit: str
    path: str
    git_blob_sha: str | None
    raw_sha256: str | None
    kind: BlobKind
    mirror_in_force: str | None
    reported_publication: str | None
    amending_act_label: str | None


@dataclass(frozen=True)
class Timing:
    effective: str
    publication: str
    amending_act_label: str


@dataclass
class Provision:
    source_act: str
    source_article: str
    language: str
    numac: None = None  # The source-native key is not a verified NUMAC.
    current_path: str | None = None
    current_kind: BlobKind | None = None
    events: list[Event] = field(default_factory=list)
    unresolved: set[str] = field(default_factory=set)
    timing: list[Timing] = field(default_factory=list)


@dataclass
class NativeHistoryIndex:
    pinned_commit: str
    source: str
    synthetic: bool
    observation_day: str
    paths_sha256: str
    reproduction_sha256: str
    license_sha256: str
    acts: dict[str, Act]
    records: dict[tuple[str, str], Provision]
    summary: dict[str, object]

    def metadata(self) -> dict[str, object]:
        records: list[dict[str, object]] = []
        for key in sorted(self.records):
            item = asdict(self.records[key])
            item["unresolved"] = sorted(self.records[key].unresolved)
            records.append(item)
        return {
            "schema": "caseproof-lexifina-native-history-research-v1",
            "source": self.source, "pinned_commit": self.pinned_commit,
            "synthetic": self.synthetic, "research_only": True, "edition": "NOT_ESTABLISHED",
            "observation_day": self.observation_day, "paths_sha256": self.paths_sha256,
            "reproduction_sha256": self.reproduction_sha256, "license_sha256": self.license_sha256,
            "acts": [asdict(self.acts[key]) for key in sorted(self.acts)],
            "records": records, "summary": self.summary,
        }

    def lookup(self, source_act: str, source_article: str, language: str,
               requested_date: str | None) -> dict[str, object]:
        """Source-native lookup (e.g. loi-contrats-travail/art-037), not a legal citation resolver."""
        result: dict[str, object] = {
            "source": self.source, "pinned_commit": self.pinned_commit,
            "edition": "NOT_ESTABLISHED", "research_only": True,
            "source_act": source_act, "source_article": source_article, "language": language,
            "requested_date": requested_date, "numac": None, "lead": None,
        }

        def unavailable(reason: str, *, timing: list[Timing] | None = None) -> dict[str, object]:
            result.update(status="NO_LEAD", reason=reason)
            if timing:
                result["timing"] = [asdict(t) for t in timing]
            return result

        act = self.acts.get(source_act)
        if act is None:
            return unavailable("source_act_not_indexed")
        if language != act.language:
            return unavailable("historical_language_unavailable")
        if requested_date is None or _day(requested_date) is None:
            return unavailable("historical_date_required")
        if act.reported_first is None or act.reported_last is None:
            return unavailable("mirror_span_unknown")
        if not act.reported_first <= requested_date <= min(act.reported_last, self.observation_day):
            return unavailable("outside_reported_mirror_span")
        provision = self.records.get((source_act, source_article))
        if provision is None:
            return unavailable("source_article_not_indexed")
        if provision.unresolved:
            result["details"] = sorted(provision.unresolved)
            return unavailable("history_unresolved")
        overlaps = [t for t in provision.timing if t.effective <= requested_date < t.publication]
        if overlaps:
            return unavailable("documented_retroactive_window", timing=overlaps)
        winner = next((e for e in reversed(provision.events)
                       if e.mirror_in_force is not None and e.mirror_in_force <= requested_date), None)
        if winner is None:
            return unavailable("before_first_recorded_version")
        if winner.kind != "text":
            return unavailable("mirror_" + winner.kind)
        result.update(
            status="HISTORICAL_LEAD", reason="mirror_history_only", lead=asdict(winner),
            timing=[asdict(t) for t in provision.timing if t.publication == winner.mirror_in_force],
        )
        return result


class _Git:
    def __init__(self, path: Path) -> None:
        self.path = path.resolve()
        self.env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
        self.env.update(GIT_CONFIG_GLOBAL=os.devnull, GIT_CONFIG_NOSYSTEM="1",
                        GIT_NO_REPLACE_OBJECTS="1", GIT_NO_LAZY_FETCH="1",
                        GIT_ALLOW_PROTOCOL="", GIT_TERMINAL_PROMPT="0", GIT_OPTIONAL_LOCKS="0", LC_ALL="C")
        self.base = ["git", "--no-pager", "--literal-pathspecs", "-c", "protocol.allow=never",
                     "-C", str(self.path)]

    def run(self, *args: str, timeout: int = 180, max_bytes: int = 64 * 1024) -> bytes:
        # Fixed-size chunks + a watchdog bound both buffered output and
        # blocked reads. Large log/tree requests explicitly opt into MAX_LOG.
        try:
            process = subprocess.Popen(
                [*self.base, *args], env=self.env, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
            )
        except OSError as exc:
            raise HistoryImportError("git_read_failed") from exc
        assert process.stdout is not None
        timer = threading.Timer(timeout, process.kill)
        timer.daemon = True
        timer.start()
        raw = bytearray()
        try:
            while chunk := process.stdout.read(min(65536, max_bytes + 1 - len(raw))):
                raw.extend(chunk)
                if len(raw) > max_bytes:
                    process.kill()
                    raise HistoryImportError("git_output_limit")
            if process.wait(timeout=10) != 0:
                raise HistoryImportError("git_read_failed")
            return bytes(raw)
        except (OSError, subprocess.SubprocessError) as exc:
            raise HistoryImportError("git_read_failed") from exc
        finally:
            timer.cancel()
            if process.poll() is None:
                process.kill()
                process.wait(timeout=10)
            process.stdout.close()

    def pinned_file(self, pin: str, path: str) -> bytes:
        blob = self.run("rev-parse", f"{pin}:{path}").decode("ascii").strip()
        if not SHA.fullmatch(blob):
            raise HistoryImportError("invalid_pinned_blob")
        raw = self.run("cat-file", "blob", blob, max_bytes=MAX_BLOB)
        if len(raw) > MAX_BLOB or _oid(b"blob", raw) != blob:
            raise HistoryImportError("invalid_pinned_blob")
        return raw

    def validate(self, pin: str) -> str:
        if self.run("rev-parse", "--is-shallow-repository").strip() != b"false":
            raise HistoryImportError("shallow_history")
        grafts = self.run("rev-parse", "--git-path", "info/grafts").decode("utf-8").strip()
        if (self.path / grafts).exists() or self.run("rev-list", "--merges", "--max-count=1", pin).strip():
            raise HistoryImportError("nonlinear_history")
        if _oid(b"commit", self.run("cat-file", "commit", pin, max_bytes=MAX_BLOB)) != pin:
            raise HistoryImportError("invalid_pinned_commit")
        timestamp = self.run("show", "-s", "--no-show-signature", "--format=%cI", pin).decode().strip()
        observation = _day(timestamp[:10])
        if not observation:
            raise HistoryImportError("invalid_observation")
        return observation


def _catalog(raw: bytes, reproduction: str) -> dict[str, Act]:
    try:
        doc = json.loads(raw, object_pairs_hook=_unique_pairs)
        paths = doc["paths"]
        if not isinstance(paths, dict) or len(paths) > 200:
            raise HistoryImportError("invalid_paths_manifest")
        roots = {**paths, "constitution": "constitution", "grondwet": "grondwet"}
        spans = {
            m[1]: (m[2], m[3])
            for m in re.finditer(
                r"(?m)^\| `([a-z0-9-]+)` \|[^\n]+?\|\s*\d+\s*\|\s*"
                r"(\d{4}-\d{2}-\d{2}) to (\d{4}-\d{2}-\d{2})\s*\|$", reproduction,
            )
        }
        acts: dict[str, Act] = {}
        for slug, root in roots.items():
            if not isinstance(root, str) or not ROOT.fullmatch(root) or not re.fullmatch(r"[a-z0-9-]+", slug):
                raise HistoryImportError("invalid_paths_manifest")
            if PurePosixPath(root).as_posix() != root or root in {v.root for v in acts.values()}:
                raise HistoryImportError("ambiguous_paths_manifest")
            low, high = spans.get(slug, (None, None))
            if low is not None and (not _day(low) or not high or not _day(high) or low > high):
                raise HistoryImportError("invalid_reported_span")
            acts[slug] = Act(slug, root, "nl" if root.startswith("wetboek/") or root == "grondwet"
                            else "fr", low, high)
        return acts
    except (KeyError, TypeError, json.JSONDecodeError, UnicodeDecodeError) as exc:
        raise HistoryImportError("invalid_paths_manifest") from exc


def _key(path: str, aliases: dict[str, str]) -> tuple[str, str] | None:
    p = PurePosixPath(path)
    if not ARTICLE.fullmatch(p.name):
        return None
    candidates = {slug for prefix, slug in aliases.items() if path.startswith(prefix + "/")}
    if len(candidates) != 1:
        return None
    return next(iter(candidates)), p.stem


def _frames(raw: bytes) -> Iterator[tuple[str, str | None, str | None, str | None, list[tuple[str, str, str, str]]]]:
    if len(raw) > MAX_LOG:
        raise HistoryImportError("history_log_limit")
    frames = raw.split(FRAME)
    if frames[0]:
        raise HistoryImportError("malformed_history_log")
    for frame in frames[1:]:
        data = frame.rstrip(b"\0").split(b"\0")
        # No diff file at all may leave trailing empty format fields.
        if len(data) < 6:
            continue
        try:
            commit, force, published, law = (x.decode("utf-8") for x in data[:4])
        except UnicodeDecodeError as exc:
            raise HistoryImportError("malformed_commit_metadata") from exc
        if not SHA.fullmatch(commit) or data[4] != b"" or (len(data) - 5) % 2:
            raise HistoryImportError("malformed_history_log")
        changes: list[tuple[str, str, str, str]] = []
        for i in range(5, len(data), 2):
            match = RAW.fullmatch(data[i].lstrip(b"\n"))
            if not match:
                raise HistoryImportError("malformed_history_change")
            path = data[i + 1].decode("utf-8", errors="strict")
            if ARTICLE.fullmatch(PurePosixPath(path).name):
                if match[1] not in {b"000000", b"100644"} or match[2] not in {b"000000", b"100644"}:
                    raise HistoryImportError("unsupported_article_object")
                changes.append((path, match[3].decode(), match[4].decode(), match[5].decode()))
        safe_law = law if len(law) <= 120 and re.fullmatch(r"[\w .,/()'’°§-]+", law) else None
        yield commit, _day(force), _day(published), safe_law, changes


class _Blobs:
    def __init__(self, git: _Git) -> None:
        self.process: subprocess.Popen[bytes] = subprocess.Popen(
            [*git.base, "cat-file", "--batch"], env=git.env, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
        )
        assert self.process.stdin is not None and self.process.stdout is not None
        self.inp: IO[bytes] = self.process.stdin
        self.out: IO[bytes] = self.process.stdout
        self.cached: dict[str, tuple[str, BlobKind]] = {}

    def close(self) -> None:
        self.inp.close()
        self.out.close()
        try:
            self.process.wait(timeout=10)
        except subprocess.TimeoutExpired:
            self.process.kill()
            self.process.wait(timeout=10)

    def read(self, oid: str) -> tuple[str | None, BlobKind]:
        if oid == ZERO:
            return None, "deleted"
        if oid not in self.cached:
            self.inp.write(oid.encode("ascii") + b"\n")
            self.inp.flush()
            header = self.out.readline(256).split()
            if len(header) != 3 or header[:2] != [oid.encode(), b"blob"] or not header[2].isdigit():
                raise HistoryImportError("invalid_history_blob")
            size = int(header[2])
            if not 0 <= size <= MAX_BLOB:
                raise HistoryImportError("history_blob_limit")
            raw = self.out.read(size)
            if len(raw) != size or self.out.read(1) != b"\n" or _oid(b"blob", raw) != oid:
                raise HistoryImportError("invalid_history_blob")
            text = raw.decode("utf-8", errors="strict").strip().casefold()
            kind: BlobKind = "text"
            if not text or any(marker in text for marker in (
                "la source ne donne pas le texte en vigueur", "droit futur",
                "de bron geeft niet de tekst", "de bron vermeldt niet de tekst", "toekomstig recht",
            )):
                kind = "placeholder"
            elif re.fullmatch(r"\(?\s*(abrog[ée]|opgeheven|vervallen)\s*\)?[.\s]*", text):
                kind = "repeal_marker"
            self.cached[oid] = hashlib.sha256(raw).hexdigest(), kind
        return self.cached[oid]


def _timing_notes(reproduction: str, acts: dict[str, Act],
                  records: dict[tuple[str, str], Provision]) -> Counter[str]:
    # The initial reviewed mapping covers these precisely documented source
    # headings. Other acts retain their raw mirror dates, not a guessed effect.
    labels = {
        "Constitution:": "constitution",
        "Code pénal:": "code-penal",
        "Ancien Code civil:": "ancien-code-civil",
        "Code civil (2019-):": "code-civil",
        "Code civil:": "code-civil",
        "Code judiciaire (10 octobre 1967):": "code-judiciaire",
        "Loi relative aux contrats de travail (3 juillet 1978):": "loi-contrats-travail",
    }
    # The reproduction table supplies exact titles for the other recognized acts.
    for m in re.finditer(r"(?m)^\| `([a-z0-9-]+)` \| ([^|\n]+) \|\s*\d+\s*\|", reproduction):
        slug, label = m[1], m[2].strip()
        if slug in acts:
            labels[label + ":"] = slug
    summary: Counter[str] = Counter()
    gap_phrases = ("not committed on their own", "no new dated note", "whose in-force day is earlier",
                   "renumbered away", "are absent from the newest")
    for line in reproduction.splitlines():
        if not line.startswith("- "):
            continue
        scope = next((slug for label, slug in labels.items() if line.startswith("- " + label)), None)
        if scope is None:
            if "took effect retroactively" in line or any(phrase in line for phrase in gap_phrases):
                raise HistoryImportError("unbound_reconstruction_note_scope")
            continue
        if any(phrase in line for phrase in gap_phrases):
            for article in re.findall(r"(?<![a-z0-9-])art-[a-z0-9-]+", line):
                if p := records.get((scope, article)):
                    p.unresolved.add("documented_history_gap")
        parsed = list(re.finditer(
            r"(art-[a-z0-9-]+) in force (\d{4}-\d{2}-\d{2}), published "
            r"(\d{4}-\d{2}-\d{2}) \(([a-z0-9,-]{1,120})\)", line,
        ))
        if "took effect retroactively" in line:
            tokens = Counter(re.findall(r"(?<![a-z0-9-])art-[a-z0-9-]+", line))
            if tokens != Counter(m[1] for m in parsed):
                raise HistoryImportError("unparsed_retroactive_note")
        for m in parsed:
            summary["retroactive_notes_seen"] += 1
            if p := records.get((scope, m[1])):
                if m[2] < m[3] and _day(m[2]) and _day(m[3]):
                    p.timing.append(Timing(m[2], m[3], m[4]))
                else:
                    p.unresolved.add("invalid_retroactive_note")
            else:
                summary["retroactive_notes_unmatched"] += 1
    return summary


def import_native_history(
    repository: Path, *, pin: str = LEXIFINA_PIN, synthetic: bool = False,
) -> NativeHistoryIndex:
    """Create an isolated research index. Real mode never accepts a floating/fixture pin."""
    if not SHA.fullmatch(pin) or (synthetic and pin == LEXIFINA_PIN) or (not synthetic and pin != LEXIFINA_PIN):
        raise HistoryImportError("unexpected_source_pin")
    git = _Git(repository)
    observed = git.validate(pin)
    paths = git.pinned_file(pin, "data/paths.json")
    reproduction = git.pinned_file(pin, "REPRODUCE.md")
    license_bytes = git.pinned_file(pin, "LICENSE")
    reproduction_text = reproduction.decode("utf-8", errors="strict")
    acts = _catalog(paths, reproduction_text)
    aliases: dict[str, str] = {}
    for slug, act in acts.items():
        for root in {slug, act.root}:
            if root in aliases and aliases[root] != slug:
                raise HistoryImportError("ambiguous_path_alias")
            aliases[root] = slug
    raw = git.run("log", "--reverse", "--full-history", "--raw", "-z", "--no-abbrev", "--no-renames",
                  "--no-ext-diff", "--no-textconv", "--no-show-signature", "--format=" + FORMAT,
                  pin, "--", *sorted(aliases), max_bytes=MAX_LOG)
    records: dict[tuple[str, str], Provision] = {}
    active: dict[tuple[str, str], dict[str, str]] = defaultdict(dict)
    counts: Counter[str] = Counter()
    blobs = _Blobs(git)
    try:
        for commit, force, published, law, changes in _frames(raw):
            grouped: dict[tuple[str, str], list[tuple[str, str, str, str]]] = defaultdict(list)
            for path, old, new, action in changes:
                key = _key(path, aliases)
                if key:
                    grouped[key].append((path, old, new, action))
            if grouped:
                counts["article_commits"] += 1
                if _oid(b"commit", git.run("cat-file", "commit", commit, max_bytes=MAX_BLOB)) != commit:
                    raise HistoryImportError("invalid_history_commit")
            for key, items in grouped.items():
                act = acts[key[0]]
                p = records.setdefault(key, Provision(key[0], key[1], act.language))
                counts["raw_article_changes"] += len(items)
                if len(records) > MAX_RECORDS:
                    raise HistoryImportError("history_record_limit")
                # Process all changes in a commit atomically. A pure exact path
                # move is one deletion and one addition with the same blob.
                before = dict(active[key])
                for path, old, new, _ in items:
                    if active[key].get(path, ZERO) != old:
                        p.unresolved.add("raw_history_gap")
                    if new == ZERO:
                        active[key].pop(path, None)
                    else:
                        active[key][path] = new
                after = active[key]
                if len(before) > 1 or len(after) > 1:
                    p.unresolved.add("ambiguous_source_paths")
                if len(before) == len(after) == 1 and set(before.values()) == set(after.values()):
                    if before != after:
                        counts["exact_path_moves"] += 1
                    continue
                if len(after) > 1:
                    continue
                path, oid = next(iter(after.items())) if after else (items[0][0], ZERO)
                digest, kind = blobs.read(oid)
                if force is None:
                    p.unresolved.add("missing_in_force_trailer")
                if p.events and (force is None or p.events[-1].mirror_in_force is None
                                 or p.events[-1].mirror_in_force >= force):
                    p.unresolved.add("non_unique_mirror_dates")
                if not after and not before:
                    p.unresolved.add("history_identity_gap")
                p.events.append(Event(commit, path, oid if oid != ZERO else None, digest,
                                      kind, force, published, law))
                counts["version_events"] += 1
                if counts["version_events"] > MAX_EVENTS:
                    raise HistoryImportError("history_event_limit")
        # Compare the reconstructed final state against the pinned tree, so a
        # missed history path or discarded alias is never silently accepted.
        pinned: dict[tuple[str, str], dict[str, str]] = defaultdict(dict)
        tree = git.run("ls-tree", "-r", "-z", pin, "--", *sorted(aliases), max_bytes=MAX_LOG)
        for row in tree.split(b"\0"):
            if not row:
                continue
            head, path_bytes = row.split(b"\t", 1)
            path = path_bytes.decode("utf-8", errors="strict")
            if key := _key(path, aliases):
                mode, object_kind, oid = head.decode("ascii").split()
                if mode != "100644" or object_kind != "blob" or not SHA.fullmatch(oid):
                    raise HistoryImportError("invalid_pinned_article")
                pinned[key][path] = oid
        for key in set(active) | set(pinned):
            p = records.setdefault(key, Provision(key[0], key[1], acts[key[0]].language))
            expected = pinned.get(key, {})
            if active.get(key, {}) != expected:
                p.unresolved.add("pinned_tree_mismatch")
            if len(expected) == 1:
                path, oid = next(iter(expected.items()))
                p.current_kind = blobs.read(oid)[1]
                p.current_path = path
            elif len(expected) > 1:
                p.unresolved.add("ambiguous_source_paths")
        counts["unique_blob_objects_read"] = len(blobs.cached)
    finally:
        blobs.close()
    note_summary = _timing_notes(reproduction_text, acts, records)
    for p in records.values():
        for timing in p.timing:
            if not any(e.mirror_in_force == timing.publication for e in p.events):
                p.unresolved.add("retroactive_note_without_recorded_event")
    current = Counter(p.source_act for p in records.values() if p.current_path is not None)
    language_counts = Counter(p.language for p in records.values() if p.current_path is not None)
    kinds = Counter(p.current_kind for p in records.values() if p.current_kind is not None)
    summary: dict[str, object] = {
        **counts, **note_summary, "source_acts": len(acts), "reported_date_spans": sum(a.reported_last is not None for a in acts.values()),
        "source_article_keys": len(records), "pinned_article_files": sum(len(v) for v in pinned.values()),
        "current_by_act": dict(sorted(current.items())), "current_by_language": dict(sorted(language_counts.items())),
        "current_kind": dict(sorted(kinds.items())), "unresolved_histories": sum(bool(p.unresolved) for p in records.values()),
        "history_issue_counts": dict(sorted(Counter(issue for p in records.values() for issue in p.unresolved).items())),
        "retroactive_notes_matched": sum(len(p.timing) for p in records.values()),
    }
    return NativeHistoryIndex(pin, "synthetic:test" if synthetic else "lexifina/belgium-law", synthetic,
                              observed, hashlib.sha256(paths).hexdigest(), hashlib.sha256(reproduction).hexdigest(),
                              hashlib.sha256(license_bytes).hexdigest(), acts, records, summary)
