"""Show the proposed inventory for a plain-text bordereau; write only what a reviewer confirms.

Without --confirm the run is read-only and exits 2 after printing the proposals, so no
inventory is ever created implicitly. With every piece confirmed explicitly, it writes
bordereau.toml next to the exhibit files.
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from application.litigation.text_bordereau import (  # noqa: E402
    confirmed_bordereau_toml,
    confirmations_needed,
    parse_text_bordereau,
)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("bordereau", help="plain-text inventory supplied by the firm")
    parser.add_argument("--files", required=True, help="directory holding the exhibit files")
    parser.add_argument("--language", default="fr", choices=("fr", "nl"))
    parser.add_argument("--confirm", action="append", default=[], metavar="NUMBER=FILE",
                        help="bind one piece to one file; repeat for every piece")
    parser.add_argument("--write", action="store_true", help="write bordereau.toml once every piece is confirmed")
    args = parser.parse_args()

    root = Path(args.files).resolve()
    names = sorted(p.name for p in root.iterdir() if p.is_file())
    text = Path(args.bordereau).read_text(encoding="utf-8", errors="replace")
    proposed = parse_text_bordereau(text, names)

    print(f"bordereau: {args.bordereau} (sha256 {proposed.source_sha256[:16]}…)")
    print(f"files in {root}: {', '.join(names) or '(none)'}")
    print("PROPOSED inventory — unconfirmed")
    for piece in proposed.pieces:
        shown = ", ".join(piece.candidates) or "-"
        print(f"  {piece.number:>4}  {piece.label}   -> {shown}   [{piece.note or 'candidate'}]")
    for line in proposed.unresolved:
        print(f"  unresolved line: {line}")

    choices: dict[str, str] = {}
    for item in args.confirm:
        number, _, name = item.partition("=")
        if not number or not name:
            print(f"bad --confirm {item!r}; expected NUMBER=FILE", file=sys.stderr)
            return 2
        if name not in names:
            print(f"--confirm names a file that is not in {root}: {name}", file=sys.stderr)
            return 2
        choices[number.strip()] = name

    missing = confirmations_needed(proposed, choices)
    if missing or proposed.unresolved:
        print("not written: every piece needs an explicit confirmation, and every line must parse")
        if missing:
            print("  unconfirmed: " + ", ".join(missing))
        return 2

    body = confirmed_bordereau_toml(proposed, choices, language=args.language, files=names)
    if not args.write:
        print("confirmed but not written (add --write)")
        print(body)
        return 2
    target = root / "bordereau.toml"
    if target.exists():
        print(f"refusing to overwrite an existing inventory: {target}", file=sys.stderr)
        return 2
    target.write_text(body, encoding="utf-8")
    print(f"wrote {target}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
