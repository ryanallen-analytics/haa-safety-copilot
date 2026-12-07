"""Check, record, or re-download the raw corpus listed in data/manifest.yaml."""

import argparse
import sys
from pathlib import Path

from haa_safety_copilot.corpus import (
    FileStatus,
    ManifestError,
    check_entry,
    fetch_missing,
    load_manifest,
    record_checksums,
    save_manifest,
)

ROOT = Path(__file__).resolve().parent.parent
MANIFEST = ROOT / "data" / "manifest.yaml"


def show(statuses: list[FileStatus]) -> int:
    for status in statuses:
        line = f"{status.state:<11}{status.path}"
        if status.detail:
            line += f"  ({status.detail})"
        print(line)
    ok = sum(1 for status in statuses if status.state == "ok")
    print(f"\n{ok} of {len(statuses)} files ok")
    return 0 if ok == len(statuses) else 1


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("check", help="compare files on disk with their checksums")
    record = commands.add_parser("record", help="add checksums for files on disk")
    record.add_argument(
        "--overwrite", action="store_true", help="replace checksums already recorded"
    )
    commands.add_parser("fetch", help="re-download missing files that have a url")
    args = parser.parse_args(argv)

    try:
        entries = load_manifest(MANIFEST)
    except ManifestError as err:
        print(f"Manifest error: {err}", file=sys.stderr)
        return 2

    if args.command == "check":
        return show([check_entry(entry, ROOT) for entry in entries])

    if args.command == "record":
        updated = record_checksums(entries, ROOT, overwrite=args.overwrite)
        if updated:
            save_manifest(entries, MANIFEST)
        for path in updated:
            print(f"recorded   {path}")
        for entry in entries:
            if entry.sha256 is None:
                print(f"no file    {entry.path}")
        print(f"\n{len(updated)} checksums recorded")
        return 0

    statuses = fetch_missing(entries, ROOT)
    if not statuses:
        print("Nothing missing.")
        return 0
    return show(statuses)


if __name__ == "__main__":
    sys.exit(main())
