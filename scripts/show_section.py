"""Print a Subpart L section from the extracted text, one paragraph per line.

uv run python scripts/show_section.py            (lists the sections)
uv run python scripts/show_section.py 135.617    (prints one section)
"""

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SECTIONS = ROOT / "data/interim/text/part135_subpartL.jsonl"


def main(argv: list[str]) -> int:
    if not SECTIONS.is_file():
        print("No extracted text; run scripts/extract_text.py first.", file=sys.stderr)
        return 1
    lines = SECTIONS.read_text(encoding="utf-8").splitlines()
    records = [json.loads(line) for line in lines if line.strip()]
    if not argv:
        for record in records:
            print(f"{record['section']:<9} {record['head']}")
        return 0
    wanted = argv[0].removeprefix("§").strip()
    for record in records:
        if record["section"] == wanted:
            print(record["head"], end="\n\n")
            for paragraph in record["paragraphs"]:
                print(paragraph, end="\n\n")
            return 0
    print(f"No section {wanted}.", file=sys.stderr)
    return 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
